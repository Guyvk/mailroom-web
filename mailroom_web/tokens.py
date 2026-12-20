"""Personal access tokens for "Connect another app" (slice 33).

The token is random, shown once, stored only as a hash, and carries one scope (`sync`).
`authenticate` is the only system-level lookup: it turns a token into its user, and
everything after that goes through TenantScope. Operator CLI (prints the token once):

    python -m mailroom_web.tokens create --email <address> --name <label>
"""

import argparse
import sys
from datetime import timedelta

from sqlalchemy import select

from .models import ApiToken, User, utcnow
from .security import hash_token, new_token

PREFIX = "mrw_"
MAX_TOKENS = 5
TOUCH_EVERY = timedelta(minutes=1)


def make_token() -> str:
    return PREFIX + new_token()


def authenticate(db, raw: str):
    """(user, token) for a live token, else None. Updates last_used_at at most once a minute."""
    if not raw or not raw.startswith(PREFIX) or len(raw) > 200:
        return None
    tok = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(raw),
                                           ApiToken.revoked_at.is_(None), ApiToken.scope == "sync"))
    if tok is None:
        return None
    user = db.get(User, tok.user_id)
    if user is None or user.is_demo:
        return None
    now = utcnow()
    if tok.last_used_at is None or now - tok.last_used_at > TOUCH_EVERY:
        tok.last_used_at = now
        db.commit()
    return user, tok


def main(argv=None, session_factory=None, settings=None):
    from .config import load_settings
    from .db import make_engine, make_session_factory
    from .security import SecretBox
    from .tenant import TenantScope, TokenLimitReached
    parser = argparse.ArgumentParser(prog="mailroom_web.tokens")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="make a sync token for an existing account")
    c.add_argument("--email", required=True)
    c.add_argument("--name", required=True)
    args = parser.parse_args(argv)
    settings = settings or load_settings()
    engine = None if session_factory else make_engine(settings.database_url)
    if session_factory is None:
        from . import crypto
        session_factory = make_session_factory(engine, crypto.load_kek(settings))
    try:
        with session_factory() as db:
            user = db.scalar(select(User).where(User.email == args.email.strip().lower()))
            if user is None or user.is_demo:
                print("No account with that email address.", file=sys.stderr)
                return 2
            try:
                _, raw = TenantScope(db, user, settings, SecretBox(settings.secret_key)).create_token(args.name)
                from . import accesslog     # slice 67: an operator tool opened this account: the user sees it
                accesslog.record(db, "cli_token_create", "system", user_id=user.id)
                db.commit()
            except TokenLimitReached:
                print(f"That account already has {MAX_TOKENS} tokens. Revoke one in Settings > Connected apps first.", file=sys.stderr)
                return 1
            print(raw)
            return 0
    finally:
        if engine is not None:
            engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
