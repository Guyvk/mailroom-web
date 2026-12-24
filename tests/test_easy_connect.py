"""The easier code flow and the server detection (PR B): which-mailbox step, a code made in another of your own
accounts, Outlook messages, own domains with address and password only, AOL and Proton. Fakes only."""
import json
import logging
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select

from mailroom_web import domainlookup, googlemail, providers
from mailroom_web.googlemail import GoogleMail
from mailroom_web.config import Settings
from mailroom_web.models import Mailbox, OAuthState, User, UserPref

from .conftest import SECRET, Site
from .fakegoogle import FakeGoogle, with_google
from .fakems import FakeMs, with_ms

ADMIN = "guy@example.com"


def mk(email="pat@gmail.com", **kw):
    kw.setdefault("admin_emails", (ADMIN,))
    site, g = with_google(email, **kw)
    return site, g, site.login("plain@example.com")


def mailboxes(site):
    with site.factory() as db:
        return list(db.scalars(select(Mailbox).order_by(Mailbox.id)))


def hint_start(site, g, c, email="pat@gmail.com"):
    r = site.post(c, "/mailboxes/google/hint", {"email": email})
    assert r.status_code == 303 and "/hint?" in r.headers["location"], r.text
    return parse_qs(urlparse(r.headers["location"]).query)["state"][0]


def back(c, state, **params):
    params.setdefault("code", "c1")
    return c.get("/login/google/callback", params=dict(params, state=state))


def add(site, c, email="pat@gmail.com", how=""):
    return site.post(c, "/mailboxes/new", {"email": email, "how": how})


# --- the which-mailbox step ------------------------------------------------------------------------------------
def test_screen_one_then_google_then_get_your_code():
    site, g, c = mk()
    page = add(site, c).text
    for text in ("Connect your Gmail", "pat@gmail.com", "Change",
                 "First show Google which mailbox you mean. This gives Mailroom no access to your mail.",
                 "Continue with Google", "Get the code without this step"):
        assert text in page
    assert 'name="password"' not in page
    r = back(c, hint_start(site, g, c))
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes/new/gmail-code"
    assert "pat" not in r.headers["location"] and "pat@gmail.com" not in r.headers["set-cookie"]
    for _ in range(2):                                     # a reload shows the same screen
        page = c.get("/mailboxes/new/gmail-code").text
        for text in ("Get your code", "Google confirmed pat@gmail.com.", "Type Mailroom. Press Create. Copy the 16 letters. Come back here.",
                     "Open Google&#39;s code page", "Paste the code", "For <span id=\"code-addr-text\">pat@gmail.com"):
            assert text in page, text
    assert 'href="https://myaccount.google.com/apppasswords?authuser=pat%40gmail.com"' in page
    assert mailboxes(site) == []
    with site.factory() as db:
        assert db.scalars(select(OAuthState)).all() == []


def test_the_hop_asks_only_for_the_address():
    s = Settings(secret_key=SECRET, google_client_id="cid", google_client_secret="x", base_url="https://a.example.org")
    q = parse_qs(urlparse(GoogleMail(s).hint_url("st", "ch", "pat@gmail.com")).query)
    assert q["scope"] == ["openid email"] and q["prompt"] == ["select_account"] and q["login_hint"] == ["pat@gmail.com"]
    assert q["redirect_uri"] == ["https://a.example.org/login/google/callback"] and q["access_type"] == ["online"]


