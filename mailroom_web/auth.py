"""Magic-link sign-in, the optional account password, and server-side sessions.

Links are random, stored only as a hash, valid for 15 minutes and usable
once. Sessions are rows too, so logging out really ends them.
"""

import hmac
import re
import secrets
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from .config import Settings
from .mailer import Mailer
from .models import InviteCode, InviteTicket, LoginToken, Payment, Session, User, utcnow
from .security import derive_key, hash_password, hash_token, new_token, password_ok

EMAIL_RE = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")

SESSION_COOKIE = "mr_session"


_NEXT_RE = re.compile(r"^/[A-Za-z0-9/_\-.?=&%]*$")



def link_life(minutes: int) -> str:
    """'4 hours', '1 hour' or '15 minutes': how long a sign-in link works, in plain words."""
    if minutes % 60 == 0:
        h = minutes // 60
        return f"{h} hour" + ("" if h == 1 else "s")
    return f"{minutes} minutes"

def safe_next(value):
    """A same-site path to return to after sign-in, or "" (no open redirects)."""
    value = value or ""
    if len(value) > 300 or value.startswith("//") or not _NEXT_RE.fullmatch(value):
        return ""
    return value


def get_user(db, user_id):
    return db.get(User, user_id)


def clean_email(value):
    value = (value or "").strip().lower()
    if len(value) > 254 or not EMAIL_RE.match(value):
        return None
    return value


# --- the 6-digit code that travels with the link (simple start a8) ---------------------------------
CODE_MINUTES = 10          # a code works for 10 minutes (the link itself lives longer)
CODE_TRIES = 5             # tries per code
CODE_TRIES_PER_ADDRESS = 15   # wrong+right tries over all codes of one address in the request window
CODE_RE = re.compile(r"^[0-9]{6}$")


def new_code() -> str:
    """Six digits from the operating system's random source."""
    return f"{secrets.randbelow(10 ** 6):06d}"


def _code_mac(settings: Settings, token_hash: str, code: str) -> str:
    """Keyed hash of a code, bound to its own link row, so a leaked table gives no codes without the key."""
    return hmac.new(derive_key(settings.secret_key, "signin-code"), f"{token_hash}:{code}".encode(),
                    "sha256").hexdigest()


def clean_code(value) -> str:
    """What was typed, without spaces or dashes ("123 456" is fine). Anything else stays and simply fails."""
    return re.sub(r"[\s\-]", "", (value or "")[:40])


def request_link(db, settings: Settings, mailer: Mailer, email: str, now=None,
                 next_path: str = "", welcome: bool = False,
                 invite_code: str = "", browser: str = "") -> bool:
    """Create and send a sign-in link. Returns False if rate limited.

    The caller shows the same page either way, so the form cannot be used
    to learn who has an account.
    """
    now = now or utcnow()
    window_start = now - timedelta(minutes=settings.magic_link_window_minutes)
    recent = db.scalar(select(func.count()).select_from(LoginToken).where(
        LoginToken.email == email, LoginToken.created_at >= window_start)) or 0
    if recent >= settings.magic_link_per_window:
        return False
    token = new_token()
    code = (invite_code or "").strip()
    # A sign-in code only goes out for a request that came from a browser we can bind it to.
    pin = new_code() if browser else ""
    db.add(LoginToken(email=email, token_hash=hash_token(token), created_at=now,
                      expires_at=now + timedelta(minutes=settings.magic_link_minutes),
                      invite_hash=hash_token(code) if code and len(code) <= 100 else None,
                      code_hash=_code_mac(settings, hash_token(token), pin) if pin else None,
                      browser_hash=hash_token(browser) if pin else None, code_tries=0))
    db.commit()
    link = f"{settings.base_url}/auth/verify?token={token}"
    if safe_next(next_path):
        link += "&next=" + quote(safe_next(next_path), safe="")
    subject, lead = "Your Mailroom log-in link", "Open this link to log in to Mailroom:"
    if welcome:
        subject = "Welcome to Mailroom: your log-in link"
        lead = ("Thank you for buying Mailroom. Your account is unlocked. Open this link to "
                "log in and connect your first mailbox; your first Digest is ready "
                "a minute later:")
    code_text = ""
    if pin:
        code_text = (f"On another device? Type this code on the page where you asked:\n\n{pin}\n\n"
                     f"The code works for {CODE_MINUTES} minutes, only in the browser where you asked, "
                     "and once. Never tell it to anyone.\n\n")
    mailer.send(email, subject,
                f"{lead}\n\n{link}\n\n{code_text}"
                f"The link works once and expires in {link_life(settings.magic_link_minutes)}. "
                "If you did not ask for it, ignore this message.\n")
    return True


