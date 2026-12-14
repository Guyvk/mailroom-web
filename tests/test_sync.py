import logging
from datetime import timedelta

import pytest
from sqlalchemy import select

from mailroom_web import sync, worker
from mailroom_web.imap_client import ImapError
from mailroom_web.models import Mailbox, Message

from .conftest import NOW, Site, d
from .fakeimap import FORBIDDEN, FakeServer, make_raw
from .helpers import make_mailbox

ME = "me@example.com"


def run(site, mb_id, server, now=NOW):
    return sync.sync_mailbox(site.factory, mb_id, site.settings, site.box,
                             server.connect, now=now)


def stored(site, mb_id=None):
    with site.factory() as db:
        q = select(Message).order_by(Message.id)
        if mb_id:
            q = q.where(Message.mailbox_id == mb_id)
        return list(db.scalars(q))


def basic_server():
    s = FakeServer()
    s.add("INBOX", 1, make_raw("Pat <pat@x.org>", ME, "Hello there", "Body one",
                               d(2), "AbC.1@x.org"), d(2))
    s.add("INBOX", 2, make_raw("Lee <lee@y.org>", ME, "Second", "Body two", d(1), "m2@y.org"), d(1))
    s.add("Sent", 1, make_raw(ME, "pat@x.org", "Re: Hello", "Sure", d(1), "s1@me",
                              in_reply_to="AbC.1@x.org"), d(1), seen=True)
    return s


def commands(server):
    return [c[0] for c in server.commands]


def test_fetch_is_strictly_read_only(site):
    _, mb = make_mailbox(site)
    server = basic_server()
    assert run(site, mb, server)
    cmds = commands(server)
    assert not (set(cmds) & FORBIDDEN), cmds
    selects = [c for c in server.commands if c[0] in ("EXAMINE", "SELECT")]
    assert selects and all(c[0] == "EXAMINE" for c in selects)
    fetches = [c for c in server.commands if c[0] == "FETCH"]
    assert fetches and all("BODY.PEEK[]" in c[2] and "BODY[]" not in c[2].replace("BODY.PEEK[]", "")
                           for c in fetches)
    # nothing became \Seen on the server
    assert [m["seen"] for m in server.folders["INBOX"]["msgs"].values()] == [False, False]


def test_stores_headers_and_text_only_and_keeps_raw_message_id(site):
    _, mb = make_mailbox(site)
    run(site, mb, basic_server())
    msgs = stored(site, mb)
    assert len(msgs) == 3
    first = next(m for m in msgs if m.direction == "inbox" and m.uid == 1)
    assert first.message_id_raw == "AbC.1@x.org"          # case kept
    assert first.from_addr == "pat@x.org" and first.from_name == "Pat"
    assert first.subject == "Hello there" and first.preview == "Body one" and first.body_text == ""
    assert first.unread is True
    assert not hasattr(first, "body_html") and not hasattr(first, "raw")
    reply = next(m for m in msgs if m.direction == "sent")
    assert reply.in_reply_to == "<AbC.1@x.org>" and reply.thread_id == "abc.1@x.org"


def test_html_only_mail_is_stored_as_text(site):
    _, mb = make_mailbox(site)
    s = FakeServer()
    raw = (b"From: a@b.org\r\nTo: me@example.com\r\nSubject: Hi\r\nDate: Mon, 16 Nov 2026 09:00:00 +0000\r\n"
           b"Content-Type: text/html\r\n\r\n<p>Hello <b>world</b></p><script>x()</script>")
    s.add("INBOX", 1, raw, d(1))
    run(site, mb, s)
    assert stored(site)[0].preview == "Hello world" and stored(site)[0].body_text == ""


