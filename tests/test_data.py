import io
import json
import logging
import re
import zipfile
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import export, exports_mail
from mailroom_web.mailer import ConsoleMailer, MemoryMailer
from mailroom_web.models import (ConversationRule, Mailbox, Message, Outbox, PileRule, Reminder,
                                 SenderRule, Session, User, utcnow)

from .conftest import NOW
from .helpers import make_mailbox

_n = [0]


def add(site, u, mb, direction, addr, name="", subject="S", days=1, to="me@example.com", cc=None):
    _n[0] += 1
    with site.factory() as db:
        db.add(Message(user_id=u, mailbox_id=mb, direction=direction, uid=_n[0], thread_id=f"t{_n[0]}",
                       from_addr=addr if direction == "inbox" else "me@example.com", from_name=name,
                       to_json=json.dumps([{"name": "", "email": to if direction == "inbox" else addr}]),
                       cc_json=json.dumps([{"name": "", "email": c} for c in (cc or [])]),
                       subject=subject, date=utcnow() - timedelta(days=days), preview="PREVIEW-TEXT"))
        db.commit()


def seed(site, email="owner@example.com", username="me@example.com"):
    u, mb = make_mailbox(site, email=email, username=username)
    add(site, u, mb, "inbox", "pat@x.org", name="Pat Doe", subject="Hello there")
    add(site, u, mb, "sent", "pat@x.org", subject="Re: Hello there")
    add(site, u, mb, "inbox", "lee@y.org", name="Lee", subject="Second; one, two")
    with site.factory() as db:
        db.add_all([Reminder(user_id=u, thread_key="t1", message_id=1, remind_on=utcnow() + timedelta(days=2)),
                    PileRule(user_id=u, address="shop@x.org", pile="money"),
                    ConversationRule(user_id=u, thread_key="t3"), SenderRule(user_id=u, address="spam@x.org")])
        db.commit()
    return u, mb


def zip_of(resp):
    assert resp.headers["content-type"] == "application/zip"
    return zipfile.ZipFile(io.BytesIO(resp.content))


def test_export_has_all_files_and_no_message_text(site):
    c = site.login("owner@example.com")
    seed(site)
    z = zip_of(c.get("/data/export.zip"))
    assert set(z.namelist()) == {"contacts.csv", "contacts.vcf", "address_book.csv", "address_book.json", "address_book.vcf", "projects.csv", "projects.json", "boards.json", "preferences.json", "reminders.csv", "corrections.csv", "categories.csv", "categories.json", "tags.csv", "contact_fields.csv",
                                 "needs_no_reply.csv", "conversations.csv", "conversations.json", "README.txt", "feedback.csv", "intake.csv", "unsent_replies.csv"}
    everything = b"".join(z.read(n) for n in z.namelist()).decode()
    assert "PREVIEW-TEXT" not in everything and "imap-pass-xyz" not in everything
    contacts = z.read("contacts.csv").decode()
    assert "Pat Doe,pat@x.org,1,1" in contacts and "lee@y.org" in contacts and "me@example.com" not in contacts
    vcf = z.read("contacts.vcf").decode()
    assert "FN:Pat Doe" in vcf and "EMAIL:pat@x.org" in vcf and vcf.count("BEGIN:VCARD") == 2
    conv = json.loads(z.read("conversations.json"))
    assert len(conv) == 3 and {"date", "direction", "from", "to", "subject", "conversation"} <= set(conv[0])
    assert "Second; one, two" in z.read("conversations.csv").decode()          # csv quoting
    assert "shop@x.org,Money & admin" in z.read("corrections.csv").decode()
    rules = z.read("needs_no_reply.csv").decode()
    assert "spam@x.org" in rules and "conversation,t3" in rules
    assert "t1" in z.read("reminders.csv").decode()


