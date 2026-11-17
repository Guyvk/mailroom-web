"""The admin page: counts and the three measures, nothing else.

Only ids, counts, dates and error classes appear here. Never a message, a
subject, a name or a mailbox address, and no user email: a test fills the
database with distinctive content and checks none of it can show up.
System-level read (like the worker), so it lives here and not in the routes.

The three measures per user:
  1. days opened in the user's third week (days 14-20 after sign-up);
  2. age in days of the oldest "waiting on you" item;
  3. minutes from sign-up to the first Today screen with data.
"""

from collections import Counter
from datetime import timedelta

from sqlalchemy import func, select

from . import digest
from .models import Mailbox, Outbox, User, UserDay
from .tenant import TenantScope

MAX_USERS = 200


def error_class(message: str) -> str:
    """A fixed label for a stored sync error text (never the text itself)."""
    m = (message or "").lower()
    for needle, label in (("rejected the login", "login rejected"), ("could not connect", "cannot connect"),
                          ("cannot find a server", "unknown server"), ("private network", "private address"),
                          ("sign in with microsoft", "microsoft sign-in"), ("cannot be read", "unreadable password"),
                          ("no sent folder", "no sent folder"), ("not set up", "not configured")):
        if needle in m:
            return label
    if "unexpected problem" in m and "(" in m:
        return "unexpected: " + "".join(ch for ch in m.rsplit("(", 1)[1] if ch.isalnum())[:40]
    return "other"


def third_week_days(db, user) -> int:
    start = (user.created_at + timedelta(days=14)).strftime("%Y-%m-%d")
    end = (user.created_at + timedelta(days=21)).strftime("%Y-%m-%d")
    return db.scalar(select(func.count()).select_from(UserDay).where(
        UserDay.user_id == user.id, UserDay.day >= start, UserDay.day < end)) or 0


def collect(db, settings, secretbox, now) -> dict:
    hour_ago = now - timedelta(hours=1)
    one = lambda q: db.scalar(q) or 0
    mailboxes = list(db.scalars(select(Mailbox)))
    sync_classes = Counter(error_class(m.last_error) for m in mailboxes if m.last_error)
    out_classes = Counter()
    for ec, fe in db.execute(select(Outbox.error_class, Outbox.file_error_class)):
        for c in (ec, fe):
            if c:
                out_classes[c[:64]] += 1
    outbox = {s: n for s, n in db.execute(select(Outbox.status, func.count()).group_by(Outbox.status))}
    users = list(db.scalars(select(User).order_by(User.id.desc()).limit(MAX_USERS)))
    per_user = []
    for u in users:
        scope = TenantScope(db, u, settings, secretbox)
        waiting = digest.build_digest(scope, now)["waiting"] if scope.mailbox_count() else []
        per_user.append({
            "id": u.id,
            "mailboxes": scope.mailbox_count(),
            "third_week_days": third_week_days(db, u),
            "oldest_waiting_days": max((r.days for r in waiting), default=None),
            "minutes_to_first_today": (None if u.first_today_at is None else
                                       round((u.first_today_at - u.created_at).total_seconds() / 60)),
        })
    return {
        "counts": {
            "users": one(select(func.count()).select_from(User)),
            "mailboxes": len(mailboxes),
            "mailboxes_synced_last_hour": sum(1 for m in mailboxes if m.last_sync_at and m.last_sync_at >= hour_ago),
            "mailboxes_failing": sum(1 for m in mailboxes if m.last_error),
            "mailboxes_never_synced": sum(1 for m in mailboxes if m.last_sync_at is None),
        },
        "outbox": outbox,
        "sync_error_classes": dict(sync_classes),
        "outbox_error_classes": dict(out_classes),
        "users": per_user,
        "shown": len(per_user),
    }
