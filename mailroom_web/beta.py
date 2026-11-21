"""Beta kit (slice 24): beta invite mail, day-7 and day-21 check-ins, feedback helpers.

A beta user is someone whose account was unlocked with an invite code. Check-ins
are one plain mail each with one question, sent through the app's mailer to that
person only (never to demo or locked accounts), recorded as sent first and never
repeated, with a one-click opt-out. A reply goes to SUPPORT_EMAIL.

Logging rule: ids and counts only.
"""

import hmac
import logging
from datetime import timedelta

from sqlalchemy import select, update

from .mailer import ConsoleMailer
from .models import InviteCode, User
from .security import derive_key

log = logging.getLogger("mailroom_web.beta")

SCREENSHOT_MAX = 1_000_000
MAX_REQUEST_BYTES = 1_300_000      # a multipart request above this is refused before it is read
FEEDBACK_MAX_CHARS = 2000
FEEDBACK_PER_DAY = 10

QUESTIONS = {
    7: ("Mailroom, one question after a week",
        "Hello,\n\nYou have been using Mailroom for a week. One question: what is the "
        "one thing that annoyed you most?\n\nJust reply to this mail with a line or two."),
    21: ("Mailroom, one question after three weeks",
         "Hello,\n\nYou have had Mailroom for three weeks. One question: on a normal "
         "morning, do you open it, and if not, why not?\n\nJust reply to this mail with a line or two."),
}


SCREENSHOT_DAYS = 30           # slice 67: an attached screenshot is deleted after this


def purge_screenshots(db, now) -> int:
    """Delete feedback screenshots older than SCREENSHOT_DAYS (by age; no row is read). A count only."""
    from datetime import timedelta
    from sqlalchemy import update
    from .models import Feedback
    res = db.execute(update(Feedback).where(Feedback.created_at < now - timedelta(days=SCREENSHOT_DAYS),
                                            Feedback.shot_type != "").values(shot=None, shot_type=""))
    return res.rowcount or 0


def screenshot_type(data: bytes):
    """"image/png" or "image/jpeg" from the first bytes, else None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    return None


def clean_screen(value: str) -> str:
    """A path like /mailboxes (letters, digits and a few signs). Anything else becomes ''."""
    value = (value or "").strip()
    if not value.startswith("/") or value.startswith("//") or len(value) > 100:
        return ""
    return value if all(c.isalnum() or c in "/-_.%" for c in value) else ""


def optout_token(secret_key, user_id) -> str:
    return hmac.new(derive_key(secret_key, "checkin-optout"), f"user:{user_id}".encode(),
                    "sha256").hexdigest()


def optout_ok(secret_key, user_id, token) -> bool:
    if not token or not token.isascii():
        return False
    return hmac.compare_digest(optout_token(secret_key, user_id), token)


def optout_url(settings, user_id) -> str:
    return (f"{settings.base_url}/checkin/stop?u={user_id}"
            f"&t={optout_token(settings.secret_key, user_id)}")


def invite_mail(settings, code: str):
    subject = "You are invited to the Mailroom beta"
    body = (f"Hello,\n\nYou are invited to try Mailroom, a follow-up desk that shows who you owe a "
            f"reply to across your mailboxes.\n\n1. Open {settings.base_url}/join?code={code}\n"
            "2. Type this email address and press Email me a link.\n"
            "3. Tap the link in the mail we send you.\n\n"
            "You can also just log in with this address: the invite is saved for it.\n"
            f"Your invite code: {code}\n(Only needed if the link does not fill it in.)\n\n"
            "The code works once and only for this address. There is a Feedback button on every screen; "
            "we read every note.\n")
    return subject, body


def send_checkins(session_factory, settings, mailer, now) -> int:
    """Run on every sweep. Returns the number of mails sent."""
    if isinstance(mailer, ConsoleMailer):
        return 0                                   # a mailer that cannot send marks nothing as sent
    with session_factory() as db:
        rows = list(db.execute(
            select(User.id, InviteCode.used_at).join(InviteCode, InviteCode.used_by_user_id == User.id)
            .where(User.is_demo.is_(False), User.checkin_optout.is_(False),
                   InviteCode.used_at.isnot(None)).order_by(User.id)))
    sent = 0
    for uid, used_at in rows:
        age = now - used_at
        for day, col, nxt in ((7, "checkin7_sent", 14), (21, "checkin21_sent", 28)):
            if not (timedelta(days=day) <= age):
                continue
            late = age >= timedelta(days=nxt)          # far too late to ask "after a week": skip it
            with session_factory() as db:
                claimed = db.execute(update(User).where(
                    User.id == uid, getattr(User, col).is_(False), User.checkin_optout.is_(False))
                    .values({col: True})).rowcount
                db.commit()
                user = db.get(User, uid)
                email = user.email if user else None
            if not claimed or late or not email:
                continue
            subject, text = QUESTIONS[day]
            body = (f"{text}\n\nNo more of these: {optout_url(settings, uid)}\n")
            try:
                mailer.send(email, subject, body, headers={"Reply-To": settings.support_email})
                sent += 1
            except Exception as e:
                log.warning("check-in failed user_id=%s error_type=%s", uid, type(e).__name__)
    if sent:
        log.info("check-ins sent=%d", sent)
    return sent