def test_export_only_holds_the_users_own_data(site):
    ca = site.login("a@example.com")
    cb = site.login("b@example.com")
    seed(site, "a@example.com", "a@a.org")
    u2, mb2 = make_mailbox(site, email="b@example.com", username="b@b.org")
    add(site, u2, mb2, "inbox", "zed@z.org", subject="B-ONLY", to="b@b.org")
    za = b"".join(zip_of(ca.get("/data/export.zip")).read(n) for n in zip_of(ca.get("/data/export.zip")).namelist()).decode()
    zb = b"".join(zip_of(cb.get("/data/export.zip")).read(n) for n in zip_of(cb.get("/data/export.zip")).namelist()).decode()
    assert "B-ONLY" not in za and "pat@x.org" not in zb and "B-ONLY" in zb


def test_export_needs_sign_in(site):
    c = site.client()
    assert c.get("/data/export.zip").status_code == 303 and c.get("/data").status_code == 303


def test_download_link_is_signed_expires_and_needs_the_right_user(site):
    c = site.login("a@example.com")
    cb = site.login("b@example.com")
    seed(site, "a@example.com", "a@a.org")
    with site.factory() as db:
        uid = db.scalar(select(User).where(User.email == "a@example.com")).id
    url = export.download_url(site.settings, uid, utcnow()).replace("http://testserver", "")
    assert c.get(url).status_code == 200
    assert cb.get(url).status_code == 404                              # someone else's link
    assert c.get(url.replace("t=", "t=00")).status_code == 404
    assert c.get("/data/download?e=1&t=x").status_code == 404
    old = export.download_url(site.settings, uid, utcnow() - timedelta(days=8)).replace("http://testserver", "")
    assert c.get(old).status_code == 404                               # expired
    assert c.get("/data/download?e=%C3%A9&t=%C3%A9").status_code == 404
    anon = site.client()
    r = anon.get(url)
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=")   # sign in first


def test_monthly_mail_holds_only_a_link_once_a_month(site, monkeypatch):
    u, mb = seed(site)
    mailer = MemoryMailer()
    assert exports_mail.send_monthly(site.factory, site.settings, mailer, NOW) == 0     # off by default
    c = site.login("owner@example.com")
    site.post(c, "/data/monthly", {"monthly": "yes"})
    assert exports_mail.send_monthly(site.factory, site.settings, mailer, NOW) == 1
    assert exports_mail.send_monthly(site.factory, site.settings, mailer, NOW + timedelta(days=2)) == 0
    assert exports_mail.send_monthly(site.factory, site.settings, mailer, NOW + timedelta(days=32)) == 1
    body = mailer.outbox[0]["body"]
    assert "/data/download?e=" in body and "7 days" in body
    assert "pat@x.org" not in body and "Hello there" not in body and "PREVIEW" not in body
    m = re.search(r"http://testserver(/data/download\?\S+)", body).group(1)
    # The mail was "sent" at the fixed NOW, so it is opened by the same clock (the real one is long past its 7 days).
    monkeypatch.setattr("mailroom_web.app.utcnow", lambda: NOW + timedelta(days=6))
    assert c.get(m).status_code == 200
    monkeypatch.setattr("mailroom_web.app.utcnow", lambda: NOW + timedelta(days=8))
    assert c.get(m).status_code == 404                                        # and it does stop working


def test_console_backend_never_prints_the_export_link(site, caplog):
    seed(site)
    c = site.login("owner@example.com")
    site.post(c, "/data/monthly", {"monthly": "yes"})
    caplog.set_level(logging.DEBUG)
    exports_mail.send_monthly(site.factory, site.settings, ConsoleMailer(), NOW)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "/data/download" not in text and "owner@example.com" not in text and "DEV MAIL" not in text


