"""Slice 59: the welcome mail, the ONE automatic send (invariants 1, 5, 29)."""
import dataclasses
import json
import logging
import pathlib
import re
from datetime import timedelta

from sqlalchemy import func, select

from mailroom_web import sender, welcome, worker
from mailroom_web.models import IntakeEntry, IntakeSetting, Mailbox, Outbox, User, WelcomeLog, WelcomeSetting, utcnow
from mailroom_web.security import hash_token
from mailroom_web.tenant import TenantScope

from .fakeimap import FakeServer
from .fakesend import FakeTransport
from .test_intake import GOOD, entries, send as guest_send, turn_on

SUBJECT = "Nice to meet you, {first_name}"
BODY = "Hi {first_name},\n\nGreat to meet you. My site: https://example.com/me\n\nGuy"


def setup(site, email="owner@example.com", enable=True, **mb):
    c, link = turn_on(site, email)
    site.add_mailbox(c, **mb)
    with site.factory() as db:
        mid = db.scalars(select(Mailbox).order_by(Mailbox.id.desc())).first().id
    if enable:
        r = save(site, c, mid)
        assert r.status_code == 303, r.text
    return c, link, mid


def save(site, c, mid, enabled="yes", subject=SUBJECT, body=BODY):
    return site.post(c, "/settings/welcome", {"welcome_enabled": enabled, "mailbox_id": str(mid),
                                              "subject": subject, "body": body})


def run_worker(site, transport, later=5, settings=None):
    return worker.sweep(site.factory, settings or site.settings, site.box, FakeServer().connect,
                        now=utcnow() + timedelta(seconds=later), transport=transport)


def box(site):
    with site.factory() as db:
        return list(db.scalars(select(Outbox).order_by(Outbox.id)))


# --- off by default ------------------------------------------------------------------------------
def test_off_by_default_nothing_is_queued(site):
    c, link, mid = setup(site, enable=False)
    assert guest_send(site, link).status_code == 303
    assert box(site) == []
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(WelcomeLog)) == 0
    tr = FakeTransport()
    run_worker(site, tr)
    assert tr.sent == []


def test_switch_on_explains_when_the_mailbox_cannot_send(site):
    c, link, mid = setup(site, enable=False, smtp_host="", smtp_port="587")
    r = save(site, c, mid)
    assert r.status_code == 400 and "outgoing" in r.text and "cannot send" in r.text
    with site.factory() as db:
        s = db.scalar(select(WelcomeSetting))
        assert s is None or not s.enabled
    assert "cannot send" in c.get("/settings").text          # the picker says so too
    assert save(site, c, mid, enabled="no").status_code == 303   # switching off is always allowed
    assert site.post(c, "/settings/welcome", {"welcome_enabled": "yes", "mailbox_id": "",
                                              "subject": "a", "body": "b"}).status_code == 400


def test_switch_on_needs_text_and_own_mailbox(site):
    c, link, mid = setup(site, enable=False)
    assert save(site, c, mid, subject="", body="x").status_code == 400
    other = site.login("other@example.com")
    site.add_mailbox(other, username="o@example.com")
    with site.factory() as db:
        theirs = db.scalars(select(Mailbox).where(Mailbox.username == "o@example.com")).one().id
    assert save(site, c, theirs).status_code == 400            # someone else's mailbox is not pickable


# --- the send ------------------------------------------------------------------------------------
def test_welcome_goes_to_the_typed_address_only_and_is_filed_in_sent(site):
    c, link, mid = setup(site)
    guest_send(site, link, email="Ada@Example.org", **{"name": "Ada Lovelace"})
    (row,) = box(site)
    assert row.kind == "welcome" and row.status == "queued" and row.to_count == 1 and row.cc_count == 0
    tr = FakeTransport()
    run_worker(site, tr)
    (params, msg, rcpts), = tr.sent
    assert rcpts == ["ada@example.org"] and msg["To"] == "ada@example.org"
    assert msg["Cc"] is None and msg["Bcc"] is None
    assert msg["Subject"] == "Nice to meet you, Ada"
    assert "Hi Ada," in msg.get_content() and "https://example.com/me" in msg.get_content()
    assert not list(msg.iter_attachments())
    assert params["from_address"] == "me@example.com"
    assert len(tr.copies) == 1                                  # filed in Sent, like a reply
    (row,) = box(site)
    assert row.status == "sent" and row.filed is True and row.body_text == "" and row.to_json == "[]" and row.subject == ""
    assert entries(site)[0].welcome == "sent"
    page = c.get("/settings").text
    assert "Welcome mail to Ada Lovelace" in page


