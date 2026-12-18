"""Plain mails about mailbox health, and the operator alert.

One mail to the user when a mailbox has failed for an hour, one when it works
again; one operator alert (log line plus optional mail) when a mailbox has not
synced for an hour. Each is sent once per episode (flags on the mailbox).

Logging rule: ids and class names only. The mail to the user names the
mailbox by the label the user chose; the operator mail carries ids only.
"""

import logging
from datetime import timedelta

from sqlalchemy import select

from . import providers
from .mailer import ConsoleMailer
from .models import Mailbox, User

log = logging.getLogger("mailroom_web.notify")


_last_try = {}                      # (mailbox id, kind) -> when a send was last tried
RETRY_AFTER = timedelta(minutes=15)


def _send(mailer, to, subject, body) -> bool:
    if isinstance(mailer, ConsoleMailer):
        # The dev console mailer prints addresses and bodies; never for notices.
        log.info("notice not mailed (console mail backend)")
        return True
    try:
        mailer.send(to, subject, body)
        return True
    except Exception as e:
        log.warning("notice mail failed error_type=%s", type(e).__name__)
        return False


def _due_try(owner, mailbox_id, kind, now) -> bool:
    """A failed send is retried at most every 15 minutes."""
    last = _last_try.get((owner, mailbox_id, kind))
    if last is not None and now - last < RETRY_AFTER:
        return False
    _last_try[(owner, mailbox_id, kind)] = now
    return True


def check_health(session_factory, settings, mailer, now) -> dict:
    """Run after each sweep. Returns counts of what was sent. Each mailbox is
    handled in its own transaction; a problem with one never stops the rest."""
    sent = {"failed": 0, "recovered": 0, "operator": 0}
    with session_factory() as db:
        ids = list(db.scalars(select(Mailbox.id).join(User, User.id == Mailbox.user_id)
                              .where(User.is_demo.is_(False)).order_by(Mailbox.id)))
    for mailbox_id in ids:
        try:
            _check_one(session_factory, settings, mailer, now, mailbox_id, sent)
        except Exception as e:
            log.warning("health check failed mailbox=%s error_type=%s",
                        mailbox_id, type(e).__name__)
    return sent


def _check_one(session_factory, settings, mailer, now, mailbox_id, sent):
    stale_after = timedelta(seconds=settings.stale_after_seconds)
    with session_factory() as db:
        mb = db.get(Mailbox, mailbox_id)
        user = db.get(User, mb.user_id) if mb else None
        if mb is None or user is None:
            return
        from . import crypto, payments
        if not payments.is_unlocked(db, settings, user):
            return                                    # no product mail for an account that is not unlocked
        crypto.unlock(db, mb.user_id)          # the notice names the user's own mailbox label: their own job
        if (mb.fail_count or 0) == 0 and mb.failure_mail_sent:
            if _due_try(session_factory, mb.id, "recovered", now) and _send(
                    mailer, user.email, "Mailroom can read your mailbox again",
                    f'Good news: Mailroom can read your mailbox "{mb.label}" '
                    "again. Nothing was lost; it has caught up.\n"):
                mb.failure_mail_sent = False
                sent["recovered"] += 1
        elif (mb.failing_since is not None and not mb.failure_mail_sent
                and now - mb.failing_since >= stale_after):
            problem = f"\n{providers.plain_sync_error(mb.last_error, mb.imap_host)}\n" if mb.last_error else ""
            if _due_try(session_factory, mb.id, "failed", now) and _send(
                    mailer, user.email, "Mailroom cannot read your mailbox",
                    f'For the last hour Mailroom has not been able to read your '
                    f'mailbox "{mb.label}".{problem}'
                    f"Open {settings.base_url}/mailboxes to fix it. "
                    "Until then, your Today screen may be out of date.\n"):
                mb.failure_mail_sent = True
                sent["failed"] += 1
        last_ok = mb.last_sync_at or mb.created_at
        stale = now - last_ok >= stale_after
        if stale and not mb.operator_alerted:
            log.warning("operator alert: mailbox not synced for over an hour "
                        "mailbox=%s user=%s", mb.id, mb.user_id)
            if settings.operator_email and not _due_try(session_factory, mb.id, "operator", now):
                return
            if settings.operator_email:
                _send(mailer, settings.operator_email, "Mailroom: a mailbox is stale",
                      f"Mailbox {mb.id} (user {mb.user_id}) has not synced for over "
                      "an hour.\n")
            mb.operator_alerted = True
            sent["operator"] += 1
        elif not stale and mb.operator_alerted:
            mb.operator_alerted = False
        db.commit()
