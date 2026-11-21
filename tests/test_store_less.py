"""Slice 3: only headers and a 200-char preview are stored; full text is
fetched live, read-only, and never kept."""

import json
from datetime import timedelta

from sqlalchemy import select, text

from mailroom_web import db as dbmod
from mailroom_web import sync
from mailroom_web.models import Mailbox, Message, utcnow

from .conftest import NOW, d
from .fakeimap import FORBIDDEN, FakeServer, make_raw
from .helpers import make_mailbox

LONG = "word " * 400            # 2000 chars
ME = "me@example.com"


def long_server():
    s = FakeServer()
    s.add("INBOX", 1, make_raw("pat@x.org", ME, "Long one", "SECRETBODYSTART " + LONG + " TAILMARKER\n\nOn Mon, X wrote:\n> quoted\n\nINLINE-ANSWER-AFTER-QUOTE",
                               d(1), "p1@x"), d(1))
    return s


def run(site, mb, server):
    return sync.sync_mailbox(site.factory, mb, site.settings, site.box, server.connect, now=NOW)


def rows(site):
    with site.factory() as db:
        return list(db.scalars(select(Message)))


def test_sync_stores_preview_only(site):
    _, mb = make_mailbox(site)
    assert run(site, mb, long_server())
    m = rows(site)[0]
    assert 0 < len(m.preview) <= 200 and m.preview.startswith("SECRETBODYSTART")
    assert m.body_text == ""
    # Nothing in any stored column holds text beyond the preview.
    blob = " ".join(str(v) for v in vars(m).values())
    assert "TAILMARKER" not in blob


def test_whole_database_has_no_body_text(site):
    _, mb = make_mailbox(site)
    run(site, mb, long_server())
    with site.factory() as db:
        assert db.scalar(select(text("count(*) from messages where body_text <> ''"))) == 0


def seed_synced(site, email="a@example.com"):
    c = site.login(email)
    site.add_mailbox(c)
    site.imap = long_server()
    with site.factory() as db:
        mb_id = db.scalars(select(Mailbox).order_by(Mailbox.id.desc())).first().id
    run(site, mb_id, site.imap)
    with site.factory() as db:
        msg_id = db.scalar(select(Message.id).where(Message.mailbox_id == mb_id))
    return c, msg_id


def test_message_page_fetches_live_read_only_and_stores_nothing(site):
    c, msg_id = seed_synced(site)
    s = site.imap
    s.commands.clear()
    r = c.get(f"/messages/{msg_id}")
    assert r.status_code == 200
    assert "TAILMARKER" in r.text and "SECRETBODYSTART" in r.text
    assert "INLINE-ANSWER-AFTER-QUOTE" in r.text        # nothing cut from the live view
    cmds = [cmd[0] for cmd in s.commands]
    assert "EXAMINE" in cmds and "FETCH" in cmds
    assert not set(cmds) & FORBIDDEN
    assert all("PEEK" in str(cmd) for cmd in s.commands if cmd[0] == "FETCH")
    assert all(not m["seen"] for m in s.folders["INBOX"]["msgs"].values())
    with site.factory() as db:
        m = db.scalar(select(Message))
        assert m.body_text == "" and len(m.preview) <= 200
        assert "TAILMARKER" not in " ".join(str(v) for v in vars(m).values())


def test_message_page_is_404_for_someone_else(site):
    a, msg_id = seed_synced(site)
    b = site.login("b@example.com")
    site.imap.commands.clear()
    assert b.get(f"/messages/{msg_id}").status_code == 404
    assert site.imap.commands == []               # no mail server contacted
    assert a.get(f"/messages/{msg_id}").status_code == 200


def test_fetch_failure_shows_safe_message_and_preview(site, caplog):
    a, msg_id = seed_synced(site)
    site.imap.fail_fetch = True
    caplog.set_level("DEBUG")
    r = a.get(f"/messages/{msg_id}")
    assert r.status_code == 200 and "TAILMARKER" not in r.text
    assert "SECRETBODYSTART" in r.text
    assert "SECRETBODYSTART" not in caplog.text and "pat@x.org" not in caplog.text


def test_old_bodies_are_wiped_by_cleanup(site):
    _, mb = make_mailbox(site)
    with site.factory() as db:
        uid = db.scalar(select(Mailbox.user_id))
        for i in range(3):
            db.add(Message(user_id=uid, mailbox_id=mb, direction="inbox", uid=i + 1,
                           subject="s", date=NOW, body_text="FULL-OLD-BODY " + "x" * 500,
                           preview=""))
        db.commit()
    with site.factory() as db:
        assert sync.wipe_stored_bodies(db, batch=2) == 3
    with site.factory() as db:
        ms = list(db.scalars(select(Message)))
        assert all(m.body_text == "" and m.preview.startswith("FULL-OLD-BODY") and len(m.preview) <= 200
                   for m in ms)
        assert sync.wipe_stored_bodies(db) == 0          # idempotent


def test_startup_migrates_an_old_database(tmp_path):
    from sqlalchemy import create_engine
    from mailroom_web.db import make_engine
    url = f"sqlite:///{tmp_path}/old.db"
    eng = make_engine(url)
    dbmod.init_db(eng)
    with eng.begin() as c:
        c.execute(text("ALTER TABLE messages DROP COLUMN preview"))
        c.execute(text("INSERT INTO users (id,email,created_at) VALUES (1,'u@x','2026-01-01')"))
        c.execute(text("INSERT INTO mailboxes (id,user_id,label,imap_host,imap_port,username,password_enc,"
                       "password_len,smtp_host,smtp_port,created_at,inbox_last_uid,sent_last_uid,"
                       "sync_requested) VALUES (1,1,'m','h',993,'u','x',1,'',587,'2026-01-01',0,0,0)"))
        c.execute(text("INSERT INTO messages (user_id,mailbox_id,direction,uid,from_addr,from_name,to_json,"
                       "cc_json,reply_to_json,subject,body_text,unread,bulk,fetched_at) VALUES "
                       "(1,1,'inbox',1,'a','','[]','[]','[]','s','OLD FULL BODY',0,0,'2026-01-01')"))
    from mailroom_web import crypto
    from .conftest import make_settings
    kek = crypto.load_kek(make_settings())
    dbmod.init_db(make_engine(url), kek=kek)
    with make_engine(url).connect() as c:
        row = c.execute(text("select body_text, preview from messages")).one()
    assert row[0] == "" and crypto.is_token(row[1])            # the preview is made, and sealed (slice 67)
    with dbmod.make_session_factory(make_engine(url), kek)() as db:
        crypto.unlock(db, 1)
        assert db.scalar(select(Message)).preview == "OLD FULL BODY"
