"""Slice 67: Mailroom staff cannot see anyone's data. Field encryption at rest with a per-user data key, blind
indexes, the migration of old rows, the staff access log, support access, the admin page, and logs."""
import logging
import os
import re
from pathlib import Path
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, inspect, select, text, update

from mailroom_web import admin, beta, crypto, encrypt_existing, rotate, sync, worker
from mailroom_web.config import Settings
from mailroom_web.models import (AccessLog, Contact, ContactEmail, Feedback, IntakeEntry, Mailbox, Message,
                                 Project, User, UserKey, utcnow)
from mailroom_web.tenant import TenantScope

from .conftest import NOW, SECRET, Site, d, make_settings
from .fakeimap import FakeServer, make_raw

ME = "me@example.com"
SECRETS = ["ZEBRA-SUBJECT-41", "ZEBRA-BODY-42", "zebra.sender@x.org", "Zelda Zebra", "ZEBRA-NOTE-43",
           "ZEBRA-DEAL-44", "ZEBRA-DEALNOTE-45", "Ingrid Intake", "ingrid@guest.example", "ZEBRA-GUESTNOTE-46"]


def server():
    s = FakeServer()
    s.add("INBOX", 1, make_raw("Zelda Zebra <zebra.sender@x.org>", ME, "ZEBRA-SUBJECT-41", "ZEBRA-BODY-42",
                               d(2), "z1@x.org"), d(2))
    s.add("Sent", 1, make_raw(ME, "zebra.sender@x.org", "Re: ZEBRA-SUBJECT-41", "Sure", d(1), "s1@me",
                              in_reply_to="z1@x.org"), d(1), seen=True)
    return s


def strict(site):
    """The app's own session factory without the test reader: exactly what the worker and the admin page get."""
    return site.app.state.session_factory


def full_flow(site, caplog=None):
    """Sync, CRM, project and intake: everything a user does that stores content."""
    c = site.login("owner@example.com")
    site.add_mailbox(c, username=ME)
    with site.factory() as db:
        mb = db.scalar(select(Mailbox))
    assert sync.sync_mailbox(site.factory, mb.id, site.settings, site.box, server().connect, now=NOW)
    assert c.get("/contacts").status_code == 200          # contacts are built from the two-way exchange
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
    assert cid
    r = site.post(c, f"/contacts/{cid}/edit", {"name": "Zelda Zebra", "kind": "person", "notes": "ZEBRA-NOTE-43"})
    assert r.status_code in (200, 303)
    assert site.post(c, "/projects", {"title": "ZEBRA-DEAL-44", "notes": "ZEBRA-DEALNOTE-45"}).status_code in (200, 303)
    r = site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "Guy", "intro": "Hi"})
    assert r.status_code == 303
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        link = TenantScope(db, user, site.settings, site.box).intake_state()["link"].replace("http://testserver", "")
    r = site.client().post(link, data={"name": "Ingrid Intake", "email": "ingrid@guest.example", "phone": "",
                                       "country": "NL", "company": "", "role": "", "note": "ZEBRA-GUESTNOTE-46",
                                       "when": "", "when_date": ""})
    assert r.status_code in (200, 303)
    worker.sweep(site.factory, site.settings, site.box, server().connect, now=NOW, force=True)
    return c


def raw_dump(site) -> str:
    """Every text and blob value of every table, read with plain SQL (what a database copy or backup holds)."""
    eng = site.app.state.session_factory.kw["bind"]
    out = []
    with eng.connect() as conn:
        for table in inspect(eng).get_table_names():
            for row in conn.execute(text(f'SELECT * FROM "{table}"')):
                for v in row:
                    if isinstance(v, (bytes, memoryview)):
                        out.append(bytes(v).decode("latin-1"))
                    elif v is not None:
                        out.append(str(v))
    return "\n".join(out)


# --- the primitives --------------------------------------------------------------------------------------------
def test_round_trip_fresh_nonce_and_binding_to_user_table_and_column():
    dek = os.urandom(32)
    a, b = crypto.Ring(1, dek), crypto.Ring(2, dek)
    t1, t2 = a.seal("messages.subject", "Hello"), a.seal("messages.subject", "Hello")
    assert t1 != t2 and crypto.is_token(t1) and "Hello" not in t1
    assert a.open("messages.subject", t1) == "Hello"
    with pytest.raises(crypto.CryptoError):
        b.open("messages.subject", t1)                       # another user (even with the same key bytes)
    with pytest.raises(crypto.CryptoError):
        a.open("contacts.notes", t1)                         # another column
    assert a.open_bytes("feedback.shot", a.seal_bytes("feedback.shot", b"\x89PNG")) == b"\x89PNG"
    assert a.bidx("contact_emails.email", "x@y.z") == a.bidx("contact_emails.email", "x@y.z")
    assert a.bidx("contact_emails.email", "x@y.z") != crypto.Ring(1, os.urandom(32)).bidx("contact_emails.email", "x@y.z")


