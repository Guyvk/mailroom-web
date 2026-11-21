"""Rotate MAILROOM_SECRET_KEY: re-encrypt every saved mailbox password, sign-in token, intake form link and own-AI key (slice 61).
Or (slice 67) rotate the key-encryption key: re-wrap every user's data key with a new KEK file.

    OLD_SECRET_KEY=... NEW_SECRET_KEY=... DATABASE_URL=... python -m mailroom_web.rotate [--check]
    OLD_KEK_FILE=... NEW_KEK_FILE=... DATABASE_URL=... python -m mailroom_web.rotate --kek [--check]

The users' content itself is sealed with their own data keys (crypto.py), which do not change: rotating the KEK
only re-wraps those keys, so it is quick and touches one small table. Without a KEK file (development with
ALLOW_DEV_KEK=1) the KEK is derived from the secret, so a secret rotation re-wraps the data keys in the same
transaction. With a KEK file, rotating the secret leaves the data keys alone.

The keys come from the environment, never from arguments (arguments show up in process lists). Stop the
web app and the worker and take a backup first (docs/OPERATIONS.md). All or nothing: if any password
cannot be read with the old key nothing is changed and the count is printed. Everything is done in one
transaction. `--check` only reads. Short-lived Microsoft sign-in states are discarded (they live ten minutes).
Other things derived from the key stop working after the change, by design: browser sessions' form tokens
(people just reload), old unsubscribe links in sent mails, and export links not yet used.
"""

import argparse
import logging
import os
import sys

from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from . import crypto
from .models import AiKey, IntakeSetting, Mailbox, OAuthState, User, UserKey
from .security import DecryptError, SecretBox


def _rewrap(db, old_kek, new_kek):
    """{row id: new wrapped key} for every user's data key, plus how many could not be opened with old_kek."""
    fresh, unreadable = {}, 0
    for row in db.scalars(select(UserKey).order_by(UserKey.id)):
        try:
            fresh[row.id] = crypto.wrap_dek(new_kek, row.user_id, crypto.unwrap_dek(old_kek, row.user_id, row.wrapped))
        except crypto.CryptoError:
            unreadable += 1
    return fresh, unreadable


def _apply_rewrap(db, fresh, new_kek):
    kid = crypto.kek_id(new_kek)
    for row in db.scalars(select(UserKey)):
        row.wrapped, row.kek_id = fresh[row.id], kid


def rotate_kek(database_url, old_kek: bytes, new_kek: bytes, check_only=False) -> dict:
    """Re-wrap every data key with the new KEK. All or nothing, one transaction."""
    if old_kek == new_kek:
        raise ValueError("The new key file holds the same key as the old one.")
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            fresh, unreadable = _rewrap(db, old_kek, new_kek)
            if unreadable or check_only:
                db.rollback()
                return {"keys": len(fresh) + unreadable, "unreadable": unreadable, "changed": 0}
            _apply_rewrap(db, fresh, new_kek)
            db.commit()
            return {"keys": len(fresh), "unreadable": 0, "changed": len(fresh)}
    finally:
        engine.dispose()

log = logging.getLogger("mailroom_web.rotate")


