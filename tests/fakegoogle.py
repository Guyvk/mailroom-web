"""A fake Google mailbox OAuth client: the same methods as googlemail.GoogleMail."""
import urllib.parse

from mailroom_web import googlemail
from mailroom_web.googlemail import GoogleMailError, Tokens


class FakeGoogle:
    def __init__(self, email="pat@gmail.com"):
        self.email, self.verified = email, True
        self.scopes = ("openid", "https://www.googleapis.com/auth/userinfo.email", googlemail.MAIL_SCOPE)
        self.no_refresh_token = False
        self.exchange_error = self.refresh_error = None
        self.n = 0
        self.exchanged, self.refreshed, self.authorize_calls = [], [], []
        self.hint_calls = []

    def authorize_url(self, state, challenge, hint):
        self.authorize_calls.append((state, challenge, hint))
        return "https://accounts.google.example.test/o?" + urllib.parse.urlencode({"state": state})

    def hint_url(self, state, challenge, hint):
        self.hint_calls.append((state, challenge, hint))
        return "https://accounts.google.example.test/hint?" + urllib.parse.urlencode({"state": state})

    def exchange_code(self, code, verifier):
        self.exchanged.append((code, verifier))
        if self.exchange_error:
            raise self.exchange_error
        self.n += 1
        return Tokens(f"goog-access-{self.n}", "" if self.no_refresh_token else f"goog-refresh-{self.n}",
                      self.email, self.verified, self.scopes)

    def refresh(self, refresh_token):
        self.refreshed.append(refresh_token)
        if self.refresh_error:
            raise self.refresh_error
        self.n += 1
        return Tokens(f"goog-access-{self.n}")


def expired():
    return GoogleMailError("Google says Mailroom's permission has ended or was taken away. Sign in with Google again.")


def with_google(email="pat@gmail.com", **settings):
    from .conftest import Site
    google = FakeGoogle(email)
    settings.setdefault("google_client_id", "cid.apps.googleusercontent.com")
    settings.setdefault("google_client_secret", "csecret")
    return Site(gmail=google, **settings), google
