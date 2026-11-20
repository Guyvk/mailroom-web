"""Rotate MAILROOM_SECRET_KEY: re-encrypt every saved mailbox password, sign-in token, intake form link and own-AI key (slice 61).

    OLD_SECRET_KEY=... NEW_SECRET_KEY=... DATABASE_URL=... python -m mailroom_web.rotate [--check]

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

from .models import AiKey, IntakeSetting, Mailbox, OAuthState, User
from .security import DecryptError, SecretBox

log = logging.getLogger("mailroom_web.rotate")


def rotate(database_url, old_key, new_key, check_only=False) -> dict:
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
            db.execute(delete(OAuthState))
            db.commit()
            return {"mailboxes": len(rows), "unreadable": 0, "changed": len(rows)}
    finally:
        engine.dispose()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.rotate")
    parser.add_argument("--check", action="store_true", help="only check that the old key opens everything")
    args = parser.parse_args(argv)
    url, old, new = (os.environ.get(k, "") for k in ("DATABASE_URL", "OLD_SECRET_KEY", "NEW_SECRET_KEY"))
    if not (url and old and new):
        print("Set DATABASE_URL, OLD_SECRET_KEY and NEW_SECRET_KEY in the environment.", file=sys.stderr)
        return 2
    try:
        out = rotate(url, old, new, args.check)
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
