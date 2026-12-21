import base64
import json
import logging
from datetime import timedelta

import pytest
from sqlalchemy import select

from mailroom_web import msauth, sync, worker
from mailroom_web.config import Settings
from mailroom_web.models import Mailbox, OAuthState, utcnow
from mailroom_web.msauth import MsAuthError, MsClient

from .conftest import NOW, SECRET, Site
from .fakeimap import FakeServer, make_raw
from .fakems import FakeMs, with_ms
from .fakesend import FakeTransport
from .test_replies import seed, send


def connect(site, ms, c, email=None, mailbox_id=""):
    r = site.post(c, "/mailboxes/microsoft/start", {"mailbox_id": mailbox_id})
    assert r.status_code == 303 and r.headers["location"].startswith("https://login.example.test/")
    state = ms.authorize_calls[-1][0]
    return state


def callback(c, state, code="code-1", **extra):
    q = {"code": code, "state": state, **extra}
    return c.get("/mailboxes/microsoft/callback", params=q)


def mailboxes(site):
    with site.factory() as db:
        return list(db.scalars(select(Mailbox)))


def test_pkce_pair_is_s256_of_the_verifier():
    import hashlib
    v, ch = msauth.pkce_pair()
    assert ch == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
    assert len(v) >= 43 and "=" not in ch


def test_authorize_url_has_pkce_scopes_and_redirect():
    s = Settings(secret_key=SECRET, ms_client_id="cid", ms_tenant="common",
                 base_url="https://app.example.org")
    url = MsClient(s).authorize_url("st", "chal", "https://app.example.org/cb")
    assert url.startswith("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?")
    for part in ("client_id=cid", "response_type=code", "code_challenge=chal",
                 "code_challenge_method=S256", "state=st", "offline_access",
                 "IMAP.AccessAsUser.All", "SMTP.Send"):
        assert part in url


def test_real_client_exchange_refresh_and_error_mapping():
    calls = []
    def id_token(email):
        body = base64.urlsafe_b64encode(json.dumps({"preferred_username": email}).encode()).decode()
        return f"h.{body.rstrip('=')}.s"
    def http(url, form):
        calls.append((url, form))
        if form["grant_type"] == "authorization_code":
            return {"access_token": "A", "refresh_token": "R", "id_token": id_token("Pat@Corp.Example")}
        if form["refresh_token"] == "dead":
            return {"error": "invalid_grant", "error_description": "secret text pat@corp.example"}
        return {"access_token": "A2", "refresh_token": "R2"}
    s = Settings(secret_key=SECRET, ms_client_id="cid", ms_client_secret="shh", ms_tenant="contoso")
    cl = MsClient(s, http=http)
    t = cl.exchange_code("c", "ver", "https://x/cb")
    assert (t.access_token, t.refresh_token, t.email) == ("A", "R", "pat@corp.example")
    url, form = calls[0]
    assert "/contoso/oauth2/v2.0/token" in url and form["code_verifier"] == "ver"
    assert form["client_secret"] == "shh" and form["redirect_uri"] == "https://x/cb"
    assert cl.refresh("R").access_token == "A2"
    with pytest.raises(MsAuthError) as e:
        cl.refresh("dead")
    assert "again" in str(e.value) and "pat@" not in str(e.value) and "secret" not in str(e.value)
    with pytest.raises(MsAuthError):
        MsClient(s, http=lambda u, f: {"error": "unreachable"}).refresh("R")


def test_xoauth2_string_format():
    assert msauth.xoauth2_string("a@b.c", "TOK") == "user=a@b.c\x01auth=Bearer TOK\x01\x01"


