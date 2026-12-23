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


def test_chooser_is_one_box_and_one_button(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new?other=1").text
    assert "Your email address" in page and ">Continue<" in page
    for gone in ("Or pick your provider", "iCloud Mail", "Yahoo Mail", "opens your whole mailbox", "own domain"):
        assert gone not in page
    bad = site.post(c, "/mailboxes/new", {"email": "nope"})
    assert bad.status_code == 400 and "Type your whole email address" in bad.text


def test_email_on_the_chooser_is_posted_and_fills_in_its_provider(site):
    c = site.login("a@example.com")
    r = site.post(c, "/mailboxes/new", {"email": "pat@gmail.com"})
    assert r.status_code == 200                  # rendered directly: no URL carries the address
    page = r.text
    assert 'value="pat@gmail.com"' in page and 'value="imap.gmail.com"' in page      # the address is kept (hidden) ...
    assert 'value="smtp.gmail.com"' in page and "myaccount.google.com/apppasswords?authuser=pat%40gmail.com" in page
    assert 'id="username"' not in page and "Get your code" in page                    # ... and shown as text, not a box
    assert 'method="post" action="/mailboxes/new"' in c.get("/mailboxes/new?other=1").text
    assert c.post("/mailboxes/new", data={"email": "x@gmail.com"}).status_code == 403   # csrf


def test_the_address_never_appears_in_a_url(site):
    c = site.login("a@example.com")
    r = site.post(c, "/mailboxes/new", {"email": "pat@outlook.com"})
    assert "location" not in r.headers and "Connect your Outlook" in r.text
    assert "pat%40" not in str(r.url) and "pat@" not in str(r.url)


@pytest.mark.parametrize("key,imap,smtp,port", [
    ("gmail", "imap.gmail.com", "smtp.gmail.com", "587"),
    ("icloud", "imap.mail.me.com", "smtp.mail.me.com", "587"),
    ("yahoo", "imap.mail.yahoo.com", "smtp.mail.yahoo.com", "465"),
    ("fastmail", "imap.fastmail.com", "smtp.fastmail.com", "465")])
def test_each_provider_page_has_two_steps_and_hidden_filled_in_hosts(site, key, imap, smtp, port):
    c = site.login("a@example.com")
    page = c.get(f"/mailboxes/new/{key}").text
    assert f'type="hidden" name="imap_host" value="{imap}"' in page and f'name="smtp_host" value="{smtp}"' in page
    assert f'name="smtp_port" value="{port}"' in page
    assert 'id="step-get"' in page and 'id="step-code"' in page and 'name="password"' in page
    for gone in ("Test connection", "Advanced", "Cancel", "Connect a different address", "<ol"):
        assert gone not in page


def test_other_provider_asks_for_servers_only_when_none_were_found_and_unknown_provider_is_404(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/other").text
    assert 'name="password"' in page and 'id="imap_host"' not in page and "Test connection" not in page   # address + password
    assert 'id="step-get"' not in page
    found = site.post(c, "/mailboxes/new", {"email": "pat@gmail.com"}).text
    assert 'id="imap_host"' not in found
    assert c.get("/mailboxes/new/nope").status_code == 404


def test_microsoft_shows_sign_in_instead_of_a_password_box(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/microsoft").text
    assert "Connect your Outlook" in page and "Outlook does not work in Mailroom yet" in page
    assert 'name="password"' not in page and "Test connection" not in page


def test_microsoft_hosts_are_refused_on_save(site):
    c = site.login("a@example.com")
    r = site.add_mailbox(c, imap_host="outlook.office365.com", username="a@corp.com")
    assert r.status_code == 400 and "Sign in with Microsoft" in r.text
    for host in ("outlook.office365.com.", "OUTLOOK.com"):
        assert site.add_mailbox(c, imap_host=host).status_code == 400
    assert site.add_mailbox(c, smtp_host="smtp.office365.com").status_code == 400
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        assert db.scalars(select(Mailbox)).all() == []


def test_failed_test_shows_plain_words_not_server_text(site):
    c = site.login("a@example.com")
    data = dict(label="x", imap_host="imap2.example.com", imap_port="993",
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
    assert "Reading your mail" in page and 'http-equiv="refresh"' in page
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        assert db.scalars(select(Mailbox)).one().sync_requested is True   # worker picks it up at once


def test_edit_page_also_explains_the_app_password(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    assert "opens your whole mailbox" in c.get("/mailboxes/1/edit").text


def test_an_already_saved_microsoft_mailbox_can_still_be_edited_and_tested(site):
    from mailroom_web.tenant import TenantScope
    from sqlalchemy import select
    from mailroom_web.models import Mailbox, User
    c = site.login("a@example.com")
    with site.factory() as db:
        user = db.scalar(select(User))
        mb = TenantScope(db, user, site.settings, site.box).create_mailbox(
            label="Old", imap_host="outlook.office365.com", imap_port=993,
            username="a@corp.com", password="pw", smtp_host="", smtp_port=587)
        mb_id = mb.id
    data = dict(label="Renamed", imap_host="outlook.office365.com", imap_port="993",
                username="a@corp.com", password="", smtp_host="", smtp_port="587")
    assert site.post(c, f"/mailboxes/{mb_id}", data).status_code == 303
    assert site.post(c, "/mailboxes/test", dict(data, mailbox_id=str(mb_id))).json()["ok"] is True
    bad = dict(data, imap_port="abc")
    assert "opens your whole mailbox" in site.post(c, f"/mailboxes/{mb_id}", bad).text


# --- slice 26: simplest start ------------------------------------------------

def test_known_provider_shows_the_code_box_and_no_server_boxes(site):
    c = site.login("a@example.com")
    page = c.get("/mailboxes/new/gmail").text
    assert "The 16 letters from Google" in page and 'type="text"' in page and 'name="password"' in page
    for field in ('id="imap_host"', 'id="imap_port"', 'id="smtp_host"', 'id="smtp_port"'):
        assert field not in page
    assert '<details class="advanced"' not in page


def test_a_refused_code_comes_back_on_the_code_screen_with_the_address_kept(site):
    c = site.login("a@example.com")
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = site.add_mailbox(c, imap_host="imap.gmail.com", smtp_host="smtp.gmail.com", username="pat@gmail.com",
                         provider="gmail", label="")
    assert r.status_code == 400
    assert "Google did not accept this code for pat@gmail.com. Often it was made in another Google account." in r.text
    assert "myaccount.google.com/apppasswords?authuser=pat%40gmail.com" in r.text and 'id="imap_host"' not in r.text
    assert 'data-start="code"' in r.text and 'name="username" value="pat@gmail.com"' in r.text


def test_connect_saves_only_when_incoming_mail_works(site):
    c = site.login("a@example.com")
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = site.add_mailbox(c)
    assert r.status_code == 400 and "did not accept that username and password" in r.text
    assert "Reading your mail" not in c.get("/").text and "Add your first mailbox" in c.get("/").text
    site.test_result = (True, "Incoming and outgoing mail both work.")
    r = site.add_mailbox(c)
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1"


def test_when_only_outgoing_fails_it_saves_and_says_replies_are_off(site):
    c = site.login("a@example.com")
    site.test_result = (False, "Incoming mail works, but the outgoing server rejected the login")
    r = site.add_mailbox(c)
    assert r.status_code == 303 and r.headers["location"] == "/?connected=1&replies=off"
    page = c.get(r.headers["location"]).text
    assert "Replies are off for now" in page
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        assert db.scalars(select(Mailbox)).one().smtp_host == ""


def test_editing_checks_the_login_too(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        mid = db.scalars(select(Mailbox)).one().id
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = site.post(c, f"/mailboxes/{mid}", dict(label="x", imap_host="imap2.example.com", imap_port="993",
                                              username="me@example.com", password="", smtp_host="smtp.example.com",
                                              smtp_port="587"))
    assert r.status_code == 400


def test_today_says_reading_with_progress_and_hides_empty_chips_until_history_is_in(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    from datetime import datetime, timezone
    from sqlalchemy import update
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        db.execute(update(Mailbox).values(last_sync_at=datetime.now(timezone.utc), months_read=3))
        db.commit()
    page = c.get("/").text
    assert "Reading your mail" in page and "Work: 3 of 12 months read" in page
    assert "You are done" not in page and 'class="piles"' not in page
    with site.factory() as db:
        db.execute(update(Mailbox).values(months_read=12))
        db.commit()
    page = c.get("/").text
    assert "You are done" in page and "Reading your mail" not in page and 'class="piles"' in page


def test_rename_alone_needs_no_login_and_outgoing_blip_keeps_saved_smtp(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        mid = db.scalars(select(Mailbox)).one().id
    site.tested.clear()
    form = dict(label="Renamed", imap_host="imap.example.com", imap_port="993", username="me@example.com",
                password="", smtp_host="smtp.example.com", smtp_port="587")
    assert site.post(c, f"/mailboxes/{mid}", form).status_code == 303 and site.tested == []
    site.test_result = (False, "Incoming mail works, but timed out")
    r = site.post(c, f"/mailboxes/{mid}", dict(form, password="new-pass-123"))
    assert r.headers["location"] == "/mailboxes?saved=1&replies=off"
    with site.factory() as db:
        assert db.scalars(select(Mailbox)).one().smtp_host == "smtp.example.com"
