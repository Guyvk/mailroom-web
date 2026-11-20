"""Seal the rows written before slice 67 (field encryption at rest), in batches. Also the way back.

    python -m mailroom_web.encrypt_existing --dry-run      # count what would be sealed, change nothing
    python -m mailroom_web.encrypt_existing                # seal, batch by batch (safe to stop and run again)
    python -m mailroom_web.encrypt_existing --rollback --dry-run
    python -m mailroom_web.encrypt_existing --rollback     # open everything back to plain text (before a downgrade)

DATABASE_URL and KEK_FILE (or ALLOW_DEV_KEK on a development machine) come from the environment, like the app.
Stop the web app and the worker and take a backup first (docs/OPERATIONS.md). Each batch is one transaction;
a value that is already sealed is left alone, so a run that stopped half way just continues. Every user gets
their data key the first time one of their rows is sealed. Only table names and counts are printed.
"""

import argparse
import sys

from sqlalchemy import LargeBinary, Text, bindparam, select, update
from sqlalchemy.orm import attributes

from . import crypto, models  # registers the sealed columns
from .config import load_settings
from .db import make_engine, make_session_factory

BATCH = 200


def _needs_seal(row, spec) -> list:
    d = row.__dict__
    cols = [c for c in spec.text if isinstance(d.get(c), str) and d.get(c) not in crypto._EMPTY
            and not crypto.is_token(d.get(c))]
    cols += [c for c in spec.binary if isinstance(d.get(c), (bytes, bytearray, memoryview)) and len(d.get(c))
             and not crypto.is_sealed_bytes(d.get(c))]
    for col, (src, _fn) in spec.derived.items():
        if src in cols or (isinstance(d.get(col), str) and d.get(col) and not crypto._BIDX_RE.match(d.get(col))):
            cols.append(col)
    for src, bcol in spec.blind.items():
        v = d.get(src)
        if d.get(bcol) is None and src not in cols and (isinstance(v, crypto.Sealed) or crypto.is_token(v)):
            cols.append(src)          # sealed already but its blind index is missing: recompute
    return cols


def _ready(factory, cls, out) -> bool:
    """A table this database does not have (yet), or not with every column, has nothing to do: skipped, said so."""
    from sqlalchemy import inspect
    with factory() as db:
        insp = inspect(db.get_bind())
        if cls.__tablename__ not in insp.get_table_names():
            return False
        have = {c["name"] for c in insp.get_columns(cls.__tablename__)}
    if set(cls.__table__.columns.keys()) - have:
        out(f"{cls.__tablename__}: skipped (not migrated: run alembic upgrade head first)")
        return False
    return True


def ensure_keys(factory, dry_run=False, out=print) -> int:
    """Every account gets its data key now (in one quiet pass), not on a busy first request later."""
    from .models import User, UserKey
    with factory() as db:
        missing = list(db.scalars(select(User.id).where(User.id.not_in(select(UserKey.user_id)))))
        if not dry_run:
            for uid in missing:
                crypto.ring_for(db, uid)
            db.commit()
    if missing:
        out(f"user_keys: {len(missing)} {'to make' if dry_run else 'made'}")
    return len(missing)


def seal(factory, dry_run=False, batch=BATCH, out=print) -> dict:
    counts = {}
    if _ready(factory, models.UserKey, out) and _ready(factory, models.User, out):
        ensure_keys(factory, dry_run, out)
    for cls, spec in crypto.SPECS.items():
        if not _ready(factory, cls, out):
            continue
        last, n = 0, 0
        while True:
            with factory() as db:
                rows = list(db.scalars(select(cls).where(cls.id > last).order_by(cls.id).limit(batch)))
                if not rows:
                    break
                last = rows[-1].id
                for row in rows:
                    cols = _needs_seal(row, spec)
                    if not cols:
                        continue
                    n += 1
                    if dry_run:
                        continue
                    for col in cols:
                        v = row.__dict__.get(col)
                        if col in spec.blind and (isinstance(v, crypto.Sealed) or crypto.is_token(v)):
                            # only the blind index is missing: open the value with the owner's key to recompute it
                            crypto.unlock(db, row.user_id)
                        attributes.flag_modified(row, col)
                if not dry_run:
                    db.commit()
        counts[spec.table] = n
        if n:
            out(f"{spec.table}: {n} rows {'to seal' if dry_run else 'sealed'}")
    return counts


def rollback(factory, dry_run=False, batch=BATCH, out=print) -> dict:
    """Write every sealed value back as plain text (raw UPDATEs that skip the guard), blind indexes emptied."""
    counts = {}
    for cls, spec in crypto.SPECS.items():
        if not _ready(factory, cls, out):
            continue
        tbl = cls.__table__
        last, n = 0, 0
        while True:
            with factory() as db:
                rows = list(db.scalars(select(cls).where(cls.id > last).order_by(cls.id).limit(batch)))
                if not rows:
                    break
                last = rows[-1].id
                for row in rows:
                    d = row.__dict__
                    sealed = [c for c in spec.text if isinstance(d.get(c), crypto.Sealed) or crypto.is_token(d.get(c))]
                    sealed += [c for c in spec.binary if isinstance(d.get(c), crypto.Sealed) or crypto.is_sealed_bytes(d.get(c))]
                    if not sealed:
                        continue
                    n += 1
                    if dry_run:
                        continue
                    crypto.unlock(db, row.user_id)
                    values = {}
                    for c in spec.text + spec.binary:
                        if c in sealed:
                            values[c] = bindparam(f"v_{c}", d.get(c), type_=LargeBinary() if c in spec.binary else Text())
                    for src, bcol in spec.blind.items():
                        values[bcol] = None
                    for col, (src, fn) in spec.derived.items():
                        values[col] = bindparam(f"v_{col}", fn(d.get(src) or ""), type_=Text())
                    db.execute(update(tbl).where(tbl.c.id == row.id).values(**values))
                if not dry_run:
                    db.commit()
        counts[spec.table] = n
        if n:
            out(f"{spec.table}: {n} rows {'to open' if dry_run else 'opened'}")
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.encrypt_existing")
    parser.add_argument("--dry-run", action="store_true", help="only count, change nothing")
    parser.add_argument("--rollback", action="store_true", help="open everything back to plain text")
    parser.add_argument("--batch", type=int, default=BATCH)
    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        kek = crypto.load_kek(settings)
    except Exception as e:                 # a config problem: the message names the setting, never a key
        print(str(e), file=sys.stderr)
        return 2
    engine = make_engine(settings.database_url)
    try:
        factory = make_session_factory(engine, kek)
        counts = (rollback if args.rollback else seal)(factory, args.dry_run, max(1, args.batch))
    finally:
        engine.dispose()
    total = sum(counts.values())
    verb = ("would open" if args.dry_run else "opened") if args.rollback else ("would seal" if args.dry_run else "sealed")
    print(f"{verb} {total} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
