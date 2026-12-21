"""List anything still unset or unsafe in the server's settings.

    python -m mailroom_web.check [--env-file /etc/mailroom/env]      (or deploy/check.sh)

Prints UNSET (things a live Mailroom needs) and UNSAFE (things that are set wrongly) and NOTE lines
(optional features that are off). Exit code 0 when there is nothing under UNSET or UNSAFE, else 1.
It never prints a secret value, only the name of the setting and what is wrong with it.
"""

import argparse
import os
import stat
import sys
from pathlib import Path
from urllib.parse import urlparse

from . import offsite

REQUIRED = [
    ("MAILROOM_SECRET_KEY", "the app key (encrypts saved mailbox passwords)"),
    ("DATABASE_URL", "the database"),
    ("BASE_URL", "the public address"),
    ("MAIL_SMTP_HOST", "the transactional mail server (sign-in links cannot be sent without it)"),
    ("MAIL_FROM", "the From address of Mailroom's own mail"),
    ("BACKUP_PASSPHRASE", "the backup passphrase"),
    ("OPERATOR_EMAIL", "where alerts and the Monday mail go"),
    ("ADMIN_EMAILS", "who may open /admin"),
    ("STATE_DIR", "where alerts and the worker heartbeat are kept (add STATE_DIR=/var/lib/mailroom)"),
]


def _truthy(v):
    return (v or "").strip().lower() in ("1", "true", "yes", "on")


