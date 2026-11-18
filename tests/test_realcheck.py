"""Slice 23: the real-mailbox check is read-only by construction, and prints counts only."""
import imaplib
import json
import pathlib

import pytest

from mailroom_web import imap_client, realcheck
from mailroom_web.realcheck import Forbidden, GuardedConn, GuardedSmtp, Recorder

from .conftest import NOW
from .fakeimap import FORBIDDEN, FakeServer
from .test_sync import ME, basic_server

BOX = dict(name="A", imap_host="imap.example.com", imap_port=993, user=ME,
           password="pw-very-secret", smtp_host="", smtp_port=587)


def guarded(server):
    rec = Recorder()
    conn = GuardedConn(server.connect(), rec)
    return conn, rec, server


def test_run_reads_and_reports_numbers_only():
    s = basic_server()
    report, ok = realcheck.run([BOX], connect_factory=s.connect, now=NOW)
    assert ok and report["result"] == "ok" and report["violations"] == 0
    row = report["mailboxes"][0]
    assert row["messages_read"] == 3 and row["inbox"] == 2 and row["sent"] == 1
    assert row["conversations"] == 2
    assert report["waiting_on_you"] == 1            # Lee's mail; Pat's got a reply
    text = json.dumps(report)
    for secret in ("Hello there", "Second", "pat@x.org", "lee@y.org", "Body one", "pw-very-secret",
                   "imap.example.com", ME):
        assert secret not in text
    allowed = set(realcheck.ALLOWED_PLAIN)
    assert set(report["commands"]) <= allowed
    assert not {c[0] for c in s.commands} & FORBIDDEN


@pytest.mark.parametrize("call", [
    lambda c: c.store("1", "+FLAGS", "\\Seen"),
    lambda c: c.copy("1", "Other"),
    lambda c: c.append("Sent", None, None, b"x"),
    lambda c: c.expunge(),
    lambda c: c.delete("Old"),
    lambda c: c.create("New"),
    lambda c: c.rename("a", "b"),
    lambda c: c.select('"INBOX"'),                       # a read-write SELECT
    lambda c: c.uid("STORE", "1", "+FLAGS", "\\Seen"),
    lambda c: c.uid("COPY", "1", "Other"),
    lambda c: c.uid("MOVE", "1", "Other"),
    lambda c: c.uid("EXPUNGE", "1"),
    lambda c: c.uid("FETCH", "1", "(BODY[])"),           # would set \Seen
    lambda c: c.uid("FETCH", "1", "(RFC822)"),
    lambda c: c.uid("FETCH", "1", "(UID BODY.PEEK[] STORE)"),
])
def test_recorder_blocks_every_write_and_never_sends_it(call):
    conn, rec, server = guarded(FakeServer())
    server.commands.clear()
    with pytest.raises(Forbidden):
        call(conn)
    assert rec.violations and server.commands == []     # not even recorded by the server


def test_allowed_commands_pass():
    conn, rec, server = guarded(FakeServer())
    conn.list()
    assert conn.select('"INBOX"', readonly=True)[0] == "OK"
    conn.uid("SEARCH", None, "ALL")
    conn.uid("FETCH", "1", "(UID BODY.PEEK[])")
    conn.uid("FETCH", "1", "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")
    conn.logout()
    assert not rec.violations
    assert {"EXAMINE", "SEARCH", "FETCH", "LIST", "LOGOUT"} <= set(rec.commands)


def test_a_forbidden_command_inside_the_sync_fails_the_run(monkeypatch):
    s = basic_server()
    monkeypatch.setattr(imap_client, "fetch_peek",
                        lambda conn, uids: conn.uid("FETCH", ",".join(map(str, uids)), "(UID BODY[])"))
    report, ok = realcheck.run([BOX], connect_factory=s.connect, now=NOW)
    assert not ok and report["result"] == "failed" and report["violations"] >= 1
    assert "FETCH-UNSAFE" in report["violation_kinds"]
    assert not any(c[0] == "FETCH" for c in s.commands)


def test_login_failure_is_reported_as_a_fixed_label():
    s = basic_server()
    s.fail_login = True
    report, ok = realcheck.run([BOX], connect_factory=s.connect, now=NOW)
    assert not ok
    assert "pw-very-secret" not in json.dumps(report) and "bad credentials" not in json.dumps(report)