def test_delete_everything_really_deletes_and_only_this_user(site):
    ca = site.login("a@example.com")
    cb = site.login("b@example.com")
    ua, mba = seed(site, "a@example.com", "a@a.org")
    ub, mbb = seed(site, "b@example.com", "b@b.org")
    with site.factory() as db:
        db.add(Outbox(user_id=ua, mailbox_id=mba, status="sent", send_after=utcnow()))
        db.commit()
    assert site.post(ca, "/data/delete", {"confirm": "nope"}).status_code == 400
    with site.factory() as db:
        assert db.get(User, ua) is not None
    r = site.post(ca, "/data/delete", {"confirm": "Delete"})
    assert r.status_code == 200 and "Everything is deleted" in r.text and "17 December" not in "" and "days" in r.text
    with site.factory() as db:
        for model in (User, Mailbox, Message, Outbox, Reminder, PileRule, ConversationRule, SenderRule, Session):
            col = model.id if model is User else model.user_id
            assert db.scalars(select(model).where(col == ua)).all() == [], model
        assert db.scalars(select(Message).where(Message.user_id == ub)).all()            # B untouched
        assert db.get(User, ub) is not None
    assert ca.get("/").status_code == 303                                                 # signed out
    assert cb.get("/").status_code == 200


def test_delete_states_the_backup_date_and_needs_csrf(site):
    c = site.login("a@example.com")
    assert c.get("/data").headers["location"] == "/settings?page=data"      # Your data is a page of the Settings popup
    page = c.get("/settings?page=data").text
    assert "30 days" in page and "Type delete to confirm" in page
    assert c.post("/data/delete", data={"confirm": "delete"}).status_code == 403


def test_change_journal_lists_sent_replies_without_text(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    with site.factory() as db:
        db.add(Outbox(user_id=u, mailbox_id=mb, status="sent", send_after=utcnow(), sent_at=utcnow(),
                      to_count=2, cc_count=1, body_len=120, filed=True, body_hash="h"))
        db.add(Outbox(user_id=u, mailbox_id=mb, status="cancelled", send_after=utcnow(), cancelled_at=utcnow()))
        db.commit()
    page = c.get("/data/changes").text
    assert "Sent" in page and "Undone" in page and "copy filed in Sent" in page and "2 to, 1 copied" in page
    assert "never" in page.lower() or "Nothing else" in page
    other = site.login("b@example.com")
    assert "2 to, 1 copied" not in other.get("/data/changes").text
    assert "has not changed anything" in other.get("/data/changes").text


def test_old_database_gets_the_export_columns(tmp_path):
    from sqlalchemy import text
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/old.db"
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).begin() as c:
        for col in ("export_monthly", "export_last"):
            c.execute(text(f"ALTER TABLE users DROP COLUMN {col}"))
        c.execute(text("INSERT INTO users (id,email,created_at) VALUES (1,'u@x','2026-01-01')"))
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).connect() as c:
        assert tuple(c.execute(text("select export_monthly from users")).one()) == (0,)


def test_csv_cells_that_look_like_formulas_are_defused(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "evil@x.org", name='=cmd|"/c calc"!A1', subject='=HYPERLINK("http://evil/","open")')
    add(site, u, mb, "inbox", "e2@x.org", name="+1", subject="@SUM(A1)")
    z = zip_of(c.get("/data/export.zip"))
    import csv as _csv
    for name in ("conversations.csv", "contacts.csv"):
        rows = list(_csv.reader(io.StringIO(z.read(name).decode())))[1:]
        for row in rows:
            for cell in row:
                assert cell[:1] not in ("=", "+", "-", "@"), (name, cell)
    assert "'=HYPERLINK" in z.read("conversations.csv").decode()


def test_vcard_cannot_be_injected_through_a_name():
    out = export._vcard_escape("a\rEMAIL:x@y\nTEL:1")
    assert "\r" not in out and "\n" not in out and "\\;" in export._vcard_escape("a;b")


def test_odd_unicode_digits_in_the_link_are_a_404_not_a_500(site):
    c = site.login("a@example.com")
    assert c.get("/data/download?e=%C2%B2&t=a").status_code == 404
    assert export.link_ok("k" * 20, 1, "\u00b2", "a", utcnow()) is False


def test_delete_also_removes_the_sign_in_link_rows_of_the_address(site):
    from mailroom_web.models import LoginToken
    c = site.login("a@example.com")
    with site.factory() as db:
        assert db.scalars(select(LoginToken).where(LoginToken.email == "a@example.com")).all()
    site.post(c, "/data/delete", {"confirm": "delete"})
    with site.factory() as db:
        assert db.scalars(select(LoginToken).where(LoginToken.email == "a@example.com")).all() == []
