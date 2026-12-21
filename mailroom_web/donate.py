"""The chip-in note (21 Dec 2026, owner decision, Guy).

A FREE account (a friend: not a demo, not an admin, no paid order, unlocked by a used invite code) that has opened
Mailroom on 10 or more days sees one calm note on the Digest asking if they would like to chip in. DONATE_URL is a Stripe
Payment Link where the customer chooses the price; nothing shows while it is empty. "Not now" and "Chip in" hide the
note for 60 days. Nobody is ever locked or asked twice a day; nothing here touches mail.

The day counter is one number per user (`users.active_days`) and the local date of the last counted day
(`users.active_last_day`): a count of the days they opened Mailroom, used only to decide when to show this note.
Logging: nothing (no ids, no addresses).
"""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import or_, select, update

from .models import InviteCode, Payment, User, utcnow

MIN_DAYS = 10             # the note shows from the tenth day of use
HIDE_DAYS = 60


def local_day(now, tz_name: str) -> str:
    """The user's local calendar date (YYYY-MM-DD) at `now`; an unknown zone counts as UTC."""
    try:
        from zoneinfo import ZoneInfo
        zone = ZoneInfo(tz_name) if tz_name else timezone.utc
    except Exception:
        zone = timezone.utc
    return now.astimezone(zone).date().isoformat()


def count_day(db, user, tz_name: str, now=None) -> bool:
    """Count today for this user once per local calendar day. No query at all when the loaded user already
    shows today; otherwise ONE guarded UPDATE (two tabs cannot count the same day twice). Demo users never count."""
    if user is None or user.is_demo:
        return False
    today = local_day(now or utcnow(), tz_name)
    if user.active_last_day == today:
        return False
    before = user.active_days or 0
    uid = user.id
    res = db.execute(update(User).where(
        User.id == uid, or_(User.active_last_day.is_(None), User.active_last_day != today))
        .values(active_days=User.active_days + 1, active_last_day=today).execution_options(synchronize_session=False))
    db.commit()
    from sqlalchemy.orm.attributes import set_committed_value      # the loaded user shows today without being written again
    if res.rowcount == 1:
        set_committed_value(user, "active_days", before + 1)
        set_committed_value(user, "active_last_day", today)
        return True
    set_committed_value(user, "active_last_day", today)
    return False


def is_free_account(db, settings, user) -> bool:
    """A friend: not demo, not an admin, no paid order for them, and unlocked by a used invite code."""
    if user is None or user.is_demo or user.email.lower() in settings.admin_emails:
        return False
    if db.scalar(select(Payment.id).where(
            Payment.status == "paid",
            (Payment.email == user.email.lower()) | (Payment.user_ref == user.id))) is not None:
        return False
    return db.scalar(select(InviteCode.id).where(InviteCode.used_by_user_id == user.id)) is not None


def card_due(db, settings, user, now=None) -> bool:
    """Show the note on the Digest? The cheap checks come first, so a paid or new account costs no query."""
    if not settings.donate_url or user is None or user.is_demo:
        return False
    if (user.active_days or 0) < MIN_DAYS:
        return False
    now = now or utcnow()
    if user.donate_hide_until is not None and user.donate_hide_until > now:
        return False
    return is_free_account(db, settings, user)


def line_due(db, settings, user) -> bool:
    """The one line on the Account page: always for a free account while DONATE_URL is set."""
    return bool(settings.donate_url) and is_free_account(db, settings, user)


def hide(db, user, now=None) -> None:
    """"Not now" or "Chip in": hide the note for 60 days."""
    until = (now or utcnow()) + timedelta(days=HIDE_DAYS)
    db.execute(update(User).where(User.id == user.id).values(donate_hide_until=until))
    db.commit()
    user.donate_hide_until = until