class SignupClosed(Exception):
    """A new address tried to sign in while the service is closing."""


TICKET_MAX_ATTEMPTS = 5


class InviteRequired(Exception):
    """A new address, whose link was just proven, has no valid invite code yet.
    `ticket` is the plain one-time ticket for the code form (never logged)."""

    def __init__(self, ticket: str = ""):
        super().__init__()
        self.ticket = ticket


def _spend_invite(db, user_id, email, code_hash, now) -> bool:
    """Spend one invite for this user and address with a guarded UPDATE, or return False.
    The typed code first; else an unused invite that was mailed to exactly this address.
    An invite mailed to an address works for that address only."""
    eh = hash_token(email.strip().lower())
    ok_for_address = (InviteCode.invited_email_hash.is_(None)) | (InviteCode.invited_email_hash == eh)
    if code_hash:
        res = db.execute(update(InviteCode).where(
            InviteCode.code_hash == code_hash, InviteCode.used_at.is_(None), ok_for_address)
            .values(used_by_user_id=user_id, used_at=now))
        if res.rowcount == 1:
            return True
    for cid in db.scalars(select(InviteCode.id).where(
            InviteCode.invited_email_hash == eh, InviteCode.used_at.is_(None)).order_by(InviteCode.id).limit(3)):
        res = db.execute(update(InviteCode).where(InviteCode.id == cid, InviteCode.used_at.is_(None))
                         .values(used_by_user_id=user_id, used_at=now))
        if res.rowcount == 1:
            return True
    return False


INVITE_LINK_DAYS = 14
_INVITE_PREFIX = "invite:"                 # a sign-in token never contains ":", so the two kinds cannot be swapped


def new_invite_link(db, settings: Settings, email: str, code: str, now=None) -> str:
    """The one-click link for an invite mail. Being able to open it proves the address, like a sign-in link.
    It lives longer (INVITE_LINK_DAYS) because it can only CREATE the invited address's account: it never
    signs in an account that already exists."""
    now = now or utcnow()
    token = new_token()
    db.add(LoginToken(email=email, token_hash=hash_token(_INVITE_PREFIX + token), created_at=now,
                      expires_at=now + timedelta(days=INVITE_LINK_DAYS), invite_hash=hash_token(code)))
    db.commit()
    return f"{settings.base_url}/auth/welcome?token={token}"


def invite_link_email(db, token: str):
    """The address an invite link was mailed to (used or not), or None for an unknown link."""
    if not token or len(token) > 200:
        return None
    return db.scalar(select(LoginToken.email).where(LoginToken.token_hash == hash_token(_INVITE_PREFIX + token)))


def invite_link_live(db, token: str, now=None) -> bool:
    """Unused, not expired, and the address has no account yet. Reads only: a GET never spends a link."""
    email = invite_link_email(db, token)
    if email is None or db.scalar(select(User.id).where(User.email == email)) is not None:
        return False
    return db.scalar(select(LoginToken.id).where(
        LoginToken.token_hash == hash_token(_INVITE_PREFIX + token), LoginToken.used_at.is_(None),
        LoginToken.expires_at > (now or utcnow()))) is not None


def consume_invite_link(db, token: str, now=None, **rules):
    """Spend an invite link and make the account. Same answers as consume_link."""
    if not invite_link_live(db, token, now):
        return None
    return _consume(db, _INVITE_PREFIX + token, now, **rules)


