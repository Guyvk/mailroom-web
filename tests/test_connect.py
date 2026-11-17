import pytest

from mailroom_web import providers


@pytest.mark.parametrize("email,key", [
    ("a@gmail.com", "gmail"), ("a@googlemail.com", "gmail"), ("a@icloud.com", "icloud"),
    ("a@me.com", "icloud"), ("a@yahoo.co.uk", "yahoo"), ("a@ymail.com", "yahoo"),
    ("a@fastmail.com", "fastmail"), ("a@outlook.com", "microsoft"),
    ("a@hotmail.nl", "microsoft"), ("a@live.com", "microsoft"),
    ("a@mydomain.studio", "other"), ("nonsense", "other"), ("", "other")])
def test_detect_provider(email, key):
    assert providers.detect(email) == key


def test_chooser_lists_all_providers_and_states_what_an_app_password_does(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new").text
    for name in ("Gmail", "iCloud Mail", "Yahoo Mail", "Fastmail", "own domain",
                 "Outlook, Hotmail or Microsoft 365"):
        assert name in page
    assert "opens your whole mailbox" in page and "encrypted" in page


def test_email_on_the_chooser_goes_to_its_provider_with_the_address_filled_in(site):
    c = site.login("a@example.com")
    r = c.get("/mailboxes/new?email=pat%40gmail.com")
    assert r.status_code == 303 and r.headers["location"].startswith("/mailboxes/new/gmail?")
    page = c.get(r.headers["location"]).text
    assert 'value="pat@gmail.com"' in page and 'value="imap.gmail.com"' in page
    assert 'value="smtp.gmail.com"' in page and "myaccount.google.com/apppasswords" in page
    assert "opens your whole mailbox" in page


@pytest.mark.parametrize("key,imap,smtp,port", [
    ("gmail", "imap.gmail.com", "smtp.gmail.com", "587"),
    ("icloud", "imap.mail.me.com", "smtp.mail.me.com", "587"),
    ("yahoo", "imap.mail.yahoo.com", "smtp.mail.yahoo.com", "465"),
    ("fastmail", "imap.fastmail.com", "smtp.fastmail.com", "465")])
def test_each_provider_page_has_steps_and_filled_in_hosts(site, key, imap, smtp, port):
    c = site.login("a@example.com")
    page = c.get(f"/mailboxes/new/{key}").text
    assert f'value="{imap}"' in page and f'value="{smtp}"' in page
    assert f'name="smtp_port" inputmode="numeric" value="{port}"' in page
    assert "<ol" in page and "Test connection" in page and 'name="password"' in page


def test_other_provider_leaves_hosts_empty_and_unknown_provider_is_404(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/other").text
    assert "IMAP settings" in page and 'name="password"' in page
    assert c.get("/mailboxes/new/nope").status_code == 404


def test_microsoft_shows_sign_in_instead_of_a_password_box(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/microsoft").text
    assert "Sign in with Microsoft" in page and 'name="password"' not in page
    assert "Test connection" not in page


def test_microsoft_hosts_are_refused_on_save(site):
    c = site.login("a@example.com")
    r = site.add_mailbox(c, imap_host="outlook.office365.com", username="a@corp.com")
    assert r.status_code == 400 and "Sign in with Microsoft" in r.text
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        assert db.scalars(select(Mailbox)).all() == []


def test_failed_test_shows_plain_words_not_server_text(site):
    c = site.login("a@example.com")
    data = dict(label="x", imap_host="imap.example.com", imap_port="993",
                username="me@example.com", password="pw", smtp_host="", smtp_port="587")
    cases = [
        ("Incoming mail: the server rejected the login (AUTHENTICATIONFAILED me@example.com)",
         "app password"),
        ("Incoming mail: cannot find a server called imap.exmple.com", "How it is spelled".lower()),
        ("Incoming mail: could not connect to imap.example.com:993 (timed out)", "port 993"),
        ("Incoming mail works, but outgoing server smtp.x:587: (535, b'bad')", "outgoing"),
        ("Incoming mail: weird", "That did not work")]
    for raw, expect in cases:
        site.test_result = (False, raw)
        out = site.post(c, "/mailboxes/test", data).json()
        assert out["ok"] is False and expect.lower() in out["message"].lower(), raw
        assert "AUTHENTICATIONFAILED" not in out["message"] and "535" not in out["message"]
    site.test_result = (True, "Incoming mail works.")
    assert site.post(c, "/mailboxes/test", data).json() == {"ok": True, "message": "Incoming mail works."}


def test_saving_goes_straight_to_today_which_refreshes_until_the_first_sync(site):
    c = site.login("a@example.com")
    r = site.add_mailbox(c)
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1"
    page = c.get("/?connected=1").text
    assert "first sync is waiting" in page and 'http-equiv="refresh"' in page
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        assert db.scalars(select(Mailbox)).one().sync_requested is True   # worker picks it up at once


def test_edit_page_also_explains_the_app_password(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    assert "opens your whole mailbox" in c.get("/mailboxes/1/edit").text
