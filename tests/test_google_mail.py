"""Sign in with Google for a Gmail mailbox (googlemail.py): who is offered it, the state split on the shared return
address, what is refused, and XOAUTH2 for reading and sending. Fakes only."""
import base64
import json
import logging
import re
import time
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

from sqlalchemy import select

from mailroom_web import admin, googlemail, sync, worker
from mailroom_web.config import Settings, load_settings
from mailroom_web.googlemail import GoogleMail, GoogleMailError
from mailroom_web.models import GoogleSeat, InviteCode, Mailbox, OAuthState, User, utcnow

from .conftest import NOW, SECRET, Site
from .fakegoogle import FakeGoogle, expired, with_google
from .fakeimap import FakeServer, make_raw
from .fakesend import FakeTransport
from .test_replies import send, seed

CID = "cid.apps.googleusercontent.com"
ADMIN = "guy@example.com"
FRIEND = "friend@example.com"
NO_MAIL_SCOPE = ("openid",)


def mk(email="pat@gmail.com", **kw):
    kw.setdefault("admin_emails", (ADMIN,))
    return with_google(email, **kw)


def users(site):
    with site.factory() as db:
        return {u.email: u.google_mail for u in db.scalars(select(User))}


def allow(site, email, on=True):
    with site.factory() as db:
        db.scalar(select(User).where(User.email == email)).google_mail = on
        db.commit()


def mailboxes(site):
    with site.factory() as db:
        return list(db.scalars(select(Mailbox).order_by(Mailbox.id)))


def fill_seats(site, used):
    with site.factory() as db:
        for i in range(used - googlemail.EARLIER_USE):
            googlemail.record_seat(db, site.settings, f"seat{i}@gmail.com")


def start(site, c, email="pat@gmail.com", mailbox_id="", gmail=None):
    r = site.post(c, "/mailboxes/google/start", {"email": email, "mailbox_id": mailbox_id})
    assert r.status_code == 303 and r.headers["location"].startswith("https://accounts.google.example.test/"), r.text
    return parse_qs(urlparse(r.headers["location"]).query)["state"][0]


def back(c, state, code="code-1", **extra):
    return c.get("/login/google/callback", params=dict(state=state, code=code, **extra))


def add_screen(site, c, email="pat@gmail.com", how=""):
    return site.post(c, "/mailboxes/new", {"email": email, "how": how}).text


def me(**kw):
    site_, g = mk(**kw)
    c = site_.login(ADMIN)
    return site_, g, c


# --- who is offered it -----------------------------------------------------------------------------------------
def test_the_screen_for_someone_with_the_permission():
    site, g, c = me()
    page = add_screen(site, c)
    for text in ("Connect your Gmail", "pat@gmail.com", "You sign in at Google. Mailroom never sees your password.",
                 "Sign in with Google", "Google will warn that it has not checked Mailroom. Press Advanced, then Go to Mailroom.",
                 "Use a code instead"):
        assert text in page
    assert 'name="password"' not in page and "apppasswords" not in page
    code = add_screen(site, c, how="code")
    assert "Continue with Google" in code and "Sign in with Google" not in code
    assert 'name="password"' in add_screen(site, c, how="nohop")


def test_without_the_permission_the_code_flow_shows_and_the_route_refuses():
    site, g = mk()
    c = site.login("stranger@example.com")
    page = add_screen(site, c)
    assert "Continue with Google" in page and "Sign in with Google" not in page
    r = site.post(c, "/mailboxes/google/start", {"email": "pat@gmail.com"})
    assert r.status_code == 403 and g.authorize_calls == []