def link_email(db, token: str):
    """The address a sign-in link was mailed to (live or not), or None for a link we never made.
    Only someone holding the link can ask, and they got it in that mail."""
    if not token or ":" in token or len(token) > 200:
        return None
    return db.scalar(select(LoginToken.email).where(LoginToken.token_hash == hash_token(token)))


def link_live(db, token: str, now=None) -> bool:
    """A sign-in link that is unused and not expired. Reads only: a GET never spends a link.
    It says nothing about the address (a link exists for known and unknown addresses alike)."""
    if not token or ":" in token or len(token) > 200:
        return False
    return db.scalar(select(LoginToken.id).where(
        LoginToken.token_hash == hash_token(token), LoginToken.used_at.is_(None),
        LoginToken.expires_at > (now or utcnow()))) is not None


def consume_code(db, settings: Settings, browser: str, typed: str, now=None, allow_new: bool = True,
                 exempt=(), invite_required: bool = False, ttl_minutes: int = 15):
    """Spend a sign-in code typed in the browser that asked. Returns (User or None, why).

    `why` is "" on success, else "gone" (no live code for this browser: expired, used, or never made),
    "tries" (the 5 tries or the address's limit are used up) or "code" (a wrong code). The answers do not
    depend on whether the address has an account (a row exists for every address that asked).
    A try is counted and committed BEFORE the code is compared, so parallel requests cannot get more than 5
    guesses. Spending the code also spends its link. A link opened in ANOTHER browser (your phone, or a mail
    scanner) leaves the code alive here; a link opened in this browser ends it (`drop_codes`). A spent code has
    no hash left, so it can never work again.
    """
    now = now or utcnow()
    if not browser or len(browser) > 200:
        return None, "gone"
    bh = hash_token(browser)
    row = db.execute(select(LoginToken.id, LoginToken.email, LoginToken.token_hash, LoginToken.code_hash,
                            LoginToken.invite_hash).where(
        LoginToken.browser_hash == bh, LoginToken.code_hash.is_not(None),
        LoginToken.expires_at > now, LoginToken.created_at > now - timedelta(minutes=CODE_MINUTES))
        .order_by(LoginToken.id.desc()).limit(1)).first()
    if row is None:
        return None, "gone"
    rid, email, token_hash, code_hash, invite_hash = row
    window = now - timedelta(minutes=settings.magic_link_window_minutes)
    used = db.scalar(select(func.coalesce(func.sum(LoginToken.code_tries), 0)).where(
        LoginToken.email == email, LoginToken.created_at >= window)) or 0
    if used >= CODE_TRIES_PER_ADDRESS:
        return None, "tries"
    took = db.execute(update(LoginToken).where(
        LoginToken.id == rid, LoginToken.code_hash.is_not(None), LoginToken.code_tries < CODE_TRIES)
        .values(code_tries=LoginToken.code_tries + 1))
    db.commit()
    if took.rowcount != 1:
        return None, "tries"
    typed = clean_code(typed)
    good = hmac.compare_digest(_code_mac(settings, token_hash, typed if CODE_RE.match(typed) else "000000"),
                               code_hash) and bool(CODE_RE.match(typed))
    if not good:
        return None, "code"
    if not _spend_code(db, rid, now):
        db.rollback()
        return None, "gone"
    user = admit(db, email, invite_hash, now, allow_new, exempt, invite_required,
                 ttl_minutes=ttl_minutes, code_row=rid)
    return (user, "") if user is not None else (None, "gone")


def _spend_code(db, row_id: int, now) -> bool:
    """One guarded UPDATE decides who gets the code; its link is spent with it. The caller commits."""
    res = db.execute(update(LoginToken).where(
        LoginToken.id == row_id, LoginToken.code_hash.is_not(None), LoginToken.expires_at > now,
        LoginToken.created_at > now - timedelta(minutes=CODE_MINUTES)).values(code_hash=None))
    if res.rowcount != 1:
        return False
    db.execute(update(LoginToken).where(LoginToken.id == row_id, LoginToken.used_at.is_(None)).values(used_at=now))
    return True