def test_the_hop_never_logs_in_or_connects_and_is_bound_to_the_user():
    site, g, c = mk()
    state = hint_start(site, g, c)
    stranger = site.client()
    r = back(stranger, state)
    assert r.status_code == 400 and "mr_session" not in r.headers.get("set-cookie", "") and g.exchanged == []
    other = site.login("other@example.com")
    assert "expired or was already used" in back(other, state).text
    assert back(c, state).status_code == 303
    assert back(c, state).status_code == 400                                   # replay
    # a hop state is not a mailbox state and the other way round
    s2, g2 = with_google(admin_emails=(ADMIN,))
    a = s2.login(ADMIN)
    r = s2.post(a, "/mailboxes/google/start", {"email": "pat@gmail.com"})
    mail_state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    assert back(a, googlemail.HINT_PREFIX + mail_state[3:]).status_code == 400
    h = hint_start(s2, g2, a)
    assert back(a, googlemail.STATE_PREFIX + h[3:]).status_code == 400 and mailboxes(s2) == []
    with s2.factory() as db:
        assert db.scalar(select(User).where(User.email == "pat@gmail.com")) is None


def test_another_account_and_stopping():
    site, g, c = mk()
    g.email = "work@gmail.com"
    r = back(c, hint_start(site, g, c))
    assert "You chose work@gmail.com at Google, not pat@gmail.com." in r.text
    assert "Choose again" in r.text and "Connect work@gmail.com" in r.text and 'action="/mailboxes/google/hint"' in r.text
    r = back(c, hint_start(site, g, c), code="", error="access_denied")
    assert "You stopped at Google. Nothing was connected." in r.text
    assert "Try again" in r.text and "Get the code without this step" in r.text
    assert mailboxes(site) == []


def test_digits_only_authuser_is_kept_for_the_other_link_form(monkeypatch):
    address = "pat+x@gmail.com"
    assert providers.google_codes_url(address, "2") == "https://myaccount.google.com/apppasswords?authuser=pat%2Bx%40gmail.com"
    monkeypatch.setattr(providers, "GOOGLE_CODE_LINK", "u")
    assert providers.google_codes_url(address, "2") == "https://myaccount.google.com/u/2/apppasswords"
    for bad in ("", "x", "1/../..", "١"):
        assert "authuser=" in providers.google_codes_url(address, bad)
    site, g, c = mk()
    back(c, hint_start(site, g, c), authuser="3")
    assert "https://myaccount.google.com/u/3/apppasswords" in c.get("/mailboxes/new/gmail-code").text


def test_without_the_google_client_the_flow_has_no_hop():
    site = Site()
    c = site.login("a@example.com")
    page = add(site, c).text
    assert "Continue with Google" not in page and "Get your code" in page and 'name="password"' in page
    assert "Google confirmed" not in page


def test_google_mail_off_turns_the_hop_off():
    site, g, c = mk(google_mail=False)
    assert "Continue with Google" not in add(site, c).text
    assert 'name="password"' in site.post(c, "/mailboxes/google/hint", {"email": "pat@gmail.com"}).text
    assert g.hint_calls == []


def test_confirmed_addresses_are_the_users_own_sealed_exported_and_deleted():
    site, g, c = mk()
    back(c, hint_start(site, g, c))
    with site.factory() as db:
        (row,) = db.scalars(select(UserPref)).all()
        assert "pat@gmail.com" in row.data                       # (test code may read sealed rows)
    with site.factory() as db:
        from sqlalchemy import text
        assert "pat@gmail.com" not in db.execute(text("select data from user_prefs")).scalar()
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    assert "pat@gmail.com" in z.read("preferences.json").decode()


# --- a code made in another account -----------------------------------------------------------------------------
CODE = "abcdefghijklmnop"


def mk_choosy():
    """A site whose login test accepts the code only for the accounts in `site.ok`."""
    from mailroom_web.app import create_app
    google = FakeGoogle()
    site = Site(gmail=google, google_client_id="cid", google_client_secret="s")
    ok, calls = set(), []

    def tester(params):
        calls.append(dict(params))
        if params["username"] in ok:
            return True, "Incoming mail works."
        return False, "Incoming mail: the server rejected the login"
    site.app = create_app(site.settings, mailer=site.mailer, connection_tester=tester,
                          imap_connect=lambda p: site.imap.connect(p), google_mail_client=google)
    site.factory = site.app.state.session_factory
    site.ok, site.calls = ok, calls
    return site, google


