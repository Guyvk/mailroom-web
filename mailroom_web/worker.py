"""Sync worker: `python -m mailroom_web.worker [--once]`.

Loops over every mailbox that is due (or was asked to sync) and syncs each
on its own; one failing mailbox never affects another.
"""

import argparse
import logging
import time
from datetime import timedelta

from sqlalchemy import select

from . import admin, alerts, auth as auth_mod, beta, demo, ending, exports_mail, googlemail, intake, morning, msauth, notify, payments, sender, sync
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


def scan_contacts(session_factory, settings, secretbox, user_ids) -> int:
    """b13: add and refresh each user's contacts from their stored mail right after a sync, as that user's own
    background job (their own scope), so a look at the CRM no longer scans every message. Counts only in the log."""
    from .models import User
    from .tenant import TenantScope
    done = 0
    for uid in sorted(set(user_ids)):
        try:
            with session_factory() as db:
                user = db.get(User, uid)
                if user is None or user.is_demo:
                    continue
                TenantScope(db, user, settings, secretbox).sync_contacts()
                done += 1
        except Exception as e:
            log.warning("contact scan failed user=%s error_type=%s", uid, type(e).__name__)
    return done


def sweep(session_factory, settings, secretbox, connect, now=None, force=False,
          transport=None, mailer=None, ms=None, ai=None, own_ai_http=None, gm=None):
    """One pass. Returns (ok_count, failed_count)."""
    now = now or utcnow()
    if settings.state_dir:
        alerts.write_heartbeat(settings.state_dir, now)
    with session_factory() as db:
        # Accounts that are not unlocked (payment on): nothing is read, sent or mailed for them.
        locked = payments.locked_user_ids(db, settings)
        due = [mb for mb in db.scalars(select(Mailbox).order_by(Mailbox.id))
               if mb.user_id not in locked and (force or is_due(mb, settings, now))]
        ids = [mb.id for mb in due]
        synced_users = {mb.user_id for mb in due}
    if transport is not None:      # replies whose undo window has passed
        sender.process_due(session_factory, settings, secretbox, transport, now, ms=ms,
                           skip_users=locked, gm=gm)
    ok = failed = 0
    for mailbox_id in ids:
        if settings.state_dir:
            alerts.write_heartbeat(settings.state_dir)          # a long first sync is not a dead worker
        if sync.sync_mailbox(session_factory, mailbox_id, settings, secretbox,
                             connect, now=now, ms=ms, gm=gm):
            ok += 1
        else:
            failed += 1
    # Replies (above) go first. AI sorting (slice 62) comes last among the mailbox work and is bounded: a short
    # timeout per call, one time budget for the whole sweep, a heartbeat per call, and a breaker across users.
    if ids:
        _ai_sort(session_factory, settings, secretbox, ids, locked, ai, own_ai_http, now)
        # the admin page's "oldest waiting" number, worked out here as each user's own job (slice 67)
        admin.measure(session_factory, settings, secretbox, synced_users, now)
        scan_contacts(session_factory, settings, secretbox, synced_users)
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
        auth_mod.purge_tickets(db, now)               # spent or expired invite tickets (by age, no row read)
        old_orders = payments.purge_old(db, now)      # orders of deleted accounts, after the 10 years tax law asks
        shots = beta.purge_screenshots(db, now)       # feedback screenshots after 30 days (slice 67)
        sender.purge_failed(db, now)                  # the saved text of a reply that failed to send: 7 days (owner decision 18 Dec 2026)
        db.commit()
        if old_orders:
            log.info("payment retention removed=%d", old_orders)
        if shots:
            log.info("screenshot retention removed=%d", shots)
        if stale:
            log.info("intake retention removed=%d", stale)
    if removed:
        log.info("retention removed=%d", removed)
    return ok, failed


def _ai_sort(session_factory, settings, secretbox, mailbox_ids, locked, ai, own_ai_http, now):
    """Each user is handled on their own, through their own TenantScope; one failing never affects another.
    Demo and locked accounts are never touched; a user who has not switched it on costs nothing."""
    from . import aisort
    from .models import User
    from .tenant import TenantScope
    deadline = time.monotonic() + aisort.SWEEP_BUDGET

    def beat():
        if settings.state_dir:
            alerts.write_heartbeat(settings.state_dir)
    if aisort.BREAKER.open(now):
        return
    with session_factory() as db:
        uids = sorted({mb.user_id for mb in db.scalars(select(Mailbox).where(Mailbox.id.in_(mailbox_ids)))} - set(locked))
        uids = [i for i in uids if db.scalar(select(User.ai_sort_enabled).where(User.id == i))]
    for uid in uids:
        if time.monotonic() >= deadline or aisort.BREAKER.open(now):
            break
        beat()
        try:
            with session_factory() as db:
                user = db.get(User, uid)
                if user is not None and not user.is_demo:
                    TenantScope(db, user, settings, secretbox).ai_sort_run(ai, own_ai_http, now, deadline=deadline, beat=beat)
        except Exception as e:
            log.warning("ai sort pass failed user=%s error_type=%s", uid, type(e).__name__)


def _unsealed_check(factory, settings, mailer=None, now=None):
    """Rows stored before field encryption are sealed by `python -m mailroom_web.encrypt_existing` (deploy/update.sh
    runs it; the FIRST update to field encryption runs the old update.sh, so OPERATIONS.md has it as a step). While
    any are left: a log line and an operator alert (a count only, one mail, cleared when done). Returns the count."""
    left = 0
    try:
        from . import encrypt_existing
        if settings.state_dir:
            alerts.write_heartbeat(settings.state_dir)
        left = encrypt_existing.pending(factory)
        if left:
            log.warning("unsealed rows=%d (run: python -m mailroom_web.encrypt_existing)", left)
        if mailer is not None:
            alerts.report_unsealed(settings, mailer, left, now or utcnow())
    except Exception as e:
        log.warning("unsealed row check failed error_type=%s", type(e).__name__)
    return left


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.worker")
    parser.add_argument("--once", action="store_true", help="one pass, then exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = load_settings()
    engine = make_engine(settings.database_url)
    from . import crypto
    kek = crypto.load_kek(settings)
    init_db(engine, kek=kek)
    with engine.connect() as conn:
        crypto.verify_kek(conn, kek)
    factory = make_session_factory(engine, kek)
    box = SecretBox(settings.secret_key)
    connect = sync.real_connect(settings)
    transport = sender.RealTransport(settings)
    mailer = make_mailer(settings)
    ms = msauth.MsClient(settings) if settings.ms_configured else None
    gm = googlemail.GoogleMail(settings) if settings.google_mail_on else None
    from . import ai as ai_mod
    ai = ai_mod.AnthropicClient(settings) if settings.ai_configured else None
    log.info("worker started")
    first, next_check = True, 0.0
    while True:
        ok, failed = sweep(factory, settings, box, connect, force=args.once,
                         transport=transport, mailer=mailer, ms=ms, ai=ai, gm=gm)
        if ok or failed:
            log.info("sweep done ok=%d failed=%d", ok, failed)
        if first or (args.once is False and time.monotonic() >= next_check):
            # after the first sweep (the heartbeat is never held up by it), then once an hour (slice 67)
            first, next_check = False, time.monotonic() + 3600
            _unsealed_check(factory, settings, mailer)
        if args.once:
            return 0
        time.sleep(3 if not args.once else 0)


if __name__ == "__main__":
    raise SystemExit(main())
