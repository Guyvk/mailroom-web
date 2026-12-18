from sqlalchemy import func, select

from mailroom_web.models import Mailbox, User
from mailroom_web.tenant import TenantScope


def make_mailbox(site, email="owner@example.com", username="me@example.com",
                 password="imap-pass-xyz", label="Main"):
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email)
            db.add(user)
            db.commit()
        scope = TenantScope(db, user, site.settings, site.box)
        mb = scope.create_mailbox(label=label, imap_host="imap.example.com",
                                  imap_port=993, username=username, password=password,
                                  smtp_host="", smtp_port=587)
        return user.id, mb.id


# Slice 67: content columns are sealed in the database, so tests find rows by comparing in Python
# (the test session opens them; SQL cannot compare a sealed value).
def rows(db, model, **eq):
    return [r for r in db.scalars(select(model).order_by(model.id)) if all(getattr(r, k) == v for k, v in eq.items())]


def first(db, model, **eq):
    found = rows(db, model, **eq)
    return found[0] if found else None


def the(db, model, **eq):
    found = rows(db, model, **eq)
    assert len(found) == 1, f"{model.__name__}: {len(found)} rows"
    return found[0]


def first_id(db, model, **eq):
    r = first(db, model, **eq)
    return r.id if r else None


def wrote_to(site, u, mb, addr, uid=900000):
    """You have written to this address before (Needs you is the Mac's: mail from people you have written to)."""
    import json as _json
    from datetime import timedelta as _td
    from mailroom_web.models import Message, utcnow
    with site.factory() as db:
        n = db.scalar(select(func.count()).select_from(Message)) or 0
        db.add(Message(user_id=u, mailbox_id=mb, direction="sent", uid=uid + n, thread_id=f"sent-{uid + n}",
                       from_addr="me@example.com", to_json=_json.dumps([{"name": "", "email": addr}]),
                       subject="Earlier", date=utcnow() - _td(days=3000)))
        db.commit()


def old_account(site, email):
    """An account made BEFORE simple start: its row is old, so its first sign-in does not mark it as new
    (no Getting started state, the morning mail still on, Music industry in its starter set)."""
    from datetime import timedelta
    from mailroom_web.models import utcnow
    with site.factory() as db:
        db.add(User(email=email, created_at=utcnow() - timedelta(days=40)))
        db.commit()
    return site.login(email)