def test_data_keys_are_wrapped_and_bound_to_their_user():
    kek, dek = os.urandom(32), os.urandom(32)
    w = crypto.wrap_dek(kek, 5, dek)
    assert crypto.unwrap_dek(kek, 5, w) == dek and dek.hex() not in w
    with pytest.raises(crypto.CryptoError):
        crypto.unwrap_dek(kek, 6, w)
    with pytest.raises(crypto.CryptoError):
        crypto.unwrap_dek(os.urandom(32), 5, w)


def test_kek_file_is_required_unless_dev_and_must_not_be_world_readable(tmp_path):
    with pytest.raises(crypto.KekMissing):
        crypto.load_kek(Settings(secret_key=SECRET, kek_file=str(tmp_path / "none")))
    p = tmp_path / "kek"
    p.write_text(crypto.new_kek_text() + "\n")
    os.chmod(p, 0o640)
    k = crypto.load_kek(Settings(secret_key=SECRET, kek_file=str(p)))
    assert len(k) == 32
    os.chmod(p, 0o644)
    with pytest.raises(crypto.KekMissing):
        crypto.load_kek(Settings(secret_key=SECRET, kek_file=str(p)))
    with pytest.raises(crypto.KekMissing):
        Site(kek_file=str(tmp_path / "none"), allow_dev_kek=False)       # the app refuses to start


def test_the_app_uses_a_kek_file_when_there_is_one(tmp_path):
    p = tmp_path / "kek"
    p.write_text(crypto.new_kek_text())
    os.chmod(p, 0o600)
    s = Site(kek_file=str(p), allow_dev_kek=False)
    c = s.login("a@example.com")
    s.add_mailbox(c, label="ZEBRA-LABEL")
    with s.factory() as db:
        assert db.scalar(select(UserKey)).kek_id == crypto.kek_id(crypto.read_kek_file(str(p)))
    assert "ZEBRA-LABEL" in c.get("/settings?page=mailboxes").text and "ZEBRA-LABEL" not in raw_dump(s)


# --- what the database holds -------------------------------------------------------------------------------------
def test_database_and_backups_hold_no_content_and_the_app_still_shows_it(site):
    c = full_flow(site)
    dump = raw_dump(site)
    for needle in SECRETS + ["Re: ZEBRA"]:
        assert needle not in dump, needle
    assert "mre1:" in dump
    # ... while the owner sees everything as before
    with site.factory() as db:
        mid = db.scalar(select(Message.id).where(Message.direction == "inbox"))
    site.imap = server()
    assert "ZEBRA-SUBJECT-41" in c.get(f"/messages/{mid}").text
    assert "ZEBRA-DEAL-44" in c.get("/projects").text
    with site.factory() as db:
        assert db.scalar(select(IntakeEntry)).note == "ZEBRA-GUESTNOTE-46"


def test_lookup_by_address_works_through_the_blind_index(site):
    full_flow(site)
    with site.factory() as db:
        user = db.scalar(select(User))
        scope = TenantScope(db, user, site.settings, site.box)
        row = db.scalar(select(ContactEmail))
        assert row.email == "zebra.sender@x.org" and re.fullmatch(r"[0-9a-f]{64}", row.email_bidx)
        assert row.email_bidx == crypto.bidx(db, user.id, "contact_emails.email", "zebra.sender@x.org")
        with pytest.raises(Exception):         # a plain comparison never reaches the database
            db.scalar(select(ContactEmail).where(ContactEmail.email == "zebra.sender@x.org"))
        assert scope.create_contact  # noqa: B018  (the scope still works)


def test_plaintext_can_never_be_written_to_a_content_column(site):
    full_flow(site)
    with site.factory() as db:
        with pytest.raises(Exception):
            db.execute(update(Message).values(subject="plain text"))
        db.rollback()


# --- isolation: who can open what --------------------------------------------------------------------------------
def test_a_session_opens_only_the_users_it_unlocked(site, monkeypatch):
    full_flow(site)
    monkeypatch.setattr(crypto, "TEST_READER", False)          # behave exactly like app code
    other = site.login("other@example.com")
    site.add_mailbox(other, username="o@example.com", label="OTHER-LABEL")
    with strict(site)() as db:                 # no unlock at all: the worker's and admin page's view
        rows = list(db.scalars(select(Mailbox).order_by(Mailbox.id)))
        assert all(isinstance(m.label, crypto.Sealed) for m in rows)
        with pytest.raises(crypto.ContentLocked):
            str(rows[0].label)
        with pytest.raises(crypto.ContentLocked):
            f"{rows[0].label}"
        owner = db.scalar(select(User).where(User.email == "owner@example.com"))
        TenantScope(db, owner, site.settings, site.box)          # the owner's scope opens the owner's rows only
        assert rows[0].label == "Work" and isinstance(rows[1].label, crypto.Sealed)
        assert all(isinstance(m.subject, str) for m in db.scalars(select(Message).where(Message.user_id == owner.id)))


def test_a_sealed_value_moved_to_another_users_row_does_not_open(site):
    full_flow(site)
    other = site.login("other@example.com")
    site.add_mailbox(other, username="o@example.com", label="OTHER-LABEL")
    eng = strict(site).kw["bind"]
    with eng.begin() as conn:
        a, b = conn.execute(text("SELECT id, label FROM mailboxes ORDER BY id")).all()
        conn.execute(text("UPDATE mailboxes SET label = :l WHERE id = :i"), {"l": a.label, "i": b.id})
    with pytest.raises(Exception):
        other.get("/settings?page=mailboxes")


