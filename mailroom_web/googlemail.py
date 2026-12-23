"""Sign in with Google for a Gmail mailbox: OAuth2 authorization code + PKCE, then XOAUTH2 (modelled on msauth.py).

Only for the owner and people he knows (`users.google_mail`): the scope https://mail.google.com/ is restricted, so
without Google's review it may be offered to a small group only, with a warning, and to at most 100 Google accounts
over the project's lifetime. `seats` counts them; at OFFER_LIMIT no new account is offered the button.
Login ("Continue with Google", googlelogin.py) is a separate request and never gets this scope.

Mailroom never sees a Google password. It keeps a refresh token (encrypted like a mailbox password, bound to the
user) and trades it for a short-lived access token each time it reads or sends. Tokens are never logged or shown,
and are never revoked from here (revoking one could end another working connection of the same Google account).
The HTTP calls go through `GoogleMail.http`, which tests replace; nothing here touches the network in tests.
"""

import base64
import hashlib
import hmac
import json
import time
import urllib.parse

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from .googlepeople import AUTH_URL, TOKEN_URL, _default_http
from .imap_client import ImapError
from .models import GoogleSeat
from .security import derive_key

MAIL_SCOPE = "https://mail.google.com/"
SCOPE = "openid email " + MAIL_SCOPE
IMAP_HOST, IMAP_PORT = "imap.gmail.com", 993
SMTP_HOST, SMTP_PORT = "smtp.gmail.com", 587
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
GMAIL_DOMAINS = ("gmail.com", "googlemail.com")

HINT_SCOPE = "openid email"  # "which mailbox do you mean": the address only, no access to mail
STATE_PREFIX = "gm."         # a mailbox state; a login state (token_urlsafe) never holds a "."
STATE_KIND = "gmail"         # OAuthState.kind
HINT_PREFIX = "gh."          # the which-mailbox step before the code flow
HINT_KIND = "ghint"

SEAT_CAP = 100               # Google's lifetime cap for an app it has not reviewed
EARLIER_USE = 3              # used before this counter existed
WARN_AT, OFFER_LIMIT = 60, 80


class GoogleMailError(ImapError):
    """The message is safe to show the customer and to store as last_error."""


class Tokens:
    def __init__(self, access_token, refresh_token="", email="", verified=False, scopes=()):
        self.access_token, self.refresh_token = access_token, refresh_token
        self.email, self.verified, self.scopes = email, verified, tuple(scopes)

    @property
    def has_mail(self):
        return MAIL_SCOPE in self.scopes


def same_key(address: str) -> str:
    """Two spellings of one mailbox compare equal: Gmail ignores dots and a +tag, and googlemail.com is gmail.com."""
    address = (address or "").strip().lower()
    local, _, domain = address.rpartition("@")
    if domain in GMAIL_DOMAINS:
        local, domain = local.split("+", 1)[0].replace(".", ""), "gmail.com"
    return f"{local}@{domain}"


def _claims(id_token, client_id, now):
    try:
        part = id_token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        if (data.get("iss") not in ISSUERS or data.get("aud") != client_id or data.get("exp", 0) < now):
            return {}
        return data
    except (IndexError, ValueError, TypeError, AttributeError):
        return {}


class GoogleMail:
    def __init__(self, settings, http=None):
        self.s = settings
        self.http = http or _default_http

    @property
    def redirect_uri(self):
        return self.s.base_url + "/login/google/callback"       # the one address registered at Google

    def authorize_url(self, state, challenge, hint):
        q = {"client_id": self.s.google_client_id, "response_type": "code", "redirect_uri": self.redirect_uri,
             "scope": SCOPE, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
             "access_type": "offline", "prompt": "select_account consent"}
        if hint:
            q["login_hint"] = hint
        return AUTH_URL + "?" + urllib.parse.urlencode(q)

    def hint_url(self, state, challenge, hint):
        q = {"client_id": self.s.google_client_id, "response_type": "code", "redirect_uri": self.redirect_uri,
             "scope": HINT_SCOPE, "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
             "access_type": "online", "prompt": "select_account"}
        if hint:
            q["login_hint"] = hint
        return AUTH_URL + "?" + urllib.parse.urlencode(q)

    def _token(self, form):
        form = dict(form, client_id=self.s.google_client_id, client_secret=self.s.google_client_secret)
        out = self.http("POST", TOKEN_URL, form)
        if not isinstance(out, dict) or not out.get("access_token"):
            code = str(out.get("error", "")) if isinstance(out, dict) else ""
            if code == "invalid_grant":
                raise GoogleMailError("Google says Mailroom's permission has ended or was taken away. "
                                      "Sign in with Google again.")
            if code == "unreachable":
                raise GoogleMailError("Could not reach Google right now. Mailroom will try again.")
            raise GoogleMailError("Google did not accept the request. Sign in with Google again.")
        return out

    def exchange_code(self, code, verifier, now=None):
        out = self._token({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                           "redirect_uri": self.redirect_uri})
        claims = _claims(out.get("id_token") or "", self.s.google_client_id, now or time.time())
        return Tokens(out["access_token"], out.get("refresh_token") or "",
                      str(claims.get("email") or "").strip().lower(),
                      claims.get("email_verified") in (True, "true"), str(out.get("scope") or "").split())

    def refresh(self, refresh_token):
        out = self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})
        return Tokens(out["access_token"], out.get("refresh_token") or "")


# --- who is offered the button --------------------------------------------------------------------------------
def allowed(settings, user) -> bool:
    """The user's own permission. NULL = never set: on for the owner's admin addresses, else off."""
    if user is None or user.is_demo:
        return False
    if user.google_mail is None:
        return user.email.lower() in settings.admin_emails
    return bool(user.google_mail)


def _seat_hash(settings, address):
    return hmac.new(derive_key(settings.secret_key, "googleseat"), same_key(address).encode(),
                    hashlib.sha256).hexdigest()


def seats_used(db) -> int:
    """About how many of Google's 100 are used: distinct addresses that ever granted mail access, plus earlier use."""
    return (db.scalar(select(func.count()).select_from(GoogleSeat)) or 0) + EARLIER_USE


def counted(db, settings, address) -> bool:
    return db.scalar(select(GoogleSeat.id).where(GoogleSeat.address_hash == _seat_hash(settings, address))) is not None


def may_offer(db, settings, user, address) -> bool:
    """Show the button for this address: permission, and either room under Google's cap or an address that
    already holds a place there."""
    return allowed(settings, user) and (seats_used(db) < OFFER_LIMIT or counted(db, settings, address))


def record_seat(db, settings, address) -> None:
    """Google granted mail access to this address. Kept as a keyed hash with no link to any account: Google's cap is
    for the app's lifetime, so the count must outlive the mailbox and the account. Commits."""
    if counted(db, settings, address):
        return
    db.add(GoogleSeat(address_hash=_seat_hash(settings, address)))
    try:
        db.commit()
    except IntegrityError:           # the same address twice at once: one row is right
        db.rollback()
