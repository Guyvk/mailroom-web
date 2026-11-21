"""Sign in with Google (login + sign-up only). A fake http stands in for Google."""
import base64
import json
import logging
import time
from urllib.parse import parse_qs, urlparse

from sqlalchemy import func, select

from mailroom_web import payments
from mailroom_web.models import InviteCode, User
from tests.conftest import Site

CID = "cid.apps.googleusercontent.com"


def idtoken(**over):
    claims = dict(iss="https://accounts.google.com", aud=CID, exp=int(time.time()) + 600,
                  email="Ann@Example.com", email_verified=True, hd="example.com")
    claims.update(over)
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{part({'alg': 'RS256'})}.{part(claims)}.sig"


class FakeGoogle:
    def __init__(self, **claims):
        self.claims, self.calls = claims, []

    def __call__(self, method, url, form=None, token=None):
        self.calls.append((method, url, form))
        return {"id_token": idtoken(**self.claims), "access_token": "ya29.SECRET-ACCESS"}


def mk(claims=None, **kw):
    g = FakeGoogle(**(claims or {}))
    kw.setdefault("google_login", True)
    return Site(google_http=g, google_client_id=CID, google_client_secret="shh", **kw), g


def start(site, c, query=""):
    r = c.get("/login/google/start" + query)
    assert r.status_code == 303
    q = parse_qs(urlparse(r.headers["location"]).query)
    return r, q["state"][0], q


def users(site):
    with site.factory() as db:
        return db.scalar(select(func.count()).select_from(User))


def test_start_redirect_uses_exact_scope_pkce_and_redirect_uri():
    site, _ = mk()
    r, state, q = start(site, site.client())
    assert r.headers["location"].startswith("https://accounts.google.com/")
    assert q["scope"] == ["openid email profile"] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://testserver/login/google/callback"]
    assert "HttpOnly" in r.headers["set-cookie"]


def test_new_user_signs_up_in_open_mode_and_gets_a_session():
    site, g = mk()
    c = site.client()
    _, state, _ = start(site, c)
    r = c.get(f"/login/google/callback?code=abc&state={state}")
    assert r.status_code == 303 and "mr_session" in r.headers["set-cookie"]
    with site.factory() as db:
        assert db.scalar(select(User.email)) == "ann@example.com"
    assert g.calls[0][2]["code_verifier"] and g.calls[0][2]["code"] == "abc"
    assert c.get("/").status_code in (200, 303)


def test_existing_user_logs_in_without_a_second_account():
    site, _ = mk()
    site.login("ann@example.com")
    c = site.client()
    _, state, _ = start(site, c)
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 303
    assert users(site) == 1


def test_invite_mode_refuses_without_code_and_accepts_with_one():
    site, _ = mk(signup_mode="invite")
    c = site.client()
    _, state, _ = start(site, c)
    r = c.get(f"/login/google/callback?code=x&state={state}")
    assert r.status_code == 200 and "invite-only during the beta" in r.text and users(site) == 0
    assert 'name="invite_code"' in r.text            # slice 68: a code field, not a dead end
    assert "mr_session" not in r.headers.get("set-cookie", "")
    with site.factory() as db:
        code = payments.new_invite_codes(db, 1)[0]
    c2 = site.client()
    _, state, _ = start(site, c2, f"?code={code}")
    r = c2.get(f"/login/google/callback?code=x&state={state}")
    assert r.status_code == 303 and users(site) == 1
    with site.factory() as db:
        assert db.scalar(select(InviteCode.used_at)) is not None
    c3 = site.client()
    _, state, _ = start(site, c3, f"?code={code}")           # a spent code does not work twice
    assert c3.get(f"/login/google/callback?code=x&state={state}").status_code == 303   # existing user now
    assert users(site) == 1


def test_admin_needs_no_invite():
    site, _ = mk(signup_mode="invite", admin_emails=("ann@example.com",))
    c = site.client()
    _, state, _ = start(site, c)
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 303