def test_connect_page_offers_the_button_only_when_configured(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/microsoft").text
    assert "does not work in Mailroom yet" in page and 'action="/mailboxes/microsoft/start"' not in page
    s2, ms = with_ms()
    c2 = s2.login("a@example.com")
    page = c2.get("/mailboxes/new/microsoft").text
    assert 'action="/mailboxes/microsoft/start"' in page and 'name="password"' not in page
    assert "Mailroom never sees your password" in page


def test_start_without_configuration_says_so_and_needs_csrf(site):
    c = site.login("a@example.com")
    r = site.post(c, "/mailboxes/microsoft/start")
    assert r.status_code == 400 and "not set up" in r.text
    s2, ms = with_ms()
    c2 = s2.login("a@example.com")
    assert c2.post("/mailboxes/microsoft/start", data={}).status_code == 403


def test_full_sign_in_creates_an_encrypted_microsoft_mailbox():
    site, ms = with_ms()
    c = site.login("a@example.com")
    state = connect(site, ms, c)
    st, challenge, redirect = ms.authorize_calls[0]
    assert redirect == "http://testserver/mailboxes/microsoft/callback" and challenge
    r = callback(c, state)
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1"
    (mb,) = mailboxes(site)
    assert (mb.auth_type, mb.username, mb.imap_host, mb.smtp_host) == (
        "microsoft", "pat@corp.example", "outlook.office365.com", "smtp.office365.com")
    assert mb.sync_requested and mb.password_len == 0
    assert "refresh-1" not in mb.password_enc
    assert site.box.decrypt(mb.password_enc, mb.user_id) == "refresh-1"
    code, verifier, _ = ms.exchanged[0]
    assert code == "code-1" and verifier and verifier not in mb.password_enc
    with site.factory() as db:
        assert db.scalars(select(OAuthState)).all() == []           # spent
    for url in ("/", "/settings?page=mailboxes", f"/mailboxes/{mb.id}/edit"):
        page = c.get(url).text
        assert "refresh-1" not in page and "access-" not in page
    assert "Signed in with Microsoft" in c.get("/settings?page=mailboxes").text
    edit = c.get(f"/mailboxes/{mb.id}/edit").text
    assert 'name="password"' not in edit and "holds no password" in edit


def test_state_is_single_use_user_bound_and_expires():
    site, ms = with_ms()
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    state = connect(site, ms, a)
    assert "expired or was already used" in callback(b, state).text      # another user's state
    assert mailboxes(site) == []
    assert callback(a, "forged").status_code == 400
    assert callback(a, state).status_code == 303
    assert callback(a, state).status_code == 400                           # replay
    s2 = connect(site, ms, a)
    with site.factory() as db:
        db.scalars(select(OAuthState)).one().expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert callback(a, s2).status_code == 400


def test_cancelled_or_failed_sign_in_connects_nothing():
    site, ms = with_ms()
    c = site.login("a@example.com")
    r = callback(c, connect(site, ms, c), error="access_denied", code="")
    assert r.status_code == 400 and "cancelled" in r.text and mailboxes(site) == []
    r = callback(c, connect(site, ms, c), code="bad")
    assert r.status_code == 400 and "did not accept" in r.text and mailboxes(site) == []


def test_sign_in_again_needs_the_same_account_and_keeps_the_mailbox():
    site, ms = with_ms()
    c = site.login("a@example.com")
    callback(c, connect(site, ms, c))
    (mb,) = mailboxes(site)
    r = callback(c, connect(site, ms, c, mailbox_id=str(mb.id)))
    assert r.headers["location"] == "/mailboxes?saved=1"
    (mb2,) = mailboxes(site)
    assert mb2.id == mb.id and site.box.decrypt(mb2.password_enc, mb2.user_id) == "refresh-2"
    ms.email = "someone.else@corp.example"
    r = callback(c, connect(site, ms, c, mailbox_id=str(mb.id)))
    assert r.status_code == 400 and "different Microsoft account" in r.text
    assert site.box.decrypt(mailboxes(site)[0].password_enc, mb.user_id) == "refresh-2"


def test_another_users_mailbox_cannot_be_reauthorised():
    site, ms = with_ms()
    a = site.login("a@example.com")
    callback(a, connect(site, ms, a))
    b = site.login("b@example.com")
    r = site.post(b, "/mailboxes/microsoft/start", {"mailbox_id": str(mailboxes(site)[0].id)})
    assert r.status_code == 404


def test_microsoft_mailbox_edit_only_changes_the_name_and_cannot_be_tested():
    site, ms = with_ms()
    c = site.login("a@example.com")
    callback(c, connect(site, ms, c))
    (mb,) = mailboxes(site)
    r = site.post(c, f"/mailboxes/{mb.id}", dict(label="Work", imap_host="evil.example.org",
                  imap_port="993", username="x@y.z", password="pw", smtp_host="evil.example.org",
                  smtp_port="587"))
    assert r.status_code == 303
    (mb,) = mailboxes(site)
    assert (mb.label, mb.imap_host, mb.username, mb.auth_type) == (
        "Work", "outlook.office365.com", "pat@corp.example", "microsoft")
    assert site.box.decrypt(mb.password_enc, mb.user_id) == "refresh-1"
    out = site.post(c, "/mailboxes/test", dict(imap_host="x", username="x", mailbox_id=str(mb.id))).json()
    assert "Nothing to test" in out["message"]


def test_six_mailbox_limit_applies():
    site, ms = with_ms()
    c = site.login("a@example.com")
    for i in range(6):
        ms.email = f"u{i}@corp.example"
        assert callback(c, connect(site, ms, c)).status_code == 303
    ms.email = "u9@corp.example"
    r = callback(c, connect(site, ms, c))
    assert r.status_code == 400 and "up to 6" in r.text and len(mailboxes(site)) == 6


def _ms_mailbox(site, ms):
    c = site.login("a@example.com")
    callback(c, connect(site, ms, c))
    return c, mailboxes(site)[0]


def basic_server():
    s = FakeServer()
    s.add("INBOX", 1, make_raw("pat@x.org", "pat@corp.example", "Hello", "x", NOW, "a@x"), NOW)
    return s


def test_sync_logs_in_with_an_access_token_and_saves_the_rotated_refresh_token():
    site, ms = with_ms()
    c, mb = _ms_mailbox(site, ms)
    seen = []
    server = basic_server()
    def conn(params):
        seen.append(dict(params))
        return server.connect(params)
    assert sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, conn, now=NOW, ms=ms)
    assert seen[0].get("access_token") == "access-2" and "password" not in seen[0]
    assert ms.refreshed == ["refresh-1"]
    with site.factory() as db:
        got = db.get(Mailbox, mb.id)
        assert got.last_error is None and got.last_sync_at is not None
        assert site.box.decrypt(got.password_enc, got.user_id) == "refresh-2"   # rotated and saved
    assert sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, conn, now=NOW, ms=ms)
    assert ms.refreshed == ["refresh-1", "refresh-2"]