def test_deleting_the_account_deletes_its_data_key(site):
    c = full_flow(site)
    site.post(c, "/data/delete", {"confirm": "delete"})
    with site.factory() as db:
        assert db.scalar(select(UserKey)) is None and db.scalar(select(AccessLog)) is None


# --- (b) the admin page: counts, plan status and health ----------------------------------------------------------
def test_admin_page_holds_no_content_and_never_opens_anyone_s_data(site):
    s2 = Site(admin_emails=("boss@example.com",))
    full_flow(s2)
    a = s2.login("boss@example.com")
    page = a.get("/admin").text
    for needle in SECRETS:
        assert needle not in page
    with strict(s2)() as db:            # the admin page's own data needs no key at all
        data = admin.collect(db, s2.settings, s2.box, NOW)
        assert not db.info.get("mr_read")
    assert data["users"]


def test_oldest_waiting_is_measured_by_the_users_own_job(site):
    c = site.login("owner@example.com")
    site.add_mailbox(c, username=ME)
    s = FakeServer()
    s.add("INBOX", 1, make_raw("Pat <pat@x.org>", ME, "Hello", "Body", d(3), "m1@x.org"), d(3))
    with site.factory() as db:
        from mailroom_web.models import Mailbox
        from .helpers import wrote_to
        wrote_to(site, db.scalar(select(User)).id, db.scalar(select(Mailbox)).id, "pat@x.org")   # Needs you = people you wrote to
    worker.sweep(strict(site), site.settings, site.box, s.connect, now=NOW, force=True)
    with site.factory() as db:
        u = db.scalar(select(User))
        assert u.waiting_days_measure == 3 and u.measured_at is not None


def test_feedback_screenshot_only_with_the_tick_logged_when_opened_and_gone_after_30_days(site):
    s2 = Site(admin_emails=("boss@example.com",))
    c = s2.login("owner@example.com")
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 100
    r = s2.post(c, "/feedback", {"text": "no tick"}, files={"shot": ("s.png", png, "image/png")})
    assert r.status_code == 400 and "did not tick the box" in r.text and "no tick" in r.text      # b14: the note comes back
    with s2.factory() as db:
        assert db.scalars(select(Feedback)).all() == []             # the picture is never stored without the tick, nor the note
    s2.post(c, "/feedback", {"text": "note only"})
    s2.post(c, "/feedback", {"text": "ZEBRA-FEEDBACK", "attach": "yes"}, files={"shot": ("s.png", png, "image/png")})
    with s2.factory() as db:
        a, b = db.scalars(select(Feedback).order_by(Feedback.id)).all()
        assert a.shot is None and b.shot == png
    dump = raw_dump(s2)
    assert "ZEBRA-FEEDBACK" not in dump and "\x89PNG" not in dump
    boss = s2.login("boss@example.com")
    assert "ZEBRA-FEEDBACK" not in boss.get("/admin").text
    assert c.get("/settings?page=data").text.count("Mailroom staff access: none") == 1
    r = boss.get(f"/admin/feedback/{b.id}/screenshot")
    assert r.status_code == 200 and r.content == png
    assert "opened the screenshot" in c.get("/settings?page=data").text and "staff access: none" not in c.get("/settings?page=data").text
    with s2.factory() as db:
        db.execute(update(Feedback).values(created_at=utcnow() - timedelta(days=31)))
        assert beta.purge_screenshots(db, utcnow()) == 1
        db.commit()
        assert db.scalar(select(Feedback).where(Feedback.id == b.id)).shot is None


