"""The admin page: counts, health and the three measures, nothing else.

Slice 67: the admin page never opens anyone's data. It holds no data key: user content is sealed with each
user's own key and only the user's TenantScope or their own background jobs unlock it. The "oldest waiting"
measure is worked out by the worker for each user (their own job) and only the number is read here. Two
deliberate exceptions, both written to that user's staff access log (accesslog.py) and shown to them:
a feedback screenshot the user chose to attach for support, and the support view while the user has
switched on "Let Mailroom support see my account for 24 hours".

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

from . import digest, googlemail
from .models import Mailbox, Outbox, User, UserDay
from .tenant import TenantScope

MAX_USERS = 200


_KNOWN = (("rejected the login", "login rejected"), ("could not connect", "cannot connect"),
          ("cannot find a server", "unknown server"), ("private network", "private address"),
          ("sign in with microsoft", "microsoft sign-in"), ("sign in with google", "google sign-in"), ("cannot be read", "unreadable password"),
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
    """The newest feedback notes: ids, dates, the screen path and whether a screenshot is attached. The text
    itself went to SUPPORT_EMAIL when the user sent it and is sealed here, so it is not shown (slice 67)."""
    from .models import Feedback
    rows = db.execute(select(Feedback.id, Feedback.user_id, Feedback.created_at, Feedback.screen, Feedback.shot_type)
                      .order_by(Feedback.id.desc()).limit(MAX_FEEDBACK)).all()
    return [{"id": i, "user_id": u, "when": when, "screen": screen, "has_shot": bool(kind)}
            for i, u, when, screen, kind in rows]


def feedback_shot(db, feedback_id, admin_id=None, now=None):
    """The screenshot a user chose to attach for support: opened with that user's key, and the opening is
    written to their staff access log (they see it under Your data)."""
    from . import accesslog, crypto
    from .models import Feedback
    row = db.execute(select(Feedback.user_id, Feedback.shot_type).where(Feedback.id == feedback_id)).first()
    if row is None or not row.shot_type:
        return None, None
    crypto.unlock(db, row.user_id)
    f = db.get(Feedback, feedback_id)
    if not f.shot:
        return None, None
    accesslog.record(db, "feedback_shot", "support", user_id=f.user_id, actor_id=admin_id, now=now)
    db.commit()
    return f.shot, f.shot_type


def log_action(db, action, admin_id, user_id=None):
    """An admin action, into the staff access log (site-wide ones have no user)."""
    from . import accesslog
    accesslog.record(db, action, "admin", user_id=user_id, actor_id=admin_id)
    db.commit()


def support_users(db, now):
    """Accounts whose owner switched on support access and whose 24 hours are not over: ids and end times."""
    return [{"id": i, "until": until} for i, until in db.execute(
        select(User.id, User.support_until).where(User.support_until > now, User.is_demo.is_(False))
        .order_by(User.id)).all()]


def beta_user_ids(db):
    from .models import InviteCode
    return set(db.scalars(select(InviteCode.used_by_user_id).where(
        InviteCode.used_by_user_id.isnot(None))))


def measure(session_factory, settings, secretbox, user_ids, now, every=timedelta(hours=1)):
    """The worker's part: the "oldest waiting" number per user, through that user's own scope (their own
    background job), at most once an hour each. Only the number is stored."""
    from .models import Mailbox
    done = 0
    for uid in sorted(set(user_ids)):
        try:
            with session_factory() as db:
                user = db.get(User, uid)
                if user is None or user.is_demo or (user.measured_at and user.measured_at > now - every):
                    continue
                if not db.scalar(select(func.count()).select_from(Mailbox).where(Mailbox.user_id == uid)):
                    continue
                days = digest.oldest_waiting_days(TenantScope(db, user, settings, secretbox), now)
                user.waiting_days_measure, user.measured_at = days, now
                db.commit()
                done += 1
        except Exception as e:
            import logging
            logging.getLogger("mailroom_web.admin").warning("measure failed user=%s error_type=%s", uid, type(e).__name__)
    return done


def set_google_mail(db, admin_id, on: bool, user_id: int | None = None, email: str = "") -> bool:
    """The "Google button" switch: by user id (the table) or by the person's address (the box, so the admin page
    never has to show an address). One flag on the account; nothing of theirs is read."""
    from . import accesslog
    where = User.id == user_id if user_id is not None else User.email == (email or "").strip().lower()
    user = db.scalar(select(User).where(where, User.is_demo.is_(False)))
    if user is None:
        return False
    user.google_mail = bool(on)
    # On that person's own access log: the privacy page says every admin action on an account is shown to its owner.
    accesslog.record(db, "admin_google_on" if on else "admin_google_off", "admin", user_id=user.id, actor_id=admin_id)
    db.commit()
    return True


def google_mail_counts(db) -> dict:
    used = googlemail.seats_used(db)
    return {"used": used, "cap": googlemail.SEAT_CAP, "warn": used >= googlemail.WARN_AT,
            "stopped": used >= googlemail.OFFER_LIMIT, "warn_at": googlemail.WARN_AT, "limit": googlemail.OFFER_LIMIT}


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
        per_user.append({
            "id": u.id,
            "beta": u.id in beta,
            "joined": u.created_at.strftime("%d %b %Y"),
            "google": googlemail.allowed(settings, u),
            "mailboxes": n_boxes,
            "third_week_days": third_week_days(db, u, now),
            # worked out by the worker for each user (their own job); the admin page never opens anyone's mail
            "oldest_waiting_days": u.waiting_days_measure if n_boxes else None,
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
        "support": support_users(db, now),
        "google_mail": google_mail_counts(db) if settings.google_mail_on else None,
    }
