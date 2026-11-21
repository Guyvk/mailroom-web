"""The support view (slice 67): what Mailroom support sees of ONE account, and only while its owner has switched on
"Let Mailroom support see my account for 24 hours". Every look is written to that user's staff access log first.
Kept apart from admin.py, which never opens anyone's data."""

from .admin import error_class
from .models import User
from .tenant import TenantScope

SUPPORT_MESSAGES = 20


def support_view(db, settings, secretbox, user_id, admin_id, now) -> dict | None:
    """What support sees while the user allows it: counts, mailbox sync state and the newest message headers.
    None (a 404) when the user has not allowed it or the 24 hours are over. Every look is logged for the user."""
    from . import accesslog
    user = db.get(User, user_id)
    if user is None or user.is_demo or not accesslog.support_active(user, now):
        return None
    accesslog.record(db, "support_view", "support", user_id=user.id, actor_id=admin_id, now=now)
    db.commit()
    scope = TenantScope(db, user, settings, secretbox)        # the user said yes, and this look is logged
    msgs = sorted(scope.messages("inbox"), key=lambda m: (m.date or m.fetched_at), reverse=True)[:SUPPORT_MESSAGES]
    return {"id": user.id, "until": user.support_until,
            "mailboxes": [{"label": m.label, "last_sync_at": m.last_sync_at, "error": error_class(m.last_error)
                           if m.last_error else ""} for m in scope.mailboxes()],
            "messages": [{"when": m.date or m.fetched_at, "from": m.from_name or m.from_addr, "subject": m.subject}
                         for m in msgs],
            "contacts": len(scope.contacts_list())}