def paste(site, c, email="second@gmail.com", code=CODE):
    return site.post(c, "/mailboxes", dict(provider="gmail", username=email, password=code, imap_host="imap.gmail.com",
                                           imap_port="993", smtp_host="smtp.gmail.com", smtp_port="587", label=""))


def confirm(site, g, c, email):
    g.email = email
    back(c, hint_start(site, g, c, email))


def test_a_code_from_another_own_account_is_named_and_connects_only_when_asked(caplog):
    site, g = mk_choosy()
    c = site.login("plain@example.com")
    confirm(site, g, c, "first@gmail.com")
    site.ok.add("first@gmail.com")
    caplog.set_level(logging.DEBUG)
    r = paste(site, c)
    assert r.status_code == 400 and "This code belongs to first@gmail.com, not second@gmail.com." in r.text
    assert "Connect first@gmail.com" in r.text and "Make a code for second@gmail.com" in r.text
    assert mailboxes(site) == [] and CODE not in r.text
    assert CODE not in "\n".join(x.getMessage() for x in caplog.records)
    import html
    import re
    kept = html.unescape(re.search(r'name="kept" value="([^"]+)"', r.text).group(1))
    assert CODE not in kept
    other = site.login("other@example.com")
    assert "took too long" in site.post(other, "/mailboxes/google/use-code", {"kept": kept}).text
    assert mailboxes(site) == []
    r = site.post(c, "/mailboxes/google/use-code", {"kept": kept})
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1"
    (mb,) = mailboxes(site)
    assert mb.username == "first@gmail.com" and site.box.decrypt(mb.password_enc, mb.user_id) == CODE


def test_a_code_from_an_already_connected_account_offers_only_a_new_code():
    site, g = mk_choosy()
    c = site.login("plain@example.com")
    site.ok.add("first@gmail.com")
    assert paste(site, c, "first@gmail.com", "zzzzzzzzzzzzzzzz").status_code == 303
    r = paste(site, c)
    assert "This code belongs to first@gmail.com, not second@gmail.com." in r.text
    assert "Connect first@gmail.com" not in r.text and "Make a code for second@gmail.com" in r.text


def test_nobody_elses_address_is_ever_tried_and_at_most_three():
    site, g = mk_choosy()
    stranger = site.login("stranger@example.com")
    confirm(site, g, stranger, "stranger.box@gmail.com")
    c = site.login("plain@example.com")
    for i in range(5):
        confirm(site, g, c, f"own{i}@gmail.com")
    site.ok.add("stranger.box@gmail.com")
    site.calls.clear()
    r = paste(site, c)
    tried = [x["username"] for x in site.calls]
    assert tried[0] == "second@gmail.com" and len(tried) == 4 and "stranger.box@gmail.com" not in tried
    assert all(x["imap_host"] == "imap.gmail.com" and x["smtp_host"] == "" for x in site.calls[1:])
    assert "Google did not accept this code for second@gmail.com. Often it was made in another Google account. Make a new one." in r.text
    assert "apppasswords?authuser=second%40gmail.com" in r.text and "stranger" not in r.text and CODE not in r.text


# --- Outlook ----------------------------------------------------------------------------------------------------
def ms_connect(site, ms, c, **data):
    r = site.post(c, "/mailboxes/microsoft/start", data)
    assert r.status_code == 303
    return ms.authorize_calls[-1][0]


def test_outlook_gets_the_address_as_a_hint():
    site, ms = with_ms()
    c = site.login("a@example.com")
    page = add(site, c, "pat@outlook.com").text
    assert 'name="email" value="pat@outlook.com"' in page
    ms_connect(site, ms, c, email="pat@outlook.com")
    assert ms.hints[-1] == "pat@outlook.com"
    s = Settings(secret_key=SECRET, ms_client_id="cid")
    from mailroom_web.msauth import MsClient
    assert "login_hint=pat%40outlook.com" in MsClient(s).authorize_url("s", "c", "https://x/cb", "pat@outlook.com")
    assert "login_hint" not in MsClient(s).authorize_url("s", "c", "https://x/cb")