def check(env, env_file=None):
    unset, unsafe, notes = [], [], []
    get = lambda k: (env.get(k) or "").strip()
    for key, what in REQUIRED:
        if not get(key):
            unset.append(f"{key}: {what}")
    key = get("MAILROOM_SECRET_KEY")
    if key and (len(key) < 32 or "change-me" in key.lower()):
        unsafe.append("MAILROOM_SECRET_KEY: too short or still a placeholder (use 32+ random characters)")
    pw = get("BACKUP_PASSPHRASE")
    if pw and (len(pw) < 16 or "change-me" in pw.lower()):
        unsafe.append("BACKUP_PASSPHRASE: too short or still a placeholder (use 16+ characters)")
    if key and pw and key == pw:
        unsafe.append("BACKUP_PASSPHRASE: the same as MAILROOM_SECRET_KEY (keep them different)")
    url = get("DATABASE_URL")
    if url.startswith("sqlite"):
        unsafe.append("DATABASE_URL: SQLite is for development; production uses Postgres")
    if url and "change-me" in url.lower():
        unsafe.append("DATABASE_URL: still holds a placeholder password")
    base = get("BASE_URL")
    if base and urlparse(base).scheme != "https":
        unsafe.append("BASE_URL: must start with https:// (sign-in cookies and links need it)")
    if base and ("localhost" in base or "127.0.0.1" in base):
        unsafe.append("BASE_URL: points at this machine; people receive links that cannot open")
    if get("SIGNUP_MODE").lower() == "open":
        notes.append("SIGNUP_MODE is open: anyone can create an account (default is invite-only)")
    else:
        notes.append("SIGNUP_MODE is invite (default): a new address needs an invite code made in /admin")
    if get("MAIL_BACKEND").lower() != "smtp":
        unsafe.append("MAIL_BACKEND: must be smtp (the default only prints mails to a log)")
    if get("SCHEMA_MANAGED").lower() != "alembic":
        unsafe.append("SCHEMA_MANAGED: must be alembic in production")
    if _truthy(get("ALLOW_PRIVATE_HOSTS")):
        unsafe.append("ALLOW_PRIVATE_HOSTS: must be off in production (it lets customers aim Mailroom at your network)")
    if _truthy(get("ALLOW_DEV_KEK")):
        unsafe.append("ALLOW_DEV_KEK: development only (the key is derived from the secret); production uses the key file")
    kek_path = get("KEK_FILE") or "/etc/mailroom/kek"
    if env_file:                      # on the server: the key file itself (slice 67), never its content
        from . import crypto
        if not os.path.lexists(kek_path):
            unset.append(f"KEK_FILE: no key file at {kek_path} (deploy/setup.sh makes it; on a server with data, "
                         "put back the saved copy)")
        else:
            try:
                crypto.read_kek_file(kek_path)
            except crypto.KekMissing as e:
                unsafe.append(f"KEK_FILE: {e}")
    if _truthy(get("PAYMENT_ACCEPT_TEST")):
        unsafe.append("PAYMENT_ACCEPT_TEST: on means test-mode orders unlock real accounts")
    if get("UNDO_SECONDS") == "0":
        notes.append("UNDO_SECONDS is 0: no undo window after pressing Send")
    if _truthy(get("PAYMENT_REQUIRED")):
        price = get("PRICE_CENTS")
        if price and (not price.isdigit() or int(price) < 1):
            unsafe.append("PRICE_CENTS: zero or not a number, so a free order would unlock an account")
        for k, what in (("STRIPE_WEBHOOK_SECRET", "Stripe's webhook signing secret"),
                        ("CHECKOUT_URL", "the buy link")):
            if not get(k):
                unset.append(f"{k}: {what} (PAYMENT_REQUIRED is on)")
    else:
        notes.append("PAYMENT_REQUIRED is off: everyone who signs in can use Mailroom without paying")
    notes.append("FRIENDS_LINK is off: the private /kelp-can-try page answers 404" if get("FRIENDS_LINK").lower() in ("0", "false", "no", "off")
                 else "FRIENDS_LINK is on (default): the private page /kelp-can-try gives friends a free invite")
    if _truthy(get("WAITLIST_AUTO_INVITE")):
        notes.append("WAITLIST_AUTO_INVITE is on: the public waitlist form hands out free invites (default is off)")
    if get("DONATE_URL") and not get("DONATE_LINK_ID"):
        unset.append("DONATE_LINK_ID: the plink_ id of the chip-in Payment Link (DONATE_URL is set; without it a gift is read as an under-priced order)")
    if get("DONATE_URL"):
        notes.append("DONATE_URL is set: free (friend) accounts see the chip-in note after 10 days of use")
    if _truthy(get("OFFSITE_ALLOW_HTTP")):
        unsafe.append("OFFSITE_ALLOW_HTTP: on lets backups travel to the storage without TLS (tests only)")
    try:
        if offsite.from_env(env) is None:
            if any(get(k) for k in ("OFFSITE_ENDPOINT", "OFFSITE_BUCKET", "OFFSITE_ACCESS_KEY", "OFFSITE_SECRET_KEY")):
                unset.append("OFFSITE_*: only some of the four off-server storage settings are filled in")
            else:
                notes.append("OFFSITE_* not set: backups stay on this server only (a dead server loses them)")
    except offsite.OffsiteError as e:
        unsafe.append(f"OFFSITE_ENDPOINT: {e}")
    if not get("BACKUP_DIR"):
        notes.append("BACKUP_DIR not set here: alerts cannot read the backup status")
    if not get("ANTHROPIC_API_KEY"):
        notes.append("ANTHROPIC_API_KEY not set: the AI draft button is off")
    if not get("MS_CLIENT_ID"):
        notes.append("MS_CLIENT_ID not set: Sign in with Microsoft is off (Outlook/Hotmail cannot connect)")
    if env_file:
        p = Path(env_file)
        try:
            mode = stat.S_IMODE(p.stat().st_mode)
            if mode & 0o007:
                unsafe.append(f"{p}: readable by every user on the server (chmod 640)")
            if mode & 0o020:
                unsafe.append(f"{p}: writable by a group (chmod 640)")
        except OSError:
            unset.append(f"{p}: cannot be read")
    return unset, unsafe, notes


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.check")
    parser.add_argument("--env-file", help="check this file (default: the environment as it is)")
    args = parser.parse_args(argv)
    env = dict(os.environ)
    if args.env_file:
        from .backup import _load_env_file
        env = {}
        saved = dict(os.environ)
        try:
            os.environ.clear()
            _load_env_file(args.env_file)
            env = dict(os.environ)
        finally:
            os.environ.clear()
            os.environ.update(saved)
    unset, unsafe, notes = check(env, args.env_file)
    for title, items in (("UNSET", unset), ("UNSAFE", unsafe), ("NOTE", notes)):
        for item in items:
            print(f"{title}: {item}")
    if not (unset or unsafe):
        print("OK: nothing unset or unsafe." + (" (See the notes above.)" if notes else ""))
        return 0
    print(f"{len(unset)} unset, {len(unsafe)} unsafe. Fix these, then run this check again.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
