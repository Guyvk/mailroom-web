"""Payment: a verified webhook from Stripe (Managed Payments, Stripe is the merchant of record)
unlocks accounts.

The body is JSON; the `Stripe-Signature` header carries `t=<unix time>,v1=<hex>[,v1=<hex>...]`, each v1
being HMAC-SHA256 of `"{t}.{raw body}"` keyed by STRIPE_WEBHOOK_SECRET. The signature is the only
authentication (no cookie, no CSRF token: a server calls it), so it is checked on the raw bytes, in
constant time, with a five-minute tolerance, before anything is parsed. Orders are stored by the
Checkout Session id: a repeated delivery changes nothing, and a refund is final (an old "paid" event
replayed afterwards cannot unlock again). The app never calls Stripe; this webhook is all it sees.

A checkout session made with the donation Payment Link (DONATE_LINK_ID, the chip-in link for friends) is stored
as its own status "donation": kept for accounting like any order, but it never unlocks anything, never mails a
sign-in link and is never an under-priced order.

Nothing here is logged except order counts and statuses; never an email address.
"""

import hashlib
import hmac
import secrets
import time

from sqlalchemy import select, update

from .models import InviteCode, LoginToken, Payment, User, utcnow
from .security import hash_token

MAX_BODY = 100_000
WEBHOOK_PATH = "/webhooks/stripe"
TOLERANCE_SECONDS = 300
PAID_EVENTS = ("checkout.session.completed", "checkout.session.async_payment_succeeded")
REFUND_EVENTS = ("charge.refunded", "refund.created")


def verify_signature(secret: str, raw: bytes, header, now=None) -> bool:
    if not secret or not header or not header.isascii():
        return False
    stamp, sigs = "", []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            stamp = value.strip()
        elif key == "v1":
            sigs.append(value.strip().lower())
    if not stamp.isdecimal() or len(stamp) > 12 or not sigs:
        return False
    if abs((time.time() if now is None else now) - int(stamp)) > TOLERANCE_SECONDS:
        return False
    expected = hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    ok = False
    for sig in sigs:                                     # compare all of them: no early exit
        ok |= hmac.compare_digest(expected, sig)
    return ok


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
    """Record one webhook. Returns "paid", "donation", "refunded", "test", "low" or "ignored"."""
    return apply_event_ex(db, settings, payload)[0]


def _clean(value, n):
    return str(value or "").strip()[:n].replace("\x00", "")


def _refund(db, intent: str) -> str:
    """Lock the order(s) paid with this payment intent for good. An order we have not seen yet
    gets a refunded marker, so a late 'paid' event cannot unlock it."""
    now = utcnow()
    res = db.execute(update(Payment).where(Payment.payment_ref == intent).values(
        status="refunded", updated_at=now))
    if res.rowcount == 0:
        db.add(Payment(order_id=("refund:" + intent)[:100], email="", status="refunded", amount_cents=0,
                       currency="", payment_ref=intent, created_at=now, updated_at=now))
    try:
        db.commit()
    except Exception:                                    # a simultaneous delivery of the same refund
        db.rollback()
        db.execute(update(Payment).where(Payment.payment_ref == intent).values(
            status="refunded", updated_at=now))
        db.commit()
    return "refunded"


