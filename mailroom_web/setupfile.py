"""apply_setup.py: apply a setup JSON file (categories, tags with colours) to ONE account. Dry run unless --apply.
Runs against whatever DATABASE_URL points at, so the builder never runs it on the live server."""
import argparse
import json
import sys

from sqlalchemy import select

from . import crypto
from .config import load_settings
from .db import make_engine, make_session_factory
from .models import User
from .security import SecretBox
from .tenant import TenantScope


def run(session_factory, settings, email, data, apply) -> dict:
    with session_factory() as db:
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None:
            raise ValueError("No account with that address.")
        if user.is_demo:
            raise ValueError("Demo accounts cannot be set up.")
        scope = TenantScope(db, user, settings, SecretBox(settings.secret_key))
        from . import accesslog            # slice 67: an operator tool opened this account (even a dry run): logged
        accesslog.record(db, "cli_setup_apply", "system", user_id=user.id)
        db.commit()
        plan = scope.setup_plan(data)
        plan.pop("data")
        if apply:
            run = scope.setup_apply(data)
            plan["run_id"] = run.id if run else None
        return plan


def main(argv=None):
    ap = argparse.ArgumentParser(prog="apply_setup")
    ap.add_argument("--email", required=True)
    ap.add_argument("--file", required=True)
    ap.add_argument("--apply", action="store_true", help="write (default is a dry run)")
    a = ap.parse_args(argv)
    try:
        data = json.load(open(a.file, encoding="utf-8"))
        settings = load_settings()
        out = run(make_session_factory(make_engine(settings.database_url), crypto.load_kek(settings)),
                  settings, a.email, data, a.apply)
    except crypto.KekMissing as e:
        print(str(e), file=sys.stderr)
        return 2
    except (ValueError, OSError, KeyError) as e:
        print(type(e).__name__ + ": " + (str(e) if isinstance(e, ValueError) else "cannot read file"), file=sys.stderr)
        return 2
    print(("applied" if a.apply else "dry run (nothing saved)") + ": " +
          ", ".join(f"{k.replace('_', ' ')} {len(v)}" for k, v in out.items() if isinstance(v, list)))
    return 0
