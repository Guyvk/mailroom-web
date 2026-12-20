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


def known_zone(name) -> bool:
    try:
        ZoneInfo(name or "")
        return bool(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


def _word(day: date, today: date) -> str:
    delta = (today - day).days
    if delta == 0:
        return "today"
    if delta == 1:
        return "yesterday"
    if delta == -1:
        return "tomorrow"
    if 2 <= delta <= 6:                      # only the past reads as a weekday; a future day is never ambiguous
        return DAYS[day.weekday()]
    if day.year == today.year:
        return f"{day.day} {MONTHS[day.month - 1]}"
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def fmt(when, now, tz_name="UTC", with_time=True) -> str:
    """A datetime (aware, any zone) or a plain date. Today shows the time (14:05); other days show only the day."""
    if when is None or when == "":
        return ""
    if isinstance(when, str):                # a due date typed as YYYY-MM-DD (anything else is shown as typed)
        raw = when
        try:
            when = date.fromisoformat(when[:10]) if len(when) >= 10 else None
        except ValueError:
            when = None
        if when is None:
            return raw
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


def on(text: str) -> str:
    """"on 13 Nov" but "today" / "tomorrow" / "yesterday" stand alone."""
    return text if text in ("today", "tomorrow", "yesterday") or text.startswith("today ") else f"on {text}"


def full(when, tz_name="UTC") -> str:
    """The exact moment in the user's own zone next to the relative words: "Tue 15 Dec 2026, 14:05". Empty if none."""
    if not isinstance(when, datetime):
        return ""
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    local = when.astimezone(zone(tz_name))
    return f"{DAYS[local.weekday()]} {local.day} {MONTHS[local.month - 1]} {local.year}, {local:%H:%M}"
