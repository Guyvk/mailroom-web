"""The monthly export mail: a link, never the data. Sent once a month to users
who switched it on. The dev console mailer prints nothing about it."""

import logging

from sqlalchemy import select

from . import export, payments
from .mailer import ConsoleMailer
from .models import Mailbox, User

log = logging.getLogger("mailroom_web.exports")


def send_monthly(session_factory, settings, mailer, now) -> int:
    month = now.strftime("%Y-%m")
    with session_factory() as db:
        ids = list(db.scalars(select(User.id).where(User.export_monthly.is_(True), User.is_demo.is_(False),
                                                    (User.export_last.is_(None)) | (User.export_last != month))))
    sent = 0
    for uid in ids:
        try:
            with session_factory() as db:
                user = db.get(User, uid)
                if user is None or not db.scalar(select(Mailbox.id).where(Mailbox.user_id == uid)):
                    continue
                if not payments.is_unlocked(db, settings, user):
                    continue
                if isinstance(mailer, ConsoleMailer):
                    log.info("monthly export not mailed (console mail backend) user=%s", uid)
                else:
                    url = export.download_url(settings, uid, now)
                    mailer.send(user.email, "Your monthly Mailroom data export",
                                "Your export is ready: contacts, reminders, rules and your "
                                "conversation list.\n\n"
                                f"Download it (you will be asked to sign in): {url}\n\n"
                                "The link works for 7 days. Switch this mail off under Your data.\n")
                    sent += 1
                user.export_last = month
                db.commit()
        except Exception as e:
            log.warning("monthly export failed user=%s error_type=%s", uid, type(e).__name__)
    return sent