def test_sent_append_failure_still_counts_as_sent_and_is_not_resent(site):
    c, link, mid = setup(site)
    guest_send(site, link)
    tr = FakeTransport()
    tr.file_error = RuntimeError("x")
    run_worker(site, tr)
    run_worker(site, tr, later=500)
    assert len(tr.sent) == 1
    (row,) = box(site)
    assert row.status == "sent" and row.filed is False


def test_once_per_address_ever_and_only_a_hash_is_kept(site):
    c, link, mid = setup(site)
    guest_send(site, link, email="ada@example.org")
    guest_send(site, link, email=" ADA@example.org ", name="Ada Again")
    assert len(box(site)) == 1
    tr = FakeTransport()
    run_worker(site, tr)
    guest_send(site, link, email="ada@example.org", name="Third")             # even after it went out
    assert len(box(site)) == 1 and [e.welcome for e in entries(site)] == ["sent", "skipped", "skipped"]
    with site.factory() as db:
        (log,) = list(db.scalars(select(WelcomeLog)))
        assert log.addr_hash == welcome.address_hash(site.settings.secret_key, log.user_id, "ada@example.org") and len(log.addr_hash) == 64
        assert "ada" not in repr([c.name for c in WelcomeLog.__table__.columns]) and "ada@example.org" not in repr(log.__dict__)
    K = site.settings.secret_key
    h = lambda a, u=1: welcome.address_hash(K, u, a)       # noqa: E731
    assert h("Ａda@Example.org ") == h("ada@example.org")   # NFKC, case, trim
    assert h("ada+news@example.org") == h("ada@example.org") == h("ada@example.org.")   # +tag and trailing dot
    assert h("ada@example.org", 1) == h("ada@example.org", 1) and h("ada@example.org", 1) != h("ada@example.org", 2)
    assert h("ada@example.org") != welcome.text_hash("ada@example.org")                  # keyed, not a plain SHA-256


def test_daily_cap_is_30_per_user(site):
    c, link, mid = setup(site)
    base = utcnow().replace(hour=1, minute=0, second=0, microsecond=0)
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, u, site.settings, site.box)
        for i in range(32):          # spaced out so the form's own flood limit does not interfere
            e = dict(GOOD, name=f"P{i}", email=f"p{i}@example.org", phone="", country="NL")
            e = {k: e[k] for k in ("name", "email", "phone", "company", "role", "note")}
            assert scope.add_intake_entry({**e, "catch_up_on": ""}, base + timedelta(minutes=11 * i)) == "ok"
    rows = box(site)
    assert len(rows) == welcome.DAILY_CAP == 30
    marks = [e.welcome for e in entries(site)]
    assert marks.count("queued") == 30 and marks.count("skipped") == 2


def test_no_cc_bcc_or_recipient_can_be_set_by_a_guest(site):
    c, link, mid = setup(site)
    guest_send(site, link, email="ada@example.org", cc="evil@evil.org", bcc="evil@evil.org", to="evil@evil.org")
    tr = FakeTransport()
    run_worker(site, tr)
    (_, msg, rcpts), = tr.sent
    assert rcpts == ["ada@example.org"] and msg["Cc"] is None and msg["Bcc"] is None


def test_sender_refuses_a_welcome_row_with_two_recipients(site):
    c, link, mid = setup(site)
    guest_send(site, link)
    with site.factory() as db:
        o = db.scalars(select(Outbox)).one()
        o.to_json = json.dumps(["a@x.org", "b@x.org"])
        db.commit()
    tr = FakeTransport()
    run_worker(site, tr)
    assert tr.sent == [] and box(site)[0].status == "failed" and box(site)[0].error_class.endswith("NotOneRecipient")


def test_crlf_in_guest_name_cannot_inject_headers(site):
    c, link, mid = setup(site)
    evil = "Ada\r\nBcc: evil@evil.org\r\nSubject: pwned"
    # the form cleans control characters itself; the fill-in must be safe even if it did not
    assert "\n" not in welcome.render("Hi {first_name}", "x", evil)[0] and "\r" not in welcome.render("Hi {first_name}", "x", evil)[0]
    s, b = welcome.render("Hi {first_name}", "Dear {first_name}", "Ada\r\nBcc: evil@evil.org")
    assert s == "Hi Ada" and b == "Dear Ada"
    guest_send(site, link, name=evil)
    tr = FakeTransport()
    run_worker(site, tr)
    (_, msg, rcpts), = tr.sent
    assert rcpts == ["ada@example.org"] and msg["Bcc"] is None
    assert "\n" not in msg["Subject"] and "evil" not in str(msg.keys())
    # and a name that reads {first_name} is not filled twice
    assert welcome.render("{first_name}", "{first_name}", "{first_name} X")[0] == "there"
    assert welcome.render("a", "b", "")[1] == "b" and welcome.render("{first_name}", "", "")[0] == "there"
    # the template itself is stored without line breaks in the subject
    assert "\n" not in welcome.clean_subject("a\r\nBcc: x@y.z")