def drop_codes(db, browser: str) -> None:
    """The link was opened in the browser that asked: its code is no longer needed there."""
    if browser and len(browser) <= 200:
        db.execute(update(LoginToken).where(LoginToken.browser_hash == hash_token(browser)).values(code_hash=None))
        db.commit()


def consume_link(db, token: str, now=None, allow_new: bool = True, exempt=(),
                 invite_required: bool = False, ttl_minutes: int = 15):
    """Spend a sign-in link. Returns the User, or None if unknown, used or expired."""
    if not token or ":" in token:          # an invite link is only spent by consume_invite_link
        return None
    return _consume(db, token, now, allow_new, exempt, invite_required, ttl_minutes)


def _consume(db, token: str, now=None, allow_new: bool = True, exempt=(),
             invite_required: bool = False, ttl_minutes: int = 15):
    now = now or utcnow()
    h = hash_token(token)
    # One atomic UPDATE decides who gets the token, so a double click or a
    # race cannot spend it twice.
    res = db.execute(update(LoginToken).where(
        LoginToken.token_hash == h, LoginToken.used_at.is_(None),
        LoginToken.expires_at > now).values(used_at=now))
    if res.rowcount != 1:
        db.rollback()
        return None
    email, invite_hash = db.execute(select(LoginToken.email, LoginToken.invite_hash).where(
        LoginToken.token_hash == h)).one()
    return admit(db, email, invite_hash, now, allow_new, exempt, invite_required,
                 ttl_minutes=ttl_minutes, link_hash=h)


def admit(db, email: str, invite_hash, now, allow_new: bool, exempt=(), invite_required: bool = False,
          ttl_minutes: int = 15, link_hash=None, code_row=None):
    """The one decision on who may have an account, shared by the magic link and Google sign-in.

    An existing address (as stored, already cleaned) logs in. A new one is made only if the service
    is not closing (admins excepted) and, in invite mode, a valid unused invite code is spent in the
    same transaction (admins and buyers need none); an invite that was mailed to exactly this address is used
    without typing. Returns the User, or None if two sign-ins for
    one new address raced. Raises SignupClosed, or InviteRequired carrying a one-time ticket for the code
    form (the address is proven by the caller; nothing else is saved; `link_hash` keeps the spent link spent,
    `code_row` the spent code).
    """
    user = db.scalar(select(User).where(User.email == email))
    if user is None and not allow_new and email.lower() not in exempt:
        db.rollback()                      # no new accounts while the service is closing (admins excepted)
        raise SignupClosed()
    if user is None:
        user = User(email=email)
        db.add(user)
        paid = db.scalar(select(Payment.id).where(Payment.status == "paid",
                                                  Payment.email == email.lower())) is not None
        if invite_required and email.lower() not in exempt and not paid:   # a buyer needs no code
            try:
                db.flush()
            except IntegrityError:         # two links for one new address raced: the other one won
                db.rollback()
                return None
            # One guarded UPDATE spends the code for this user, or the account is never made.
            if not _spend_invite(db, user.id, email, invite_hash or "", now):
                db.rollback()
                # The address is proven (the link was just spent): keep the link spent and hand out a
                # short-lived ticket so the person can type a code on the next page.
                if code_row is not None and not _spend_code(db, code_row, now):
                    db.rollback()
                    return None
                if link_hash is not None:
                    again = db.execute(update(LoginToken).where(
                        LoginToken.token_hash == link_hash, LoginToken.used_at.is_(None),
                        LoginToken.expires_at > now).values(used_at=now))
                    if again.rowcount != 1:
                        db.rollback()
                        return None
                ticket = new_ticket(db, email, now, ttl_minutes)
                raise InviteRequired(ticket)
        _make_key(db, user)
    db.commit()
    return user