def test_unverified_email_and_wrong_audience_are_refused():
    for bad in ({"email_verified": False}, {"aud": "someone-else"}, {"iss": "https://evil.example"},
                {"exp": 1}):
        site, _ = mk(bad)
        c = site.client()
        _, state, _ = start(site, c)
        r = c.get(f"/login/google/callback?code=x&state={state}")
        assert r.status_code == 400 and "mr_session" not in r.headers.get("set-cookie", ""), bad
        assert users(site) == 0


def test_bad_missing_and_reused_state_are_refused():
    site, _ = mk()
    c = site.client()
    assert c.get("/login/google/callback?code=x&state=nope").status_code == 400
    _, state, _ = start(site, c)
    assert c.get("/login/google/callback?code=x&state=wrong").status_code == 400
    _, state, _ = start(site, c)
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 303
    c2 = site.client()
    assert c2.get(f"/login/google/callback?code=x&state={state}").status_code == 400
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 400   # cookie was spent
    assert c.get("/login/google/callback?code=x").status_code == 400


def test_next_is_respected_and_open_redirects_refused():
    site, _ = mk()
    site.login("ann@example.com")
    c = site.client()
    _, state, _ = start(site, c, "?next=/contacts")
    assert c.get(f"/login/google/callback?code=x&state={state}").headers["location"] == "/contacts"
    for evil in ("//evil.example", "https://evil.example", "/\\evil"):
        c = site.client()
        _, state, _ = start(site, c, f"?next={evil}")
        assert c.get(f"/login/google/callback?code=x&state={state}").headers["location"] != evil


def test_button_shown_on_login_and_join_and_hidden_when_not_configured():
    site, _ = mk()
    for page in ("/login", "/join"):
        assert "Continue with Google" in site.client().get(page).text
    assert "code=ABC" in site.client().get("/join?code=ABC").text
    off = Site()
    assert off.settings.google_configured is False
    for page in ("/login", "/join"):
        assert "Continue with Google" not in off.client().get(page).text
    assert off.client().get("/login/google/start").headers["location"] == "/login"


def test_tampered_cookie_and_nothing_token_like_in_logs(caplog):
    caplog.set_level(logging.DEBUG)
    site, _ = mk()
    c = site.client()
    _, state, _ = start(site, c)
    c.cookies.set("mr_glogin", "x" + c.cookies.get("mr_glogin"), path="/login/google")
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 400
    c = site.client()
    _, state, _ = start(site, c)
    c.get(f"/login/google/callback?code=SECRETCODE&state={state}")
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("mailroom"))
    for needle in ("ya29", "SECRET-ACCESS", "SECRETCODE", "ann@example.com", "id_token", state):
        assert needle not in text


def test_closing_service_refuses_new_accounts(monkeypatch):
    from mailroom_web import ending
    site, _ = mk()
    monkeypatch.setattr(ending, "load", lambda s: object())
    c = site.client()
    _, state, _ = start(site, c)
    assert c.get(f"/login/google/callback?code=x&state={state}").status_code == 400
    assert users(site) == 0


def test_google_is_trusted_only_for_google_domains_or_the_hosted_domain():
    for claims, ok in (({"email": "x@gmail.com", "hd": None}, True),
                       ({"email": "x@other.com", "hd": None}, False),
                       ({"email": "x@other.com", "hd": "evil.com"}, False),
                       ({"email": "x@other.com", "hd": "other.com"}, True)):
        site, _ = mk(claims, signup_mode="open")
        c = site.client()
        _, state, _ = start(site, c)
        r = c.get(f"/login/google/callback?code=x&state={state}")
        assert (r.status_code == 303) is ok, claims


def test_join_page_google_button_carries_the_typed_invite_code():
    site, _ = mk(signup_mode="invite")
    html = site.client().get("/join").text
    assert 'formaction="/login/google/start"' in html and 'formmethod="get"' in html



def test_google_login_is_off_until_the_flag_is_set():
    """GOOGLE_LOGIN is off by default: Contacts import may set the Google client before the login redirect URI exists."""
    site, g = mk(google_login=False)
    c = site.client()
    assert "/login/google/start" not in c.get("/login").text
    assert c.get("/login/google/start", follow_redirects=False).status_code != 303 or \
        "accounts.google.com" not in c.get("/login/google/start", follow_redirects=False).headers.get("location", "")
    assert g.calls == []
