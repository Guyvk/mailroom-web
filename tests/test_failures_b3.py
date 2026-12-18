"""b3: a mailbox that could not be read is shown in plain words with a next step, never the server's own text."""
import logging

from mailroom_web import providers
from mailroom_web.models import Mailbox

from .helpers import make_mailbox

RAW = "the server rejected the login (b'[AUTHENTICATIONFAILED] Invalid credentials for ann@example.org')"


def _fail(site, email, raw):
    _, mid = make_mailbox(site, email, username="ann@example.org")
    with site.factory() as db:
        db.get(Mailbox, mid).last_error = raw
        db.commit()


def test_plain_sync_error_wording():
    t = providers.plain_sync_error(RAW, "imap.gmail.com")
    assert "app password" in t and t.endswith("Open Mailboxes and enter the password again.")
    assert "AUTHENTICATIONFAILED" not in t and "ann@example.org" not in t
    assert providers.plain_sync_error("The saved password cannot be read. Please enter it again.").endswith(
        "Open Mailboxes and enter the password again.")
    assert "open mailboxes" in providers.plain_sync_error("Unexpected problem while syncing (KeyError).").lower()
    assert "KeyError" not in providers.plain_sync_error("Unexpected problem while syncing (KeyError).")
    assert "ann@example.org" not in providers.plain_sync_error("weird text from ann@example.org BODY secret")
    assert providers.plain_sync_error("") == ""
    assert "Open Mailboxes" in providers.plain_sync_error("could not connect to imap.x.org:993 (timed out)")


def test_digest_today_settings_and_json_show_plain_words(site, caplog):
    c = site.login("owner@example.com")
    _fail(site, "owner@example.com", RAW)
    caplog.set_level(logging.DEBUG)
    for url in ("/", "/settings", "/mailboxes", "/m/api/digest"):
        r = c.get(url)
        assert "AUTHENTICATIONFAILED" not in r.text and "rejected the login" not in r.text, url
        assert "[AUTH" not in r.text
    body = c.get("/m/api/digest").text
    assert "enter the password again" in body
    assert "AUTHENTICATIONFAILED" not in caplog.text and "ann@example.org" not in caplog.text
    assert "enter the password again" in c.get("/settings").text and "enter the password again" in c.get("/").text
