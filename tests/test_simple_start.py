"""Simple start (builder 'onboarding'): a2, a3, a1, a16, a15, a14, a5, a13. Invented data only."""
import re

from sqlalchemy import select

from mailroom_web import providers
from mailroom_web.models import Mailbox, User


# --- a2: the form opens for the address you signed in with -------------------------------

def test_a2_signed_in_address_opens_its_form_at_once(site):
    for email, marker in [("nora.test@gmail.com", "imap.gmail.com"), ("nora.test@googlemail.com", "imap.gmail.com"),
                          ("nora.test@icloud.com", "imap.mail.me.com"), ("nora.test@me.com", "imap.mail.me.com"),
                          ("nora.test@yahoo.com", "imap.mail.yahoo.com")]:
        c = site.login(email)
        page = c.get("/mailboxes/new").text
        assert f'value="{email}"' in page and marker in page, email
        assert "Your email address" not in page and ">Change<" in page and "Connect a different address" not in page


def test_a2_microsoft_form_only_when_the_microsoft_key_is_set(site):
    c = site.login("nora.test@outlook.com")
    page = c.get("/mailboxes/new").text            # no Microsoft key here: the address box, as before
    assert "Your email address" in page and "Continue" in page

    class FakeMs:
        pass
    from tests.conftest import Site
    s2 = Site(ms=FakeMs())
    c2 = s2.login("nora.test@hotmail.com")
    page2 = c2.get("/mailboxes/new").text
    assert "Sign in with Microsoft" in page2 and "Your email address" not in page2 and "Connect your Outlook" in page2


def test_a2_different_address_link_shows_the_old_page_and_later_mailboxes_are_untouched(site):
    c = site.login("nora.test@gmail.com")
    other = c.get("/mailboxes/new?other=1").text
    assert "Your email address" in other and "Continue" in other
    site.add_mailbox(c)
    again = c.get("/mailboxes/new").text            # a second mailbox: the chooser, not a repeat of the sign-in address
    assert "Your email address" in again


def test_a2_demo_and_unknown_domains(site):
    c = site.login("nora.test@studio-vale.example")
    page = c.get("/mailboxes/new").text              # own domain: today's form, address filled in
    assert 'value="nora.test@studio-vale.example"' in page and 'name="password"' in page and 'id="imap_host"' not in page


# --- a3: boxes first, one button, short note below Connect --------------------------------

def test_a3_gmail_screens_in_order_and_nothing_else(site):
    c = site.login("nora.test@gmail.com")
    page = c.get("/mailboxes/new/gmail").text
    i = lambda s: page.index(s)   # noqa: E731
    button = "Open Google&#39;s code page"
    assert i("Get your code") < i("Type Mailroom. Press Create. Copy the 16 letters. Come back here.") < i(button) \
        < i("I have the code") < i("Google says the page is not available?") < i("Paste the code") \
        < i('name="password"') < i('id="mailbox-save"') < page.rindex("Google says the page is not available?") \
        < i("Delete the code at Google")
    assert page.count(button) == 1
    assert 'href="https://accounts.google.com/AccountChooser?continue=https://myaccount.google.com/apppasswords" target="_blank" rel="noopener noreferrer"' in page
    assert "abcd efgh ijkl mnop" in page and ">Back<" in page and "More help" in page
    assert "Google gives codes only when 2-Step Verification is on. Turn it on (Google asks for your phone), then come back." in page
    assert "Work account? Your organisation may have switched codes off. Ask your administrator." in page and "https://myaccount.google.com/signinoptions/twosv" in page
    assert 'autocomplete="off"' in page and 'spellcheck="false"' in page and 'data-busy="Checking…"' in page
    for gone in ("Test connection", "Cancel", "Advanced", "Mailroom checks the login first", "Turn on 2-Step Verification (once)"):
        assert gone not in page


def test_the_paste_screen_names_the_mailbox_and_google_asks_which_account(site):
    c = site.login("nora.test@gmail.com")
    page = c.get("/mailboxes/new").text
    code = page[page.index('id="step-code"'):]
    assert "nora.test@gmail.com" in code and code.index("nora.test@gmail.com") < code.index('name="password"')
    # the code page opens for THIS account; the 2-Step links still go through the account chooser
    assert 'href="https://myaccount.google.com/apppasswords?authuser=nora.test%40gmail.com"' in page
    assert page.count('href="https://accounts.google.com/AccountChooser?continue=https://myaccount.google.com/') == 2
    chooser = [ln for ln in page.splitlines() if "AccountChooser" in ln]
    assert chooser and not any("nora.test" in ln for ln in chooser)