def test_outlook_admin_approval():
    site, ms = with_ms()
    c = site.login("a@example.com")
    r = c.get("/mailboxes/microsoft/callback", params={"state": ms_connect(site, ms, c), "error": "access_denied",
                                                      "error_description": "AADSTS90094: secret words pat@corp.example"})
    assert "administrator must approve Mailroom first" in r.text and "secret words" not in r.text
    r = c.get("/mailboxes/microsoft/callback", params={"state": ms_connect(site, ms, c), "error": "access_denied"})
    assert "cancelled" in r.text and "administrator" in r.text


def test_outlook_sending_switched_off_by_the_organisation():
    site, ms = with_ms()
    c = site.login("a@example.com")
    site.test_result = (False, "Incoming mail works, but outgoing server smtp.office365.com:587: (535, b'5.7.139 "
                               "Authentication unsuccessful, SmtpClientAuthentication is disabled')")
    r = c.get("/mailboxes/microsoft/callback", params={"state": ms_connect(site, ms, c), "code": "c"})
    assert "Reading works. Your organisation has switched off sending from other apps." in r.text
    (mb,) = mailboxes(site)
    assert mb.smtp_host == "" and site.tested[-1]["access_token"]
    site.test_result = (True, "ok")
    c.get("/mailboxes/microsoft/callback", params={"state": ms_connect(site, ms, c, mailbox_id=str(mb.id)), "code": "c"})
    assert mailboxes(site)[0].smtp_host == "smtp.office365.com"


# --- own domains ------------------------------------------------------------------------------------------------
def own(site, c, password="pw-secret", **over):
    data = dict(provider="other", username="pat@studio-vale.example", password=password, imap_host="", imap_port="993",
                smtp_host="", smtp_port="587", label="")
    data.update(over)
    return site.post(c, "/mailboxes", data)


def domain_site(answers):
    """A site whose tester knows these servers: {imap host: True/False(login refused)}, {smtp (host, port)}."""
    from mailroom_web.app import create_app
    site = Site()
    imap, smtp, calls = answers[0], answers[1], []

    def tester(p):
        calls.append(dict(p))
        if p["imap_host"] not in imap:
            return False, f"Incoming mail: could not connect to {p['imap_host']}:993 (x)"
        if not imap[p["imap_host"]]:
            return False, "Incoming mail: the server rejected the login"
        if p["smtp_host"] and (p["smtp_host"], p["smtp_port"]) not in smtp:
            return False, "Incoming mail works, but outgoing server: no"
        return True, "ok"
    site.app = create_app(site.settings, mailer=site.mailer, connection_tester=tester)
    site.factory = site.app.state.session_factory
    site.calls = calls
    return site


def test_only_the_own_domains_names_are_tried_in_order():
    site = domain_site(({"mail.studio-vale.example": True}, {("mail.studio-vale.example", 465)}))
    c = site.login("a@example.com")
    r = own(site, c)
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1"
    (mb,) = mailboxes(site)
    assert (mb.imap_host, mb.imap_port, mb.smtp_host, mb.smtp_port) == ("mail.studio-vale.example", 993,
                                                                        "mail.studio-vale.example", 465)
    assert [x["imap_host"] for x in site.calls][:2] == ["imap.studio-vale.example", "mail.studio-vale.example"]
    hosts = {x["imap_host"] for x in site.calls} | {x["smtp_host"] for x in site.calls if x["smtp_host"]}
    assert all(h.endswith(".studio-vale.example") for h in hosts)