class FakeSmtp:
    def __init__(self):
        self.calls = []

    def login(self, u, p):
        self.calls.append("login")

    def quit(self):
        self.calls.append("quit")

    def starttls(self, **k):
        self.calls.append("starttls")

    def sendmail(self, *a):
        self.calls.append("sendmail")

    def send_message(self, *a):
        self.calls.append("send_message")


def test_smtp_is_login_only_and_sending_is_blocked():
    rec, smtp = Recorder(), FakeSmtp()
    assert realcheck.smtp_check("smtp.example.com", 587, "u", "p", rec, lambda h, p: smtp) is None
    assert smtp.calls == ["login", "quit"] and not rec.violations
    g = GuardedSmtp(smtp, rec)
    for name in ("sendmail", "send_message", "data", "mail", "rcpt"):
        with pytest.raises(Forbidden):
            getattr(g, name)("x")
    assert "sendmail" not in smtp.calls and "send_message" not in smtp.calls
    assert len(rec.violations) == 5


def test_run_with_smtp_reports_ok():
    s = basic_server()
    box = dict(BOX, smtp_host="smtp.example.com")
    report, ok = realcheck.run([box], connect_factory=s.connect, smtp_factory=lambda h, p: FakeSmtp(),
                               now=NOW)
    assert ok and report["mailboxes"][0]["smtp"] == "ok"


def test_env_parsing_and_missing_env(capsys):
    env = {"REAL_WORK_IMAP_HOST": "h", "REAL_WORK_USER": "u", "REAL_WORK_PASSWORD": "p",
           "REAL_WORK_SMTP_HOST": "s", "REAL_WORK_SMTP_PORT": "465", "OTHER": "x"}
    [b] = realcheck.mailboxes_from_env(env)
    assert b["imap_port"] == 993 and b["smtp_port"] == 465 and b["user"] == "u"
    assert realcheck.main(env={}) == 2


def test_script_exists_and_is_independent():
    root = pathlib.Path(__file__).parent.parent
    src = (root / "scripts" / "real_check.py").read_text() + (root / "mailroom_web" / "realcheck.py").read_text()
    assert "~/Mailroom" not in src and "/Mailroom/" not in src
    assert "def main" in src


@pytest.mark.parametrize("call", [
    lambda c: c.uid("FETCH", "1", "(UID BODY.PEEK[HEADER\r\nX1 UID STORE 1:* +FLAGS (\\Deleted)\r\nX2 NOOP ])"),
    lambda c: c.uid("FETCH", "1 (BODY[])\r\nX3 NOOP", "(UID)"),
    lambda c: c.uid("SEARCH", None, "ALL\r\nX4 UID STORE 1 +FLAGS (\\Seen)"),
    lambda c: c.select('"INBOX"\r\nX5 DELETE "INBOX"', readonly=True),
    lambda c: c.uid("FETCH", "1", "()"),
    lambda c: c.uid("FETCH", "1", "(BODY.PEEK[]"),
    lambda c: c.list("x\r\nX6 DELETE y"),
])
def test_line_breaks_and_odd_arguments_never_reach_the_wire(call):
    conn, rec, server = guarded(FakeServer())
    server.commands.clear()
    with pytest.raises(Forbidden):
        call(conn)
    assert server.commands == []


def test_smtp_to_a_private_address_is_refused_before_connecting():
    rec = Recorder()
    assert realcheck.smtp_check("127.0.0.1", 587, "u", "p", rec) == "smtp host refused"


def test_more_than_five_mailboxes_and_bad_ports_give_a_report_not_a_traceback(capsys):
    s = basic_server()
    boxes = [dict(BOX, name=f"B{i}") for i in range(6)]
    report, ok = realcheck.run(boxes, connect_factory=s.connect, now=NOW)
    assert ok and len(report["mailboxes"]) == 6
    assert realcheck.main(env={"REAL_A_IMAP_HOST": "h", "REAL_A_IMAP_PORT": "me@private.example"}) == 2
    assert "private.example" not in capsys.readouterr().out


def test_no_database_file_is_written(tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))
    import tempfile
    tempfile.tempdir = None
    realcheck.run([BOX], connect_factory=basic_server().connect, now=NOW)
    assert list(tmp_path.iterdir()) == []
