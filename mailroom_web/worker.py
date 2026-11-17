"""Sync worker: `python -m mailroom_web.worker [--once]`.

Loops over every mailbox that is due (or was asked to sync) and syncs each
on its own; one failing mailbox never affects another.
"""

import argparse
import logging
import time
from datetime import timedelta

from sqlalchemy import select

from . import sender, sync
from .config import load_settings
from .db import init_db, make_engine, make_session_factory
from .models import Mailbox, utcnow
from .security import SecretBox

log = logging.getLogger("mailroom_web.worker")


def sweep(session_factory, settings, secretbox, connect, now=None, force=False,
          transport=None):
    """One pass. Returns (ok_count, failed_count)."""
    now = now or utcnow()
    due_before = now - timedelta(seconds=settings.sync_interval_seconds)
    with session_factory() as db:
        ids = [mb.id for mb in db.scalars(select(Mailbox).order_by(Mailbox.id))
               if force or mb.sync_requested or mb.last_attempt_at is None
               or mb.last_attempt_at <= due_before]
    if transport is not None:      # replies whose undo window has passed
        sender.process_due(session_factory, settings, secretbox, transport, now)
    ok = failed = 0
    for mailbox_id in ids:
        if sync.sync_mailbox(session_factory, mailbox_id, settings, secretbox,
                             connect, now=now):
            ok += 1
        else:
            failed += 1
    with session_factory() as db:
        removed = sync.purge_expired(db, settings, now)
        db.commit()
    if removed:
        log.info("retention removed=%d", removed)
    return ok, failed


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.worker")
    parser.add_argument("--once", action="store_true", help="one pass, then exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    engine = make_engine(settings.database_url)
    init_db(engine)
    factory = make_session_factory(engine)
    box = SecretBox(settings.secret_key)
    connect = sync.real_connect(settings)
    transport = sender.RealTransport(settings)
    log.info("worker started")
    while True:
        ok, failed = sweep(factory, settings, box, connect, force=args.once,
                         transport=transport)
        if ok or failed:
            log.info("sweep done ok=%d failed=%d", ok, failed)
        if args.once:
            return 0
        time.sleep(3 if not args.once else 0)


if __name__ == "__main__":
    raise SystemExit(main())
