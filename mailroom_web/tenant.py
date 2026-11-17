"""The only door to customer data.

Every read and write of a customer table goes through TenantScope, which
cannot be built without a user and puts `user_id == scope.user.id` on every
query. A row that belongs to someone else is indistinguishable from a row
that does not exist: 404. Routes must not query models directly (a test
checks this).
"""

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select

from .config import Settings
from .models import Mailbox, Message, User
from .security import SecretBox


class MailboxLimitReached(Exception):
    pass


class TenantScope:
    def __init__(self, db, user: User, settings: Settings, secretbox: SecretBox):
        if user is None or user.id is None:
            raise ValueError("TenantScope requires a user")
        self.db, self.user, self.settings, self.box = db, user, settings, secretbox

    # --- mailboxes ---------------------------------------------------------
    def mailboxes(self):
        return list(self.db.scalars(
            select(Mailbox).where(Mailbox.user_id == self.user.id).order_by(Mailbox.id)))

    def mailbox(self, mailbox_id: int) -> Mailbox:
        mb = self.db.scalar(select(Mailbox).where(
            Mailbox.id == mailbox_id, Mailbox.user_id == self.user.id))
        if mb is None:
            raise HTTPException(404, "Not found")
        return mb

    def mailbox_count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(Mailbox).where(
            Mailbox.user_id == self.user.id)) or 0

    def create_mailbox(self, *, label, imap_host, imap_port, username, password,
                       smtp_host, smtp_port) -> Mailbox:
        if self.mailbox_count() >= self.settings.mailbox_limit:
            raise MailboxLimitReached()
        mb = Mailbox(user_id=self.user.id, label=label, imap_host=imap_host,
                     imap_port=imap_port, username=username,
                     password_enc=self.box.encrypt(password, self.user.id),
                     password_len=len(password), smtp_host=smtp_host,
                     smtp_port=smtp_port, sync_requested=True)
        self.db.add(mb)
        self.db.commit()
        return mb

    def update_mailbox(self, mailbox_id, *, label, imap_host, imap_port, username,
                       password, smtp_host, smtp_port) -> Mailbox:
        mb = self.mailbox(mailbox_id)
        moved = (mb.imap_host, mb.imap_port, mb.username) != (imap_host, imap_port, username)
        if moved:
            # Different server or login: UID positions and stored mail belong
            # to something else. Start from scratch.
            self.db.execute(delete(Message).where(Message.mailbox_id == mb.id,
                                                  Message.user_id == self.user.id))
            mb.sent_folder = mb.inbox_uidvalidity = mb.sent_uidvalidity = None
            mb.inbox_last_uid = mb.sent_last_uid = 0
        mb.label, mb.imap_host, mb.imap_port = label, imap_host, imap_port
        mb.username, mb.smtp_host, mb.smtp_port = username, smtp_host, smtp_port
        if password:                       # empty box = keep the saved one
            mb.password_enc = self.box.encrypt(password, self.user.id)
            mb.password_len = len(password)
        mb.sync_requested = True
        mb.last_error = None
        self.db.commit()
        return mb

    def delete_mailbox(self, mailbox_id):
        mb = self.mailbox(mailbox_id)
        self.db.delete(mb)
        self.db.commit()

    def request_sync(self, mailbox_id):
        mb = self.mailbox(mailbox_id)
        mb.sync_requested = True
        self.db.commit()
        return mb

    def saved_password(self, mailbox_id) -> str:
        """Plaintext for server-side use only (Test connection); never rendered."""
        mb = self.mailbox(mailbox_id)
        return self.box.decrypt(mb.password_enc, self.user.id)

    # --- messages ----------------------------------------------------------
    def message_count(self, mailbox_id=None) -> int:
        q = select(func.count()).select_from(Message).where(Message.user_id == self.user.id)
        if mailbox_id is not None:
            q = q.where(Message.mailbox_id == mailbox_id)
        return self.db.scalar(q) or 0

    def messages(self, direction: str, since: datetime | None = None):
        q = select(Message).where(Message.user_id == self.user.id,
                                  Message.direction == direction)
        if since is not None:
            q = q.where(func.coalesce(Message.date, Message.fetched_at) >= since)
        return list(self.db.scalars(q))

    def message(self, message_id: int) -> Message:
        msg = self.db.scalar(select(Message).where(
            Message.id == message_id, Message.user_id == self.user.id))
        if msg is None:
            raise HTTPException(404, "Not found")
        return msg