def test_failure_is_quiet_marked_and_never_retried(site, caplog):
    c, link, mid = setup(site)
    guest_send(site, link, name="Secretname Person", email="secret@example.org")
    caplog.set_level(logging.DEBUG)
    tr = FakeTransport()
    tr.send_error = sender.SendRefused("secret@example.org Secretname")
    run_worker(site, tr)
    tr.send_error = None
    run_worker(site, tr, later=600)
    run_worker(site, tr, later=6000)
    assert tr.sent == []                                              # never retried
    (row,) = box(site)
    assert row.status == "failed" and row.body_text == "" and entries(site)[0].welcome == "failed"
    assert "send failed" in caplog.text
    for needle in ("secret@example.org", "Secretname", "Great to meet you", "s3cret-pass"):
        assert needle not in caplog.text
    # the entry itself is intact
    assert entries(site)[0].name == "Secretname Person"


def test_crash_mid_send_ends_uncertain_and_is_not_retried(site):
    c, link, mid = setup(site)
    guest_send(site, link)
    tr = FakeTransport()
    tr.send_error = sender.SendUncertain("OSError")
    run_worker(site, tr)
    tr.send_error = None
    run_worker(site, tr, later=600)
    assert tr.sent == [] and box(site)[0].status == "uncertain" and entries(site)[0].welcome == "uncertain"
    # a row stuck in 'sending' is given up on as uncertain too
    c2, link2, _ = setup(site, email="two@example.com")
    guest_send(site, link2, email="b@example.org")
    with site.factory() as db:
        o = db.scalars(select(Outbox).where(Outbox.status == "queued")).one()
        o.status, o.started_at = "sending", utcnow() - timedelta(hours=1)
        db.commit()
    run_worker(site, tr, later=60)
    assert tr.sent == [] and {o.status for o in box(site)} == {"uncertain"}


def test_entry_without_an_address_gets_no_mail(site):
    c, link, mid = setup(site)
    guest_send(site, link, email="", phone="06 12345678")
    assert box(site) == []


# --- demo, locked, tenants ---------------------------------------------------------------------------
def test_demo_never_gets_a_welcome_mail(site):
    from .test_demo import start_demo
    c = start_demo(site)
    assert site.post(c, "/settings/welcome", {"welcome_enabled": "yes", "mailbox_id": "1", "subject": "a",
                                              "body": "b"}).status_code == 403
    with site.factory() as db:
        demo = db.scalar(select(User).where(User.is_demo.is_(True)))
        mb = db.scalars(select(Mailbox).where(Mailbox.user_id == demo.id)).first()
        db.add(WelcomeSetting(user_id=demo.id, enabled=True, mailbox_id=mb.id, subject="s", body="b"))
        e = IntakeEntry(user_id=demo.id, name="Ada", email="ada@example.org")
        db.add(e)
        db.commit()
        TenantScope(db, demo, site.settings, site.box)._welcome_after_entry(e.id, utcnow())
        assert db.scalar(select(func.count()).select_from(Outbox).where(Outbox.kind == "welcome")) == 0


def test_locked_account_gets_no_welcome_mail(site):
    from .conftest import Site
    s = Site(payment_required=True)
    c = s.login("locked@example.com")
    with s.factory() as db:
        u = db.scalar(select(User).where(User.email == "locked@example.com"))
        db.add(IntakeSetting(user_id=u.id, enabled=True, token_hash=hash_token("l" * 32), display_name="L"))
        db.commit()
    assert guest_send(s, "/hi/" + "l" * 32).status_code == 404
    with s.factory() as db:
        assert db.scalar(select(func.count()).select_from(IntakeEntry)) == 0
        assert db.scalar(select(func.count()).select_from(Outbox)) == 0


def test_worker_skips_a_locked_user_row(site):
    c, link, mid = setup(site)
    guest_send(site, link)
    locked = dataclasses.replace(site.settings, payment_required=True)
    tr = FakeTransport()
    run_worker(site, tr, settings=locked)
    assert tr.sent == [] and box(site)[0].status == "queued"
    run_worker(site, tr)                                              # unlocked again: goes once
    assert len(tr.sent) == 1


def test_tenants_are_separate(site):
    ca, la, _ = setup(site, email="a@example.com")
    cb, lb, _ = setup(site, email="b@example.com", username="b@example.com")
    guest_send(site, la, email="same@example.org")
    guest_send(site, lb, email="same@example.org")                 # another owner may welcome the same address
    tr = FakeTransport()
    run_worker(site, tr)
    assert len(tr.sent) == 2 and {p["from_address"] for p, _, _ in tr.sent} == {"me@example.com", "b@example.com"}
    assert "Welcome mail to Ada Lovelace" in ca.get("/settings").text


