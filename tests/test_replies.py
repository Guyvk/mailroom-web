import json
import logging
import pathlib
import re
from datetime import timedelta

import pytest
from sqlalchemy import select

from mailroom_web import sender, worker
from mailroom_web.models import Mailbox, Message, Outbox, utcnow
from mailroom_web.sender import RealTransport, SendRefused, SendUncertain

from .conftest import NOW
from .helpers import first, first_id, rows, the  # noqa: F401
from .fakeimap import FakeServer
from .fakesend import FakeTransport


def seed(site, email="a@example.com", username="me@example.com", **msg):
    c = site.login(email)
    site.add_mailbox(c, username=username)
    with site.factory() as db:
        mb = the(db, Mailbox, username=username)
        fields = dict(
            user_id=mb.user_id, mailbox_id=mb.id, direction="inbox", uid=1,
            message_id_raw="orig1@x.org", references="<root@x.org>",
            from_addr="friend@x.org", from_name="Friend", subject="Lunch?",
            to_json=json.dumps([{"name": "", "email": username},
                                {"name": "", "email": "pal@x.org"}]),
            cc_json=json.dumps([{"name": "", "email": "boss@x.org"}]),
            preview="ORIGINAL-BODY", date=utcnow() - timedelta(days=1), thread_id="t1")
        fields.update(msg)
        m = Message(**fields)
        db.add(m)
        db.commit()
        return c, mb.id, m.id


def send(site, c, mid, body="Sounds good", cc=("pal@x.org", "boss@x.org"), **extra):
    data = dict(body=body, confirm="yes", cc=list(cc))
    data.update(extra)
    return site.post(c, f"/messages/{mid}/reply/send", data)


def run_worker(site, transport, later=60):
    return worker.sweep(site.factory, site.settings, site.box, FakeServer().connect,
                        now=utcnow() + timedelta(seconds=later), transport=transport)


def outbox(site):
    with site.factory() as db:
        return list(db.scalars(select(Outbox).order_by(Outbox.id)))


# --- recipients and Cc ---------------------------------------------------------

def test_recipient_cannot_be_injected(site):
    c, _, mid = seed(site)
    r = send(site, c, mid, to="evil@evil.org", recipients="evil@evil.org",
             reply_to="evil@evil.org", bcc="evil@evil.org")
    assert r.status_code == 303
    tr = FakeTransport()
    run_worker(site, tr)
    (_, msg, rcpts), = tr.sent
    assert rcpts == ["friend@x.org", "pal@x.org", "boss@x.org"]
    assert msg["To"] == "friend@x.org" and msg["Bcc"] is None
    assert "evil" not in msg.as_string()


def test_reply_to_header_wins_over_from(site):
    c, _, mid = seed(site, reply_to_json=json.dumps([{"name": "", "email": "desk@x.org"}]))
    assert send(site, c, mid).status_code == 303
    tr = FakeTransport(); run_worker(site, tr)
    assert tr.sent[0][1]["To"] == "desk@x.org"


def test_cc_only_untick_and_foreign_cc_refused(site):
    c, _, mid = seed(site)
    page = c.get(f"/messages/{mid}/reply").text
    assert page.count("checked") == 2 and "me@example.com\" checked" not in page
    r = send(site, c, mid, cc=("pal@x.org", "stranger@x.org"))
    assert r.status_code == 400 and outbox(site) == []
    assert send(site, c, mid, cc=("pal@x.org",)).status_code == 303
    tr = FakeTransport(); run_worker(site, tr)
    assert tr.sent[0][1]["Cc"] == "pal@x.org"
    assert "boss@x.org" not in tr.sent[0][2]


def test_user_own_address_not_offered_as_cc(site):
    c, _, mid = seed(site)
    assert "value=\"me@example.com\"" not in c.get(f"/messages/{mid}/reply").text


# --- confirm, threading --------------------------------------------------------

