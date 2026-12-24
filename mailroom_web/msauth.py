"""Sign in with Microsoft: OAuth2 authorization code + PKCE, then XOAUTH2.

Mailroom never sees a Microsoft password. It keeps a refresh token (encrypted
like a mailbox password, bound to the user) and trades it for a short-lived
access token each time it needs to read or send. Tokens are never logged or
shown. The HTTP calls go through `MsClient.http`, which tests replace with a
fake; nothing here touches the network in tests.
"""

import base64
import hashlib
import json
import re
import secrets
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from .imap_client import ImapError

AUTHORITY = "https://login.microsoftonline.com"
SCOPES = ("openid email offline_access "
          "https://outlook.office.com/IMAP.AccessAsUser.All "
          "https://outlook.office.com/SMTP.Send")
IMAP_HOST, IMAP_PORT = "outlook.office365.com", 993
SMTP_HOST, SMTP_PORT = "smtp.office365.com", 587
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MsAuthError(ImapError):
    """The message is safe to show the customer and to store as last_error."""


@dataclass
class Tokens:
    access_token: str
    refresh_token: str = ""
    email: str = ""


def pkce_pair():
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def xoauth2_string(user: str, access_token: str) -> str:
    return f"user={user}\x01auth=Bearer {access_token}\x01\x01"


def _default_http(url, form):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(form).encode(),
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"error": "http_error"}
    except (OSError, ValueError):
        return {"error": "unreachable"}


def _email_from_id_token(id_token: str) -> str:
    try:
        payload = id_token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError):
        return ""
    for key in ("preferred_username", "email"):   # the UPN is the mailbox login
        value = str(claims.get(key) or "").strip().lower()
        if _EMAIL_RE.match(value):
            return value
    return ""


class MsClient:
    def __init__(self, settings, http=None):
        self.s = settings
        self.http = http or _default_http

    @property
    def _base(self):
        return f"{AUTHORITY}/{self.s.ms_tenant}/oauth2/v2.0"

    def authorize_url(self, state, challenge, redirect_uri, hint=""):
        q = {"client_id": self.s.ms_client_id, "response_type": "code",
             "redirect_uri": redirect_uri, "response_mode": "query", "scope": SCOPES,
             "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
             "prompt": "select_account"}
        if hint:
            q["login_hint"] = hint          # Microsoft opens with this address filled in
        return f"{self._base}/authorize?{urllib.parse.urlencode(q)}"

    def _token(self, form):
        form = dict(form, client_id=self.s.ms_client_id, scope=SCOPES)
        if self.s.ms_client_secret:
            form["client_secret"] = self.s.ms_client_secret
        out = self.http(f"{self._base}/token", form)
        if not isinstance(out, dict) or not out.get("access_token"):
            code = str(out.get("error", "")) if isinstance(out, dict) else ""
            if code in ("invalid_grant", "interaction_required", "consent_required"):
                raise MsAuthError("Microsoft says the sign-in has expired or was taken "
                                  "away. Sign in with Microsoft again.")
            if code == "unreachable":
                raise MsAuthError("Could not reach Microsoft right now. Mailroom will try again.")
            raise MsAuthError("Microsoft did not accept the sign-in. Sign in with "
                              "Microsoft again.")
        return Tokens(out["access_token"], out.get("refresh_token", ""),
                      _email_from_id_token(out.get("id_token", "")))

    def exchange_code(self, code, verifier, redirect_uri):
        return self._token({"grant_type": "authorization_code", "code": code,
                            "code_verifier": verifier, "redirect_uri": redirect_uri})

    def refresh(self, refresh_token):
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})


def saver(session_factory, mailbox_id, user_id):
    """A `save(encrypted_refresh_token)` function for mailbox_secret."""
    def save(new_enc):
        from .models import Mailbox
        with session_factory() as db:
            mb = db.get(Mailbox, mailbox_id)
            if mb is not None and mb.user_id == user_id:
                mb.password_enc = new_enc
                db.commit()
    return save


def mailbox_secret(user_id, auth_type, enc, secretbox, ms, save, gm=None):
    """What to log in with: {"password": ...} or {"access_token": ...}. For a
    Microsoft or Google mailbox the refresh token is traded for an access token, and a
    rotated refresh token is saved (encrypted) straight away via `save`."""
    secret = secretbox.decrypt(enc, user_id)
    if auth_type == "google":
        if gm is None:
            raise MsAuthError("Sign in with Google is switched off on this server.")
        client = gm
    elif auth_type == "microsoft":
        if ms is None:
            raise MsAuthError("Sign in with Microsoft is not set up on this server.")
        client = ms
    else:
        return {"password": secret}
    tokens = client.refresh(secret)
    if tokens.refresh_token and tokens.refresh_token != secret:
        save(secretbox.encrypt(tokens.refresh_token, user_id))
    return {"access_token": tokens.access_token}