# --- export, delete, hygiene -------------------------------------------------------------------------
def test_export_and_delete_everything(site):
    c, link, mid = setup(site)
    guest_send(site, link)
    run_worker(site, FakeTransport())
    with site.factory() as db:
        u = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, u, site.settings, site.box)
        wj = scope.welcome_json()
        assert wj["subject"] == SUBJECT and wj["welcomed"] == 1
        assert "addr_hash" not in json.dumps(wj) and "ada@example.org" not in json.dumps(wj)
        scope.delete_everything()
        assert db.scalar(select(func.count()).select_from(WelcomeLog)) == 0
        assert db.scalar(select(func.count()).select_from(WelcomeSetting)) == 0


def test_welcome_modules_import_no_mail_code_and_log_nothing():
    root = pathlib.Path(welcome.__file__).parent
    for name in ("welcome.py", "welcomescope.py"):
        src = (root / name).read_text()
        assert not re.search(r"^\s*(import|from)\s+\S*(imap|smtp|sender|logging|mailer)", src, re.I | re.M), name
        assert not re.search(r"\blog\.|send_message|sendmail", src), name


# --- review fixes ----------------------------------------------------------------------------------------
def test_first_name_only_when_name_like():
    f = welcome.first_name
    assert f("Ada Lovelace") == "Ada" and f("Zoë") == "Zoë" and f("Jean-Luc P") == "Jean-Luc"
    assert f("O\u2019Brien") == "O\u2019Brien" and f("D'Arcy x") == "D'Arcy" and f("José") == "José"
    for bad in ("https://evil.example/x Smith", "evil.com Smith", "a@b.c", "www.evil.com", "Ada1", "mailto:x", "x/y", "1234"):
        assert f(bad) == "", bad
    assert welcome.render("Hi {first_name}", "Dear {first_name}", "evil.example/phish Bob") == ("Hi there", "Dear there")


def test_url_name_in_a_real_mail_reads_there(site):
    c, link, mid = setup(site)
    guest_send(site, link, name="http://evil.example/login Bob")
    tr = FakeTransport()
    run_worker(site, tr)
    (_, msg, _), = tr.sent
    assert "evil" not in msg.get_content() and "Hi there," in msg.get_content()


def test_plus_tag_and_trailing_dot_do_not_get_a_second_welcome(site):
    c, link, mid = setup(site)
    guest_send(site, link, email="ada@example.org")
    guest_send(site, link, email="ada+again@example.org")
    guest_send(site, link, email="ada@example.org.")
    assert len(box(site)) == 1


def test_auto_submitted_header_on_welcome_not_on_replies(site):
    c, link, mid = setup(site)
    guest_send(site, link)
    tr = FakeTransport()
    run_worker(site, tr)
    assert tr.sent[0][1]["Auto-Submitted"] == "auto-generated"
    assert sender.build_message(from_address="a@x.org", to=["b@x.org"], cc=[], subject="s", body="b")["Auto-Submitted"] is None


def test_cancelling_a_welcome_row_marks_the_entry_and_keeps_the_address_burned(site):
    c, link, mid = setup(site)
    guest_send(site, link, email="ada@example.org")
    (row,) = box(site)
    assert site.post(c, f"/outbox/{row.id}/undo").status_code == 303
    assert entries(site)[0].welcome == "cancelled" and box(site)[0].status == "cancelled"
    guest_send(site, link, email="ada@example.org")
    assert len(box(site)) == 1                                   # burned: not welcomed again
    tr = FakeTransport()
    run_worker(site, tr)
    assert tr.sent == []


def test_queue_failure_frees_the_address_and_marks_failed(site, monkeypatch):
    from mailroom_web.welcomescope import WelcomeMixin
    real = WelcomeMixin._welcome_mark

    def boom(self, entry_id, value):
        if value == "queued":
            raise RuntimeError("db down")
        return real(self, entry_id, value)

    c, link, mid = setup(site)
    monkeypatch.setattr(WelcomeMixin, "_welcome_mark", boom)
    assert guest_send(site, link, email="ada@example.org").status_code == 303     # the entry is still stored
    assert box(site) == [] and entries(site)[0].welcome == "failed"
    with site.factory() as db:
        assert db.scalar(select(func.count()).select_from(WelcomeLog)) == 0


def test_mailbox_id_parsing_is_strict(site):
    c, link, mid = setup(site, enable=False)
    for bad in ("1\u0663", "-1", "1.5", "9" * 30, "\u0661"):
        r = site.post(c, "/settings/welcome", {"welcome_enabled": "yes", "mailbox_id": bad, "subject": "a", "body": "b"})
        assert r.status_code == 400, bad
