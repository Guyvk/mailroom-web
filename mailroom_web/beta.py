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
from .auth import INVITE_LINK_DAYS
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


def invite_mail(settings, code: str, link: str):
    subject = "Start the free Mailroom beta"
    body = (f"Hello,\n\nHere is your link to try Mailroom, a page you open each morning that shows, "
            f"across your mailboxes, who you still owe a reply to.\n\nOpen this link and you are in:\n{link}\n\n"
            f"It works once, for {INVITE_LINK_DAYS} days. After that you can still log in with this address at "
            f"{settings.base_url}/login: your place is saved for it.\n"
            f"Your start key: {code}\n(Only needed if Mailroom asks for it. It works once and only for this "
            "address.)\n\nThere is a Feedback button on every screen; "
            "we read every note.\n\nWelcome aboard,\nGuy\nMailroom\n")
    return subject, body


WAITLIST_MAX_BODY = 4096


def waitlist_mail(settings, code: str, link: str, uses_now: str = ""):
    """The one mail a signup from the site gets: welcome, the link, and how to start."""
    subject = "Welcome to Mailroom: start the free beta"
    now = (uses_now or "").lower()
    sheet = any(w in now for w in ("sheet", "excel", "numbers", "csv", "crm", "hubspot", "pipedrive", "notion",
                                   "airtable", "planilha", "spreadsheet"))
    tip = ("You keep things in a spreadsheet now? Bring it along: In the CRM, + New contact > Import from a file or account takes .xlsx and .csv "
           "files, guesses which column is which (you can change it) and can be undone for 30 days.\n\n"
           if sheet else
           "Got a spreadsheet or a CRM export? In the CRM, + New contact > Import from a file or account takes .xlsx and .csv files and can be "
           "undone for 30 days.\n\n")
    body = ("Hello,\n\nCongratulations, you are in! Thanks for joining the Mailroom list. You do not have to "
            "wait: here is your own link to the free beta. Mailroom is a page you open each morning that shows, across your "
            "mailboxes, who you still owe a reply to.\n\n"
            "How to start:\n"
            f"1. Open this link and you are in: {link}\n"
            "2. Connect your mailboxes. The Digest then shows who is waiting on you.\n\n"
            f"The link works once, for {INVITE_LINK_DAYS} days. After that you can still log in with this address "
            f"at {settings.base_url}/login: your place is saved for it.\n\n"
            + tip +
            f"Your start key: {code}\n(Only needed if Mailroom asks for it. It works once and only "
            "for this address.)\n\n"
            "There is a Feedback button on every screen and we read every note. After a week and after three "
            "weeks we will ask you one short question about how it goes. Or just reply to this mail.\n\n"
            "Welcome aboard,\nGuy\nMailroom\n")
    return subject, body


def waitlist_should_invite(db, settings, email: str, now) -> str:
    """'' when this address may get an invite now, else the reason it may not (never shown to the caller)."""
    if not settings.waitlist_auto_invite:
        return "off"
    return invite_should_go(db, settings, email, now)


def invite_should_go(db, settings, email: str, now) -> str:
    """The checks the old public door and the private friends link share: no account yet, not invited before,
    and the daily cap (one count for both)."""
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        return "has_account"
    from .security import hash_token
    if db.scalar(select(InviteCode.id).where(InviteCode.invited_email_hash == hash_token(email))) is not None:
        return "already_invited"
    from sqlalchemy import func
    today = db.scalar(select(func.count()).select_from(InviteCode).where(
        InviteCode.invited_email_hash.isnot(None), InviteCode.created_at >= now - timedelta(days=1)))
    if today >= settings.waitlist_invites_per_day:
        return "daily_cap"
    return ""


FRIENDS_PATH = "/kelp-can-try"
FRIENDS_IP_PER_HOUR = 5


def friends_mail(settings, code: str, link: str):
    """The one mail a friend gets from the private link: from Guy, free, Feedback button, chip in later (no pressure)."""
    subject = "Your link to try Mailroom"
    body = ("Hello,\n\nGuy here. Thanks for wanting to try Mailroom. It is a page you open each morning that shows, "
            "across your mailboxes, who you still owe a reply to.\n\n"
            "It is free for friends. Open this link and you are in:\n"
            f"{link}\n\n"
            f"The link works once, for {INVITE_LINK_DAYS} days. After that you can still log in with this address "
            f"at {settings.base_url}/login: your place is saved for it.\n"
            f"Your start key: {code}\n(Only needed if Mailroom asks for it. It works once and only for this address.)\n\n"
            "Then connect your mailboxes. The Digest shows who is waiting on you.\n\n"
            "There is a Feedback button on every screen and I read every note. Or just reply to this mail.\n\n"
            "If you end up using it a lot, you can chip in later. No pressure at all.\n\n"
            "Guy\nMailroom\n")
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
            body = (f"{text}\n\nStop these check-in mails: {optout_url(settings, uid)}\n")
            try:
                mailer.send(email, subject, body, headers={"Reply-To": settings.support_email})
                sent += 1
            except Exception as e:
                log.warning("check-in failed user_id=%s error_type=%s", uid, type(e).__name__)
    if sent:
        log.info("check-ins sent=%d", sent)
    return sent