def test_confirm_required(site):
    c, _, mid = seed(site)
    r = site.post(c, f"/messages/{mid}/reply/send", dict(body="hi", cc=["pal@x.org"]))
    assert r.status_code == 400 and outbox(site) == []
    r = site.post(c, f"/messages/{mid}/reply/send",
                  dict(body="hi", confirm="no"))
    assert r.status_code == 400 and outbox(site) == []


def test_review_page_shows_full_message_and_changes_nothing(site):
    c, _, mid = seed(site)
    r = site.post(c, f"/messages/{mid}/reply/review", dict(body="Hello there", cc=["pal@x.org"]))
    assert r.status_code == 200
    for needle in ["me@example.com", "friend@x.org", "pal@x.org", "Re: Lunch?", "Hello there"]:
        assert needle in r.text
    assert "boss@x.org" not in r.text.split("Cc:")[1].split("</p>")[0]
    assert outbox(site) == []


def test_threading_and_subject(site):
    c, _, mid = seed(site, subject="Re: Lunch?")
    send(site, c, mid)
    tr = FakeTransport(); run_worker(site, tr)
    msg = tr.sent[0][1]
    assert msg["Subject"] == "Re: Lunch?"
    assert msg["In-Reply-To"] == "<orig1@x.org>"
    assert msg["References"] == "<root@x.org> <orig1@x.org>"
    assert msg["From"] == "me@example.com"


def test_empty_body_refused(site):
    c, _, mid = seed(site)
    assert send(site, c, mid, body="   ").status_code == 400
    assert outbox(site) == []


# --- undo window, idempotence --------------------------------------------------

def test_nothing_sent_inside_undo_window(site):
    c, _, mid = seed(site)
    send(site, c, mid)
    tr = FakeTransport()
    assert run_worker(site, tr, later=1) == (0, 0) or tr.sent == []
    assert tr.sent == [] and outbox(site)[0].status == "queued"
    run_worker(site, tr, later=30)
    assert len(tr.sent) == 1


def test_undo_cancels_and_wipes(site):
    c, _, mid = seed(site)
    r = send(site, c, mid)
    page = r.headers["location"]
    assert "Undo" in c.get(page).text
    assert site.post(c, page + "/undo").status_code == 303
    row = outbox(site)[0]
    assert row.status == "cancelled" and row.body_text == "" and row.to_json == "[]"
    tr = FakeTransport(); run_worker(site, tr)
    assert tr.sent == []


def test_undo_too_late_does_nothing(site):
    c, _, mid = seed(site)
    page = send(site, c, mid).headers["location"]
    tr = FakeTransport(); run_worker(site, tr)
    site.post(c, page + "/undo")
    assert outbox(site)[0].status == "sent" and len(tr.sent) == 1


def test_double_send_impossible(site):
    c, _, mid = seed(site)
    send(site, c, mid); send(site, c, mid)          # double press
    assert len(outbox(site)) == 1
    tr = FakeTransport()
    run_worker(site, tr); run_worker(site, tr, later=120)
    assert len(tr.sent) == 1
    # a row already claimed ('sending') is never picked up again
    with site.factory() as db:
        db.execute(Outbox.__table__.update().values(status="queued"))
        db.commit()
    # claim guard: two passes at once cannot both win
    from mailroom_web import sender as s
    t2 = FakeTransport()
    now = utcnow() + timedelta(seconds=300)
    assert s._send_one(site.factory, outbox(site)[0].id, site.settings, site.box, t2, now)
    assert not s._send_one(site.factory, outbox(site)[0].id, site.settings, site.box, t2, now)
    assert len(t2.sent) == 1


def test_crash_while_sending_is_never_retried(site):
    c, _, mid = seed(site)
    send(site, c, mid)
    with site.factory() as db:
        db.execute(Outbox.__table__.update().values(
            status="sending", started_at=utcnow() - timedelta(hours=1)))
        db.commit()
    tr = FakeTransport(); run_worker(site, tr, later=0)
    assert tr.sent == [] and outbox(site)[0].status == "uncertain"