def test_first_sync_is_newest_month_then_incremental_by_uid(site):
    _, mb = make_mailbox(site)
    s = FakeServer()
    s.add("INBOX", 1, make_raw("old@x.org", ME, "Ancient", "x", d(200), "old@x"), d(200))
    s.add("INBOX", 2, make_raw("pat@x.org", ME, "Hello", "x", d(2), "p@x"), d(2))
    s.add("INBOX", 3, make_raw("lee@y.org", ME, "Second", "x", d(1), "l@y"), d(1))
    s.add("Sent", 1, make_raw(ME, "pat@x.org", "Re", "x", d(1), "s@me"), d(1))
    assert run(site, mb, s)
    assert len(stored(site, mb)) == 3                     # 200-day-old mail not fetched
    assert ("SEARCH", "SINCE", (NOW - timedelta(days=30)).strftime("%d-%b-%Y")) in s.commands

    s.commands.clear()
    s.add("INBOX", 4, make_raw("new@x.org", ME, "Fresh", "y", d(0), "n@x"), d(0))
    assert run(site, mb, s)
    assert ("SEARCH", "UID", "4:*") in [c for c in s.commands if c[0] == "SEARCH"] or \
           any(c[:2] == ("SEARCH", "UID") for c in s.commands)
    fetched = [c for c in s.commands if c[0] == "FETCH"]
    inbox_fetches = [c[1] for c in fetched]
    assert inbox_fetches == ["4"]                          # only the new UID
    assert len(stored(site, mb)) == 4
    with site.factory() as db:
        assert db.get(Mailbox, mb).inbox_last_uid == 4


def test_incremental_with_nothing_new_fetches_nothing_and_no_duplicates(site):
    _, mb = make_mailbox(site)
    s = basic_server()
    run(site, mb, s)
    s.commands.clear()
    assert run(site, mb, s)
    assert "FETCH" not in commands(s)
    assert len(stored(site, mb)) == 3


def test_unread_flag_is_re_read_every_sync(site):
    _, mb = make_mailbox(site)
    s = basic_server()
    run(site, mb, s)
    assert [m.unread for m in stored(site, mb) if m.direction == "inbox"] == [True, True]
    s.folders["INBOX"]["msgs"][1]["seen"] = True            # read elsewhere
    run(site, mb, s)
    flags = {m.uid: m.unread for m in stored(site, mb) if m.direction == "inbox"}
    assert flags == {1: False, 2: True}
    s.folders["INBOX"]["msgs"][1]["seen"] = False           # marked unread again
    run(site, mb, s)
    assert {m.uid: m.unread for m in stored(site, mb) if m.direction == "inbox"}[1] is True


def test_uidvalidity_change_resets_that_folder(site):
    _, mb = make_mailbox(site)
    s = basic_server()
    run(site, mb, s)
    s.folders["INBOX"]["validity"] = 99
    s.folders["INBOX"]["msgs"] = {1: {"raw": make_raw("z@z.org", ME, "After reset", "b", d(1), "z@z"),
                                     "date": d(1), "seen": True}}
    run(site, mb, s)
    inbox = [m for m in stored(site, mb) if m.direction == "inbox"]
    assert [m.from_addr for m in inbox] == ["z@z.org"]


def test_sent_folder_found_by_flag_and_by_name(site):
    _, mb = make_mailbox(site)
    s = FakeServer(sent_name="Verzonden berichten", sent_flag=False)
    s.add("Verzonden berichten", 1, make_raw(ME, "q@x.org", "Out", "b", d(1), "o@me"), d(1))
    assert run(site, mb, s)
    assert stored(site, mb)[0].direction == "sent"
    with site.factory() as db:
        assert db.get(Mailbox, mb).sent_folder == "Verzonden berichten"
    _, mb2 = make_mailbox(site, email="o2@example.com", username="o2@example.com")
    s2 = FakeServer(sent_name="Weird Folder Name", sent_flag=True)
    s2.add("Weird Folder Name", 1, make_raw(ME, "q@x.org", "Out", "b", d(1), "o2@me"), d(1))
    assert run(site, mb2, s2)
    assert stored(site, mb2)[0].direction == "sent"


def test_no_sent_folder_is_an_error_not_an_empty_set(site):
    _, mb = make_mailbox(site)
    s = FakeServer(sent_name="Stuff", sent_flag=False)
    assert run(site, mb, s) is False
    with site.factory() as db:
        err = db.get(Mailbox, mb).last_error
    assert "sent mail" in err and stored(site, mb) == []


def test_one_failing_mailbox_does_not_affect_others_and_records_error(site):
    _, good = make_mailbox(site, username="good@example.com")
    _, bad = make_mailbox(site, email="other@example.com", username="bad@example.com")
    good_server, bad_server = basic_server(), basic_server()
    bad_server.fail_login = True
    servers = {"good@example.com": good_server, "bad@example.com": bad_server}
    connect = lambda params: servers[params["username"]].connect(params)
    ok, failed = worker.sweep(site.factory, site.settings, site.box, connect, now=NOW, force=True)
    assert (ok, failed) == (1, 1)
    assert len(stored(site, good)) == 3 and stored(site, bad) == []
    with site.factory() as db:
        g, b = db.get(Mailbox, good), db.get(Mailbox, bad)
        assert g.last_error is None and g.last_sync_at is not None
        assert "rejected the login" not in (g.last_error or "")
        assert b.last_error and b.last_sync_at is None


