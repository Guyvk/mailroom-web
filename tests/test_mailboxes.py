import re

import pytest
from sqlalchemy import select, text

from mailroom_web.models import Mailbox
from .helpers import first, first_id, rows, the  # noqa: F401
from mailroom_web.security import DecryptError, SecretBox

PW = "s3cret-pass"


def test_encryption_round_trip_and_binding():
    box = SecretBox("k" * 32)
    enc = box.encrypt("hunter2", 5)
    assert "hunter2" not in enc
    assert box.decrypt(enc, 5) == "hunter2"
    assert box.encrypt("hunter2", 5) != enc            # fresh nonce each time
    with pytest.raises(DecryptError):
        box.decrypt(enc, 6)                             # another owner
    with pytest.raises(DecryptError):
        SecretBox("z" * 32).decrypt(enc, 5)             # another key
    with pytest.raises(DecryptError):
        box.decrypt(enc[:-3] + "AAA", 5)                # tampered


def test_add_mailbox_encrypts_at_rest(site):
    c = site.login("a@example.com")
    r = site.add_mailbox(c)
    assert r.status_code == 303
    with site.factory() as db:
        mb = db.scalar(select(Mailbox))
        assert mb.password_enc != PW and PW not in mb.password_enc
        assert site.box.decrypt(mb.password_enc, mb.user_id) == PW
        raw = db.execute(text("select * from mailboxes")).fetchall()
        assert PW not in repr(raw)


