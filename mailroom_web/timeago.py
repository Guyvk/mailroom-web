"""Plain-words times: "just now", "3 minutes ago", "2 days ago"."""


def ago(when, now):
    if when is None:
        return "not yet"
    secs = int((now - when).total_seconds())
    if secs < 60:
        return "just now"
    mins = secs // 60
    if mins < 60:
        return f"{mins} minute{'' if mins == 1 else 's'} ago"
    hours = mins // 60
    if hours < 48:
        return f"{hours} hour{'' if hours == 1 else 's'} ago"
    days = hours // 24
    return f"{days} days ago"