def test_nothing_found_then_the_server_boxes_appear():
    site = domain_site(({}, set()))
    c = site.login("a@example.com")
    page = add(site, c, "pat@studio-vale.example").text
    assert 'id="imap_host"' not in page and 'name="password"' in page
    r = own(site, c)
    assert r.status_code == 400 and "We could not find your mail server. Your provider&#39;s help calls it the IMAP server." in r.text
    assert 'id="imap_host"' in r.text and "pw-secret" not in r.text and mailboxes(site) == []


def test_a_wrong_password_keeps_the_two_boxes_and_never_goes_elsewhere():
    site = domain_site(({"imap.studio-vale.example": False}, set()))
    c = site.login("a@example.com")
    r = own(site, c)
    assert "did not accept that username and password" in r.text and 'id="imap_host"' not in r.text
    assert 'name="imap_host" value="imap.studio-vale.example"' in r.text
    assert {x["imap_host"] for x in site.calls} == {"imap.studio-vale.example", "mail.studio-vale.example"}


@pytest.mark.parametrize("address", ["pat@localhost", "pat@10.0.0.1", "pat@mail.internal", "pat@[::1]"])
def test_private_or_odd_domains_are_never_guessed(address):
    site = domain_site(({}, set()))
    c = site.login("a@example.com")
    assert own(site, c, username=address).status_code == 400 and site.calls == []


def test_no_password_no_guess():
    site = domain_site(({}, set()))
    c = site.login("a@example.com")
    r = own(site, c, password="")
    assert "Enter the mailbox password" in r.text and site.calls == [] and 'id="imap_host"' not in r.text


def test_the_connector_sends_no_password_without_a_valid_certificate(monkeypatch):
    import imaplib
    import ssl
    from mailroom_web import imap_client
    seen = []

    class Bad:
        def __init__(self, host, port, ssl_context=None, timeout=None):
            seen.append((ssl_context.verify_mode, ssl_context.check_hostname, timeout))
            raise ssl.SSLCertVerificationError("wrong name")

        def login(self, *a):
            raise AssertionError("password sent")
    monkeypatch.setattr(imaplib, "IMAP4_SSL", Bad)
    monkeypatch.setattr(imap_client.socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("93.184.216.34", 0))])
    ok, message = imap_client.test_connection(dict(imap_host="imap.studio-vale.example", imap_port=993,
                                                   username="u", password="p", smtp_host="", timeout=8))
    assert not ok and seen == [(ssl.CERT_REQUIRED, True, 8)]


# --- detection order --------------------------------------------------------------------------------------------
XML = lambda imap, smtp: (  # noqa: E731
    f'<clientConfig><emailProvider><incomingServer type="imap"><hostname>{imap}</hostname><port>993</port>'
    f'<socketType>SSL</socketType></incomingServer><outgoingServer type="smtp"><hostname>{smtp}</hostname>'
    f'<port>587</port><socketType>STARTTLS</socketType></outgoingServer></emailProvider></clientConfig>').encode()


class Net:
    def __init__(self, mx=(), ispdb=None, srv=None):
        self.mx, self.ispdb, self.srv, self.asked = list(mx), ispdb or {}, srv or {}, []

    def __call__(self, url, headers, timeout):
        parts = urlparse(url)
        if parts.netloc == "cloudflare-dns.com":
            q = parse_qs(parts.query)
            name, kind = q["name"][0], q["type"][0]
            self.asked.append(f"{kind} {name}")
            answers = ([{"type": 15, "data": f"10 {h}."} for h in self.mx] if kind == "MX" else
                       [{"type": 33, "data": d} for d in self.srv.get(name, [])])
            return json.dumps({"Answer": answers}).encode()
        assert parts.netloc == "autoconfig.thunderbird.net"
        name = parts.path.rsplit("/", 1)[-1]
        self.asked.append(f"ISPDB {name}")
        return self.ispdb.get(name)


def find(net, domain="studio-vale.example"):
    domainlookup.clear_cache()
    return domainlookup.lookup(domain, net)