def test_password_never_sent_back(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb_id = db.scalar(select(Mailbox.id))
    pages = [c.get("/mailboxes"), c.get(f"/mailboxes/{mb_id}/edit"), c.get("/")]
    for p in pages:
        assert PW not in p.text
    edit = pages[1].text
    assert f"Set ({len(PW)} characters)" in edit
    assert 'type="password"' in edit and 'value="s3cret' not in edit
    # a failed edit re-renders the form and still does not echo it
    r = site.post(c, f"/mailboxes/{mb_id}", {"label": "x", "imap_host": "", "username": "",
                                              "imap_port": "993", "password": "typed-secret-9"})
    assert r.status_code == 400 and "typed-secret-9" not in r.text
    # and a failed add
    r = site.add_mailbox(c, imap_host="", password="another-secret-7")
    assert r.status_code == 400 and "another-secret-7" not in r.text


def test_edit_keeps_password_when_box_empty_and_replaces_when_typed(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb = db.scalar(select(Mailbox)); mb_id, uid = mb.id, mb.user_id
    base = dict(label="Renamed", imap_host="imap.example.com", imap_port="993",
                username="me@example.com", smtp_host="", smtp_port="587")
    assert site.post(c, f"/mailboxes/{mb_id}", dict(base, password="")).status_code == 303
    with site.factory() as db:
        mb = db.get(Mailbox, mb_id)
        assert mb.label == "Renamed" and site.box.decrypt(mb.password_enc, uid) == PW
    site.post(c, f"/mailboxes/{mb_id}", dict(base, password="brand-new"))
    with site.factory() as db:
        mb = db.get(Mailbox, mb_id)
        assert site.box.decrypt(mb.password_enc, uid) == "brand-new" and mb.password_len == 9


def test_remove_mailbox(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb_id = db.scalar(select(Mailbox.id))
    assert site.post(c, f"/mailboxes/{mb_id}/delete").status_code == 303
    with site.factory() as db:
        assert db.scalar(select(Mailbox.id)) is None


def test_test_connection_uses_what_is_typed_before_saving(site):
    c = site.login("a@example.com")
    r = site.post(c, "/mailboxes/test", dict(imap_host="IMAP.Test.org", imap_port="993",
                                              username="u@test.org", password="typed",
                                              smtp_host="smtp.test.org", smtp_port="465"))
    assert r.json() == {"ok": True, "message": "Incoming mail works."}
    p = site.tested[-1]
    assert (p["imap_host"], p["imap_port"], p["password"], p["smtp_port"]) == \
        ("imap.test.org", 993, "typed", 465)
    with site.factory() as db:
        assert db.scalar(select(Mailbox.id)) is None       # nothing saved
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = site.post(c, "/mailboxes/test", dict(imap_host="h", username="u", password="x"))
    assert r.json()["ok"] is False


def test_test_connection_on_edit_uses_saved_password_when_empty(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb_id = db.scalar(select(Mailbox.id))
    r = site.post(c, "/mailboxes/test", dict(mailbox_id=str(mb_id), imap_host="imap.example.com",
                                              username="me@example.com", password=""))
    assert r.json()["ok"] is True and site.tested[-1]["password"] == PW
    assert PW not in r.text


def test_limit_of_six_mailboxes_enforced_server_side(site):
    c = site.login("a@example.com")
    for i in range(6):
        assert site.add_mailbox(c, username=f"u{i}@example.com").status_code == 303
    r = site.add_mailbox(c, username="u8@example.com")
    assert r.status_code == 400 and "up to 6" in r.text
    with site.factory() as db:
        assert len(list(db.scalars(select(Mailbox)))) == 6
    # the limit is per user
    other = site.login("b@example.com")
    assert site.add_mailbox(other).status_code == 303
    # removing one frees a slot
    with site.factory() as db:
        first = the(db, Mailbox, username="u0@example.com").id
    site.post(c, f"/mailboxes/{first}/delete")
    assert site.add_mailbox(c, username="u7@example.com").status_code == 303


def test_validation_errors(site):
    c = site.login("a@example.com")
    assert site.add_mailbox(c, imap_port="abc").status_code == 400
    assert site.add_mailbox(c, imap_port="70000").status_code == 400
    assert site.add_mailbox(c, password="").status_code == 400


def test_sync_now_marks_request(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb = db.scalar(select(Mailbox)); mb.sync_requested = False; db.commit(); mb_id = mb.id
    assert site.post(c, f"/mailboxes/{mb_id}/sync").status_code == 303
    with site.factory() as db:
        assert db.get(Mailbox, mb_id).sync_requested is True


def test_last_error_is_shown(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb = db.scalar(select(Mailbox)); mb.last_error = "the server rejected the login"; db.commit()
    for url in ("/settings?page=mailboxes", "/"):                 # b3: plain words and a next step, never the server's own text
        page = c.get(url).text
        assert "the server rejected the login" not in page and "enter the password again" in page


def test_provider_pages_link_to_the_setup_pages(site):
    c = site.login("links@example.com")
    for path, url in [("/mailboxes/new/gmail", "https://accounts.google.com/AccountChooser?continue=https://myaccount.google.com/apppasswords"),
                      ("/mailboxes/new/icloud", "https://account.apple.com"),
                      ("/mailboxes/new/yahoo", "https://login.yahoo.com/myaccount/security/app-password"),
                      ("/mailboxes/new/fastmail", "https://app.fastmail.com/settings/security"),
                      ("/help/connect/gmail", "https://support.google.com/accounts/answer/185833")]:
        r = c.get(path)
        assert r.status_code == 200, path
        assert f'href="{url}" target="_blank" rel="noopener noreferrer"' in r.text, path


def test_the_mailbox_form_has_a_test_connection_button_that_posts_what_is_typed(site):
    c = site.login("a@example.com")
    site.add_mailbox(c)
    with site.factory() as db:
        mb_id = db.scalar(select(Mailbox.id))
    form = c.get(f"/mailboxes/{mb_id}/edit").text
    assert 'id="mailbox-test"' in form and "Test connection" in form and 'data-url="/mailboxes/test"' in form
    js = open("mailroom_web/static/app.js").read()
    assert "mailbox-test" in js and "Tested as typed; nothing was saved." in js


def test_spaces_are_stripped_from_gmail_icloud_yahoo_fastmail_app_passwords_only(site):
    c = site.login("a@example.com")
    for host in ("imap.gmail.com", "imap.mail.me.com", "imap.mail.yahoo.com", "imap.fastmail.com"):
        r = site.post(c, "/mailboxes/test", dict(imap_host=host, username="u@test.org", password="abcd efgh  ijkl\tmnop"))
        assert r.json()["ok"] is True and site.tested[-1]["password"] == "abcdefghijklmnop", host
    site.post(c, "/mailboxes/test", dict(imap_host="imap.other.org", username="u@test.org", password="abcd efgh"))
    assert site.tested[-1]["password"] == "abcd efgh"              # any other provider: exactly as typed
    r = site.post(c, "/mailboxes", dict(label="G", imap_host="imap.gmail.com", imap_port="993", username="g@gmail.com",
                                        password="abcd efgh ijkl mnop", smtp_host="smtp.gmail.com", smtp_port="587"))
    assert r.status_code == 303 and site.tested[-1]["password"] == "abcdefghijklmnop"
    with site.factory() as db:
        mb_id = db.scalar(select(Mailbox.id))
    from mailroom_web.tenant import TenantScope
    from mailroom_web.models import User
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "a@example.com"))
        assert TenantScope(db, user, site.settings, site.box).saved_password(mb_id) == "abcdefghijklmnop"