def test_a3_other_provider_is_one_screen(site):
    c = site.login("nora.test@studio-vale.example")
    page = c.get("/mailboxes/new/other").text
    assert 'id="step-get"' not in page and "Test connection" not in page and 'name="password"' in page


# --- helpers ---------------------------------------------------------------------------------

from datetime import timedelta, datetime, timezone   # noqa: E402

from mailroom_web import morning   # noqa: E402
from mailroom_web.models import UserPref, utcnow   # noqa: E402
from mailroom_web.tenant import TenantScope   # noqa: E402

from .helpers import old_account   # noqa: E402


def user_of(site, email):
    with site.factory() as db:
        return db.scalar(select(User).where(User.email == email))


def scope_run(site, email, fn):
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == email))
        return fn(TenantScope(db, u, site.settings, site.box))


# --- a1: straight to Connect, then a list that can be skipped ---------------------------------

def test_a1_first_sign_in_goes_straight_to_connect(site):
    c = site.client()
    site.post(c, "/login", {"email": "nora.test@gmail.com"})
    import re
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    r = site.post(c, "/auth/verify", {"token": token})
    assert r.status_code == 303 and r.headers["location"] == "/mailboxes/new"


def test_a1_getting_started_card_on_the_digest_both_pages(site):
    c = site.login("nora.test@gmail.com")
    for path in ("/", "/m/today"):
        page = c.get(path).text
        assert "Getting started" in page and "Connect a mailbox" in page and "Morning mail" in page, path
        assert "Starter sets" in page and "A password" in page and "Skip" in page and "Close this list" in page, path


def test_a1_every_step_can_be_skipped_and_the_whole_list_closed(site):
    c = site.login("nora.test@gmail.com")
    for step in ("connect", "morning", "sets", "password"):
        r = site.post(c, "/getting-started/skip", {"step": step, "back": "/m/today"})
        assert r.status_code == 303 and r.headers["location"] == "/m/today"
    assert "start-card" not in c.get("/m/today").text            # nothing left to ask: no card
    page = c.get("/getting-started").text
    assert page.count("Skipped") == 4
    assert site.post(c, "/getting-started/skip", {"step": "nope"}).status_code == 400


def test_a1_close_hides_the_card_and_the_list_stays_reachable_from_settings_and_help(site):
    c = site.login("nora.test@gmail.com")
    r = site.post(c, "/getting-started/close", {"back": "/m/today"})
    assert r.status_code == 303
    assert "start-card" not in c.get("/").text and "start-card" not in c.get("/m/today").text
    assert c.get("/getting-started").status_code == 200
    assert 'href="/getting-started"' in c.get("/settings").text
    assert 'href="/getting-started"' in c.get("/help").text


def test_a1_done_comes_from_real_state(site):
    c = site.login("nora.test@gmail.com")
    page = c.get("/getting-started").text
    assert page.count('<span class="ok">Done</span>') == 0
    site.add_mailbox(c)                                          # connect: real mailbox
    assert c.get("/getting-started").text.count('<span class="ok">Done</span>') == 1
    assert site.post(c, "/start/apply", {"pack": "consulting"}).status_code == 303     # starter set: a real pack run
    assert c.get("/getting-started").text.count('<span class="ok">Done</span>') == 2
    site.post(c, "/getting-started/morning", {"answer": "no", "back": "/getting-started"})
    assert c.get("/getting-started").text.count('<span class="ok">Done</span>') == 3
    with site.factory() as db:                                   # password: the account really has one
        u = db.scalar(select(User)); u.password_hash = "scrypt$x"; db.commit()
    page = c.get("/getting-started").text
    assert page.count('<span class="ok">Done</span>') == 4
    assert "start-card" not in c.get("/m/today").text            # everything done: no card


def test_a1_list_is_per_user_and_demo_gets_nothing(site):
    a, b = site.login("nora.test@gmail.com"), site.login("sam.test@gmail.com")
    site.post(a, "/getting-started/close", {})
    assert "start-card" not in a.get("/m/today").text and "start-card" in b.get("/m/today").text
    d = site.client()
    site.post(d, "/demo/start")
    assert d.get("/getting-started").status_code == 403
    assert "start-card" not in d.get("/m/today").text


