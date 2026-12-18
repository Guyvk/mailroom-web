"""Morning mail: a short mail to the user with the people waiting longest.

Weekdays, at the user's chosen local time (default 08:00 in their timezone).
Nothing is sent when nobody is waiting. Sent through the app's own mailer,
never through a customer's mailbox. Each link opens the message after sign-in
(a deep link carries no login). Every mail has a one-click unsubscribe.

Logging rule: ids and counts only. The mail itself holds names and subjects
(it goes to the person they belong to); the dev console mailer would print
them, so with it nothing is mailed and only a count is logged.
"""

import hmac
import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select

from . import today
from .mailer import ConsoleMailer
from .models import User
from .security import derive_key
from .tenant import TenantScope

log = logging.getLogger("mailroom_web.morning")

MAX_PEOPLE = 5
GRACE = timedelta(hours=6)           # a mail more than this late is skipped, not sent
RETRY_AFTER = timedelta(minutes=15)
_last_try = {}

COMMON_ZONES = [
    "UTC", "Europe/Amsterdam", "Europe/Lisbon", "Europe/London", "Europe/Paris",
    "Europe/Berlin", "Europe/Madrid", "Europe/Rome", "Europe/Athens", "Europe/Helsinki",
    "Atlantic/Reykjavik", "Africa/Johannesburg", "Africa/Lagos", "Asia/Dubai",
    "Asia/Kolkata", "Asia/Singapore", "Asia/Tokyo", "Australia/Sydney",
    "Pacific/Auckland", "America/Sao_Paulo", "America/New_York", "America/Chicago",
    "America/Denver", "America/Los_Angeles", "America/Toronto",
]


def valid_zone(name) -> bool:
    try:
        ZoneInfo(name or "")
        return bool(name) and len(name) <= 64 and ".." not in name
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


def valid_time(text) -> bool:
    try:
        datetime.strptime(text or "", "%H:%M")
        return len(text) == 5
    except ValueError:
        return False


def local_now(user, now):
    try:
        return now.astimezone(ZoneInfo(user.timezone or "UTC"))
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return now.astimezone(timezone.utc)


def state(user, now, days=(0, 1, 2, 3, 4)):
    """"send" | "skip" | "wait" for this user right now."""
    local = local_now(user, now)
    if not user.morning_enabled or local.weekday() not in days:
        return "wait"
    if user.morning_last_date == local.date().isoformat():
        return "wait"
    h, m = (int(x) for x in (user.morning_time or "08:00").split(":"))
    at = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if local < at:
        return "wait"
    return "send" if local - at <= GRACE else "skip"


def unsubscribe_token(secret_key, user_id) -> str:
    key = derive_key(secret_key, "unsubscribe")
    return hmac.new(key, f"user:{user_id}".encode(), "sha256").hexdigest()


def unsubscribe_ok(secret_key, user_id, token) -> bool:
    if not token or not token.isascii():
        return False
    return hmac.compare_digest(unsubscribe_token(secret_key, user_id), token)


def unsubscribe_url(settings, user_id) -> str:
    return (f"{settings.base_url}/unsubscribe?u={user_id}"
            f"&t={unsubscribe_token(settings.secret_key, user_id)}")


def waiting_items(scope, now):
    data = today.build_today(scope, now)
    items = list(data["back"]) + list(data["waiting"])
    items.sort(key=lambda r: (-r.days, r.message_id))
    return items


def compose(settings, user, items):
    shown = items[:MAX_PEOPLE]
    n = len(items)
    lines = [f"Good morning. {n} {'person is' if n == 1 else 'people are'} waiting on you.", ""]
    for i, r in enumerate(shown, 1):
        who = r.from_name or r.from_addr
        lines.append(f"{i}. {who}: {r.subject} ({r.waiting})")
        lines.append(f"   {settings.base_url}/messages/{r.message_id}")
    if n > len(shown):
        lines.append(f"...and {n - len(shown)} more.")
    unsub = unsubscribe_url(settings, user.id)
    lines += ["", f"See everything: {settings.base_url}/", "",
              "You get this mail on the days you picked, when someone is waiting on you.",
              f"Stop it with one click: {unsub}", "-- Mailroom"]
    subject = (f"{n} {'person is' if n == 1 else 'people are'} waiting on you")
    return subject, "\n".join(lines) + "\n", {"List-Unsubscribe": f"<{unsub}>"}


def send_due(session_factory, settings, secretbox, mailer, now) -> int:
    """Run on every sweep. Returns the number of mails sent. Each user is
    handled on their own; one failure never stops the others."""
    with session_factory() as db:
        ids = list(db.scalars(select(User.id).where(User.morning_enabled.is_(True), User.is_demo.is_(False))
                              .order_by(User.id)))
    sent = 0
    for uid in ids:
        try:
            sent += _one(session_factory, settings, secretbox, mailer, now, uid)
        except Exception as e:
            log.warning("morning mail failed user=%s error_type=%s", uid, type(e).__name__)
    return sent


def _one(session_factory, settings, secretbox, mailer, now, uid) -> int:
    with session_factory() as db:
        user = db.get(User, uid)
        if user is None:
            return 0
        from . import payments
        if not payments.is_unlocked(db, settings, user):
            return 0                              # no product mail for an account that is not unlocked
        from .tenant import TenantScope
        st = state(user, now, TenantScope(db, user, settings, secretbox).prefs()["morning_days"])
        if st == "wait":
            return 0
        local_date = local_now(user, now).date().isoformat()
        if st == "skip":                      # the worker was away; do not mail late
            user.morning_last_date = local_date
            db.commit()
            return 0
        items = waiting_items(TenantScope(db, user, settings, secretbox), now)
        if not items:                         # nothing waiting: send nothing
            user.morning_last_date = local_date
            db.commit()
            return 0
        if isinstance(mailer, ConsoleMailer):
            log.info("morning mail not mailed (console mail backend) user=%s items=%d",
                     uid, len(items))
            user.morning_last_date = local_date
            db.commit()
            return 0
        last = _last_try.get((session_factory, uid))
        if last is not None and now - last < RETRY_AFTER:
            return 0
        _last_try[(session_factory, uid)] = now
        subject, body, headers = compose(settings, user, items)
        mailer.send(user.email, subject, body, headers)
        user.morning_last_date = local_date
        db.commit()
        log.info("morning mail sent user=%s items=%d", uid, len(items))
        return 1
