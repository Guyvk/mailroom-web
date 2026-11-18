"""Payment: a verified webhook from the payment provider unlocks accounts.

Lemon Squeezy style: the body is JSON, signed with HMAC-SHA256 (hex) in the
`X-Signature` header, keyed by LS_WEBHOOK_SECRET. The signature is the only
authentication (no cookie, no CSRF token: a server calls it), so it is checked
on the raw bytes, in constant time, before anything is parsed. Orders are stored
by the provider's order id: a repeated delivery changes nothing, and a refund is
final (an old "paid" event replayed afterwards cannot unlock again).

Nothing here is logged except order counts and statuses; never an email address.
"""

import hashlib
import hmac
import json
import secrets
from datetime import datetime

from sqlalchemy import select, update

from .models import InviteCode, Payment, User, utcnow
from .security import hash_token

MAX_BODY = 100_000
WEBHOOK_PATH = "/webhooks/lemonsqueezy"


def verify_signature(secret: str, raw: bytes, header) -> bool:
    if not secret or not header or not header.isascii():
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.strip().lower())


def _int(value, default=0):
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(0, min(n, 10 ** 9))


def _welcome_to(db, user_ref, email) -> str:
    """Whom to send the welcome link: the account that started the checkout when the
    order carries its id (the buyer may type another address at checkout), else the buyer."""
    if user_ref is not None:
        u = db.get(User, user_ref)
        if u is not None:
            return u.email
    return email


def apply_event(db, settings, payload) -> str:
    """Record one webhook. Returns "paid", "refunded", "test", "low" or "ignored"."""
    return apply_event_ex(db, settings, payload)[0]


def apply_event_ex(db, settings, payload):
    """Like apply_event, but returns (outcome, email) where email is set only when
    this delivery is the one that turned the order into "paid" (so a replayed
    delivery never triggers a second welcome mail)."""
    from sqlalchemy.exc import IntegrityError
    if not isinstance(payload, dict):
        return "ignored", ""
    meta, data = payload.get("meta"), payload.get("data")
    if not isinstance(meta, dict) or not isinstance(data, dict):
        return "ignored", ""
    attrs = data.get("attributes")
    if not isinstance(attrs, dict):
        return "ignored", ""
    event = str(meta.get("event_name") or "")
    order_id = str(data.get("id") or "")[:64].replace("\x00", "")
    if event not in ("order_created", "order_refunded") or not order_id:
        return "ignored", ""
    email = str(attrs.get("user_email") or "").strip().lower()[:320].replace("\x00", "")
    # Price excluding tax (after discounts) when the provider gives it, else the total.
    amount = _int(attrs.get("subtotal") if attrs.get("subtotal") is not None else attrs.get("total"))
    currency = str(attrs.get("currency") or "").upper()[:8].replace("\x00", "")
    custom = meta.get("custom_data") if isinstance(meta.get("custom_data"), dict) else {}
    user_ref = _int(custom.get("user_id"), None) if str(custom.get("user_id", "")).isdigit() else None
    status_attr = attrs.get("status")
    if event == "order_refunded":
        if status_attr != "refunded":            # a partial refund (e.g. VAT back) does not lock anyone
            return "ignored", ""
        status = "refunded"
    elif status_attr == "refunded":
        status = "refunded"
    elif status_attr != "paid":
        return "ignored", ""
    elif attrs.get("test_mode") and not settings.payment_accept_test:
        status = "test"
    elif currency != settings.payment_currency or amount < settings.price_cents:
        status = "low"
    else:
        status = "paid"
    now = utcnow()
    for _attempt in (1, 2):
        row = db.scalar(select(Payment).where(Payment.order_id == order_id))
        if row is not None:
            became_paid = row.status != "refunded" and row.status != "paid" and status == "paid"
            if row.status != "refunded":                      # a refund is final
                row.status, row.updated_at = status, now
            db.commit()                                       # never writes the email back (it may have been deleted)
            return (row.status if row.status == "refunded" else status), (_welcome_to(db, user_ref, email) if became_paid else "")
        db.add(Payment(order_id=order_id, email=email, status=status, amount_cents=amount,
                       currency=currency, user_ref=user_ref, created_at=now, updated_at=now))
        try:
            db.commit()
            return status, (_welcome_to(db, user_ref, email) if status == "paid" else "")
        except IntegrityError:                                # a simultaneous delivery of the same order
            db.rollback()
    return status, ""


def is_unlocked(db, settings, user) -> bool:
    if not settings.payment_required or user.is_demo:
        return True
    if user.email.lower() in settings.admin_emails:
        return True
    if db.scalar(select(Payment.id).where(
            Payment.status == "paid",
            (Payment.email == user.email.lower()) | (Payment.user_ref == user.id))) is not None:
        return True
    return db.scalar(select(InviteCode.id).where(InviteCode.used_by_user_id == user.id)) is not None


def locked_user_ids(db, settings) -> set:
    """Users the worker must leave alone: demo accounts always, and (payment on)
    accounts that are not unlocked."""
    demo = set(db.scalars(select(User.id).where(User.is_demo.is_(True))))
    if not settings.payment_required:
        return demo
    return demo | {u.id for u in db.scalars(select(User)) if not is_unlocked(db, settings, u)}


def new_invite_codes(db, n: int):
    """Make n single-use codes; returns the plain codes (shown once, never stored)."""
    n = max(1, min(int(n), 50))
    codes = []
    for _ in range(n):
        code = secrets.token_urlsafe(9)
        db.add(InviteCode(code_hash=hash_token(code)))
        codes.append(code)
    db.commit()
    return codes


def discard_invite_code(db, code: str):
    """Remove a code that was never given to anyone (the mail failed)."""
    from sqlalchemy import delete
    db.execute(delete(InviteCode).where(InviteCode.code_hash == hash_token(code),
                                        InviteCode.used_by_user_id.is_(None)))
    db.commit()


def redeem(db, user, code: str) -> bool:
    """Spend a code for this user. One guarded UPDATE: two people cannot both win it."""
    code = (code or "").strip()
    if not code or len(code) > 100:
        return False
    res = db.execute(update(InviteCode).where(
        InviteCode.code_hash == hash_token(code), InviteCode.used_at.is_(None))
        .values(used_by_user_id=user.id, used_at=utcnow()))
    db.commit()
    return res.rowcount == 1


def counts(db):
    from sqlalchemy import func
    paid = dict(db.execute(select(Payment.status, func.count()).group_by(Payment.status)).all())
    total = db.scalar(select(func.count()).select_from(InviteCode)) or 0
    used = db.scalar(select(func.count()).select_from(InviteCode).where(InviteCode.used_at.isnot(None))) or 0
    return {"orders": paid, "invites_total": total, "invites_used": used}