def apply_event_ex(db, settings, payload):
    """Like apply_event, but returns (outcome, email) where email is set only when
    this delivery is the one that turned the order into "paid" (so a replayed
    delivery never triggers a second welcome mail)."""
    from sqlalchemy.exc import IntegrityError
    if not isinstance(payload, dict):
        return "ignored", ""
    data = payload.get("data")
    obj = data.get("object") if isinstance(data, dict) else None
    event = _clean(payload.get("type"), 80)
    if not isinstance(obj, dict) or event not in PAID_EVENTS + REFUND_EVENTS:
        return "ignored", ""
    intent = _clean(obj.get("payment_intent"), 80)
    if event in REFUND_EVENTS:
        if not intent:
            return "ignored", ""
        if event == "charge.refunded":
            if obj.get("refunded") is not True:          # a partial refund (e.g. VAT back) does not lock anyone
                return "ignored", ""
            return _refund(db, intent), ""
        if obj.get("status") != "succeeded":          # a pending refund can still fail
            return "ignored", ""
        row = db.scalar(select(Payment).where(Payment.payment_ref == intent))
        if row is None or _int(obj.get("amount")) < row.amount_cents or row.amount_cents <= 0:
            return "ignored", ""                         # unknown order, or only part of the price
        return _refund(db, intent), ""
    order_id = _clean(obj.get("id"), 100)
    if not order_id or obj.get("payment_status") != "paid":
        return "ignored", ""                             # e.g. a card still pending: its later event pays
    details = obj.get("customer_details") if isinstance(obj.get("customer_details"), dict) else {}
    email = (_clean(details.get("email") or obj.get("customer_email"), 320)).lower()
    # Price excluding tax (after discounts): the total minus the tax when both are given.
    total = obj.get("amount_total")
    totals = obj.get("total_details") if isinstance(obj.get("total_details"), dict) else {}
    if total is not None and totals.get("amount_tax") is not None:
        amount = max(0, _int(total) - _int(totals.get("amount_tax")))
    else:
        amount = _int(obj.get("amount_subtotal") if obj.get("amount_subtotal") is not None else total)
    currency = _clean(obj.get("currency"), 8).upper()
    ref = _clean(obj.get("client_reference_id"), 20)
    user_ref = int(ref) if ref.isascii() and ref.isdecimal() and int(ref) < 10 ** 9 else None
    link = _clean(obj.get("payment_link"), 80)
    donation = bool(settings.donate_link_id) and link == settings.donate_link_id
    if obj.get("livemode") is not True and not settings.payment_accept_test:
        status = "test"
    elif donation:
        status = "donation"            # a chosen-price gift: kept for accounting, never unlocks, never mails, never "low"
    elif currency != settings.payment_currency or amount < settings.price_cents:
        status = "low"
    else:
        status = "paid"
    if status in ("paid", "donation") and intent and db.scalar(select(Payment.id).where(
            Payment.payment_ref == intent, Payment.status == "refunded")) is not None:
        status = "refunded"                              # the refund arrived first
    now = utcnow()
    for _attempt in (1, 2):
        row = db.scalar(select(Payment).where(Payment.order_id == order_id))
        if row is not None:
            became_paid = row.status != "refunded" and row.status != "paid" and status == "paid"
            if row.status != "refunded":                      # a refund is final
                row.status, row.updated_at = status, now
            if intent and not row.payment_ref:
                row.payment_ref = intent
            db.commit()                                       # never writes the email back (it may have been deleted)
            return (row.status if row.status == "refunded" else status), (_welcome_to(db, user_ref, email) if became_paid else "")
        db.add(Payment(order_id=order_id, email=email, status=status, amount_cents=amount,
                       currency=currency, user_ref=user_ref, payment_ref=intent or None,
                       created_at=now, updated_at=now))
        try:
            db.commit()
            if status in ("paid", "donation") and intent and db.scalar(select(Payment.id).where(
                    Payment.order_id == "refund:" + intent[:90])) is not None:
                _refund(db, intent)                           # the refund raced in between: it wins
                return "refunded", ""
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


def new_invite_codes(db, n: int, email: str = "", google_mail: bool = False):
    """Make n single-use codes; returns the plain codes (shown once, never stored)."""
    n = max(1, min(int(n), 50))
    codes = []
    for _ in range(n):
        code = secrets.token_urlsafe(9)
        db.add(InviteCode(code_hash=hash_token(code), google_mail=bool(google_mail and email),
                          invited_email_hash=hash_token(email.strip().lower()) if email else None))
        codes.append(code)
    db.commit()
    return codes


def discard_invite_code(db, code: str):
    """Remove a code, and the one-click link made for it, that was never given to anyone (the mail failed)."""
    from sqlalchemy import delete
    db.execute(delete(LoginToken).where(LoginToken.invite_hash == hash_token(code), LoginToken.used_at.is_(None)))
    db.execute(delete(InviteCode).where(InviteCode.code_hash == hash_token(code),
                                        InviteCode.used_by_user_id.is_(None)))
    db.commit()


def redeem(db, user, code: str) -> bool:
    """Spend a code for this user. One guarded UPDATE: two people cannot both win it."""
    code = (code or "").strip()
    if not code or len(code) > 100:
        return False
    eh = hash_token(user.email.strip().lower())       # an invite mailed to an address is for that address only
    res = db.execute(update(InviteCode).where(
        InviteCode.code_hash == hash_token(code), InviteCode.used_at.is_(None),
        (InviteCode.invited_email_hash.is_(None)) | (InviteCode.invited_email_hash == eh))
        .values(used_by_user_id=user.id, used_at=utcnow()))
    db.commit()
    return res.rowcount == 1


def counts(db):
    from sqlalchemy import func
    paid = dict(db.execute(select(Payment.status, func.count()).group_by(Payment.status)).all())
    total = db.scalar(select(func.count()).select_from(InviteCode)) or 0
    used = db.scalar(select(func.count()).select_from(InviteCode).where(InviteCode.used_at.isnot(None))) or 0
    return {"orders": paid, "invites_total": total, "invites_used": used}


KEEP_YEARS = 10          # Portuguese tax law: accounting records are kept for 10 years


def purge_old(db, now) -> int:
    """Worker job (a system-level purge like the others: deletes by age, reads no row, returns a count).
    An order whose account was deleted (email blanked) is kept until the end of the 10th year after the
    year of the sale, then deleted. Orders of accounts that still exist stay with them."""
    from datetime import datetime, timezone
    from sqlalchemy import delete, select
    cutoff = datetime(now.year - KEEP_YEARS, 1, 1, tzinfo=timezone.utc)
    from .models import User
    gone = (Payment.user_ref.is_(None)) | (Payment.user_ref.not_in(select(User.id)))
    res = db.execute(delete(Payment).where(Payment.email == "", gone, Payment.created_at < cutoff))
    return res.rowcount or 0