def test_google_mail_off_or_not_configured_turns_everything_off():
    for kw in (dict(google_mail=False), dict(google_client_secret="")):
        site, g = mk(**kw)
        c = site.login(ADMIN)
        assert "Sign in with Google" not in add_screen(site, c)
        r = site.post(c, "/mailboxes/google/start", {"email": "pat@gmail.com"})
        assert r.status_code == 400 and "not switched on" in r.text and g.authorize_calls == []
        assert "Google sign-ins used" not in c.get("/admin").text
    env = {"MAILROOM_SECRET_KEY": SECRET, "GOOGLE_CLIENT_ID": "a", "GOOGLE_CLIENT_SECRET": "b"}
    assert load_settings(env).google_mail_on
    assert not load_settings(dict(env, GOOGLE_MAIL="0")).google_mail_on


def test_switched_off_for_an_admin_stays_off():
    site, g, c = me()
    allow(site, ADMIN, False)
    assert "Sign in with Google" not in add_screen(site, c)


def test_a_new_account_from_the_friends_link_gets_it_and_an_admin_invite_does_not():
    from .test_friends_link import friends_site
    s = friends_site(google_client_id=CID, google_client_secret="x")
    r = s.post(s.client(), "/kelp-can-try", {"email": "Friend@Example.com", "consent": "yes"})
    assert r.status_code == 200
    token = re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    assert s.post(s.client(), "/auth/welcome", {"token": token}).status_code == 303
    assert users(s)["friend@example.com"] is True
    admin_client = s.login("boss@example.com")
    s.post(admin_client, "/admin/beta-invite", {"email": "other@example.com"})
    token = re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    assert s.post(s.client(), "/auth/welcome", {"token": token}).status_code == 303
    assert users(s)["other@example.com"] is None


def test_admin_switch_by_address_and_by_id_and_only_for_admins():
    site, g, a = me()
    site.login(FRIEND)
    friend = site.login(FRIEND)
    assert site.post(friend, "/admin/google-button", {"email": FRIEND, "on": "1"}).status_code == 404
    assert users(site)[FRIEND] is None
    r = site.post(a, "/admin/google-button", {"email": " Friend@Example.com ", "on": "1"})
    assert r.headers["location"] == "/admin?google=ok#google" and users(site)[FRIEND] is True
    assert "Sign in with Google" in add_screen(site, friend)
    with site.factory() as db:
        uid = db.scalar(select(User).where(User.email == FRIEND)).id
    site.post(a, "/admin/google-button", {"user_id": str(uid), "on": "0"})
    assert users(site)[FRIEND] is False
    assert site.post(a, "/admin/google-button", {"email": "nobody@example.com", "on": "1"}).headers["location"] == "/admin?google=none#google"
    page = a.get("/admin").text
    assert "Google button" in page and FRIEND not in page          # the admin page still shows no address


def test_count_warning_at_60_and_no_new_offer_at_80():
    site, g, c = me()
    assert "Google sign-ins used: about 3 of 100" in c.get("/admin").text
    fill_seats(site, 59)
    assert "Warning" not in c.get("/admin").text
    fill_seats(site, 60)
    with site.factory() as db:
        assert admin.google_mail_counts(db)["warn"]
    assert "Warning: more than 59 used" in c.get("/admin").text
    fill_seats(site, 79)
    assert "Sign in with Google" in add_screen(site, c)
    fill_seats(site, 80)
    page = add_screen(site, c)
    assert "Sign in with Google" not in page and "Continue with Google" in page   # they simply get the code flow
    r = site.post(c, "/mailboxes/google/start", {"email": "new@gmail.com"})
    assert r.status_code == 200 and "Continue with Google" in r.text and g.authorize_calls == []
    assert "no longer offered to people who have not used it yet" in c.get("/admin").text


def test_an_address_that_already_holds_a_place_is_still_offered_at_80():
    site, g, c = me()
    with site.factory() as db:
        googlemail.record_seat(db, site.settings, "P.at@googlemail.com")
    fill_seats(site, 85)
    assert "Sign in with Google" in add_screen(site, c)                            # same mailbox, another spelling
    assert back(c, start(site, c)).status_code == 303


