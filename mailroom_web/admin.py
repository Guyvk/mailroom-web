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

import re
from collections import Counter
from datetime import timedelta

from sqlalchemy import func, select

from . import digest
from .models import Mailbox, Outbox, User, UserDay
from .tenant import TenantScope

MAX_USERS = 200


_KNOWN = (("rejected the login", "login rejected"), ("could not connect", "cannot connect"),
          ("cannot find a server", "unknown server"), ("private network", "private address"),
          ("sign in with microsoft", "microsoft sign-in"), ("cannot be read", "unreadable password"),
          ("holds your sent mail", "no sent folder"), ("not set up", "not configured"))


def error_class(message: str) -> str:
    """A fixed label for a stored sync error text (never the text itself)."""
    m = (message or "").lower()
    for needle, label in _KNOWN:
        if needle in m:
            return label
    hit = re.search(r"^(?i:unexpected problem while syncing) \(([A-Za-z]{1,40}(?:Error|Exception|Refused|Failure))\)", message or "")
    return f"unexpected: {hit.group(1)}" if hit else "other"


def third_week_days(db, user, now):
    """Days opened on days 14-20 after sign-up; None before that week has begun."""
    if now < user.created_at + timedelta(days=14):
        return None
    start = (user.created_at + timedelta(days=14)).strftime("%Y-%m-%d")
    end = (user.created_at + timedelta(days=21)).strftime("%Y-%m-%d")
    return db.scalar(select(func.count()).select_from(UserDay).where(
        UserDay.user_id == user.id, UserDay.day >= start, UserDay.day < end)) or 0


MAX_FEEDBACK = 100


def feedback_list(db):
    """The newest feedback notes. The user wrote these for us (see Feedback in models.py);
    this is the one place the admin page shows user-written text, never mail."""
    from .models import Feedback
    return [{"id": f.id, "user_id": f.user_id, "when": f.created_at, "screen": f.screen,
             "text": f.text, "has_shot": bool(f.shot)}
            for f in db.scalars(select(Feedback).order_by(Feedback.id.desc()).limit(MAX_FEEDBACK))]


def feedback_shot(db, feedback_id):
    from .models import Feedback
    f = db.get(Feedback, feedback_id)
    return (f.shot, f.shot_type) if f is not None and f.shot else (None, None)


def beta_user_ids(db):
    from .models import InviteCode
    return set(db.scalars(select(InviteCode.used_by_user_id).where(
        InviteCode.used_by_user_id.isnot(None))))


def collect(db, settings, secretbox, now) -> dict:
    hour_ago = now - timedelta(hours=1)
    # Only the columns needed: never the password, the label or the address.
    boxes = db.execute(select(Mailbox.last_sync_at, Mailbox.last_error).join(User, User.id == Mailbox.user_id)
                       .where(User.is_demo.is_(False))).all()
    sync_classes = Counter(error_class(err) for _, err in boxes if err)
    out_classes = Counter()
    for ec, fe in db.execute(select(Outbox.error_class, Outbox.file_error_class)
                             .where((Outbox.error_class.isnot(None)) | (Outbox.file_error_class.isnot(None)))):
        for c in (ec, fe):
            if c:
                out_classes[c[:64]] += 1
    outbox = {s: n for s, n in db.execute(select(Outbox.status, func.count()).group_by(Outbox.status))}
    total_users = db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(False))) or 0
    users = list(db.scalars(select(User).where(User.is_demo.is_(False)).order_by(User.id).limit(MAX_USERS)))     # oldest first
    box_counts = dict(db.execute(select(Mailbox.user_id, func.count()).group_by(Mailbox.user_id)).all())
    per_user = []
    beta = beta_user_ids(db)
    for u in users:
        n_boxes = box_counts.get(u.id, 0)
        scope = TenantScope(db, u, settings, secretbox)
        per_user.append({
            "id": u.id,
            "beta": u.id in beta,
            "mailboxes": n_boxes,
            "third_week_days": third_week_days(db, u, now),
            "oldest_waiting_days": digest.oldest_waiting_days(scope, now) if n_boxes else None,
            "minutes_to_first_today": (None if u.first_today_at is None else
                                       round((u.first_today_at - u.created_at).total_seconds() / 60)),
        })
    return {
        "counts": {
            "users": total_users,
            "mailboxes": len(boxes),
            "mailboxes_synced_last_hour": sum(1 for ts, _ in boxes if ts and ts >= hour_ago),
            "mailboxes_failing": sum(1 for _, err in boxes if err),
            "mailboxes_never_synced": sum(1 for ts, _ in boxes if ts is None),
        },
        "outbox": outbox,
        "sync_error_classes": dict(sync_classes),
        "outbox_error_classes": dict(out_classes),
        "users": per_user,
        "shown": len(per_user),
        "total_users": total_users,
        "feedback": feedback_list(db),
    }