# --- (c) support access ------------------------------------------------------------------------------------------
def test_support_access_is_off_by_default_logged_shown_and_ends_by_itself(site):
    s2 = Site(admin_emails=("boss@example.com",))
    c = full_flow(s2)
    boss = s2.login("boss@example.com")
    with s2.factory() as db:
        uid = db.scalar(select(User.id).where(User.email == "owner@example.com"))
    assert boss.get(f"/admin/support/{uid}").status_code == 404           # off by default
    assert "Mailroom staff access: none" in c.get("/settings?page=data").text
    assert s2.post(c, "/settings/support", {"on": "yes"}).status_code == 303
    page = c.get("/settings?page=data").text
    assert "On until" in page and "You let Mailroom support see your account" in page
    view = boss.get(f"/admin/support/{uid}")
    assert view.status_code == 200 and "ZEBRA-SUBJECT-41" in view.text
    assert "looked at your account" in c.get("/settings?page=data").text
    with s2.factory() as db:                    # 24 hours later it is over by itself
        db.execute(update(User).where(User.id == uid).values(support_until=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert boss.get(f"/admin/support/{uid}").status_code == 404
    assert "Off." in c.get("/settings?page=data").text
    other = s2.login("other@example.com")
    assert other.get(f"/admin/support/{uid}").status_code == 404           # not an admin


def test_settings_ends_with_the_quiet_technical_settings_line(site):
    """The quiet "Technical settings" line is gone with the long page: support access, the staff access list and how
    the data is protected are on the Your data page of the popup, and the old address lands there."""
    c = site.login("owner@example.com")
    r = c.get("/settings/technical")
    assert r.status_code == 303 and r.headers["location"] == "/settings?page=data"
    page = c.get("/settings?page=data").text
    data = page.split('id="spp-data"')[1].split("</section>")[0]
    assert "Support access" in data and "How your data is protected" in data and "Mailroom staff access: none" in data


# --- (e) logs ----------------------------------------------------------------------------------------------------
def test_sync_crm_project_and_intake_flows_log_no_content(site, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    c = full_flow(site)
    c.get("/"); c.get("/contacts"); c.get("/projects"); c.get("/m/crm"); c.get("/settings"); c.get("/data")
    out = capsys.readouterr()
    blob = caplog.text + out.out + out.err
    assert "sync ok" in blob
    for needle in SECRETS:
        assert needle not in blob, needle


# --- the migration -----------------------------------------------------------------------------------------------
def legacy_rows(site):
    """Rows as an older version wrote them: plain text, no blind index, no data key."""
    eng = strict(site).kw["bind"]
    with eng.begin() as conn:
        if eng.dialect.name == "postgresql":        # the raw 0/1 below stand for booleans; only this throwaway test database accepts them
            conn.execute(text("UPDATE pg_cast SET castcontext = 'a' WHERE castsource = 'integer'::regtype"
                              " AND casttarget = 'boolean'::regtype"))
        conn.execute(text("INSERT INTO users (email, created_at, morning_enabled, morning_time, timezone, ai_enabled, ai_count,"
                          " ai_sort_enabled, ai_sort_count, export_monthly, is_demo, checkin7_sent, checkin21_sent, checkin_optout)"
                          " VALUES ('old@example.com', '2026-01-01 00:00:00', 1, '08:00', 'UTC', 0, 0, 0, 0, 0, 0, 0, 0, 0)"))
        uid = conn.execute(text("SELECT id FROM users WHERE email='old@example.com'")).scalar()
        conn.execute(text("INSERT INTO mailboxes (user_id, label, imap_host, imap_port, username, password_enc, password_len,"
                          " smtp_host, smtp_port, created_at, inbox_last_uid, sent_last_uid, sync_requested, auth_type, months_read,"
                          " fail_count, failure_mail_sent, operator_alerted) VALUES (:u, 'OLD-LABEL', 'h', 993, 'old@me.example', 'x', 1,"
                          " '', 587, '2026-01-01 00:00:00', 0, 0, 0, 'password', 0, 0, 0, 0)"), {"u": uid})
        mb = conn.execute(text("SELECT id FROM mailboxes WHERE user_id=:u"), {"u": uid}).scalar()
        conn.execute(text("INSERT INTO messages (user_id, mailbox_id, direction, uid, from_addr, from_name, to_json, cc_json,"
                          " reply_to_json, subject, preview, body_text, unread, bulk, fetched_at) VALUES (:u, :m, 'inbox', 1,"
                          " 'old.sender@x.org', 'Olga Old', '[]', '[]', '[]', 'OLD-SUBJECT', 'OLD-PREVIEW', '', 0, 0,"
                          " '2026-11-01 00:00:00')"), {"u": uid, "m": mb})
        conn.execute(text("INSERT INTO contacts (user_id, name, kind, email, org_name, job_title, phone, links, location, tags,"
                          " notes, follow_up, msg_in, msg_out, hidden, source, created_at, updated_at, imported_from, confirmed)"
                          " VALUES (:u, 'Olga Old', 'person', 'old.sender@x.org', '', '', '', '', '', 'vip', 'OLD-NOTE', '', 1, 1,"
                          " 0, 'mail', '2026-01-01 00:00:00', '2026-01-01 00:00:00', '', 0)"), {"u": uid})
        cid = conn.execute(text("SELECT id FROM contacts WHERE user_id=:u"), {"u": uid}).scalar()
        conn.execute(text("INSERT INTO contact_emails (user_id, contact_id, email) VALUES (:u, :c, 'old.sender@x.org')"),
                     {"u": uid, "c": cid})
        conn.execute(text("INSERT INTO tags (user_id, name, name_key, color, position) VALUES (:u, 'VIP', 'vip', '#94a3b8', 0)"),
                     {"u": uid})
        conn.execute(text("INSERT INTO feedback (user_id, created_at, screen, text, shot_type, shot) VALUES (:u,"
                          " '2026-11-01 00:00:00', '/', 'OLD-FEEDBACK', 'image/png', :b)"), {"u": uid, "b": b"\x89PNG-old"})
    return uid


def test_migration_dry_run_then_seal_in_batches_then_rollback(site):
    uid = legacy_rows(site)
    lines = []
    counts = encrypt_existing.seal(strict(site), dry_run=True, batch=1, out=lines.append)
    assert counts["messages"] == 1 and counts["contacts"] == 1 and counts["tags"] == 1 and counts["feedback"] == 1
    assert "OLD-SUBJECT" in raw_dump(site)                                  # the dry run changed nothing
    assert not any("OLD" in x for x in lines)                               # names and counts only
    encrypt_existing.seal(strict(site), batch=1, out=lines.append)
    dump = raw_dump(site)
    for needle in ("OLD-SUBJECT", "OLD-PREVIEW", "Olga Old", "old.sender@x.org", "OLD-NOTE", "OLD-LABEL", "OLD-FEEDBACK",
                   "PNG-old"):
        assert needle not in dump, needle
    assert sum(encrypt_existing.seal(strict(site), dry_run=True, out=lines.append).values()) == 0    # nothing left
    with site.factory() as db:
        user = db.get(User, uid)
        scope = TenantScope(db, user, site.settings, site.box)
        assert scope.messages("inbox")[0].subject == "OLD-SUBJECT"
        assert scope._tag_name_taken("vip") and scope._tag_name_taken("VIP")      # the tag's blind index works
        assert db.scalar(select(ContactEmail)).email_bidx == crypto.bidx(db, uid, "contact_emails.email", "old.sender@x.org")
        assert db.scalar(select(Feedback)).shot == b"\x89PNG-old"
    # ... and back
    assert encrypt_existing.rollback(strict(site), dry_run=True, out=lines.append)["messages"] == 1
    encrypt_existing.rollback(strict(site), out=lines.append)
    dump = raw_dump(site)
    assert "OLD-SUBJECT" in dump and "Olga Old" in dump and "PNG-old" in dump
    eng = strict(site).kw["bind"]
    with eng.connect() as conn:
        assert conn.execute(text("SELECT name_key FROM tags")).scalar() == "vip"
        assert conn.execute(text("SELECT email_bidx FROM contact_emails")).scalar() is None


def test_migration_command_line_prints_counts_only(site, tmp_path, monkeypatch, capsys):
    url = f"sqlite:///{tmp_path}/m.db"
    s = Site(database_url=url)
    legacy_rows(s)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("MAILROOM_SECRET_KEY", SECRET)
    monkeypatch.setenv("ALLOW_DEV_KEK", "1")
    monkeypatch.delenv("KEK_FILE", raising=False)
    monkeypatch.delenv("SCHEMA_MANAGED", raising=False)
    assert encrypt_existing.main(["--dry-run"]) == 0
    assert encrypt_existing.main([]) == 0
    out = capsys.readouterr().out
    assert "sealed" in out and "OLD" not in out and "old.sender" not in out


# --- rotation ----------------------------------------------------------------------------------------------------
def test_kek_rotation_rewraps_every_data_key_all_or_nothing(tmp_path):
    url = f"sqlite:///{tmp_path}/r.db"
    old_p, new_p = tmp_path / "old", tmp_path / "new"
    old_p.write_text(crypto.new_kek_text()); new_p.write_text(crypto.new_kek_text())
    os.chmod(old_p, 0o600); os.chmod(new_p, 0o600)
    s = Site(database_url=url, kek_file=str(old_p), allow_dev_kek=False)
    c = s.login("a@example.com")
    s.add_mailbox(c, label="ROT-LABEL")
    old, new = crypto.read_kek_file(str(old_p)), crypto.read_kek_file(str(new_p))
    bad = rotate.rotate_kek(url, os.urandom(32), new)
    assert bad["unreadable"] == 1 and bad["changed"] == 0
    assert rotate.rotate_kek(url, old, new, check_only=True)["changed"] == 0
    assert rotate.rotate_kek(url, old, new)["changed"] == 1
    s2 = Site(database_url=url, kek_file=str(new_p), allow_dev_kek=False)
    c2 = s2.login("a@example.com")
    assert "ROT-LABEL" in c2.get("/settings?page=mailboxes").text


def test_secret_rotation_without_a_kek_file_rewraps_the_derived_kek(tmp_path):
    url = f"sqlite:///{tmp_path}/s.db"
    s = Site(database_url=url)
    c = s.login("a@example.com")
    s.add_mailbox(c, label="SEC-LABEL")
    new_secret = "n" * 40
    old_kek = crypto.load_kek(make_settings())
    new_kek = crypto.load_kek(make_settings(secret_key=new_secret))
    out = rotate.rotate(url, SECRET, new_secret, old_kek=old_kek, new_kek=new_kek)
    assert out["unreadable"] == 0
    s2 = Site(database_url=url, secret_key=new_secret)
    with strict(s2)() as db:                     # the new secret's KEK opens the re-wrapped data key
        user = db.scalar(select(User))
        assert TenantScope(db, user, s2.settings, s2.box).mailboxes()[0].label == "SEC-LABEL"
    eng = create_engine(url)
    with eng.connect() as conn:
        assert "SEC-LABEL" not in str(conn.execute(text("SELECT label FROM mailboxes")).all())


# --- fix pass: review findings -------------------------------------------------------------------------------------
def test_a_data_key_made_in_a_rolled_back_transaction_is_never_used(site):
    with site.factory() as db:
        db.add(User(email="new@example.com"))           # no key yet (made outside sign-in)
        db.commit()
    with strict(site)() as db:
        user = db.scalar(select(User).where(User.email == "new@example.com"))
        TenantScope(db, user, site.settings, site.box)  # makes the key inside this transaction ...
        db.rollback()                                   # ... which never commits
        scope = TenantScope(db, user, site.settings, site.box)
        scope.create_mailbox(label="AFTER-ROLLBACK", imap_host="imap.example.com", imap_port=993, username="n@x.org",
                             password="pw-123456", smtp_host="", smtp_port=587)
        uid = user.id
    with strict(site)() as db:                          # a fresh session reads it with the stored key
        user = db.get(User, uid)
        assert TenantScope(db, user, site.settings, site.box).mailboxes()[0].label == "AFTER-ROLLBACK"


def test_plaintext_that_only_looks_sealed_is_sealed_by_trial_decryption(site):
    uid = legacy_rows(site)
    fake = "mre1:" + "A" * 60                             # an "attacker-shaped" plain value
    eng = strict(site).kw["bind"]
    with eng.begin() as conn:
        conn.execute(text("UPDATE messages SET subject = :v"), {"v": fake})
        conn.execute(text("UPDATE contact_emails SET email = :v"), {"v": "mre1:" + "B" * 60})
        conn.execute(text("UPDATE tags SET name = :n, name_key = :k"), {"n": "c" * 64, "k": "c" * 64})   # key looks like a hash
    encrypt_existing.seal(strict(site), out=lambda _l: None)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT subject FROM messages")).scalar() != fake
        assert conn.execute(text("SELECT name_key FROM tags")).scalar() != "c" * 64
    with site.factory() as db:
        user = db.get(User, uid)
        scope = TenantScope(db, user, site.settings, site.box)
        assert scope.messages("inbox")[0].subject == fake               # the plain text survives, now sealed
        assert db.scalar(select(ContactEmail)).email == "mre1:" + "B" * 60
        assert db.scalar(select(ContactEmail)).email_bidx == crypto.bidx(db, uid, "contact_emails.email", "mre1:" + "B" * 60)
        assert scope._tag_name_taken("c" * 64)


def test_the_app_and_the_tools_refuse_a_key_file_that_does_not_match(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path}/k.db"
    good, bad = tmp_path / "good", tmp_path / "bad"
    for p in (good, bad):
        p.write_text(crypto.new_kek_text())
        os.chmod(p, 0o600)
    s = Site(database_url=url, kek_file=str(good), allow_dev_kek=False)
    s.add_mailbox(s.login("a@example.com"))
    with pytest.raises(crypto.KekMismatch):
        Site(database_url=url, kek_file=str(bad), allow_dev_kek=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("MAILROOM_SECRET_KEY", SECRET)
    monkeypatch.setenv("KEK_FILE", str(bad))
    assert encrypt_existing.main([]) == 2 and encrypt_existing.main(["--rollback"]) == 2
    assert encrypt_existing.main(["--key-status"]) == 3


def test_dev_kek_only_for_a_development_sqlite_database(tmp_path, monkeypatch):
    with pytest.raises(crypto.KekMissing):
        crypto.load_kek(make_settings(database_url="postgresql+psycopg://x@127.0.0.1/y", kek_file="", allow_dev_kek=True))
    with pytest.raises(crypto.KekMissing):
        crypto.load_kek(make_settings(base_url="https://app.example.test", kek_file="", allow_dev_kek=True))
    monkeypatch.setenv("SCHEMA_MANAGED", "alembic")
    with pytest.raises(crypto.KekMissing):
        crypto.load_kek(make_settings())
    monkeypatch.delenv("SCHEMA_MANAGED")
    with pytest.raises(crypto.KekMissing):                # a KEK_FILE that is set must exist: no fallback
        crypto.load_kek(make_settings(kek_file=str(tmp_path / "missing")))
    from mailroom_web.config import load_settings
    st = load_settings({"MAILROOM_SECRET_KEY": SECRET, "ALLOW_DEV_KEK": "1", "KEK_FILE": str(tmp_path / "missing")})
    assert st.kek_file == str(tmp_path / "missing")
    assert load_settings({"MAILROOM_SECRET_KEY": SECRET, "ALLOW_DEV_KEK": "1"}).kek_file == ""


def test_the_key_file_must_be_a_private_regular_file(tmp_path):
    real = tmp_path / "real"
    real.write_text(crypto.new_kek_text())
    os.chmod(real, 0o640)
    assert len(crypto.read_kek_file(str(real))) == 32
    link = tmp_path / "link"
    link.symlink_to(real)
    with pytest.raises(crypto.KekMissing):
        crypto.read_kek_file(str(link))
    os.chmod(real, 0o660)                                 # group may write
    with pytest.raises(crypto.KekMissing):
        crypto.read_kek_file(str(real))
    os.chmod(real, 0o604)                                 # others may read
    with pytest.raises(crypto.KekMissing):
        crypto.read_kek_file(str(real))
    d = tmp_path / "dir"
    d.mkdir()
    with pytest.raises(crypto.KekMissing):
        crypto.read_kek_file(str(d))


def test_the_kek_never_shows_in_a_repr(site):
    kek = crypto.load_kek(site.settings)
    factory = site.app.state.session_factory
    for text_ in (repr(factory), str(factory.kw), repr(factory().info)):
        assert kek.hex() not in text_ and repr(kek) not in text_


def test_address_blind_indexes_ignore_case_and_spaces():
    r = crypto.Ring(1, os.urandom(32))
    assert r.bidx("contact_emails.email", " Pat@X.org ") == r.bidx("contact_emails.email", "pat@x.org")
    assert r.bidx("tags.name_key", "A") != r.bidx("tags.name_key", "a")       # only address labels


def test_command_line_tools_that_open_an_account_are_in_its_staff_log(site, capsys):
    from mailroom_web import setupfile, tokens
    c = site.login("owner@example.com")
    assert tokens.main(["create", "--email", "owner@example.com", "--name", "Mac"],
                       session_factory=site.factory, settings=site.settings) == 0
    setupfile.run(site.factory, site.settings, "owner@example.com", {"categories": [], "tags": []}, False)
    page = c.get("/settings?page=data").text
    assert "sync token for your account" in page and "setup file" in page
    assert "Mailroom staff access: none" not in page


def test_alembic_downgrade_refuses_while_data_is_sealed(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    url = f"sqlite:///{tmp_path}/d.db"
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    monkeypatch.setenv("SCHEMA_MANAGED", "alembic")
    s = Site(database_url=url, kek_file=str(_kekfile(tmp_path)), allow_dev_kek=False)
    s.add_mailbox(s.login("a@example.com"), label="SEALED")
    with pytest.raises(RuntimeError, match="Refusing to downgrade"):
        command.downgrade(cfg, "0022")
    encrypt_existing.rollback(strict(s), out=lambda _l: None)       # the way back opens everything and drops the keys
    command.downgrade(cfg, "0022")


def _kekfile(tmp_path):
    p = tmp_path / "kekfile"
    p.write_text(crypto.new_kek_text())
    os.chmod(p, 0o600)
    return p


def test_health_notices_open_nothing_for_a_locked_account(monkeypatch):
    from mailroom_web import notify
    s = Site(payment_required=True, stripe_webhook_secret="whsec_test")
    from .helpers import make_mailbox
    uid, mb = make_mailbox(s)
    with s.factory() as db:
        m = db.get(Mailbox, mb)
        m.fail_count, m.failing_since = 5, utcnow() - timedelta(hours=3)
        db.commit()
    opened = []
    real = crypto.unlock
    monkeypatch.setattr(crypto, "unlock", lambda db, u: (opened.append(u), real(db, u))[1])
    notify.check_health(strict(s), s.settings, s.mailer, utcnow())
    assert uid not in opened


# --- second fix pass ---------------------------------------------------------------------------------------------
def test_a_key_made_before_a_close_without_commit_is_forgotten(site):
    with site.factory() as db:
        db.add(User(email="late@example.com"))
        db.commit()
    db = strict(site)()
    user = db.scalar(select(User).where(User.email == "late@example.com"))
    TenantScope(db, user, site.settings, site.box)          # key made in this transaction ...
    db.close()                                              # ... which ends without a commit
    user = db.scalar(select(User).where(User.email == "late@example.com"))
    TenantScope(db, user, site.settings, site.box).create_mailbox(
        label="AFTER-CLOSE", imap_host="imap.example.com", imap_port=993, username="l@x.org", password="pw-123456",
        smtp_host="", smtp_port=587)
    uid = user.id
    db.close()
    with strict(site)() as db2:
        assert TenantScope(db2, db2.get(User, uid), site.settings, site.box).mailboxes()[0].label == "AFTER-CLOSE"


def test_the_seal_mark_follows_the_column_list_and_force_checks_again(site, monkeypatch):
    legacy_rows(site)
    encrypt_existing.seal(strict(site), out=lambda _l: None)
    assert encrypt_existing.pending(strict(site)) == 0
    monkeypatch.setattr(encrypt_existing, "fingerprint", lambda: "0123456789abcdef")   # a release seals a new column
    assert encrypt_existing.seal(strict(site), dry_run=True, out=lambda _l: None) is not None
    assert encrypt_existing._marked(strict(site)) is False
    encrypt_existing.seal(strict(site), out=lambda _l: None)
    assert encrypt_existing._marked(strict(site)) is True
    lines = []
    assert encrypt_existing.seal(strict(site), out=lines.append) == {}                   # marked: instant
    assert encrypt_existing.seal(strict(site), out=lines.append, force=True) != {}       # --force: every row again


def test_odd_values_are_counted_and_rollback_leaves_token_shaped_plain_text_alone(site):
    legacy_rows(site)
    fake = "mre1:" + "Z" * 60
    eng = strict(site).kw["bind"]
    with eng.begin() as conn:
        conn.execute(text("UPDATE contacts SET notes = :v"), {"v": fake})
    lines = []
    encrypt_existing.seal(strict(site), out=lines.append)
    assert any("looked sealed but did not open" in l for l in lines)
    assert not any("ZZZ" in l for l in lines)
    with eng.begin() as conn:                 # a token-shaped plain value written behind the app's back
        conn.execute(text("UPDATE messages SET preview = :v"), {"v": fake})
    lines = []
    encrypt_existing.rollback(strict(site), out=lines.append)          # does not abort
    assert any("left as they are" in l for l in lines)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT preview FROM messages")).scalar() == fake
        assert conn.execute(text("SELECT notes FROM contacts")).scalar() == fake          # opened back to the plain value
        assert conn.execute(text("SELECT count(*) FROM user_keys")).scalar() == 0     # nothing really sealed is left


def test_the_worker_alerts_the_operator_while_rows_are_unsealed(tmp_path):
    from mailroom_web.mailer import MemoryMailer
    s = Site(state_dir=str(tmp_path), operator_email="ops@example.test")
    legacy_rows(s)
    m = MemoryMailer()
    assert worker._unsealed_check(strict(s), s.settings, m, NOW) > 0
    assert len(m.outbox) == 1 and "not all encrypted" in m.outbox[0]["subject"]
    assert "OLD" not in m.outbox[0]["body"] and "old" not in m.outbox[0]["body"].lower().replace("hold", "")
    worker._unsealed_check(strict(s), s.settings, m, NOW)                 # one mail per episode
    assert len(m.outbox) == 1
    encrypt_existing.seal(strict(s), out=lambda _l: None)
    assert worker._unsealed_check(strict(s), s.settings, m, NOW) == 0
    assert len(m.outbox) == 2 and "cleared" in m.outbox[1]["subject"]


def test_key_files_never_enter_the_image_or_the_repository():
    root = Path(__file__).resolve().parent.parent
    for name in (".dockerignore", ".gitignore"):
        assert "**/kek" in (root / name).read_text(), name
    assert "./kek" not in (root / "deploy/docker-compose.yml").read_text()


def test_migration_0025_is_safe_to_run_on_a_database_where_the_columns_are_text_already(tmp_path):
    from alembic import command
    from alembic.config import Config
    url = f"sqlite:///{tmp_path}/m.db"
    root = Path(__file__).resolve().parent.parent
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    command.stamp(cfg, "0024")            # an early copy of 0023 already made them TEXT
    command.upgrade(cfg, "head")          # nothing to do, no error
    command.downgrade(cfg, "0024")        # no data keys: allowed
    command.upgrade(cfg, "head")


# --- third fix pass ----------------------------------------------------------------------------------------------
def test_a_twin_made_before_the_seal_is_resolved_not_fatal(site):
    """Reproduction: a legacy contact address has no blind index yet, so the app cannot see it and lets the same
    address be added again; the seal used to die on the unique index and every later update rolled back."""
    uid = legacy_rows(site)
    with site.factory() as db:
        scope = TenantScope(db, db.get(User, uid), site.settings, site.box)
        scope.create_contact({"name": "Olga Again"}, email="old.sender@x.org", capped=False)
        db.commit()
        n_contacts = len(db.scalars(select(Contact)).all())
    eng = strict(site).kw["bind"]
    with eng.begin() as conn:                # twins for a correction and a tag too, the way the window could make them
        conn.execute(text("INSERT INTO pile_rules (user_id, address, pile, created_at) VALUES (:u, 'twin@x.org', 'money',"
                          " '2026-01-01 00:00:00')"), {"u": uid})
    with site.factory() as db:
        scope = TenantScope(db, db.get(User, uid), site.settings, site.box)
        from mailroom_web.models import PileRule, Tag
        db.add(PileRule(user_id=uid, address="twin@x.org", pile="people"))
        db.add(Tag(user_id=uid, name="vip", name_key="vip", color="#000000", position=9))
        db.commit()
    lines = []
    encrypt_existing.seal(strict(site), out=lines.append)
    assert any("duplicates made before the seal were removed" in l for l in lines)
    assert not any("old.sender" in l or "twin@" in l for l in lines)
    assert encrypt_existing._marked(strict(site))
    with site.factory() as db:
        from mailroom_web.models import PileRule, Tag
        assert len(db.scalars(select(Contact)).all()) == n_contacts           # no contact lost
        assert [e.email for e in db.scalars(select(ContactEmail))].count("old.sender@x.org") == 1
        rules = [r for r in db.scalars(select(PileRule)) if r.address == "twin@x.org"]
        assert len(rules) == 1 and rules[0].pile == "people"                  # the newest correction wins
        assert [t.name_key for t in db.scalars(select(Tag))].count("vip") == 1
    assert encrypt_existing.seal(strict(site), out=lambda _l: None, force=True) is not None   # runs again cleanly


def test_no_mark_when_a_table_was_skipped_and_rollback_drops_the_mark_first(site, monkeypatch):
    legacy_rows(site)
    real = encrypt_existing._ready
    monkeypatch.setattr(encrypt_existing, "_ready", lambda f, cls, out: False if cls is Project else real(f, cls, out))
    lines = []
    encrypt_existing.seal(strict(site), out=lines.append)
    assert not encrypt_existing._marked(strict(site)) and any("not marked complete" in l for l in lines)
    monkeypatch.setattr(encrypt_existing, "_ready", real)
    encrypt_existing.seal(strict(site), out=lambda _l: None)
    assert encrypt_existing._marked(strict(site))

    def boom(*a, **k):
        raise RuntimeError("stopped half way")
    monkeypatch.setattr(encrypt_existing, "sealed_left", boom)
    with pytest.raises(RuntimeError):
        encrypt_existing.rollback(strict(site), out=lambda _l: None)
    assert not encrypt_existing._marked(strict(site))            # half-opened data is never called "all sealed"
