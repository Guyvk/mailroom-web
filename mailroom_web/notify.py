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

from .models import Mailbox, User

log = logging.getLogger("mailroom_web.notify")


def _send(mailer, to, subject, body) -> bool:
    try:
        mailer.send(to, subject, body)
        return True
    except Exception as e:
        log.warning("notice mail failed error_type=%s", type(e).__name__)
        return False


def check_health(session_factory, settings, mailer, now) -> dict:
    """Run after each sweep. Returns counts of what was sent."""
    stale_after = timedelta(seconds=settings.stale_after_seconds)
    sent = {"failed": 0, "recovered": 0, "operator": 0}
    with session_factory() as db:
        for mb in db.scalars(select(Mailbox).order_by(Mailbox.id)):
            user = db.get(User, mb.user_id)
            if user is None:
                continue
            if (mb.fail_count or 0) == 0 and mb.failure_mail_sent:
                if _send(mailer, user.email, "Mailroom can read your mailbox again",
                         f'Good news: Mailroom can read your mailbox "{mb.label}" '
                         "again. Nothing was lost; it has caught up.\n"):
                    mb.failure_mail_sent = False
                    sent["recovered"] += 1
            elif (mb.failing_since is not None and not mb.failure_mail_sent
                    and now - mb.failing_since >= stale_after):
                problem = f"\nWhat it said: {mb.last_error}\n" if mb.last_error else ""
                if _send(mailer, user.email, "Mailroom cannot read your mailbox",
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
                if settings.operator_email:
                    _send(mailer, settings.operator_email, "Mailroom: a mailbox is stale",
                          f"Mailbox {mb.id} (user {mb.user_id}) has not synced for over "
                          "an hour.\n")
                mb.operator_alerted = True
                sent["operator"] += 1
            elif not stale and mb.operator_alerted:
                mb.operator_alerted = False
        db.commit()
    return sent
