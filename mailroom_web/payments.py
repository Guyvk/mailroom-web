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


def apply_event(db, settings, payload) -> str:
    """Record one webhook. Returns "paid", "refunded", "test", "low" or "ignored"."""
    if not isinstance(payload, dict):
        return "ignored"
    meta, data = payload.get("meta"), payload.get("data")
    if not isinstance(meta, dict) or not isinstance(data, dict):
        return "ignored"
    attrs = data.get("attributes")
    if not isinstance(attrs, dict):
        return "ignored"
    event = str(meta.get("event_name") or "")
    order_id = str(data.get("id") or "")[:64]
    if event not in ("order_created", "order_refunded") or not order_id:
        return "ignored"
    email = str(attrs.get("user_email") or "").strip().lower()[:320]
    try:
        amount = int(attrs.get("total") or 0)
    except (TypeError, ValueError):
        amount = 0
    currency = str(attrs.get("currency") or "").upper()[:8]
    now = utcnow()
    row = db.scalar(select(Payment).where(Payment.order_id == order_id))
    if event == "order_refunded" or attrs.get("status") == "refunded":
        status = "refunded"
    elif attrs.get("status") != "paid":
        return "ignored"
    elif attrs.get("test_mode") and not settings.payment_accept_test:
        status = "test"
    elif currency != "EUR" or amount < settings.price_cents:
        status = "low"
    else:
        status = "paid"
    if row is None:
        db.add(Payment(order_id=order_id, email=email, status=status, amount_cents=amount,
                       currency=currency, created_at=now, updated_at=now))
    elif row.status != "refunded":                      # a refund is final
        row.status, row.updated_at = status, now
        row.email = row.email or email
    db.commit()
    return status


def is_unlocked(db, settings, user) -> bool:
    if not settings.payment_required:
        return True
    if user.email.lower() in settings.admin_emails:
        return True
    if db.scalar(select(Payment.id).where(Payment.email == user.email.lower(),
                                          Payment.status == "paid")) is not None:
        return True
    return db.scalar(select(InviteCode.id).where(InviteCode.used_by_user_id == user.id)) is not None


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


def redeem(db, user, code: str) -> bool:
    """Spend a code for this user. One guarded UPDATE: two people cannot both win it."""
    code = (code or "").strip()
    if not code or len(code) > 100:
        return False
    res = db.execute(update(InviteCode).where(
        InviteCode.code_hash == hash_token(code), InviteCode.used_by_user_id.is_(None))
        .values(used_by_user_id=user.id, used_at=utcnow()))
    db.commit()
    return res.rowcount == 1


def counts(db):
    from sqlalchemy import func
    paid = dict(db.execute(select(Payment.status, func.count()).group_by(Payment.status)).all())
    total = db.scalar(select(func.count()).select_from(InviteCode)) or 0
    used = db.scalar(select(func.count()).select_from(InviteCode).where(InviteCode.used_by_user_id.isnot(None))) or 0
    return {"orders": paid, "invites_total": total, "invites_used": used}