def _grant_google_mail(db, user):
    """A new account for an address the private friends link mailed gets the Google mailbox button (googlemail.py)."""
    if db.scalar(select(InviteCode.id).where(InviteCode.invited_email_hash == hash_token(user.email.strip().lower()),
                                             InviteCode.google_mail.is_(True)).limit(1)) is not None:
        user.google_mail = True


def _make_key(db, user):
    """Slice 67: a new account's own data key, made in the same transaction as the account. Every way to make an
    account must call this: a page that has to make the key itself also reads it on a second connection."""
    _grant_google_mail(db, user)
    if db.info.get("mr_kek"):
        from . import crypto
        db.flush()
        crypto.ring_for(db, user.id)


def new_ticket(db, email: str, now, ttl_minutes: int = 15) -> str:
    """A random single-use ticket for one proven address; only its hash is stored. Commits."""
    ticket = new_token()
    db.add(InviteTicket(token_hash=hash_token(ticket), email=email, created_at=now,
                        expires_at=now + timedelta(minutes=ttl_minutes)))
    db.commit()
    return ticket


def ticket_live(db, ticket: str, now=None) -> bool:
    now = now or utcnow()
    return bool(ticket) and db.scalar(select(InviteTicket.id).where(
        InviteTicket.token_hash == hash_token(ticket), InviteTicket.used_at.is_(None),
        InviteTicket.expires_at > now)) is not None


def redeem_ticket(db, ticket: str, code: str, now=None, allow_new: bool = True, exempt=()):
    """Create the account for the address a ticket was issued to, with a typed invite code.

    Returns (user, "") on success, else (None, reason) with reason "gone" (unknown, spent or
    expired ticket), "tries" (too many wrong codes), "code" (wrong or used code; the ticket stays
    valid) or "closed". The ticket never names another address: the account is made for the
    ticket's own email. Each try is counted first by one guarded UPDATE, so parallel tries cannot
    beat the cap; the code and the ticket are spent in the same transaction as the account."""
    now = now or utcnow()
    if not ticket or len(ticket) > 200:
        return None, "gone"
    h = hash_token(ticket)
    row = db.execute(select(InviteTicket.email, InviteTicket.attempts).where(
        InviteTicket.token_hash == h, InviteTicket.used_at.is_(None),
        InviteTicket.expires_at > now)).first()
    if row is None:
        return None, "gone"
    if row.attempts >= TICKET_MAX_ATTEMPTS:
        return None, "tries"
    counted = db.execute(update(InviteTicket).where(
        InviteTicket.token_hash == h, InviteTicket.used_at.is_(None), InviteTicket.expires_at > now,
        InviteTicket.attempts < TICKET_MAX_ATTEMPTS).values(attempts=InviteTicket.attempts + 1))
    db.commit()
    if counted.rowcount != 1:
        return None, "tries"
    email = row.email
    if not allow_new and email.lower() not in exempt:
        return None, "closed"
    code = (code or "").strip()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        return None, "gone"                # a ticket never signs in an existing account
    user = User(email=email)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:                 # the address got an account meanwhile: it logs in the normal way
        db.rollback()
        return None, "gone"
    if not _spend_invite(db, user.id, email, hash_token(code) if code and len(code) <= 100 else "", now):
        db.rollback()
        return None, "code"
    spent = db.execute(update(InviteTicket).where(
        InviteTicket.token_hash == h, InviteTicket.used_at.is_(None)).values(used_at=now))
    if spent.rowcount != 1:
        db.rollback()
        return None, "gone"
    _make_key(db, user)
    db.commit()
    return user, ""


def purge_tickets(db, now) -> int:
    """Worker job: delete invite tickets a day after they expired. By age only; reads no row."""
    from sqlalchemy import delete
    n = db.execute(delete(InviteTicket).where(InviteTicket.expires_at < now - timedelta(days=1))).rowcount
    db.commit()
    return n or 0


def set_checkin_optout(db, user_id):
    from sqlalchemy import update
    db.execute(update(User).where(User.id == user_id).values(checkin_optout=True))
    db.commit()