def test_smtp_failure_is_recorded_and_not_retried(site):
    c, _, mid = seed(site)
    send(site, c, mid)
    tr = FakeTransport(); tr.send_error = SendRefused("auth")
    run_worker(site, tr)
    row = outbox(site)[0]
    # owner decision 18 Dec 2026: a refused reply keeps its words (sealed, 7 days); see tests/test_failed_reply.py
    assert row.status == "failed" and row.body_text == "Sounds good" and row.in_reply_to == "" and tr.copies == []
    tr.send_error = None
    run_worker(site, tr, later=200)
    assert tr.sent == []
    tr.send_error = SendUncertain("OSError")
    send(site, c, mid, body="second try")
    run_worker(site, tr, later=400)
    assert outbox(site)[1].status == "uncertain"


# --- Sent copy -----------------------------------------------------------------

def test_sent_copy_filed_after_send(site):
    c, _, mid = seed(site)
    send(site, c, mid)
    tr = FakeTransport(); run_worker(site, tr)
    row = outbox(site)[0]
    assert row.status == "sent" and row.filed is True
    assert tr.copies[0][1] == tr.sent[0][1].as_bytes()
    assert row.body_text == "" and row.body_len == len("Sounds good") and len(row.body_hash) == 64


def test_append_failure_keeps_send_done_and_never_resends(site):
    c, _, mid = seed(site)
    send(site, c, mid)
    tr = FakeTransport(); tr.file_error = RuntimeError("boom")
    run_worker(site, tr)
    row = outbox(site)[0]
    assert row.status == "sent" and row.filed is False and row.file_error_class == "RuntimeError"
    run_worker(site, tr, later=500)
    assert len(tr.sent) == 1
    assert "could not file a copy" in c.get(f"/outbox/{row.id}").text


def test_real_transport_smtp_and_append(site, monkeypatch):
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None, **kw):
            calls.append(("connect", host, port, timeout))
        def starttls(self, context=None): calls.append("starttls")
        def login(self, u, p): calls.append("login")
        def send_message(self, msg, from_addr=None, to_addrs=None):
            calls.append(("send", from_addr, tuple(to_addrs)))
        def quit(self): calls.append("quit")

    monkeypatch.setattr("mailroom_web.sender.smtplib.SMTP", FakeSMTP)
    tr = RealTransport(site.settings)
    monkeypatch.setattr("mailroom_web.imap_client.socket.getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", ("127.0.0.1", 0))])
    params = dict(smtp_host="smtp.example.com", smtp_port=587, imap_host="imap.example.com",
                  imap_port=993, username="me@example.com", password="pw",
                  from_address="me@example.com", sent_folder=None)
    msg = sender.build_message(from_address="me@example.com", to=["a@x.org"], cc=[],
                               subject="Re: x", body="hi")
    tr.send(params, msg, ["a@x.org"])
    assert ("send", "me@example.com", ("a@x.org",)) in calls and "starttls" in calls
    assert calls[0][3] == sender.TIMEOUT

    srv = FakeServer(sent_name="Sent Items")
    monkeypatch.setattr("mailroom_web.imap_client.connect_imap",
                        lambda *a, **k: srv.connect())
    assert tr.file_copy(params, msg.as_bytes()) == "Sent Items"
    kinds = [c[0] for c in srv.commands]
    assert kinds.count("APPEND") == 1
    assert not {"SELECT", "EXAMINE", "STORE", "COPY", "EXPUNGE", "DELETE", "CREATE"} & set(kinds)
    folder, flags = srv.appended[0][0], srv.appended[0][1]
    assert folder == '"Sent Items"' and flags == r"(\Seen)"
    srv.fail_append = True
    with pytest.raises(Exception):
        tr.file_copy(params, msg.as_bytes())


def test_real_transport_refuses_private_host():
    from mailroom_web.config import Settings
    tr = RealTransport(Settings(secret_key="x" * 20, allow_private_hosts=False))
    with pytest.raises(SendRefused):
        tr.send(dict(smtp_host="localhost", smtp_port=587, username="u", password="p",
                     from_address="u@x.org"), None, [])


# --- tenant isolation ----------------------------------------------------------