def test_each_google_address_is_counted_once_and_as_a_hash_only():
    site, g, c = me()
    assert back(c, start(site, c)).status_code == 303
    (mb,) = mailboxes(site)
    assert back(c, start(site, c, mailbox_id=str(mb.id))).status_code == 303
    with site.factory() as db:
        rows = list(db.scalars(select(GoogleSeat)))
        assert len(rows) == 1 and "pat" not in rows[0].address_hash
    # a consent Google granted counts even when nothing is connected (another account than typed)
    g.email = "other@gmail.com"
    back(c, start(site, c, "third@gmail.com"))
    with site.factory() as db:
        assert googlemail.seats_used(db) == 5


# --- the request to Google -------------------------------------------------------------------------------------
def test_authorize_url_and_token_exchange():
    s = Settings(secret_key=SECRET, google_client_id=CID, google_client_secret="shh", base_url="https://app.example.org")
    q = parse_qs(urlparse(GoogleMail(s).authorize_url("st", "chal", "pat@gmail.com")).query)
    assert q["scope"] == ["openid email https://mail.google.com/"]
    assert q["redirect_uri"] == ["https://app.example.org/login/google/callback"]
    assert q["access_type"] == ["offline"] and q["prompt"] == ["select_account consent"]
    assert q["login_hint"] == ["pat@gmail.com"] and q["code_challenge_method"] == ["S256"]
    assert "include_granted_scopes" not in q

    def idtoken(**over):
        claims = dict(iss="https://accounts.google.com", aud=CID, exp=time.time() + 60, email="Pat@Gmail.com",
                      email_verified=True)
        claims.update(over)
        return "h." + base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=") + ".s"
    answer = {"access_token": "A", "refresh_token": "R", "id_token": idtoken(),
              "scope": "openid https://mail.google.com/"}
    t = GoogleMail(s, http=lambda *a, **k: answer).exchange_code("c", "v")
    assert (t.access_token, t.refresh_token, t.email, t.verified, t.has_mail) == ("A", "R", "pat@gmail.com", True, True)
    for bad in (dict(aud="someone-else"), dict(iss="https://evil.example"), dict(exp=1)):
        answer = {"access_token": "A", "id_token": idtoken(**bad)}
        assert GoogleMail(s, http=lambda *a, **k: answer).exchange_code("c", "v").email == ""
    for error, words in (("invalid_grant", "Sign in with Google again"), ("unreachable", "Could not reach Google"),
                         ("other", "did not accept")):
        try:
            GoogleMail(s, http=lambda *a, **k: {"error": error, "error_description": "secret pat@gmail.com"}).refresh("R")
            raise AssertionError("no error")
        except GoogleMailError as e:
            assert words in str(e) and "secret" not in str(e)


def test_login_request_is_unchanged():
    site, _ = mk(google_login=True)
    r = site.client().get("/login/google/start")
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["scope"] == ["openid email profile"] and "access_type" in q and q["access_type"] == ["online"]
    assert not q["state"][0].startswith(googlemail.STATE_PREFIX)


# --- coming back from Google -----------------------------------------------------------------------------------
def test_connect_saves_an_encrypted_google_mailbox_and_shows_no_token():
    site, g, c = me()
    state = start(site, c)
    assert g.authorize_calls[0][2] == "pat@gmail.com"
    with site.factory() as db:
        row = db.scalars(select(OAuthState)).one()
        assert row.kind == "gmail" and "pat@gmail.com" not in (row.data_enc or "")
    r = back(c, state)
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1"
    (mb,) = mailboxes(site)
    assert (mb.auth_type, mb.username, mb.imap_host, mb.imap_port, mb.smtp_host) == (
        "google", "pat@gmail.com", "imap.gmail.com", 993, "smtp.gmail.com")
    assert mb.sync_requested and "goog-refresh" not in mb.password_enc
    assert site.box.decrypt(mb.password_enc, mb.user_id) == "goog-refresh-1"
    assert site.tested[-1]["access_token"] == "goog-access-1" and site.tested[-1]["password"] == ""
    for url in ("/", "/settings?page=mailboxes", f"/mailboxes/{mb.id}/edit", "/data"):
        page = c.get(url).text
        assert "goog-refresh" not in page and "goog-access" not in page
    assert "Signed in with Google" in c.get("/settings?page=mailboxes").text
    edit = c.get(f"/mailboxes/{mb.id}/edit").text
    assert 'name="password"' not in edit and "holds no password" in edit
    export = c.get("/data/export.zip").content
    assert b"goog-refresh" not in export


