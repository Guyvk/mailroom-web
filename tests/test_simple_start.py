"""The start of the journey, kept simple (audit of 18 Dec): one mailbox is connected once, a refused login
gets advice for that provider, and the form only opens Advanced when the server details are the problem."""
from sqlalchemy import select

from mailroom_web import providers
from mailroom_web.models import Mailbox

from .fakems import with_ms
from .test_microsoft import callback, connect


def boxes(site):
    with site.factory() as db:
        return list(db.scalars(select(Mailbox)))


def test_the_same_mailbox_is_connected_only_once(site):
    c = site.login("a@example.com")
    assert site.add_mailbox(c).status_code == 303
    again = site.add_mailbox(c, username="ME@Example.com", imap_host="IMAP.example.com", label="Twin")
    assert again.status_code == 400 and "already connected" in again.text
    assert len(boxes(site)) == 1
    # another login on the same server is a different mailbox
    assert site.add_mailbox(c, username="other@example.com").status_code == 303
    assert len(boxes(site)) == 2


def test_the_same_mailbox_may_belong_to_two_accounts(site):
    a, b = site.login("a@example.com"), site.login("b@example.com")
    assert site.add_mailbox(a).status_code == 303
    assert site.add_mailbox(b).status_code == 303          # tenant isolation: b never learns that a has it
    assert len(boxes(site)) == 2


def test_a_duplicate_is_refused_before_the_login_is_tested(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    tested = len(site.tested)
    site.add_mailbox(c)
    assert len(site.tested) == tested                      # no second login at the provider for nothing


def test_the_same_microsoft_account_is_not_added_twice():
    site, ms = with_ms()
    c = site.login("a@example.com")
    ms.email = "me@corp.example"
    assert callback(c, connect(site, ms, c)).status_code == 303
    r = callback(c, connect(site, ms, c))
    assert r.status_code == 400 and "already connected" in r.text
    assert len(boxes(site)) == 1


def test_a_refused_login_gets_advice_for_that_provider():
    raw = "Incoming mail: the server rejected the login"
    gmail = providers.plain_error(raw, "imap.gmail.com")
    assert "did not accept that username and password" in gmail and "16 letters" in gmail
    assert "work or school" in gmail
    icloud = providers.plain_error(raw, "imap.mail.me.com")
    assert "iCloud Mail needs an app password" in icloud and "Gmail" not in icloud
    own = providers.plain_error(raw, "mail.my-studio.example")
    assert "did not accept that username and password" in own and "Gmail" not in own
    assert "full email address" in own
    # no server known (a reply's check before sending): the general line, as before
    assert "Gmail, iCloud, Yahoo and Fastmail" in providers.plain_error(raw)


def test_advanced_stays_closed_for_a_refused_login_and_opens_for_server_trouble(site):
    c = site.login("a@example.com")
    gmail = dict(provider="gmail", imap_host="imap.gmail.com", smtp_host="smtp.gmail.com", username="me@gmail.com")
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = site.add_mailbox(c, **gmail)
    assert r.status_code == 400 and "16 letters" in r.text
    assert '<details class="advanced">' in r.text and '<details class="advanced" open>' not in r.text
    r = site.add_mailbox(c, password="", **gmail)
    assert r.status_code == 400 and '<details class="advanced" open>' not in r.text
    site.test_result = (False, "Incoming mail: could not connect to imap.gmail.com:993")
    r = site.add_mailbox(c, **gmail)
    assert r.status_code == 400 and '<details class="advanced" open>' in r.text


def test_the_connect_button_says_it_is_working(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/gmail").text
    assert 'id="mailbox-save" data-busy="Connecting..."' in page
    js = c.get("/static/app.js").text
    assert "mailbox-save" in js and "Press Save to keep it" not in js


def test_the_digest_never_says_all_handled_when_nothing_was_read(site):
    c = site.login("a@example.com")
    js = c.get("/static/m/digest.js").text
    assert "Mailroom could not read your mail." in js and "No mail yet." in js
    assert '" account. "' in js                                  # "across 1 account", not "1 accounts"
    assert "No mailbox yet" in js                                # Fetch new mail without a mailbox is not "Fetched"
    assert "signedOut(r)" in js                                  # an ended session goes to the login page


def test_a_feedback_picture_without_the_tick_is_not_dropped_in_silence(site):
    c = site.login("a@example.com")
    png = b"\\x89PNG\\r\\n\\x1a\\n" + b"0" * 64
    r = site.post(c, "/feedback", {"text": "The button did nothing"}, files={"shot": ("s.png", png, "image/png")})
    assert r.status_code == 400 and "did not tick the box" in r.text and "The button did nothing" in r.text
    r = site.post(c, "/feedback", {"text": "The button did nothing"})
    assert r.status_code == 200 and "did not tick the box" not in r.text