def start_session(db, settings: Settings, user: User, now=None) -> str:
    now = now or utcnow()
    token = new_token()
    db.add(Session(user_id=user.id, token_hash=hash_token(token), created_at=now,
                   expires_at=now + timedelta(days=settings.session_days)))
    db.commit()
    return token


def user_for_session(db, token, now=None):
    if not token:
        return None
    now = now or utcnow()
    return db.scalar(select(User).join(Session, Session.user_id == User.id).where(
        Session.token_hash == hash_token(token), Session.expires_at > now))


def end_session(db, token):
    if token:
        from sqlalchemy import delete
        db.execute(delete(Session).where(Session.token_hash == hash_token(token)))
        db.commit()


# --- the optional account password ------------------------------------------
PASSWORD_MIN, PASSWORD_MAX = 10, 200
FRESH_SIGN_IN = timedelta(minutes=30)      # this soon after signing in, a forgotten password can be replaced


class PasswordRefused(Exception):
    """The password was not saved; `code` picks the fixed wording in PASSWORD_ERRORS."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


PASSWORD_ERRORS = {
    "short": f"Use at least {PASSWORD_MIN} characters.",
    "long": f"Use at most {PASSWORD_MAX} characters.",
    "email": "Do not use your email address as your password.",
    "match": "The two passwords are not the same.",
    "current": "That is not your current password. Forgot it? Log out, log in with an email link, "
               "and set a new one here within 30 minutes.",
    "tries": "Too many tries. Please wait a few minutes.",
}

# What the Settings card says after a save (fixed text; the query value only picks one).
PASSWORD_DONE = {
    "set": "Password set. You can use it the next time you log in.",
    "removed": "Password removed. You log in with an email link.",
}


def login_with_password(db, email: str, password: str):
    """The User, or None. An unknown address, no password set and a wrong password look and cost the same."""
    user = db.scalar(select(User).where(User.email == email, User.is_demo.is_(False)))
    ok = password_ok(password[:PASSWORD_MAX + 1], user.password_hash if user else None)
    return user if ok else None


def session_is_fresh(db, token, now=None) -> bool:
    now = now or utcnow()
    return bool(token) and db.scalar(select(Session.id).where(
        Session.token_hash == hash_token(token), Session.created_at > now - FRESH_SIGN_IN)) is not None


def _may_change(db, user, current, session_token, now):
    if user.password_hash and not session_is_fresh(db, session_token, now) \
            and not password_ok((current or "")[:PASSWORD_MAX + 1], user.password_hash):
        raise PasswordRefused("current")


def _store_password(db, user, value, session_token):
    """Save (or clear) the hash and end every other session, in one transaction."""
    from sqlalchemy import delete
    db.execute(update(User).where(User.id == user.id).values(password_hash=value))
    db.execute(delete(Session).where(Session.user_id == user.id,
                                     Session.token_hash != hash_token(session_token or "")))
    db.commit()


def set_password(db, user, new: str, again: str, current: str, session_token: str, now=None):
    """Set or change the password of the signed-in user. Raises PasswordRefused."""
    _may_change(db, user, current, session_token, now)
    if new != again:
        raise PasswordRefused("match")
    if len(new) < PASSWORD_MIN:
        raise PasswordRefused("short")
    if len(new) > PASSWORD_MAX:
        raise PasswordRefused("long")
    if new.strip().lower() == user.email.lower():
        raise PasswordRefused("email")
    _store_password(db, user, hash_password(new), session_token)


def remove_password(db, user, current: str, session_token: str, now=None):
    _may_change(db, user, current, session_token, now)
    _store_password(db, user, None, session_token)


def password_notice(settings: Settings, mailer: Mailer, email: str, removed: bool):
    what = "removed from" if removed else "set on"
    mailer.send(email, f"Your Mailroom password was {'removed' if removed else 'set'}",
                f"A password was just {what} your Mailroom account, and your other devices were logged out.\n\n"
                "If this was you, there is nothing to do.\n\n"
                f"If it was not you: log in with an email link at {settings.base_url}/login and set a new "
                "password under Settings > Account. That logs everyone else out.\n")