def test_a_mailbox_state_never_logs_in_and_a_login_state_never_connects():
    site, g, c = me(google_login=True)
    state = start(site, c)
    # a stranger's browser with a mailbox state: nothing happens, nobody is logged in
    stranger = site.client()
    r = back(stranger, state)
    assert r.status_code == 400 and "Log in to Mailroom first" in r.text and "mr_session" not in r.headers.get("set-cookie", "")
    assert g.exchanged == [] and mailboxes(site) == []
    # a mailbox state with the login cookie of a pending login is still only a mailbox state
    c.get("/login/google/start")
    # another user's state
    other = site.login(FRIEND)
    allow(site, FRIEND)
    r = back(other, state)
    assert r.status_code == 400 and "expired or was already used" in r.text and g.exchanged == []
    # a login state on the mailbox path: no connection
    login_state = parse_qs(urlparse(c.get("/login/google/start").headers["location"]).query)["state"][0]
    back(c, login_state)
    assert mailboxes(site) == []
    # forged mailbox state
    assert back(c, googlemail.STATE_PREFIX + "forged").status_code == 400
    assert mailboxes(site) == [] and users(site).keys() == {ADMIN, FRIEND}


def test_states_are_refused_on_the_other_paths():
    from .fakems import FakeMs
    g = FakeGoogle()
    site = Site(gmail=g, ms=FakeMs(), ms_client_id="m", google_client_id=CID, google_client_secret="x",
                google_contacts=True, admin_emails=(ADMIN,))
    c = site.login(ADMIN)
    state = start(site, c)
    r = c.get("/mailboxes/microsoft/callback", params={"state": state, "code": "x"})
    assert r.status_code == 400 and mailboxes(site) == []
    state = start(site, c)
    r = c.get("/import/google/callback", params={"state": state, "code": "x"})
    assert "expired or was already used" in r.text and mailboxes(site) == []
    # Microsoft and contacts states on the mailbox path
    site.post(c, "/mailboxes/microsoft/start")
    ms_state = "x"
    with site.factory() as db:
        assert {r.kind for r in db.scalars(select(OAuthState))} == {""}
    assert back(c, googlemail.STATE_PREFIX + ms_state).status_code == 400 and mailboxes(site) == []


def test_single_use_and_expiry():
    site, g, c = me()
    state = start(site, c)
    assert back(c, state).status_code == 303
    assert back(c, state).status_code == 400 and len(g.exchanged) == 1
    state = start(site, c, "two@gmail.com")
    with site.factory() as db:
        db.scalars(select(OAuthState)).one().expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert back(c, state).status_code == 400 and len(mailboxes(site)) == 1


def test_another_account_than_typed_connects_nothing_and_offers_both():
    site, g, c = me()
    g.email = "work@gmail.com"
    r = back(c, start(site, c, "pat@gmail.com"))
    assert r.status_code == 400 and mailboxes(site) == []
    assert "You chose work@gmail.com at Google, not pat@gmail.com." in r.text
    assert "Choose again" in r.text and "Connect work@gmail.com" in r.text
    assert 'value="work@gmail.com"' in r.text and "?" not in re.findall(r'action="([^"]*)"', r.text)[-1]
    assert back(c, start(site, c, "work@gmail.com")).status_code == 303
    assert mailboxes(site)[0].username == "work@gmail.com"


def test_dots_and_googlemail_are_the_same_account():
    site, g, c = me()
    g.email = "patsmith@gmail.com"
    assert back(c, start(site, c, "Pat.Smith@googlemail.com")).status_code == 303