def rotate(database_url, old_key, new_key, check_only=False, old_kek=None, new_kek=None) -> dict:
    """old_kek/new_kek: only when the KEK is derived from the secret (development): the data keys are re-wrapped too."""
    if len(new_key) < 32 or "change-me" in new_key.lower():
        raise ValueError("The new key must be at least 32 random characters.")
    if old_key == new_key:
        raise ValueError("The new key is the same as the old one.")
    old, new = SecretBox(old_key), SecretBox(new_key)
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            # Demo accounts hold no password (empty on purpose); they are not customer secrets.
            rows = list(db.scalars(select(Mailbox).join(User, User.id == Mailbox.user_id)
                                   .where(User.is_demo.is_(False)).order_by(Mailbox.id)))
            unreadable = 0
            fresh = {}
            for mb in rows:
                try:
                    fresh[mb.id] = new.encrypt(old.decrypt(mb.password_enc, mb.user_id), mb.user_id)
                except DecryptError:
                    unreadable += 1
            links = list(db.scalars(select(IntakeSetting).where(IntakeSetting.token_enc != "")))   # intake form links (slice 57)
            fresh_links = {}
            for row in links:
                try:
                    fresh_links[row.id] = new.encrypt(old.decrypt(row.token_enc, row.user_id), row.user_id)
                except DecryptError:
                    unreadable += 1
            ai_rows = list(db.scalars(select(AiKey).where(AiKey.key_enc != "")))        # own AI keys (slice 61)
            fresh_ai = {}
            for row in ai_rows:
                try:
                    fresh_ai[row.id] = new.encrypt(old.decrypt(row.key_enc, row.user_id), row.user_id)
                except DecryptError:
                    unreadable += 1
            fresh_keys = {}
            if old_kek is not None and new_kek is not None:          # slice 67: data keys, in the same transaction
                fresh_keys, bad_keys = _rewrap(db, old_kek, new_kek)
                unreadable += bad_keys
            if unreadable:
                db.rollback()
                return {"mailboxes": len(rows), "unreadable": unreadable, "changed": 0}
            if check_only:
                return {"mailboxes": len(rows), "unreadable": 0, "changed": 0}
            for mb in rows:
                mb.password_enc = fresh[mb.id]
            for row in links:
                row.token_enc = fresh_links[row.id]
            for row in ai_rows:
                row.key_enc = fresh_ai[row.id]
            if fresh_keys:
                _apply_rewrap(db, fresh_keys, new_kek)
            db.execute(delete(OAuthState))
            db.commit()
            return {"mailboxes": len(rows), "unreadable": 0, "changed": len(rows)}
    finally:
        engine.dispose()


def _main_kek(check):
    url, old_path, new_path = (os.environ.get(k, "") for k in ("DATABASE_URL", "OLD_KEK_FILE", "NEW_KEK_FILE"))
    if not (url and old_path and new_path):
        print("Set DATABASE_URL, OLD_KEK_FILE and NEW_KEK_FILE in the environment.", file=sys.stderr)
        return 2
    try:
        out = rotate_kek(url, crypto.read_kek_file(old_path), crypto.read_kek_file(new_path), check)
    except (ValueError, OSError, crypto.KekMissing) as e:
        print(str(e), file=sys.stderr)
        return 2
    if out["unreadable"]:
        print(f"STOP: {out['unreadable']} of {out['keys']} data keys cannot be opened with the old key file. "
              "Nothing was changed.", file=sys.stderr)
        return 1
    print(("checked" if check else "re-wrapped") + f" {out['keys']} data keys")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.rotate")
    parser.add_argument("--check", action="store_true", help="only check that the old key opens everything")
    parser.add_argument("--kek", action="store_true", help="rotate the key file (KEK) instead of the secret")
    args = parser.parse_args(argv)
    if args.kek:
        return _main_kek(args.check)
    url, old, new = (os.environ.get(k, "") for k in ("DATABASE_URL", "OLD_SECRET_KEY", "NEW_SECRET_KEY"))
    if not (url and old and new):
        print("Set DATABASE_URL, OLD_SECRET_KEY and NEW_SECRET_KEY in the environment.", file=sys.stderr)
        return 2
    set_path = os.environ.get("KEK_FILE", "").strip()
    kek_path = set_path or "/etc/mailroom/kek"
    old_kek = new_kek = None
    if not os.path.lexists(kek_path):
        dev = os.environ.get("ALLOW_DEV_KEK", "").strip().lower() in ("1", "true", "yes", "on")
        if set_path or not dev:
            print(f"No key file at {kek_path} (KEK_FILE). Rotating the secret would leave the data keys "
                  "unreadable; nothing was changed.", file=sys.stderr)
            return 2
        from types import SimpleNamespace
        try:
            old_kek, new_kek = (crypto.load_kek(SimpleNamespace(kek_file="", allow_dev_kek=True, secret_key=k,
                                                                database_url=url, base_url=os.environ.get("BASE_URL", "")))
                                for k in (old, new))
        except crypto.KekMissing as e:
            print(str(e), file=sys.stderr)
            return 2
    try:
        out = rotate(url, old, new, args.check, old_kek=old_kek, new_kek=new_kek)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    if out["unreadable"]:
        print(f"STOP: {out['unreadable']} of {out['mailboxes']} saved passwords cannot be read with the old key. "
              "Nothing was changed. Is OLD_SECRET_KEY really the key the app has been using?", file=sys.stderr)
        return 1
    print(("checked" if args.check else "re-encrypted") + f" {out['mailboxes']} mailbox passwords")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
