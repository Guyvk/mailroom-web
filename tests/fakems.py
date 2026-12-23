"""A fake Microsoft OAuth client with the same methods as msauth.MsClient."""
from mailroom_web import msauth
from mailroom_web.msauth import MsAuthError, Tokens


class FakeMs:
    def __init__(self, email="pat@corp.example", rotate=True):
        self.email, self.rotate = email, rotate
        self.n = 0
        self.refresh_error = None
        self.exchanged = []          # (code, verifier, redirect_uri)
        self.refreshed = []          # refresh tokens presented
        self.authorize_calls = []

    def authorize_url(self, state, challenge, redirect_uri, hint=""):
        self.hints = getattr(self, "hints", []) + [hint]
        self.authorize_calls.append((state, challenge, redirect_uri))
        return f"https://login.example.test/authorize?state={state}&cc={challenge}"

    def exchange_code(self, code, verifier, redirect_uri):
        self.exchanged.append((code, verifier, redirect_uri))
        if code == "bad":
            raise MsAuthError("Microsoft did not accept the sign-in. Sign in with Microsoft again.")
        self.n += 1
        return Tokens(f"access-{self.n}", f"refresh-{self.n}", self.email)

    def refresh(self, refresh_token):
        self.refreshed.append(refresh_token)
        if self.refresh_error:
            raise self.refresh_error
        self.n += 1
        return Tokens(f"access-{self.n}", f"refresh-{self.n}" if self.rotate else "", "")


def with_ms(**kw):
    from .conftest import Site
    ms = FakeMs(**kw)
    return Site(ms=ms, ms_client_id="client-123"), ms