def test_unticked_no_refresh_unverified_cancelled_blocked_and_broken():
    site, g, c = me()

    def go(**params):
        return back(c, start(site, c), **params)
    g.scopes = NO_MAIL_SCOPE
    assert "tick the box for Gmail" in go().text
    g.scopes = FakeGoogle().scopes
    g.no_refresh_token = True
    assert "did not give Mailroom a lasting permission" in go().text
    g.no_refresh_token = False
    g.verified = False
    assert "did not confirm an email address" in go().text
    g.verified = True
    r = back(c, start(site, c), code="", error="access_denied")
    assert "You stopped at Google. Nothing was connected." in r.text
    assert "Try again" in r.text and "Use a code instead" in r.text
    r = back(c, start(site, c), code="", error="admin_policy_enforced")
    assert "Your organisation must allow Mailroom first. Ask your administrator." in r.text
    g.exchange_error = GoogleMailError("Google did not accept the request. Sign in with Google again.")
    assert "Nothing was connected" in go().text
    g.exchange_error = None
    site.test_result = (False, "Incoming mail: the server rejected the login (x)")
    assert "did not open" in go().text
    assert mailboxes(site) == []


def test_already_connected_by_password_or_by_google():
    site, g, c = me()
    site.add_mailbox(c, imap_host="imap.gmail.com", username="p.at@gmail.com", smtp_host="smtp.gmail.com")
    before = mailboxes(site)[0]
    r = site.post(c, "/mailboxes/google/start", {"email": "pat@gmail.com"})
    assert "already connected" in r.text and g.authorize_calls == []
    state = start(site, c, "new@gmail.com")
    g.email = "pat@gmail.com"
    r = back(c, state)          # chose the connected one at Google: nothing changes
    assert mailboxes(site)[0].password_enc == before.password_enc and len(mailboxes(site)) == 1
    g.email = "new@gmail.com"
    assert back(c, start(site, c, "new@gmail.com")).status_code == 303
    r = site.post(c, "/mailboxes/google/start", {"email": "new@gmail.com"})
    assert "already connected" in r.text and len(mailboxes(site)) == 2
    assert mailboxes(site)[0].auth_type == "password"        # the app password mailbox is untouched


def connected(**kw):
    site, g, c = me(**kw)
    back(c, start(site, c))
    return site, g, c, mailboxes(site)[0]


def test_reconnect_same_and_other_account():
    site, g, c, mb = connected()
    r = back(c, start(site, c, mailbox_id=str(mb.id)))
    assert r.headers["location"] == "/mailboxes?saved=1"
    (mb2,) = mailboxes(site)
    assert mb2.id == mb.id and site.box.decrypt(mb2.password_enc, mb2.user_id) == "goog-refresh-2"
    g.email = "else@gmail.com"
    r = back(c, start(site, c, mailbox_id=str(mb.id)))
    assert r.status_code == 400 and "You chose else@gmail.com at Google, not pat@gmail.com." in r.text
    assert "Connect else@gmail.com" not in r.text and len(mailboxes(site)) == 1
    assert site.box.decrypt(mailboxes(site)[0].password_enc, mb.user_id) == "goog-refresh-2"


def test_someone_elses_or_a_password_mailbox_cannot_be_reconnected():
    site, g, c, mb = connected()
    other = site.login(FRIEND)
    allow(site, FRIEND)
    assert site.post(other, "/mailboxes/google/start", {"mailbox_id": str(mb.id)}).status_code == 404
    site.add_mailbox(c)
    assert site.post(c, "/mailboxes/google/start", {"mailbox_id": str(mailboxes(site)[-1].id)}).status_code == 404


def test_demo_and_csrf():
    site, g, c = me()
    assert c.post("/mailboxes/google/start", data={"email": "pat@gmail.com"}).status_code == 403
    demo = site.client()
    site.post(demo, "/demo/start")
    assert site.post(demo, "/mailboxes/google/start", {"email": "pat@gmail.com"}).status_code == 403