def test_the_mx_parent_domain_is_looked_up_in_the_provider_database():
    net = Net(mx=["mx1.mail.bighost.example"], ispdb={"bighost.example": XML("imap.bighost.example", "smtp.bighost.example")})
    got = find(net)
    assert (got.imap_host, got.smtp_host) == ("imap.bighost.example", "smtp.bighost.example")
    assert net.asked == ["MX studio-vale.example", "ISPDB studio-vale.example", "ISPDB bighost.example"]


def test_srv_records_come_after_the_database_and_only_inside_the_domain_or_provider():
    srv = {"_imaps._tcp.studio-vale.example": ["0 1 993 post.studio-vale.example."],
           "_submission._tcp.studio-vale.example": ["0 1 587 out.bighost.example."]}
    net = Net(mx=["mx1.bighost.example"], srv=srv)
    got = find(net)
    assert (got.imap_host, got.smtp_host, got.smtp_port) == ("post.studio-vale.example", "out.bighost.example", 587)
    assert net.asked[:3] == ["MX studio-vale.example", "ISPDB studio-vale.example", "ISPDB bighost.example"]
    assert net.asked[3] == "SRV _imaps._tcp.studio-vale.example"
    for bad in ("0 1 993 imap.evil.example.", "0 1 143 post.studio-vale.example.", "0 0 0 .", "0 1 993 10.0.0.1."):
        assert find(Net(srv={"_imaps._tcp.studio-vale.example": [bad]})) is None, bad


def test_shared_endings_are_not_one_owner():
    assert domainlookup.registrable("mx.host.co.uk") == "host.co.uk"
    assert domainlookup.registrable("a.b.example.com") == "example.com"
    net = Net(mx=["co.uk"])
    find(net, "vale.co.uk")
    assert "ISPDB co.uk" not in net.asked


def test_the_guesses_stay_inside_the_domain_and_autoconfig_is_never_asked():
    incoming, outgoing = domainlookup.guesses("studio-vale.example")
    assert incoming == ["imap.studio-vale.example", "mail.studio-vale.example"]
    assert all(h.endswith(".studio-vale.example") for h, _ in outgoing)
    assert not any("autoconfig" in h for h in incoming)
    assert domainlookup.guesses("10.0.0.1") == ([], [])


# --- AOL and Proton ---------------------------------------------------------------------------------------------
def test_aol_is_a_code_flow_and_proton_says_why_not():
    site = Site()
    c = site.login("a@example.com")
    page = add(site, c, "pat@aol.com").text
    assert "Connect your AOL Mail" in page and 'value="imap.aol.com"' in page and "Paste the code" in page
    for address in ("pat@proton.me", "pat@protonmail.com", "pat@pm.me"):
        page = add(site, c, address).text
        assert "Proton Mail does not let other apps read your mail. Connect another mailbox." in page
        assert 'name="password"' not in page
    assert "Proton Mail does not let other apps" in c.get("/help/connect/proton").text
    assert "Proton" in c.get("/help").text and "AOL" in c.get("/help").text
    assert providers.clean_app_password("ab cd", "imap.aol.com") == "abcd"
    assert domainlookup.provider_from_mx(["mail.protonmail.ch"]) == "proton"


def test_a_server_that_let_us_in_but_has_no_sent_folder_is_not_called_missing():
    from mailroom_web.app import create_app
    site, calls = Site(), []

    def tester(p):
        calls.append(p["imap_host"])
        return False, "Incoming mail: could not tell which folder holds your sent mail (looked for a Sent flag)"
    site.app = create_app(site.settings, mailer=site.mailer, connection_tester=tester)
    site.factory = site.app.state.session_factory
    c = site.login("a@example.com")
    r = own(site, c)
    assert "We could not find your mail server" not in r.text and mailboxes(site) == []
    assert 'value="imap.studio-vale.example"' in r.text
    assert calls == ["imap.studio-vale.example"]                  # the password is not offered to a second name
