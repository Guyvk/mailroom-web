"""The Mac's date wording, in the user's own time zone (slice 63): "today 14:05", "yesterday", "Thu", "13 Nov",
"13 Nov 2025". One function here and one mirror in static/dates.js. Display only: stored values and APIs stay ISO."""
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def zone(name):
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return timezone.utc


def _word(day: date, today: date) -> str:
    delta = (today - day).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "yesterday"
    if -6 <= delta <= 6:
        return DAYS[day.weekday()]
    if day.year == today.year:
        return f"{day.day} {MONTHS[day.month - 1]}"
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def fmt(when, now, tz_name="UTC", with_time=True) -> str:
    """A datetime (aware, any zone) or a plain date. Today shows the time (14:05); other days show only the day."""
    if when is None:
        return ""
    zi = zone(tz_name)
    today = now.astimezone(zi).date()
    if isinstance(when, datetime):
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        local = when.astimezone(zi)
        text = _word(local.date(), today)
        if text == "today" and with_time:
            text += f" {local:%H:%M}"
        return text
    return _word(when, today)