def basic_server():
    s = FakeServer()
    s.add("INBOX", 1, make_raw("sam@x.org", "pat@gmail.com", "Hello", "x", NOW, "a@x"), NOW)
    return s


def test_sync_uses_an_access_token_and_the_app_password_path_is_unchanged():
    site, g, c, mb = connected()
    seen, server = [], basic_server()

    def conn(params):
        seen.append(dict(params))
        return server.connect(params)
    assert sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, conn, now=NOW, gm=g)
    assert seen[0]["access_token"] == "goog-access-2" and "password" not in seen[0]
    assert g.refreshed == ["goog-refresh-1"]
    assert worker.sweep(site.factory, site.settings, site.box, conn, now=NOW, force=True, gm=g)[0] == 1


def test_revoked_permission_shows_a_plain_line_and_a_button_and_logs_no_secret(caplog):
    site, g, c, mb = connected()
    g.refresh_error = expired()
    caplog.set_level(logging.DEBUG)
    assert not sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, basic_server().connect, now=NOW, gm=g)
    page = c.get("/settings?page=mailboxes").text
    assert "Google asks you to sign in again" in page and 'action="/mailboxes/google/start"' in page
    assert f'name="mailbox_id" value="{mb.id}"' in page
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ("goog-refresh", "goog-access", "pat@gmail.com"):
        assert secret not in text


def test_switched_off_server_says_so_for_a_connected_mailbox():
    site, g, c, mb = connected()
    assert not sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, basic_server().connect, now=NOW)
    assert "switched off" in c.get("/settings?page=mailboxes").text


def test_reply_goes_out_with_xoauth2():
    site, g = mk()
    c, mbid, mid = seed(site, email=ADMIN, username="pat@gmail.com")
    with site.factory() as db:
        mb = db.get(Mailbox, mbid)
        mb.auth_type, mb.imap_host, mb.smtp_host = "google", "imap.gmail.com", "smtp.gmail.com"
        mb.password_enc = site.box.encrypt("goog-refresh-x", mb.user_id)
        db.commit()
    assert send(site, c, mid).status_code in (200, 303)
    t = FakeTransport()
    worker.sweep(site.factory, site.settings, site.box, FakeServer().connect, now=utcnow() + timedelta(seconds=60),
                 transport=t, gm=g)
    (params, _msg, _to), = t.sent
    assert params["access_token"] and "password" not in params and set(g.refreshed) == {"goog-refresh-x"}
    assert t.copies


def test_mailbox_update_keeps_google_servers_and_test_says_nothing_to_test():
    site, g, c, mb = connected()
    site.post(c, f"/mailboxes/{mb.id}", dict(label="Home", imap_host="evil.example.org", imap_port="993",
                                            username="x@y.z", password="pw", smtp_host="evil.example.org", smtp_port="587"))
    (got,) = mailboxes(site)
    assert (got.label, got.imap_host, got.username, got.auth_type) == ("Home", "imap.gmail.com", "pat@gmail.com", "google")
    assert site.box.decrypt(got.password_enc, got.user_id) == "goog-refresh-1"
    out = site.post(c, "/mailboxes/test", dict(imap_host="x", username="x", mailbox_id=str(mb.id))).json()
    assert "Nothing to test" in out["message"]


def test_the_switch_is_on_the_persons_own_access_log():
    site, g, a = me()
    friend = site.login(FRIEND)
    other = site.login("other@example.com")
    site.post(a, "/admin/google-button", {"email": FRIEND, "on": "1"})
    said = "An admin switched the Google button on for your account"
    assert said in friend.get("/settings?page=data").text
    assert said not in other.get("/settings?page=data").text and said not in a.get("/settings?page=data").text


def test_a_mailbox_id_that_is_not_a_plain_number_is_a_404():
    site, g, c = me()
    for bad in ("\u00b2", "9" * 40, "-1", "x"):
        assert site.post(c, "/mailboxes/google/start", {"email": "", "mailbox_id": bad}).status_code == 404
