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
