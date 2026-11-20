"""Sign in with Google (login and sign-up only): OAuth 2 authorization code + PKCE + state.

Scope is exactly `openid email profile`, so Google needs no review. It never touches a mailbox
(Gmail mailboxes still connect with an app password). The id_token comes straight from Google's
token endpoint over TLS, so its signature is not checked (OIDC Core 3.1.3.7); issuer, audience,
expiry and a verified email are. Google's tokens are used once inside the callback and are never
stored or logged. Built against a fake `http` in tests.

The pending sign-in (state, PKCE verifier, safe next, hash of an optional invite code) travels in
a short-lived HMAC-signed cookie: deleted on the callback, 10 minutes (the Google code itself is single use and PKCE-bound).
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.parse

from .googlepeople import AUTH_URL, TOKEN_URL, _default_http
from .security import derive_key

SCOPE = "openid email profile"
ISSUERS = ("accounts.google.com", "https://accounts.google.com")
COOKIE = "mr_glogin"
COOKIE_PATH = "/login/google"
MAX_AGE = 600
GOOGLE_DOMAINS = ("gmail.com", "googlemail.com")


class GoogleLoginError(Exception):
    """The message is safe to show the visitor."""


def pkce_pair():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def pack(secret_key, data, now=None):
    data = dict(data, exp=int((now if now is not None else time.time()) + MAX_AGE))
    body = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()
    sig = hmac.new(derive_key(secret_key, "googlelogin"), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def unpack(secret_key, value, now=None):
    """The pending sign-in, or None if missing, forged, malformed or older than 10 minutes."""
    try:
        body, sig = (value or "").split(".")
        good = hmac.new(derive_key(secret_key, "googlelogin"), body.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(base64.urlsafe_b64decode(body.encode()))
        if not isinstance(data, dict) or data.get("exp", 0) < (now if now is not None else time.time()):
            return None
        return data
    except (ValueError, TypeError):
        return None


class GoogleLogin:
    def __init__(self, settings, http=None):
        self.s = settings
        self.http = http or _default_http

    @property
    def redirect_uri(self):
        return self.s.base_url + "/login/google/callback"

    def authorize_url(self, state, challenge):
        return AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": self.s.google_client_id, "response_type": "code",
            "redirect_uri": self.redirect_uri, "scope": SCOPE, "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "online", "prompt": "select_account"})

    def email_for(self, code, verifier, now=None):
        """Trade the code for the signed-in person's verified address (nothing else is kept)."""
        out = self.http("POST", TOKEN_URL, {
            "client_id": self.s.google_client_id, "client_secret": self.s.google_client_secret,
            "code": code, "code_verifier": verifier, "grant_type": "authorization_code",
            "redirect_uri": self.redirect_uri})
        raw = out.get("id_token") if isinstance(out, dict) else None
        if not raw:
            raise GoogleLoginError("Google did not accept the sign-in. Please try again.")
        claims = _claims(raw)
        if (claims.get("iss") not in ISSUERS or claims.get("aud") != self.s.google_client_id
                or not isinstance(claims.get("exp"), (int, float))
                or claims["exp"] < (now if now is not None else time.time())):
            raise GoogleLoginError("Google's answer could not be trusted. Please try again.")
        if claims.get("email_verified") not in (True, "true") or not claims.get("email"):
            raise GoogleLoginError("Google has not verified that email address, so we cannot use it. "
                                   "Use the email link instead.")
        # Google speaks for the address only if it is a Google-run domain, or a Workspace account whose
        # hosted domain (`hd`) is the address's own domain. Any other address was verified once, long ago,
        # and may belong to someone else today: those people use the email link (proof of control now).
        email = str(claims["email"])
        domain = email.rsplit("@", 1)[-1].lower()
        if domain not in GOOGLE_DOMAINS and str(claims.get("hd") or "").lower() != domain:
            raise GoogleLoginError("Google cannot vouch for that address here. Use the email link instead.")
        return email


def _claims(token):
    try:
        part = token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError, TypeError):
        raise GoogleLoginError("Google's answer could not be read. Please try again.")
    if not isinstance(data, dict):
        raise GoogleLoginError("Google's answer could not be read. Please try again.")
    return data
