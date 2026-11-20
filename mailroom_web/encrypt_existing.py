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

from sqlalchemy import LargeBinary, Text, bindparam, delete, func, select, type_coerce, update
from sqlalchemy.orm.attributes import set_committed_value

from . import crypto, models  # registers the sealed columns
from .config import load_settings
from .db import make_engine, make_session_factory

BATCH = 200


def _tok(v):
    """The sealed-looking token a loaded value holds (str or bytes), or None."""
    if isinstance(v, crypto.Sealed):
        return v.token
    if crypto.is_token(v) or crypto.is_sealed_bytes(v):
        return v
    return None


def _decide(row, spec, ring) -> dict:
    """{column: plain value to write again} for one row; {} when the row is already right.

    A value counts as sealed only if it really opens with the owner's key (trial decryption): plain text that
    merely looks like a sealed value ("mre1:...", b"MRE1...") is plain text and gets sealed. Blind indexes and
    tag keys are recomputed whenever they differ from what the opened value gives."""
    d = row.__dict__
    plain, fix = {}, {}
    for col in spec.text + spec.binary:
        v = d.get(col)
        tok = _tok(v)
        if tok is not None:
            try:
                if ring is None:
                    raise crypto.CryptoError("no key yet")
                plain[col] = (ring.open_bytes if col in spec.binary else ring.open)(spec.label(col), tok)
            except crypto.CryptoError:
                fix[col] = plain[col] = bytes(tok) if col in spec.binary else tok     # plain text shaped like a token
        elif isinstance(v, (str, bytes, bytearray, memoryview)) and len(v) and v not in crypto._EMPTY:
            fix[col] = plain[col] = bytes(v) if col in spec.binary else v
        else:
            plain[col] = v
    for src, bcol in spec.blind.items():
        p = plain.get(src)
        if isinstance(p, str) and p:
            if ring is None or d.get(bcol) != ring.bidx(spec.label(src), p):
                fix.setdefault(src, p)
        elif d.get(bcol) is not None:
            fix.setdefault(src, p or "")
    for col, (src, fn) in spec.derived.items():
        p = plain.get(src)
        if isinstance(p, str) and p:
            want = fn(p)
            if ring is None or d.get(col) != ring.bidx(spec.label(col), want):
                fix[col] = want
    return fix


MARK = "seal_complete"


def _marked(factory) -> bool:
    from .models import AccessLog
    with factory() as db:
        return db.scalar(select(AccessLog.id).where(AccessLog.action == MARK, AccessLog.user_id.is_(None))) is not None


def pending(factory) -> int:
    """How many rows still need sealing: 0 at once after a complete seal (the guard keeps it that way)."""
    if not _ready(factory, models.AccessLog, lambda _l: None) or _marked(factory):
        return 0
    return sum(seal(factory, dry_run=True, out=lambda _l: None).values())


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


def seal(factory, dry_run=False, batch=BATCH, out=print, force=False) -> dict:
    """Seal every row stored before slice 67. Once a full run has finished (a mark in the access log), later runs
    return at once: from then on nothing plain can reach a sealed column. Each user whose data the check opened
    finds that in their staff access log."""
    from . import accesslog
    counts = {}
    if not (_ready(factory, models.UserKey, out) and _ready(factory, models.User, out)
            and _ready(factory, models.AccessLog, out)):
        return counts
    with factory() as db:
        crypto.verify_kek(db.connection(), crypto._kek(db))
    if _marked(factory) and not force:
        return counts
    ensure_keys(factory, dry_run, out)
    opened = set()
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
                    uid = row.user_id
                    ring = crypto.peek_ring(db, uid) if dry_run else crypto.ring_for(db, uid)
                    if ring is not None:
                        opened.add(uid)
                    fix = _decide(row, spec, ring)
                    if not fix:
                        continue
                    n += 1
                    if dry_run:
                        continue
                    for col, value in fix.items():
                        set_committed_value(row, col, None)    # never compare with a sealed placeholder
                        setattr(row, col, value)
                if not dry_run:
                    db.commit()
        counts[spec.table] = n
        if n:
            out(f"{spec.table}: {n} rows {'to seal' if dry_run else 'sealed'}")
    if not dry_run:
        with factory() as db:
            for uid in sorted(opened):
                accesslog.record(db, "cli_seal", "system", user_id=uid)
            accesslog.record(db, MARK, "system")
            db.commit()
    return counts


def rollback(factory, dry_run=False, batch=BATCH, out=print) -> dict:
    """Write every sealed value back as plain text (raw UPDATEs that skip the guard), blind indexes emptied. When
    nothing sealed is left, the data keys and the seal mark are deleted (then a downgrade is allowed). Each user
    whose data was opened finds that in their staff access log until the downgrade drops it."""
    from . import accesslog
    counts, users = {}, set()
    if _ready(factory, models.UserKey, out):
        with factory() as db:
            crypto.verify_kek(db.connection(), crypto._kek(db))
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
                    users.add(row.user_id)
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
    if not dry_run:
        left = sealed_left(factory)
        with factory() as db:
            for uid in sorted(users):
                accesslog.record(db, "cli_rollback", "system", user_id=uid)
            if not left:
                db.execute(delete(models.UserKey))
                db.execute(delete(models.AccessLog).where(models.AccessLog.action == MARK))
            db.commit()
        if left:
            out(f"{left} sealed values are left (another key?): the data keys were kept")
    return counts


def sealed_left(factory) -> int:
    """Values still sealed anywhere (a raw prefix check, no key needed)."""
    n = 0
    for cls, spec in crypto.SPECS.items():
        if not _ready(factory, cls, lambda _l: None):
            continue
        tbl = cls.__table__
        with factory() as db:
            for col in spec.text:
                n += db.scalar(select(func.count()).select_from(tbl).where(type_coerce(tbl.c[col], Text).like(crypto.PREFIX + "%"))) or 0
            for col in spec.binary:
                n += sum(1 for (v,) in db.execute(select(type_coerce(tbl.c[col], LargeBinary)).where(tbl.c[col].isnot(None)))
                         if crypto.is_sealed_bytes(v))
    return n


def _key_status() -> int:
    from sqlalchemy import inspect, text
    try:
        settings = load_settings()
        engine = make_engine(settings.database_url)
        try:
            with engine.connect() as conn:
                if "user_keys" not in inspect(conn).get_table_names():
                    return 0
                return 3 if conn.execute(text("SELECT count(*) FROM user_keys")).scalar() else 0
        finally:
            engine.dispose()
    except Exception as e:
        print(f"cannot check the database ({type(e).__name__})", file=sys.stderr)
        return 2


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.encrypt_existing")
    parser.add_argument("--dry-run", action="store_true", help="only count, change nothing")
    parser.add_argument("--rollback", action="store_true", help="open everything back to plain text")
    parser.add_argument("--batch", type=int, default=BATCH)
    parser.add_argument("--key-status", action="store_true",
                        help="exit 0 when the database holds no data keys, 3 when it does (needs no key file)")
    args = parser.parse_args(argv)
    if args.key_status:
        return _key_status()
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
    except crypto.KekMismatch as e:
        print(str(e), file=sys.stderr)
        return 2
    finally:
        engine.dispose()
    total = sum(counts.values())
    verb = ("would open" if args.dry_run else "opened") if args.rollback else ("would seal" if args.dry_run else "sealed")
    print(f"{verb} {total} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