def test_other_tenant_gets_404_everywhere(site):
    ca, _, mid = seed(site, "a@example.com", "a@a.org")
    cb, *_ = seed(site, "b@example.com", "b@b.org")
    assert cb.get(f"/messages/{mid}/reply").status_code == 404
    for path in ("review", "send", "edit"):
        r = site.post(cb, f"/messages/{mid}/reply/{path}", dict(body="x", confirm="yes"))
        assert r.status_code == 404, path
    assert outbox(site) == []
    page = send(site, ca, mid).headers["location"]
    assert cb.get(page).status_code == 404
    assert site.post(cb, page + "/undo").status_code == 404
    assert outbox(site)[0].status == "queued"


def test_cannot_reply_to_a_sent_message(site):
    c, _, mid = seed(site, direction="sent")
    assert c.get(f"/messages/{mid}/reply").status_code == 404


def test_no_smtp_server_blocks_sending(site):
    c = site.login("a@example.com")
    site.add_mailbox(c, smtp_host="")
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).one()
        m = Message(user_id=mb.user_id, mailbox_id=mb.id, direction="inbox", uid=1,
                    from_addr="f@x.org", date=utcnow()); db.add(m); db.commit(); mid = m.id
    assert send(site, c, mid).status_code == 400 and outbox(site) == []


# --- confinement and hygiene ---------------------------------------------------

def test_mailbox_writes_confined_to_sender_module():
    root = pathlib.Path(__file__).parent.parent / "mailroom_web"
    for f in root.glob("*.py"):
        text = f.read_text()
        if f.name != "sender.py":
            assert not re.search(r"\b(?:conn|server|imap|smtp)\.append\(", text), f.name
            assert not re.search(r"\.(store|expunge|copy|delete)\(", text) or f.name in ("tenant.py",), f.name
            if f.name != "mailer.py":                 # sign-in links, from our own address
                assert "send_message(" not in text and "sendmail(" not in text, f.name


def test_no_content_in_logs_on_send_path(site, caplog, capsys):
    c, _, mid = seed(site, preview="TOPSECRET-ORIGINAL")
    caplog.set_level(logging.DEBUG)
    send(site, c, mid, body="TOPSECRET-REPLY-BODY")
    tr = FakeTransport(); tr.file_error = RuntimeError("friend@x.org TOPSECRET-REPLY-BODY")
    run_worker(site, tr)
    send(site, c, mid, body="TOPSECRET-SECOND")
    tr.send_error = SendRefused("friend@x.org s3cret-pass")
    run_worker(site, tr, later=400)
    out = capsys.readouterr()
    blob = caplog.text + out.out + out.err
    assert "send ok" in blob and "send failed" in blob
    for needle in ["TOPSECRET", "friend@x.org", "pal@x.org", "s3cret-pass", "me@example.com"]:
        assert needle not in blob, needle
    for row in outbox(site):
        assert "TOPSECRET" not in repr(row.error_class) and "x.org" not in (row.error_class or "")


# --- parity 13 Dec: a wrong password shows at once, not after the undo window --------------------------------

def test_a_failing_login_is_refused_before_the_undo_window_starts(site):
    c, _, mid = seed(site)
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = send(site, c, mid)
    assert r.status_code == 400 and "did not accept that username and password" in r.text
    assert "Nothing was sent" in r.text
    assert outbox(site) == []                                  # nothing queued, so nothing waits 30 s to fail
    site.test_result = (True, "Incoming and outgoing mail both work.")
    assert send(site, c, mid).status_code == 303
    assert len(outbox(site)) == 1
    assert site.tested and site.tested[-1]["username"] == "me@example.com"


def test_the_digest_send_checks_the_login_too(site):
    c, _, mid = seed(site)
    site.test_result = (False, "Incoming mail: the server rejected the login")
    r = site.post(c, f"/m/api/messages/{mid}/reply/send", dict(body="hi", confirm="yes", cc=[]))
    assert r.status_code == 400 and r.json()["ok"] is False and "username and password" in r.json()["error"]
    assert outbox(site) == []