def test_revoked_sign_in_shows_a_plain_error_and_leaks_no_token(caplog):
    site, ms = with_ms()
    c, mb = _ms_mailbox(site, ms)
    ms.refresh_error = MsAuthError("Microsoft says the sign-in has expired or was taken away. "
                                   "Sign in with Microsoft again.")
    caplog.set_level(logging.DEBUG)
    assert not sync.sync_mailbox(site.factory, mb.id, site.settings, site.box,
                                 basic_server().connect, now=NOW, ms=ms)
    with site.factory() as db:
        got = db.get(Mailbox, mb.id)
        assert "Sign in with Microsoft again" in got.last_error and got.fail_count == 1
    page = c.get("/settings?page=mailboxes").text
    assert "Sign in with Microsoft again" in page and 'name="mailbox_id"' in page
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ("refresh-1", "access-", "pat@corp.example"):
        assert secret not in text


def test_without_configuration_a_microsoft_mailbox_fails_plainly():
    site, ms = with_ms()
    c, mb = _ms_mailbox(site, ms)
    assert not sync.sync_mailbox(site.factory, mb.id, site.settings, site.box,
                                 basic_server().connect, now=NOW, ms=None)
    with site.factory() as db:
        assert "not set up" in db.get(Mailbox, mb.id).last_error


def test_opening_a_message_uses_the_token_path_too():
    from mailroom_web.models import Message
    site, ms = with_ms()
    c, mb = _ms_mailbox(site, ms)
    server = basic_server()
    site.imap = server
    assert sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, server.connect, now=NOW, ms=ms)
    with site.factory() as db:
        mid = db.scalars(select(Message)).first().id
    r = c.get(f"/messages/{mid}")
    assert r.status_code == 200 and ms.refreshed       # a token was fetched to read it live


def test_sending_a_reply_uses_xoauth2_params_and_no_password():
    site, ms = with_ms()
    c, mb = _ms_mailbox(site, ms)
    from mailroom_web.models import Message
    with site.factory() as db:
        db.add(Message(user_id=mb.user_id, mailbox_id=mb.id, direction="inbox", uid=1,
                       message_id_raw="o@x", from_addr="friend@x.org", from_name="F",
                       subject="Hi", to_json=json.dumps([{"name": "", "email": mb.username}]),
                       cc_json="[]", date=utcnow() - timedelta(days=1), thread_id="t1"))
        db.commit()
        mid = db.scalars(select(Message)).first().id
    assert send(site, c, mid, cc=()).status_code == 303
    tr = FakeTransport()
    worker.sweep(site.factory, site.settings, site.box, FakeServer().connect,
                 now=utcnow() + timedelta(seconds=60), transport=tr, ms=ms)
    (params, msg, rcpts), = tr.sent
    assert params["access_token"].startswith("access-") and "password" not in params
    assert params["smtp_host"] == "smtp.office365.com" and rcpts == ["friend@x.org"]
    (p2, _raw), = tr.copies
    assert p2["access_token"] == params["access_token"]


def test_password_mailboxes_are_unchanged():
    site = Site()
    c, mb_id, mid = seed(site)
    with site.factory() as db:
        assert db.get(Mailbox, mb_id).auth_type == "password"


def test_old_database_gets_the_auth_type_column(tmp_path):
    from sqlalchemy import text
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/old.db"
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).begin() as c:
        c.execute(text("ALTER TABLE mailboxes DROP COLUMN auth_type"))
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).connect() as c:
        assert "auth_type" in [r[1] for r in c.execute(text("PRAGMA table_info(mailboxes)"))]


def test_csp_allows_the_redirect_to_microsoft_and_nothing_else():
    site, ms = with_ms()
    c = site.login("a@example.com")
    csp = c.get("/mailboxes").headers["content-security-policy"]
    assert "form-action 'self' https://login.microsoftonline.com" in csp
    assert "script-src" not in csp and "unsafe-inline" not in csp


def test_password_form_refusal_text_matches_whether_microsoft_is_set_up():
    site, ms = with_ms()
    c = site.login("a@example.com")
    r = site.add_mailbox(c, imap_host="outlook.office365.com")
    assert r.status_code == 400 and "pick it on the Add a mailbox page" in r.text
    plain = Site()
    c2 = plain.login("a@example.com")
    assert "not set up yet" in plain.add_mailbox(c2, imap_host="outlook.office365.com").text


def test_upn_is_preferred_over_the_email_claim():
    body = base64.urlsafe_b64encode(json.dumps(
        {"email": "alias@corp.example", "preferred_username": "upn@corp.example"}).encode()).decode()
    assert msauth._email_from_id_token(f"h.{body.rstrip('=')}.s") == "upn@corp.example"
