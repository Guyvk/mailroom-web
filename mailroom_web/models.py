"""Tables. Every customer table carries user_id; see tenant.py for access."""

from datetime import datetime, timezone

from sqlalchemy import (Boolean, Float, LargeBinary, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, false, true)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, UTCDateTime
from .crypto import BlindIndex, SealedBytes, SealedText


def utcnow():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Optional account password (invariant 7): a salted scrypt hash, never the password. NULL = none set.
    password_hash: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Morning mail (slice 9): weekdays at this local time, in this timezone.
    morning_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    morning_time: Mapped[str] = mapped_column(String(5), default="08:00", server_default="08:00")
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC")
    morning_last_date: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # AI drafts (slice 10): off until the user switches it on; counted per month.
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ai_month: Mapped[str | None] = mapped_column(String(7), nullable=True)
    ai_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # AI sorting (slice 62): off until switched on; Mailroom's AI has its own monthly count, separate from drafts.
    ai_sort_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    ai_sort_month: Mapped[str | None] = mapped_column(String(7), nullable=True)
    ai_sort_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ai_sort_pause_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Monthly data export mail (slice 11): opt in; last month it was sent.
    export_monthly: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    export_last: Mapped[str | None] = mapped_column(String(7), nullable=True)
    # Measures (slice 13): when the user first saw a Today screen with data.
    first_today_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Try-it demo (slice 21): a throw-away account with made-up mail; see demo.py.
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Beta kit (slice 24): check-in mails on day 7 and day 21 after the invite code was used.
    checkin7_sent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    checkin21_sent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    checkin_optout: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Slice 67: "Let Mailroom support see my account for 24 hours" (None/past = off; ends by itself).
    support_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Slice 67: the admin page's "oldest waiting" measure, worked out by the user's own background job
    # (the admin page never opens anyone's mail to compute it).
    waiting_days_measure: Mapped[int | None] = mapped_column(Integer, nullable=True)
    measured_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Chip-in note (21 Dec 2026, migration 0031): a count of the days the user opened Mailroom (one per local calendar day),
    # used only to decide when to show the chip-in note to a free (friend) account; and when "Not now" / "Chip in" hides it until.
    active_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active_last_day: Mapped[str | None] = mapped_column(String(10), nullable=True)
    donate_hide_until: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # "Sign in with Google" for a Gmail mailbox (migration 0032): only the owner and people he knows. NULL = never set
    # (on for ADMIN_EMAILS, else off); True/False = switched on the admin page or by the private friends link.
    google_mail: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class LoginToken(Base):
    """A magic link. Only the hash is stored; single use; short life."""
    __tablename__ = "login_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Slice 27: hash of the invite code typed with this address; spent when the link is.
    invite_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Simple start a8: the 6-digit code mailed with the link. Only a keyed hash is stored; it works only in the
    # browser that asked (hash of that browser's random cookie), at most 5 tries, and dies with the link.
    code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    browser_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    code_tries: Mapped[int] = mapped_column(default=0, server_default="0")