def test_unexpected_exception_is_contained(site):
    _, mb = make_mailbox(site)
    def boom(params):
        raise RuntimeError("kaboom with secret-subject")
    assert sync.sync_mailbox(site.factory, mb, site.settings, site.box, boom, now=NOW) is False
    with site.factory() as db:
        err = db.get(Mailbox, mb).last_error
    assert "RuntimeError" in err and "secret-subject" not in err


def test_sync_is_atomic_failure_mid_way_stores_nothing(site):
    _, mb = make_mailbox(site)
    s = basic_server()
    s.fail_fetch = True
    assert run(site, mb, s) is False
    assert stored(site, mb) == []
    with site.factory() as db:
        m = db.get(Mailbox, mb)
        assert m.inbox_last_uid == 0 and m.last_sync_at is None and m.last_error
    s.fail_fetch = False                                    # recovers, error clears
    assert run(site, mb, s) is True
    with site.factory() as db:
        assert db.get(Mailbox, mb).last_error is None
    assert len(stored(site, mb)) == 3


def test_retention_deletes_messages_older_than_12_months(site):
    uid, mb = make_mailbox(site)
    with site.factory() as db:
        for i, days in enumerate([10, 364, 366, 800]):
            db.add(Message(user_id=uid, mailbox_id=mb, direction="inbox", uid=i + 1,
                           from_addr="a@b.org", date=NOW - timedelta(days=days)))
        db.add(Message(user_id=uid, mailbox_id=mb, direction="inbox", uid=9,
                       from_addr="a@b.org", date=None, fetched_at=NOW - timedelta(days=400)))
        db.commit()
    s = FakeServer()
    worker.sweep(site.factory, site.settings, site.box, s.connect, now=NOW, force=True)
    with site.factory() as db:
        left = sorted(m.uid for m in db.scalars(select(Message)))
    assert left == [1, 2]


def test_no_message_content_or_password_in_logs(site, caplog, capsys):
    pw = "imap-pass-xyz"
    _, mb = make_mailbox(site, password=pw)
    s = FakeServer()
    s.add("INBOX", 1, make_raw("Spy <spy@x.org>", ME, "TOPSECRET-SUBJECT-123",
                               "TOPSECRET-BODY-456", d(1), "id1@x"), d(1))
    s.add("Sent", 1, make_raw(ME, "spy@x.org", "TOPSECRET-SENT-789", "TOPSECRET-SENTBODY",
                              d(1), "id2@me"), d(1))
    caplog.set_level(logging.DEBUG)
    assert run(site, mb, s)
    s.fail_login = True
    assert run(site, mb, s, now=NOW + timedelta(minutes=1)) is False   # error path logs too
    worker.sweep(site.factory, site.settings, site.box, s.connect, now=NOW, force=True)
    out = capsys.readouterr()
    blob = caplog.text + out.out + out.err
    assert "sync ok" in blob and "sync failed" in blob     # we did capture something
    for needle in ["TOPSECRET", "spy@x.org", pw, "Spy"]:
        assert needle not in blob, needle


def test_real_connect_refuses_private_hosts():
    from mailroom_web import imap_client
    with pytest.raises(ImapError):
        imap_client.check_host("localhost", allow_private=False)
    imap_client.check_host("localhost", allow_private=True)


def test_synced_mail_gives_needs_you_from_the_sent_history(site):
    from mailroom_web import digest
    from mailroom_web.models import User
    from mailroom_web.tenant import TenantScope
    _, mb = make_mailbox(site)
    assert run(site, mb, basic_server())
    with site.factory() as db:
        user = db.scalar(select(User))
        r = digest.build_digest(TenantScope(db, user, site.settings, site.box), NOW)
    # Needs you is the Mac's: Pat is someone you have written to (the Sent copy), and writing back does not end it;
    # Lee is a stranger, so Lee is in a pile, not in Needs you.
    assert [x.from_addr for x in r["waiting"]] == ["pat@x.org"]
