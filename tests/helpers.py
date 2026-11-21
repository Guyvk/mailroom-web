from sqlalchemy import select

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
