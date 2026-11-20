"""Sync worker: `python -m mailroom_web.worker [--once]`.

Loops over every mailbox that is due (or was asked to sync) and syncs each
on its own; one failing mailbox never affects another.
"""

import argparse
import logging
import time
from datetime import timedelta

from sqlalchemy import select

from . import alerts, beta, demo, ending, exports_mail, intake, morning, msauth, notify, payments, sender, sync
from .config import load_settings
from .db import init_db, make_engine, make_session_factory
from .mailer import make_mailer
from .models import Mailbox, utcnow
from .security import SecretBox

log = logging.getLogger("mailroom_web.worker")


def is_due(mb, settings, now) -> bool:
    """Every few minutes; after failures wait twice as long each time (up to
    max_backoff_seconds); while older months are still being read, go again at
    once. "Sync now" always goes."""
    if mb.sync_requested or mb.last_attempt_at is None:
        return True
    fails = mb.fail_count or 0
    if fails == 0 and mb.last_sync_at is not None and mb.months_read < settings.history_months:
        return True
    wait = settings.sync_interval_seconds
    if fails:
        wait = min(wait * 2 ** (fails - 1), settings.max_backoff_seconds)
    return mb.last_attempt_at + timedelta(seconds=wait) <= now


def sweep(session_factory, settings, secretbox, connect, now=None, force=False,
          transport=None, mailer=None, ms=None):
    """One pass. Returns (ok_count, failed_count)."""
    now = now or utcnow()
    if settings.state_dir:
        alerts.write_heartbeat(settings.state_dir, now)
    with session_factory() as db:
        # Accounts that are not unlocked (payment on): nothing is read, sent or mailed for them.
        locked = payments.locked_user_ids(db, settings)
        ids = [mb.id for mb in db.scalars(select(Mailbox).order_by(Mailbox.id))
               if mb.user_id not in locked and (force or is_due(mb, settings, now))]
    if transport is not None:      # replies whose undo window has passed
        sender.process_due(session_factory, settings, secretbox, transport, now, ms=ms,
                           skip_users=locked)
    ok = failed = 0
    for mailbox_id in ids:
        if settings.state_dir:
            alerts.write_heartbeat(settings.state_dir)          # a long first sync is not a dead worker
        if sync.sync_mailbox(session_factory, mailbox_id, settings, secretbox,
                             connect, now=now, ms=ms):
            ok += 1
        else:
            failed += 1
    if mailer is not None:
        try:
            notify.check_health(session_factory, settings, mailer, now)
        except Exception as e:
            log.warning("health check failed error_type=%s", type(e).__name__)
        try:
            alerts.run_checks(settings, mailer, now)
            alerts.send_weekly(session_factory, settings, secretbox, mailer, now)
        except Exception as e:
            log.warning("alert pass failed error_type=%s", type(e).__name__)
        try:
            ending.process(session_factory, settings, secretbox, mailer, now)
        except Exception as e:
            log.warning("ending pass failed error_type=%s", type(e).__name__)
        try:
            exports_mail.send_monthly(session_factory, settings, mailer, now)
        except Exception as e:
            log.warning("monthly export pass failed error_type=%s", type(e).__name__)
        try:
            beta.send_checkins(session_factory, settings, mailer, now)
        except Exception as e:
            log.warning("check-in pass failed error_type=%s", type(e).__name__)
        try:
            morning.send_due(session_factory, settings, secretbox, mailer, now)
        except Exception as e:
            log.warning("morning mail pass failed error_type=%s", type(e).__name__)
    with session_factory() as db:
        gone = demo.purge(db, now)          # the nightly demo reset
        if gone:
            log.info("demo reset removed=%d", gone)
        removed = sync.purge_expired(db, settings, now)
        stale = intake.purge_uncollected(db, now)     # "Let's stay in contact" entries nobody collected in 90 days
        db.commit()
        if stale:
            log.info("intake retention removed=%d", stale)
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
    mailer = make_mailer(settings)
    ms = msauth.MsClient(settings) if settings.ms_configured else None
    log.info("worker started")
    while True:
        ok, failed = sweep(factory, settings, box, connect, force=args.once,
                         transport=transport, mailer=mailer, ms=ms)
        if ok or failed:
            log.info("sweep done ok=%d failed=%d", ok, failed)
        if args.once:
            return 0
        time.sleep(3 if not args.once else 0)


if __name__ == "__main__":
    raise SystemExit(main())