class Session(Base):
    __tablename__ = "sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Mailbox(Base):
    __tablename__ = "mailboxes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(SealedText)
    imap_host: Mapped[str] = mapped_column(String(255))
    imap_port: Mapped[int] = mapped_column(Integer)
    username: Mapped[str] = mapped_column(SealedText)
    password_enc: Mapped[str] = mapped_column(Text)
    password_len: Mapped[int] = mapped_column(Integer, default=0)
    smtp_host: Mapped[str] = mapped_column(String(255), default="")
    smtp_port: Mapped[int] = mapped_column(Integer, default=587)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)

    # Sync state (written only by the worker).
    sent_folder: Mapped[str | None] = mapped_column(String(255), nullable=True)
    inbox_uidvalidity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    inbox_last_uid: Mapped[int] = mapped_column(Integer, default=0)
    sent_uidvalidity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sent_last_uid: Mapped[int] = mapped_column(Integer, default=0)
    sync_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    last_attempt_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Freshness (slice 6): history read so far (in 30-day months), failure
    # streak, and which one-off notices were already sent for this episode.
    # "password", "microsoft" or "google". For the last two, password_enc holds the
    # encrypted OAuth refresh token (never shown, never logged).
    auth_type: Mapped[str] = mapped_column(String(16), default="password",
                                           server_default="password")
    months_read: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    fail_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failing_since: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    failure_mail_sent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    operator_alerted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    messages: Mapped[list["Message"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("mailbox_id", "direction", "uid"),
        Index("ix_messages_user_date", "user_id", "date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mailbox_id: Mapped[int] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True)
    direction: Mapped[str] = mapped_column(String(8))        # inbox | sent
    uid: Mapped[int] = mapped_column(Integer)
    # Kept exactly as the sender wrote it (case matters when handing it back).
    message_id_raw: Mapped[str | None] = mapped_column(SealedText, nullable=True)
    in_reply_to: Mapped[str | None] = mapped_column(SealedText, nullable=True)
    references: Mapped[str | None] = mapped_column(SealedText, nullable=True)
    thread_id: Mapped[str | None] = mapped_column(SealedText, index=True, nullable=True)
    from_addr: Mapped[str] = mapped_column(SealedText, default="")
    from_name: Mapped[str] = mapped_column(SealedText, default="")
    to_json: Mapped[str] = mapped_column(SealedText, default="[]")
    cc_json: Mapped[str] = mapped_column(SealedText, default="[]")
    reply_to_json: Mapped[str] = mapped_column(SealedText, default="[]")
    subject: Mapped[str] = mapped_column(SealedText, default="")
    date: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True, index=True)
    # Stored: a short preview only (max 200 chars). Full text is fetched live
    # over IMAP when a message is opened and never stored.
    preview: Mapped[str] = mapped_column(SealedText, default="")
    # Legacy column from before "store less": always "" now; wiped at startup.
    body_text: Mapped[str] = mapped_column(Text, default="")
    unread: Mapped[bool] = mapped_column(Boolean, default=False)
    bulk: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Outbox(Base):
    """One reply the user pressed Send on, and the journal of what became of it.

    Content (body, recipients, subject, threading headers) lives here only
    until the row reaches a final state, then it is wiped; what stays is the
    journal: status, timestamps, mailbox, message reference, counts, a hash
    and length of the body, and error class names. Written by the tenant
    scope (queue, undo) and by sender.py (claim, send, journal).

    status: queued -> sending -> sent | failed | uncertain; queued -> cancelled.
    Every transition is a guarded UPDATE (WHERE status = <expected>), so a
    row is handed to SMTP at most once.
    """
    __tablename__ = "outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    mailbox_id: Mapped[int] = mapped_column(
        ForeignKey("mailboxes.id", ondelete="CASCADE"), index=True)
    message_ref: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="queued", index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    send_after: Mapped[datetime] = mapped_column(UTCDateTime)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    error_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    filed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    file_error_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    body_hash: Mapped[str] = mapped_column(String(64), default="")
    body_len: Mapped[int] = mapped_column(Integer, default=0)
    to_count: Mapped[int] = mapped_column(Integer, default=0)
    cc_count: Mapped[int] = mapped_column(Integer, default=0)
    # Content: wiped when the row is final.
    body_text: Mapped[str] = mapped_column(SealedText, default="")
    to_json: Mapped[str] = mapped_column(SealedText, default="[]")
    cc_json: Mapped[str] = mapped_column(SealedText, default="[]")
    subject: Mapped[str] = mapped_column(SealedText, default="")
    in_reply_to: Mapped[str] = mapped_column(SealedText, default="")
    references: Mapped[str] = mapped_column(SealedText, default="")
    # slice 59: 'reply' (the user pressed Send) or 'welcome' (the one automatic send); entry_id = the intake entry
    kind: Mapped[str] = mapped_column(String(10), default="reply", server_default="reply")
    entry_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class ConversationRule(Base):
    """"This conversation needs no reply": remembered per user until undone."""
    __tablename__ = "conversation_rules"
    __table_args__ = (UniqueConstraint("user_id", "thread_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    thread_key: Mapped[str] = mapped_column(String(998))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    # Handled covers the messages that were stored when it was pressed (id <= through_id), like the Mac's per-message
    # HANDLED set: a later reply in the same conversation shows up as new. NULL = a mark made before this column
    # existed: it covers what was fetched up to created_at.
    through_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # set when a sent reply made it (Undo send removes it)


class SenderRule(Base):
    """"Mail from this sender never needs a reply": remembered per user until undone."""
    __tablename__ = "sender_rules"
    __table_args__ = (UniqueConstraint("user_id", "address"),
                      UniqueConstraint("user_id", "address_bidx", name="uq_sender_rules_user_bidx"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    address: Mapped[str] = mapped_column(SealedText)
    address_bidx: Mapped[str | None] = mapped_column(BlindIndex(64), nullable=True)    # slice 67: equality lookups
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Reminder(Base):
    """"Later": a waiting conversation is hidden until `remind_on`, then shows
    under "Back today". Tied to the last message at the time, so a newer
    message from the other person brings the conversation back at once."""
    __tablename__ = "reminders"
    __table_args__ = (UniqueConstraint("user_id", "thread_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    thread_key: Mapped[str] = mapped_column(String(998))
    message_id: Mapped[int] = mapped_column(Integer)
    remind_on: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PileRule(Base):
    """A correction: "mail from this sender goes in Money". Per user, undoable."""
    __tablename__ = "pile_rules"
    __table_args__ = (UniqueConstraint("user_id", "address"),
                      UniqueConstraint("user_id", "address_bidx", name="uq_pile_rules_user_bidx"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    address: Mapped[str] = mapped_column(SealedText)
    address_bidx: Mapped[str | None] = mapped_column(BlindIndex(64), nullable=True)    # slice 67: equality lookups
    pile: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Category(Base):
    """One of the user's own categories (slice 43). `key` is the legacy pile id of a starter
    category (money, people, ...) and stays when it is renamed; custom ones have none (NULL).
    kind: needs_you (exactly one, first) | normal | catch_all (exactly one, last)."""
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    key: Mapped[str | None] = mapped_column(String(16), nullable=True)
    name: Mapped[str] = mapped_column(SealedText)
    color: Mapped[str] = mapped_column(String(7), default="#94a3b8")
    position: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str] = mapped_column(SealedText, default="")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    kind: Mapped[str] = mapped_column(String(12), default="normal", server_default="normal")


class CategoryRule(Base):
    """A plain matching rule of a category: field + value the user typed (no regex, no mail text)."""
    __tablename__ = "category_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    field: Mapped[str] = mapped_column(String(24))
    value: Mapped[str] = mapped_column(SealedText)


class CategoryEdit(Base):
    """What a category change touched, as it was before (only those fields), for undo."""
    __tablename__ = "category_edits"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(24))
    target_id: Mapped[int] = mapped_column(Integer, default=0)
    before_json: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class Tag(Base):
    """One of the user's own contact tags (slice 44): name + colour + order. Contacts hold the tag names in
    Contact.tags (comma separated, matched case-insensitively), so import, sync and export keep working."""
    __tablename__ = "tags"
    __table_args__ = (UniqueConstraint("user_id", "name_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(SealedText)
    name_key: Mapped[str] = mapped_column(BlindIndex(160))    # NFKC + casefold of the name in memory; stored only as its blind index (slice 67)
    color: Mapped[str] = mapped_column(String(7), default="#94a3b8")
    position: Mapped[int] = mapped_column(Integer, default=0)


class ContactField(Base):
    """A custom contact field of the user (slice 44, at most 10): label + type (text, date, link, phone,
    choice). show_column puts it in the CRM list as an extra column."""
    __tablename__ = "contact_fields"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(40))
    label_key: Mapped[str] = mapped_column(String(160))
    type: Mapped[str] = mapped_column(String(8), default="text")
    choices_json: Mapped[str] = mapped_column(SealedText, default="[]")
    position: Mapped[int] = mapped_column(Integer, default=0)
    show_column: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ContactFieldValue(Base):
    """What one contact has in one custom field. An empty value is no row."""
    __tablename__ = "contact_field_values"
    __table_args__ = (UniqueConstraint("contact_id", "field_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    field_id: Mapped[int] = mapped_column(
        ForeignKey("contact_fields.id", ondelete="CASCADE"), index=True)
    value: Mapped[str] = mapped_column(SealedText)


class TagEdit(Base):
    """What a tag or contact-field change touched, as it was before (and after, to spot newer changes), for undo."""
    __tablename__ = "tag_edits"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    action: Mapped[str] = mapped_column(String(24))
    target_id: Mapped[int] = mapped_column(Integer, default=0)
    before_json: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class OAuthState(Base):
    """One pending sign-in at Microsoft or Google: the state (hashed) and the PKCE
    verifier (encrypted), single use, 10 minutes, bound to the user. `kind` says
    which flow may spend it: "" (Microsoft mailbox, or Google Contacts when
    mailbox_id is -1) or "gmail" (a Google mailbox; data_enc holds the typed
    address, encrypted)."""
    __tablename__ = "oauth_states"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    verifier_enc: Mapped[str] = mapped_column(Text)
    mailbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    kind: Mapped[str] = mapped_column(String(16), default="", server_default="")
    data_enc: Mapped[str | None] = mapped_column(Text, nullable=True)


class GoogleSeat(Base):
    """One Google address that ever granted mail access, as a keyed hash. Site-wide and tied to no account: Google
    counts its 100 users over the app's lifetime (googlemail.py)."""
    __tablename__ = "google_seats"
    id: Mapped[int] = mapped_column(primary_key=True)
    address_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UserDay(Base):
    """One row per user per day on which they opened Today (for the "days
    opened in the third week" measure). A date and an id, nothing else."""
    __tablename__ = "user_days"
    __table_args__ = (UniqueConstraint("user_id", "day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    day: Mapped[str] = mapped_column(String(10))


class Payment(Base):
    """A paid (or refunded) order, from the payment provider's webhook. Keyed by the
    provider's order id, so a repeated delivery changes nothing. Not tied to a user
    id: the buyer may pay before the account exists; the order unlocks whoever signs
    in with that (verified) email address. When the account is deleted the email is
    blanked and the order number, amount and status stay (accounting)."""
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(String(100), unique=True)
    email: Mapped[str] = mapped_column(String(320), index=True, default="")
    status: Mapped[str] = mapped_column(String(12))          # paid | refunded | test | low | donation (order_id: Checkout Session id; old rows hold Lemon Squeezy order numbers)
    amount_cents: Mapped[int] = mapped_column(Integer, default=0)
    currency: Mapped[str] = mapped_column(String(8), default="")
    user_ref: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)   # from client_reference_id
    payment_ref: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)   # Stripe payment intent (refunds)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class InviteCode(Base):
    """A single-use code that unlocks a beta account. Only the hash is stored."""
    __tablename__ = "invite_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    used_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # Slice 68: hash of the address this invite was mailed to (admin "Send invite"); only that address can use it.
    invited_email_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Made by the private friends link: the account made for this address gets the Google button (googlemail.py).
    google_mail: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class InviteTicket(Base):
    """Slice 68: proof that an address opened its sign-in link, kept while it types an invite code.
    Only the hash of the random ticket is stored; bound to one address; single use; short life."""
    __tablename__ = "invite_tickets"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    email: Mapped[str] = mapped_column(String(320), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    attempts: Mapped[int] = mapped_column(default=0)


class Feedback(Base):
    """A note from the Feedback button: what happened, which screen, optional
    screenshot. The user wrote it for us, so (unlike mail) it may be shown on the
    admin page and mailed to SUPPORT_EMAIL. Deleted with the account."""
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    screen: Mapped[str] = mapped_column(String(200), default="")
    text: Mapped[str] = mapped_column(SealedText, default="")
    shot_type: Mapped[str] = mapped_column(String(16), default="")
    shot: Mapped[bytes | None] = mapped_column(SealedBytes, nullable=True)     # only when the user ticked "attach a screenshot"; gone after 30 days


class Contact(Base):
    """A person or organisation the user corresponds with (slice 31). Built from synced
    headers after a real two-way exchange, edited by the user, or pushed by a connected
    app (slice 33). Only what the user can see and edit is stored: no message text."""
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("user_id", "source", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(SealedText, default="")
    kind: Mapped[str] = mapped_column(String(16), default="unknown")   # person | organisation | unknown
    email: Mapped[str] = mapped_column(SealedText, default="")        # primary address
    email_bidx: Mapped[str | None] = mapped_column(BlindIndex(64), nullable=True, index=True)   # slice 67
    org_name: Mapped[str] = mapped_column(SealedText, default="")
    org_contact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    job_title: Mapped[str] = mapped_column(SealedText, default="")
    phone: Mapped[str] = mapped_column(SealedText, default="")
    links: Mapped[str] = mapped_column(SealedText, default="")               # one per line
    location: Mapped[str] = mapped_column(SealedText, default="")
    tags: Mapped[str] = mapped_column(SealedText, default="")         # comma separated
    notes: Mapped[str] = mapped_column(SealedText, default="")
    follow_up: Mapped[str] = mapped_column(SealedText, default="")
    first_contact: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_contact: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    msg_in: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    msg_out: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    merged_into: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="mail", server_default="mail")
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)   # last push applied (slice 33)
    imported_from: Mapped[str] = mapped_column(SealedText, default="", server_default="")   # slice 37
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())   # slice 42: "I checked this person" (only the user sets it)


class ContactEmail(Base):
    """An address that belongs to a contact. One address belongs to one contact per user;
    an address of a hidden ("Not a contact") contact is never auto-added again."""
    __tablename__ = "contact_emails"
    __table_args__ = (UniqueConstraint("user_id", "email"),
                      UniqueConstraint("user_id", "email_bidx", name="uq_contact_emails_user_bidx"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int] = mapped_column(
        ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(SealedText)
    email_bidx: Mapped[str | None] = mapped_column(BlindIndex(64), nullable=True)   # slice 67: one address per contact, looked up by this
    # The Mac's free-text tag per address ("personal", "business", anything typed); "" = none. Sealed (invariant 30).
    label: Mapped[str] = mapped_column(SealedText, default="", server_default="")


class ContactEdit(Base):
    """What a contact's editable fields were before an edit, so the edit can be undone."""
    __tablename__ = "contact_edits"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    contact_id: Mapped[int] = mapped_column(Integer)
    before_json: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ContactMerge(Base):
    """The merge log: which contact was folded into which, when, and what is needed to
    undo it within 30 seconds. Ids, counts and field values the user typed; no mail."""
    __tablename__ = "contact_merges"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kept_id: Mapped[int] = mapped_column(Integer)
    merged_id: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    kept_before_json: Mapped[str] = mapped_column(SealedText, default="{}")
    moved_emails_json: Mapped[str] = mapped_column(SealedText, default="[]")


class Project(Base):
    """A new opportunity the user tracks (slice 32): from first mail to won or lost.
    Only what the user typed, plus links to conversations (by key, headers only)."""
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("user_id", "source", "external_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(SealedText, default="")
    contact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    org_name: Mapped[str] = mapped_column(SealedText, default="")
    notes: Mapped[str] = mapped_column(SealedText, default="")
    next_step: Mapped[str] = mapped_column(SealedText, default="")
    due: Mapped[str] = mapped_column(String(10), default="")          # YYYY-MM-DD or ""
    stage: Mapped[str] = mapped_column(String(12), default="open")    # open|talking|waiting|active|closed
    outcome: Mapped[str] = mapped_column(String(8), default="")       # won|lost|not_now, only when closed
    rank: Mapped[float] = mapped_column(Float, default=0.0)                  # order within a stage
    archived: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    source: Mapped[str] = mapped_column(String(32), default="web", server_default="web")
    external_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)   # last push applied (slice 33)
    board_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)   # slice 45; None = the first board
    discipline: Mapped[str] = mapped_column(SealedText, default="", server_default="")  # slice 56: a tag name of the user's, "" = none


class ProjectThread(Base):
    """A conversation linked to a project (headers are read from the stored messages)."""
    __tablename__ = "project_threads"
    __table_args__ = (UniqueConstraint("project_id", "thread_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    thread_key: Mapped[str] = mapped_column(String(998))
    message_id: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ProjectEdit(Base):
    """The project as it was before a change (stage, edit, archive, delete), for undo."""
    __tablename__ = "project_edits"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(Integer)
    before_json: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ApiToken(Base):
    """A personal access token for "Connect another app" (slice 33). Only the hash is
    stored; the token is shown once. Scope is always `sync`."""
    __tablename__ = "api_tokens"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scope: Mapped[str] = mapped_column(String(16), default="sync", server_default="sync")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class SyncConflict(Base):
    """A pushed record that arrived after the same record was edited on the web: the web
    version stays, the pushed version waits here (both are shown; the user picks)."""
    __tablename__ = "sync_conflicts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))              # contact | project
    record_id: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(32), default="")
    incoming_json: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class ImportDraft(Base):
    """A file or list waiting for the user to look at the preview (slice 37). Holds the rows
    the user chose to bring in (never the uploaded file itself); deleted when confirmed,
    cancelled, or after an hour."""
    __tablename__ = "import_drafts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(10), default="contacts")      # contacts | projects
    source_label: Mapped[str] = mapped_column(SealedText, default="")
    stage: Mapped[str] = mapped_column(String(8), default="preview")       # map | preview
    headers_json: Mapped[str] = mapped_column(SealedText, default="[]")
    rows_json: Mapped[str] = mapped_column(SealedText, default="[]")             # raw table, while mapping
    mapping_json: Mapped[str] = mapped_column(SealedText, default="[]")
    records_json: Mapped[str] = mapped_column(SealedText, default="[]")
    no_replace: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class ImportRun(Base):
    """One confirmed import: what it created and filled, so all of it can be undone for 30 days.
    Ids, counts and values the user brought in; no mail."""
    __tablename__ = "import_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source_label: Mapped[str] = mapped_column(SealedText, default="")
    kind: Mapped[str] = mapped_column(String(10), default="contacts")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    created_contacts_json: Mapped[str] = mapped_column(Text, default="[]")
    created_projects_json: Mapped[str] = mapped_column(Text, default="[]")
    fills_json: Mapped[str] = mapped_column(SealedText, default="{}")            # {contact id: {fields, emails}}
    kept_json: Mapped[str] = mapped_column(SealedText, default="{}")             # what undo left alone
    n_new: Mapped[int] = mapped_column(Integer, default=0)
    n_filled: Mapped[int] = mapped_column(Integer, default=0)
    n_skipped: Mapped[int] = mapped_column(Integer, default=0)


class ContactAccount(Base):
    """A contacts account read over CardDAV (slice 37): iCloud, Fastmail, Nextcloud or an own
    server. Read-only. The app password is encrypted like a mailbox password and never shown."""
    __tablename__ = "contact_accounts"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(SealedText, default="")
    url: Mapped[str] = mapped_column(SealedText)
    username: Mapped[str] = mapped_column(SealedText)
    password_enc: Mapped[str] = mapped_column(Text)
    password_len: Mapped[int] = mapped_column(Integer, default=0)
    last_import_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Board(Base):
    """One of the user's own pipelines (slice 45), e.g. Clients, Job hunt, Fundraising."""
    __tablename__ = "boards"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class BoardStage(Base):
    __tablename__ = "board_stages"
    __table_args__ = (UniqueConstraint("board_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    board_id: Mapped[int] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(12))              # what Project.stage holds
    name: Mapped[str] = mapped_column(String(40), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)
    is_final: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class BoardOutcome(Base):
    __tablename__ = "board_outcomes"
    __table_args__ = (UniqueConstraint("board_id", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    board_id: Mapped[int] = mapped_column(ForeignKey("boards.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(8))               # what Project.outcome holds
    name: Mapped[str] = mapped_column(String(40), default="")
    position: Mapped[int] = mapped_column(Integer, default=0)


class BoardEdit(Base):
    """What a board looked like before a change (name, stages, outcomes) or that it was made or removed, for undo."""
    __tablename__ = "board_edits"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    board_id: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(8), default="def")      # def | create | delete
    before_json: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class UserPref(Base):
    """One row per user (slice 46): words, tabs and rhythm as validated JSON (see prefs.py)."""
    __tablename__ = "user_prefs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    data: Mapped[str] = mapped_column(SealedText, default="{}")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PackRun(Base):
    """One application of starter packs (slice 47): what it created, so one press undoes exactly that."""
    __tablename__ = "pack_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    pack_ids: Mapped[str] = mapped_column(String(200), default="")
    journal: Mapped[str] = mapped_column(SealedText, default="{}")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    undone_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)


class IntakeSetting(Base):
    """One row per user (slice 57): the "Let's stay in contact" form. The link token is stored hashed (for the
    lookup) and encrypted (so the owner can see the link again); the form answers only while `enabled`."""
    __tablename__ = "intake_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_enc: Mapped[str] = mapped_column(Text, default="")
    display_name: Mapped[str] = mapped_column(SealedText, default="")
    intro: Mapped[str] = mapped_column(SealedText, default="")
    auto_add: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())   # slice 58
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class IntakeEntry(Base):
    """What a visitor typed into the form. Waits here (collected_at empty) until the user takes it into
    their contacts (slice 58). Only the typed fields: no address of the visitor is kept."""
    __tablename__ = "intake_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    name: Mapped[str] = mapped_column(SealedText, default="")
    email: Mapped[str] = mapped_column(SealedText, default="")
    phone: Mapped[str] = mapped_column(SealedText, default="")
    company: Mapped[str] = mapped_column(SealedText, default="")
    role: Mapped[str] = mapped_column(SealedText, default="")
    note: Mapped[str] = mapped_column(SealedText, default="")
    catch_up_on: Mapped[str] = mapped_column(SealedText, default="")
    # slice 69 (the Mac form, carbon copy): where they are based, and a project talked about (all sealed, all optional)
    location: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    project_title: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    project_org: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    project_discipline: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    project_next_step: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    project_due: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    project_notes: Mapped[str] = mapped_column(SealedText, default="", server_default="")
    collected_at: Mapped[datetime | None] = mapped_column(UTCDateTime, nullable=True)
    # slice 58: worked out once on arrival; ids only (a contact of the same user), no text
    dup_contact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    not_same_of: Mapped[int | None] = mapped_column(Integer, nullable=True)     # "Not the same person" (undo puts it back)
    contact_id: Mapped[int | None] = mapped_column(Integer, nullable=True)      # the contact it became or was merged into
    undo_json: Mapped[str] = mapped_column(Text, default="", server_default="")  # JSON ids to undo Merge ({edit,email,set_primary}), or {dismissed} or {auto} markers
    welcome: Mapped[str] = mapped_column(String(12), default="", server_default="")   # slice 59: '', queued, sent, failed, uncertain, skipped


class WelcomeSetting(Base):
    """One row per user (slice 59): the welcome mail template. OFF until switched on; sent from `mailbox_id`."""
    __tablename__ = "welcome_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    mailbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(SealedText, default="")
    body: Mapped[str] = mapped_column(SealedText, default="")
    links_json: Mapped[str] = mapped_column(SealedText, default="", server_default="")   # slice 69: [{label, url}] under the message
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class WelcomeLog(Base):
    """Who was ever welcomed: a SHA-256 of the cleaned address, never the address. Unique per user, so an
    address is welcomed at most once, ever. Also the count behind the daily cap."""
    __tablename__ = "welcome_log"
    __table_args__ = (UniqueConstraint("user_id", "addr_hash"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    addr_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    outbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AiSort(Base):
    """AI sorting (slice 62): which category the AI picked for one stored message, as a plain assignment. `pile` is a
    category id as the pages use it (legacy key or c<id>), or "" when the answer was none or nothing was sent. No text,
    no sign of where it came from is ever shown. `asked` = a request really left (counts toward the daily cap)."""
    __tablename__ = "ai_sorts"
    __table_args__ = (UniqueConstraint("user_id", "message_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id", ondelete="CASCADE"))
    pile: Mapped[str] = mapped_column(String(16), default="")
    asked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AiKey(Base):
    """One row per user (slice 61): the user's OWN AI provider key. The key is AES-GCM encrypted like a mailbox
    password (bound to the user id), never returned; only `last4` is shown. `models_json` is the provider's own
    model list (ids only, fetched with the key); `model` must be one of them. `active` = "My own AI" is chosen."""
    __tablename__ = "ai_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    provider: Mapped[str] = mapped_column(String(12))
    key_enc: Mapped[str] = mapped_column(Text, default="")
    last4: Mapped[str] = mapped_column(String(4), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    models_json: Mapped[str] = mapped_column(Text, default="[]")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class UserKey(Base):
    """Slice 67: the user's data key (DEK), only ever stored wrapped by the key-encryption key (KEK), which lives
    in a separate file and never in the database or a backup. The wrapped key IS in the database, so backups hold it
    (still wrapped: a backup opens with the key file). Deleting the account deletes it from the live database; backups
    that still hold it are deleted after the backup retention (30 days)."""
    __tablename__ = "user_keys"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    wrapped: Mapped[str] = mapped_column(Text)
    kek_id: Mapped[str] = mapped_column(String(16), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class AccessLog(Base):
    """Slice 67: every admin action and every opening of a user's data not made by that user or their own
    background jobs (support access while the user allowed it). Fixed codes and ids only, never content.
    `user_id` = whose data or account it concerns (NULL for a site-wide admin action); shown to that user
    under Your data. `actor_id` = the admin's own user id."""
    __tablename__ = "access_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    actor: Mapped[str] = mapped_column(String(12))            # user | support | admin
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(40))           # a fixed code, see accesslog.py


# --- slice 67: which columns are sealed with the owner's data key (crypto.py) ------------------------------------
def _register_encryption():
    from . import crypto, tags as _tags
    reg = crypto.register
    reg(Mailbox, text=("label", "username"))
    reg(Message, text=("message_id_raw", "in_reply_to", "references", "thread_id", "from_addr", "from_name",
                       "to_json", "cc_json", "reply_to_json", "subject", "preview"))
    reg(Outbox, text=("body_text", "to_json", "cc_json", "subject", "in_reply_to", "references"))
    reg(SenderRule, text=("address",), blind={"address": "address_bidx"})
    reg(PileRule, text=("address",), blind={"address": "address_bidx"})
    reg(Category, text=("name", "note"))
    reg(CategoryRule, text=("value",))
    reg(CategoryEdit, text=("before_json",))
    reg(Tag, text=("name",), derived={"name_key": ("name", _tags.norm)})
    reg(ContactFieldValue, text=("value",))
    reg(TagEdit, text=("before_json",))
    reg(Feedback, text=("text",), binary=("shot",))
    reg(Contact, text=("name", "email", "org_name", "job_title", "phone", "links", "location", "tags", "notes",
                       "follow_up", "imported_from"), blind={"email": "email_bidx"})
    reg(ContactEmail, text=("email", "label"), blind={"email": "email_bidx"})
    reg(ContactEdit, text=("before_json",))
    reg(ContactMerge, text=("kept_before_json", "moved_emails_json"))
    reg(Project, text=("title", "org_name", "notes", "next_step", "discipline"))
    reg(ProjectEdit, text=("before_json",))
    reg(SyncConflict, text=("incoming_json",))
    reg(ImportDraft, text=("source_label", "headers_json", "rows_json", "mapping_json", "records_json"))
    reg(ImportRun, text=("source_label", "fills_json", "kept_json"))
    reg(ContactAccount, text=("label", "url", "username"))
    reg(BoardEdit, text=("before_json",))
    reg(IntakeSetting, text=("display_name", "intro"))
    reg(IntakeEntry, text=("name", "email", "phone", "company", "role", "note", "catch_up_on", "location",
                           "project_title", "project_org", "project_discipline", "project_next_step", "project_due",
                           "project_notes"))
    reg(WelcomeSetting, text=("subject", "body", "links_json"))
    reg(ContactField, text=("choices_json",))
    reg(UserPref, text=("data",))
    reg(PackRun, text=("journal",))


_register_encryption()