def test_a1_posts_need_the_csrf_token(site):
    c = site.login("nora.test@gmail.com")
    for url in ("/getting-started/skip", "/getting-started/close", "/getting-started/morning"):
        assert c.post(url, data={"step": "connect", "answer": "yes"}).status_code == 403


# --- a14: no morning mail until the person says yes -------------------------------------------

def test_a14_new_account_gets_no_morning_mail_until_it_says_yes(site):
    site.login("nora.test@gmail.com")
    u = user_of(site, "nora.test@gmail.com")
    assert u.morning_enabled is False
    now = datetime(2026, 11, 17, 7, 5, tzinfo=timezone.utc)
    assert morning.state(u, now) == "wait"


def test_a14_a_first_sign_in_that_leads_to_a_certain_page_is_new_too(site):
    c = site.client()
    site.post(c, "/login", {"email": "nora.test@gmail.com", "next": "/settings"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    r = site.post(c, "/auth/verify", {"token": token, "next": "/settings"})
    assert r.status_code == 303 and r.headers["location"] == "/settings"
    assert user_of(site, "nora.test@gmail.com").morning_enabled is False
    assert "Music industry" not in _names(site, "nora.test@gmail.com")


def test_a14_yes_switches_it_on_in_the_browsers_time_zone_and_it_is_asked_once(site):
    c = site.login("nora.test@gmail.com")
    c.cookies.set("mr_tz", "America%2FNew_York")
    r = site.post(c, "/getting-started/morning", {"answer": "yes", "back": "/m/today"})
    assert r.status_code == 303
    u = user_of(site, "nora.test@gmail.com")
    assert u.morning_enabled is True and u.timezone == "America/New_York" and u.morning_time == "08:00"
    page = c.get("/m/today").text
    assert "Do you want it?" not in page and "Yes, send it" not in page        # asked once
    assert "Yes, send it" not in c.get("/getting-started").text


def test_a14_no_keeps_it_off_and_a_bad_zone_is_ignored(site):
    c = site.login("nora.test@gmail.com")
    site.post(c, "/getting-started/morning", {"answer": "no"})
    assert user_of(site, "nora.test@gmail.com").morning_enabled is False
    d = site.login("sam.test@gmail.com")
    d.cookies.set("mr_tz", "Not%2FAZone")
    site.post(d, "/getting-started/morning", {"answer": "yes"})
    u = user_of(site, "sam.test@gmail.com")
    assert u.morning_enabled is True and u.timezone == "UTC"
    assert site.post(d, "/getting-started/morning", {"answer": "maybe"}).status_code == 400


def test_a14_skipping_the_question_leaves_the_morning_mail_off(site):
    c = site.login("nora.test@gmail.com")
    site.post(c, "/getting-started/skip", {"step": "morning"})
    assert user_of(site, "nora.test@gmail.com").morning_enabled is False


def test_a14_a_timezone_already_chosen_is_not_overwritten(site):
    c = site.login("nora.test@gmail.com")
    with site.factory() as db:
        u = db.scalar(select(User)); u.timezone = "Europe/Lisbon"; db.commit()
    c.cookies.set("mr_tz", "Asia%2FTokyo")
    site.post(c, "/getting-started/morning", {"answer": "yes"})
    assert user_of(site, "nora.test@gmail.com").timezone == "Europe/Lisbon"


# --- a15: Music industry only comes with the Music starter set (new accounts) --------------------

def _names(site, email):
    return scope_run(site, email, lambda s: [x.name for x in s.categories()])


def test_a15_new_account_has_no_music_industry_bucket(site):
    site.login("nora.test@gmail.com")
    names = _names(site, "nora.test@gmail.com")
    assert "Music industry" not in names and len(names) == 8
    assert names[0] == "Needs you" and names[-1] == "Not classified"


def test_a15_a_typography_newsletter_is_not_music_for_a_new_account(site):
    site.login("nora.test@gmail.com")
    from types import SimpleNamespace
    row = SimpleNamespace(from_addr="news@typefoundry.example", subject="Five new typefaces: new releases this week",
                          preview="Our label of the month, a new track of letterforms", bulk=True, bucket="newsletters",
                          message_id=None, mailbox_id=1, to_addrs=())
    got = scope_run(site, "nora.test@gmail.com", lambda s: s.sorter().bucket_for(row))
    assert got != "music"


def test_a15_the_music_set_brings_music_industry_and_undo_removes_it(site):
    c = site.login("nora.test@gmail.com")
    assert "Music industry" not in _names(site, "nora.test@gmail.com")
    assert site.post(c, "/start/apply", {"pack": "creative"}).status_code == 303
    assert "Music industry" in _names(site, "nora.test@gmail.com")
    run = scope_run(site, "nora.test@gmail.com", lambda s: s.pack_runs()[0].id)
    site.post(c, f"/start/runs/{run}/undo")
    assert "Music industry" not in _names(site, "nora.test@gmail.com")


def test_a15_an_older_account_keeps_music_industry(site):
    old_account(site, "old.test@example.com")
    names = _names(site, "old.test@example.com")
    assert "Music industry" in names and len(names) == 9


# --- a16 ---------------------------------------------------------------------------------------

def test_a16_the_digest_after_connect_says_connected(site):
    c = site.login("nora.test@gmail.com")
    assert c.get("/m/api/digest?connected=1").json()["connected"] is True
    assert c.get("/m/api/digest").json()["connected"] is False
    assert "Connected. Reading your mail, this can take a minute." in c.get("/static/m/digest.js").text
    site.add_mailbox(c)
    assert "Connected." in c.get("/?connected=1").text


# --- rule 32: an account made before this change sees no change ----------------------------------

def test_rule32_an_older_account_is_unchanged_by_everything_in_this_change(site):
    c = old_account(site, "old.test@example.com")
    u0 = user_of(site, "old.test@example.com")
    before = dict(me=u0.morning_enabled, t=u0.morning_time, tz=u0.timezone,
                  cats=_names(site, "old.test@example.com"))
    with site.factory() as db:
        row = db.scalar(select(UserPref).where(UserPref.user_id == u0.id))
        raw_before = row.data if row else None
    assert before["me"] is True and before["tz"] == "UTC"                  # the old default stays
    prefs_before = scope_run(site, "old.test@example.com", lambda s: s.prefs())
    for path in ("/", "/m/today", "/getting-started", "/mailboxes/new", "/settings", "/help", "/start"):
        assert c.get(path).status_code == 200, path
    assert "start-card" not in c.get("/m/today").text and "start-card" not in c.get("/").text
    u1 = user_of(site, "old.test@example.com")
    assert (u1.morning_enabled, u1.morning_time, u1.timezone) == (True, "08:00", "UTC")
    assert _names(site, "old.test@example.com") == before["cats"] and "Music industry" in before["cats"]
    assert scope_run(site, "old.test@example.com", lambda s: s.prefs()) == prefs_before
    assert "start" not in prefs_before
    with site.factory() as db:
        row = db.scalar(select(UserPref).where(UserPref.user_id == u0.id))
        assert (row.data if row else None) == raw_before                   # not even a stored byte moved
    # A second sign-in of that account does not turn it into a "new" one either.
    site.login("old.test@example.com")
    assert user_of(site, "old.test@example.com").morning_enabled is True
    assert "start" not in scope_run(site, "old.test@example.com", lambda s: s.prefs())


def test_rule32_resetting_words_keeps_the_getting_started_state(site):
    c = site.login("nora.test@gmail.com")
    site.post(c, "/getting-started/close", {})
    scope_run(site, "nora.test@gmail.com", lambda s: s.reset_prefs())
    assert scope_run(site, "nora.test@gmail.com", lambda s: s.prefs()["start"]["closed"]) is True


# --- a5: a work address at Google or Microsoft opens that form ---------------------------------

import json as _json   # noqa: E402

from mailroom_web import domainlookup   # noqa: E402


class FakeNet:
    """A fake transport: records every URL asked, answers from a table. Never touches the network."""

    def __init__(self, mx=None, ispdb=None):
        self.mx, self.ispdb, self.calls = mx or {}, ispdb or {}, []

    def __call__(self, url, headers, timeout):
        self.calls.append((url, dict(headers), timeout))
        import urllib.parse as up
        parts = up.urlsplit(url)
        q = up.parse_qs(parts.query)
        if parts.netloc == "cloudflare-dns.com":
            hosts = self.mx.get(q["name"][0])
            if hosts is None:
                return b'{"Status":3}'
            return _json.dumps({"Status": 0, "Answer": [{"name": q["name"][0], "type": 15, "data": f"10 {h}."} for h in hosts]}).encode()
        if parts.netloc == "autoconfig.thunderbird.net":
            return self.ispdb.get(parts.path.rsplit("/", 1)[-1])
        raise AssertionError("a request to a host that is not on the fixed list: " + url)


ISPDB_XML = b"""<?xml version="1.0"?><clientConfig><emailProvider id="studio-host.example">
<incomingServer type="imap"><hostname>imap.studio-host.example</hostname><port>993</port><socketType>SSL</socketType></incomingServer>
<outgoingServer type="smtp"><hostname>smtp.studio-host.example</hostname><port>465</port><socketType>SSL</socketType></outgoingServer>
</emailProvider></clientConfig>"""


def _lookup_site(net, **kw):
    from tests.conftest import Site
    domainlookup.clear_cache()
    return Site(lookup_http=net, domain_lookup=True, **kw)


def test_a5_google_workspace_domain_opens_the_gmail_form():
    net = FakeNet(mx={"studio-vale.example": ["aspmx.l.google.com", "alt1.aspmx.l.google.com"]})
    s = _lookup_site(net)
    c = s.login("nora.test@studio-vale.example")
    page = c.get("/mailboxes/new").text
    assert 'value="nora.test@studio-vale.example"' in page and "imap.gmail.com" in page and "apppasswords" in page
    # only the domain left the server, to the one fixed resolver
    assert len(net.calls) == 1 and net.calls[0][0].startswith("https://cloudflare-dns.com/dns-query?")
    assert "studio-vale.example" in net.calls[0][0] and "nora" not in net.calls[0][0]
    assert all("nora" not in str(x) for x in net.calls)


def test_a5_microsoft_365_domain_opens_microsoft_only_when_the_key_is_set():
    mx = {"vale-works.example": ["vale-works-example.mail.protection.outlook.com"]}

    class FakeMs:
        pass
    s = _lookup_site(FakeNet(mx=mx), ms=FakeMs())
    page = s.login("sam.test@vale-works.example").get("/mailboxes/new").text
    assert "Sign in with Microsoft" in page
    s2 = _lookup_site(FakeNet(mx=mx))                                    # no Microsoft key: today's form
    page2 = s2.login("sam.test@vale-works.example").get("/mailboxes/new").text
    assert "Sign in with Microsoft" not in page2 and 'name="imap_host"' in page2


def test_a5_other_hosts_get_the_servers_they_publish():
    net = FakeNet(mx={"studio-host.example": ["mx1.studio-host.example"]}, ispdb={"studio-host.example": ISPDB_XML})
    s = _lookup_site(net)
    c = s.login("pat.test@studio-host.example")
    page = c.get("/mailboxes/new").text
    assert 'value="imap.studio-host.example"' in page and 'value="smtp.studio-host.example"' in page
    assert 'value="465"' in page
    urls = [x[0] for x in net.calls]
    assert urls[-1] == "https://autoconfig.thunderbird.net/v1.1/studio-host.example"
    assert not any("mx1.studio-host.example" in u or "autoconfig.studio-host" in u for u in urls)   # never a host the domain controls


def test_a5_typed_address_on_the_other_address_page_is_looked_up_too():
    net = FakeNet(mx={"studio-vale.example": ["aspmx.l.google.com"]})
    s = _lookup_site(net)
    c = s.login("nora.test@gmail.com")
    r = s.post(c, "/mailboxes/new", {"email": "kim.test@studio-vale.example"})
    assert "imap.gmail.com" in r.text and 'value="kim.test@studio-vale.example"' in r.text


def test_a5_failure_or_unknown_falls_back_to_todays_form():
    for net in (FakeNet(), FakeNet(mx={"studio-vale.example": ["mail.studio-vale.example"]}),
                lambda url, headers, timeout: None,
                lambda url, headers, timeout: (_ for _ in ()).throw(TimeoutError())):
        s = _lookup_site(net)
        page = s.login("nora.test@studio-vale.example").get("/mailboxes/new").text
        assert 'value="nora.test@studio-vale.example"' in page and 'name="password"' in page and 'id="imap_host"' not in page and "imap.gmail.com" not in page


def test_a5_private_and_local_names_are_never_asked_about():
    for bad in ("localhost", "10.0.0.1", "192.168.1.5", "intranet.local", "mail.internal", "nodot", "a b.example",
                "x/y.example", "[::1]", "", "user@evil.example"):
        assert domainlookup.clean_domain(bad) is None, bad
    net = FakeNet()
    for bad in ("localhost", "10.0.0.1", "box.local"):
        assert domainlookup.lookup(bad, net) is None
    assert net.calls == []


def test_a5_published_servers_that_are_private_or_odd_are_refused():
    for host in ("127.0.0.1", "10.1.2.3", "imap.corp.local", "localhost", "%EMAILDOMAIN%", "imap"):
        xml = ISPDB_XML.replace(b"imap.studio-host.example", host.encode())
        assert domainlookup.parse_ispdb(xml) is None, host
    assert domainlookup.parse_ispdb(b"<!DOCTYPE x [<!ENTITY a 'b'>]><clientConfig/>") is None
    assert domainlookup.parse_ispdb(ISPDB_XML.replace(b"SSL", b"plain")) is None
    assert domainlookup.parse_ispdb(b"x" * 40000) is None


def test_a5_mx_decision_matches_whole_suffixes_only():
    assert domainlookup.provider_from_mx(["aspmx.l.google.com"]) == "gmail"
    assert domainlookup.provider_from_mx(["aspmx.l.google.com.evil.example"]) is None
    assert domainlookup.provider_from_mx(["evilgoogle.com"]) is None
    assert domainlookup.provider_from_mx(["x.mail.protection.outlook.com"]) == "microsoft"


def test_a5_the_real_transport_only_talks_https_to_the_two_fixed_hosts(monkeypatch):
    import urllib.request
    seen = []
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", lambda *a, **k: seen.append(a) or (_ for _ in ()).throw(OSError()))
    for url in ("http://cloudflare-dns.com/dns-query?name=x.example", "https://studio-vale.example/.well-known/x",
                "https://autoconfig.studio-vale.example/mail/config-v1.1.xml", "https://cloudflare-dns.com@evil.example/x",
                "https://cloudflare-dns.com:8443/x", "ftp://autoconfig.thunderbird.net/x"):
        assert domainlookup.real_transport(url, {}, 1) is None, url
    assert seen == []                                   # none of them was even attempted
    assert domainlookup.real_transport("https://autoconfig.thunderbird.net/v1.1/x.example", {}, 1) is None   # attempted (stubbed to fail)
    assert len(seen) == 1


def test_a5_a_hanging_lookup_cannot_hold_the_page_past_its_budget():
    # the transport is told the time it has; a slow first answer leaves no time for the second call
    clock = [0.0]

    def slow(url, headers, timeout):
        assert timeout <= domainlookup.BUDGET
        clock[0] += 5
        return None
    domainlookup.clear_cache()
    assert domainlookup.lookup("studio-slow.example", slow, now=lambda: clock[0]) is None
    assert domainlookup.BUDGET <= 2.5


def test_a5_tests_never_use_the_network_by_default(site):
    assert site.settings.domain_lookup is False          # make_settings switches it off
    c = site.login("nora.test@studio-vale.example")
    assert 'name="imap_host"' in c.get("/mailboxes/new").text


def test_a5_the_lookup_is_named_in_the_privacy_text(site):
    t = site.client().get("/privacy").text
    assert "cloudflare-dns.com" in t and "autoconfig.thunderbird.net" in t and "only the domain" in t.lower()


# --- a13 (app part): "Start the free beta"; the codes and the links already mailed still work ------

import re as _re   # noqa: E402

from mailroom_web import beta, payments   # noqa: E402
from tests.conftest import Site   # noqa: E402

BANNED = ("invite", "waitlist", "not open yet")


def _words_free(text):
    low = _re.sub(r"<[^>]+>", " ", text).lower()          # the words people read, not attribute names like name="invite_code"
    return [w for w in BANNED if w in low]


def _invite_site():
    return Site(signup_mode="invite")


def test_a13_pages_say_buy_and_start_key_not_invite_or_waitlist():
    s = _invite_site()
    c = s.client()
    page = c.get("/join").text
    assert "Start Mailroom" in page and "Start key" in page and 'href="/buy"' in page and _words_free(page) == []
    # a new address with no key: the page after the link, with and without a ticket
    s.post(c, "/login", {"email": "kim.test@example.com"})
    token = _re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    r = s.post(c, "/auth/verify", {"token": token})
    assert r.status_code == 200 and "Buy Mailroom" in r.text and _words_free(r.text) == []
    wrong = s.post(c, "/auth/invite", {"ticket": _re.search(r'name="ticket" value="([^"]+)"', r.text).group(1), "invite_code": "nope"})
    assert wrong.status_code == 400 and "start key did not work" in wrong.text and _words_free(wrong.text) == []


def test_a13_mails_use_the_new_words():
    class S:
        base_url = "https://mail.example"
    for subject, body in (beta.invite_mail(S, "KEY123", "https://mail.example/auth/welcome?token=t"),
                          beta.waitlist_mail(S, "KEY123", "https://mail.example/auth/welcome?token=t")):
        assert "KEY123" in body and "start key" in body.lower()
        assert _words_free(subject) == [] and _words_free(body) == [], (subject, _words_free(body))


def test_a13_a_mailed_join_link_with_its_code_still_works_and_the_code_stays_out_of_sight():
    s = _invite_site()
    with s.factory() as db:
        code = payments.new_invite_codes(db, 1)[0]
    c = s.client()
    page = c.get(f"/join?code={code}").text
    assert f'type="hidden" name="invite_code" value="{code}"' in page and "Start key" not in page
    r = s.post(c, "/login", {"email": "kim.test@example.com", "invite_code": code, "form": "join"})
    token = _re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    assert s.post(c, "/auth/verify", {"token": token}).status_code == 303          # the account is made, as before


def test_a13_a_wrong_code_on_the_join_page_shows_the_box_again():
    s = _invite_site()
    c = s.client()
    r = s.post(c, "/login", {"email": "kim.test@example.com", "invite_code": "", "form": "join"})
    assert r.status_code in (200, 400)
    page = s.post(c, "/login", {"email": "not an address", "invite_code": "abc123", "form": "join"}).text
    assert 'name="invite_code"' in page and 'type="hidden" name="invite_code"' not in page and "abc123" in page


def test_a13_the_gate_and_the_limit_are_unchanged():
    s = _invite_site()
    c = s.client()
    s.post(c, "/login", {"email": "kim.test@example.com"})
    token = _re.search(r"token=([\w-]+)", s.mailer.outbox[-1]["body"]).group(1)
    s.post(c, "/auth/verify", {"token": token})
    with s.factory() as db:
        assert db.scalar(select(User).where(User.email == "kim.test@example.com")) is None      # no key, no account
    assert s.settings.waitlist_invites_per_day == 50 and s.settings.signup_mode == "invite"


def test_getting_started_morning_step_is_done_when_the_morning_mail_is_on(site):
    from sqlalchemy import select
    from mailroom_web.models import User
    from mailroom_web.tenant import TenantScope
    c = site.login("nora.test@gmail.com")
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "nora.test@gmail.com"))
        scope = TenantScope(db, user, site.settings, site.box)
        step = next(s for s in scope.start_steps() if s["id"] == "morning")
        assert step["done"] is False
        user.morning_enabled = True
        db.commit()
        step = next(s for s in scope.start_steps() if s["id"] == "morning")
        assert step["done"] is True


def test_getting_started_card_is_after_the_needs_you_rows_in_the_scripted_page():
    import pathlib
    js = pathlib.Path("mailroom_web/static/m/digest.js").read_text()
    assert 'list.insertBefore(startCard, nb ? nb.nextSibling : list.firstChild)' in js
    t = pathlib.Path("mailroom_web/templates/m/today.html").read_text()
    assert t.index('id="view-digest"') < t.index("_start_card.html")        # never above the Digest


def test_no_template_promises_digest_shortcuts_and_the_digest_has_a_skip_link(site):
    c = site.login("nora.test@gmail.com")
    for path in ("/", "/m/today", "/help"):
        page = c.get(path).text
        assert "Keys: j and k" not in page and 'aria-label="Keyboard help"' not in page, path
    assert 'id="skipmsg"' in c.get("/m/today").text
