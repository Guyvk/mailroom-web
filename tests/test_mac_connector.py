"""The Mac connector (slice 33): read-only on the Mac database, counts-only output, incremental
pushes, and a real round trip against the web app's sync API. MADE-UP rows only; never the owner's
real database, never the live server."""
import hashlib
import json
import socket
import sqlite3
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from sqlalchemy import select

from connectors.mac_mailroom import sync
from mailroom_web.app import create_app
from mailroom_web.mailer import MemoryMailer
from mailroom_web.models import Contact, Project, User
from mailroom_web.security import SecretBox
from mailroom_web.tenant import TenantScope

from .conftest import SECRET, make_settings

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = (ROOT / "docs/mac-mailroom/schema.sql").read_text()


@pytest.fixture
def macdb(tmp_path):
    path = tmp_path / "mailroom.db"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    conn.execute("""INSERT INTO contacts (id, display_name, email, company, kind, notes, alternate_emails, phone, links,
                    job_title, location, email_tags, follow_up, first_seen_iso, last_seen_iso, updated_at)
                    VALUES ('c1', 'Made Up', 'made.up@example.com', 'Example Co', 'person', 'some note',
                    '["alt@example.com"]', '+000', '["https://example.com"]', 'Boss', 'Nowhere', '["vip"]',
                    'call', '2025-01-01T10:00:00+00:00', '2025-02-01T10:00:00+00:00', '2025-02-01T10:00:00')""")
    conn.execute("""INSERT INTO contacts (id, display_name, email, kind, updated_at)
                    VALUES ('c2', 'Second', 'second@example.com', 'weird', '2025-03-01T10:00:00')""")
    conn.execute("""INSERT INTO opportunities (id, contact_id, title, notes, next_step, due, stage, outcome, created_at,
                    updated_at, organisation, rank, archived_at)
                    VALUES ('o1', 'c1', 'Made up job', 'n', 'ring', '2030-01-01', 'waiting', 'won',
                    '2025-02-01', '2025-02-02T10:00:00', 'Example Co', 2.5, NULL)""")
    conn.commit()
    conn.close()
    return path


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def args(tmp_path, db, url="http://127.0.0.1:9", dry=False):
    a = sync.argparse.Namespace(db=str(db), state=str(tmp_path / "state.json"),
                                changes=str(tmp_path / "changes.json"), url=url, dry_run=dry)
    return a


def test_database_is_opened_read_only_and_never_written(macdb, tmp_path, capsys):
    before = digest(macdb)
    conn = sync.open_readonly(macdb)
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("UPDATE contacts SET notes = 'x'")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO contacts (id, updated_at) VALUES ('z', 'now')")
    conn.close()
    assert sync.run(args(tmp_path, macdb, dry=True)) == 0
    assert digest(macdb) == before
    assert "mode=ro" in Path(sync.__file__).read_text() and "query_only" in Path(sync.__file__).read_text()


def test_dry_run_prints_counts_only_and_saves_nothing(macdb, tmp_path, capsys):
    assert sync.run(args(tmp_path, macdb, dry=True)) == 0
    out = capsys.readouterr().out
    assert "2 contacts" in out and "1 opportunities" in out
    for secret in ("Made Up", "made.up", "example.com", "Example Co", "some note", "Made up job"):
        assert secret not in out
    assert not (tmp_path / "state.json").exists() and not (tmp_path / "changes.json").exists()


def test_mapping(macdb):
    conn = sync.open_readonly(macdb)
    contacts, opps, marks = sync.read_changed(conn, {})
    c1, c2 = contacts
    assert c1["external_id"] == "c1" and c1["name"] == "Made Up" and c1["organisation"] == "Example Co"
    assert c1["other_emails"] == ["alt@example.com"] and c1["tags"] == ["vip"] and c1["links"] == ["https://example.com"]
    assert c1["first_contact"].startswith("2025-01-01") and c2["kind"] == "unknown"
    o = opps[0]
    assert (o["external_id"], o["contact_external_id"], o["stage"], o["outcome"], o["rank"]) == ("o1", "c1", "waiting", "", 2.5)
    assert o["archived"] is False
    assert marks == {"contacts_since": "2025-03-01T10:00:00", "opps_since": "2025-02-02T10:00:00"}
    assert sync.read_changed(conn, marks)[0:2] == ([], [])
    conn.close()


def test_token_and_url_rules(monkeypatch):
    assert sync.get_token({"MAILROOM_WEB_TOKEN": " mrw_abc "}) == "mrw_abc"
    monkeypatch.setattr(sync.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    with pytest.raises(sync.SyncError):
        sync.get_token({})
    assert sync.check_url("https://app.mailroom.studio/") == "https://app.mailroom.studio"
    assert sync.check_url("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    for bad in ("http://app.mailroom.studio", "ftp://x", "file:///etc/passwd"):
        with pytest.raises(sync.SyncError):
            sync.check_url(bad)


class Live:
    def __init__(self, tmp):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.settings = make_settings(database_url=f"sqlite:///{tmp / 'web.db'}", base_url=self.url)
        self.app = create_app(self.settings, mailer=MemoryMailer())
        self.factory = self.app.state.session_factory
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning"))
        threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)

    def stop(self):
        self.server.should_exit = True


def test_round_trip_against_the_real_api(macdb, tmp_path, capsys):
    live = Live(tmp_path)
    try:
        with live.factory() as db:
            u = User(email="owner@example.com")
            db.add(u)
            db.commit()
            _, raw = TenantScope(db, u, live.settings, SecretBox(SECRET)).create_token("Mac")
        env = {"MAILROOM_WEB_TOKEN": raw}
        a = args(tmp_path, macdb, url=live.url)
        assert sync.run(a, env) == 0
        out = capsys.readouterr().out
        assert "contacts_created=2" in out and "opportunities_created=1" in out
        assert "Made Up" not in out and "example.com" not in out
        with live.factory() as db:
            assert {c.name for c in db.scalars(select(Contact))} == {"Made Up", "Second"}
            p = db.scalar(select(Project))
            assert p.title == "Made up job" and p.stage == "waiting" and p.contact_id is not None
            cid = db.scalar(select(Contact.id).where(Contact.external_id == "c1"))
        # nothing changed on the Mac: the next run pushes nothing
        assert sync.run(a, env) == 0
        assert "pushed nothing" in capsys.readouterr().out
        # a change on the Mac is pushed incrementally
        conn = sqlite3.connect(macdb)
        conn.execute("UPDATE opportunities SET next_step = 'visit', updated_at = '2025-04-01T00:00:00' WHERE id = 'o1'")
        conn.commit()
        conn.close()
        assert sync.run(a, env) == 0
        assert "opportunities_updated=1" in capsys.readouterr().out
        # an edit on the web is saved for the Mac app to apply; the Mac database stays untouched
        import urllib.request
        from urllib.parse import urlencode
        with live.factory() as db:
            u = db.scalar(select(User))
            TenantScope(db, u, live.settings, SecretBox(SECRET)).update_contact(cid, {"name": "Made Up", "notes": "web note"})
        before = digest(macdb)
        assert sync.run(a, env) == 0
        assert "pulled 1 contacts" in capsys.readouterr().out
        saved = json.loads((tmp_path / "changes.json").read_text())
        assert saved["contacts"][0]["external_id"] == "c1" and saved["contacts"][0]["notes"] == "web note"
        assert digest(macdb) == before
        # a bad token is a plain stop with no data in the message
        assert sync.main(["--db", str(macdb), "--state", str(tmp_path / "s2.json"), "--changes", str(tmp_path / "c2.json"),
                          "--url", live.url], {"MAILROOM_WEB_TOKEN": "mrw_wrong"}) == 1
        err = capsys.readouterr().err
        assert "401" in err and "example.com" not in err
    finally:
        live.stop()


def test_connector_is_standard_library_only():
    src = (ROOT / "connectors/mac_mailroom/sync.py").read_text()
    imports = {l.split()[1].split(".")[0] for l in src.splitlines() if l.startswith(("import ", "from "))}
    allowed = {"argparse", "json", "os", "shutil", "tempfile", "sqlite3", "subprocess", "sys", "urllib", "pathlib", "__future__"}
    assert imports <= allowed, imports - allowed


def test_reading_creates_no_files_next_to_the_mac_database(tmp_path, capsys):
    import os
    d = tmp_path / "macapp"
    d.mkdir()
    path = d / "m.db"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO contacts (id, display_name, email, updated_at) VALUES ('c1','A','a@example.com','2025-01-01')")
    conn.commit()
    conn.close()
    for extra in ("-wal", "-shm"):
        if (d / ("m.db" + extra)).exists():
            (d / ("m.db" + extra)).unlink()
    before = sorted(os.listdir(d))
    assert sync.run(args(tmp_path, path, dry=True)) == 0
    assert sorted(os.listdir(d)) == before and "1 contacts" in capsys.readouterr().out


@pytest.mark.parametrize("app_is_open", [False, True])
def test_snapshot_leaves_write_ahead_mode_and_keeps_recent_rows(tmp_path, app_is_open):
    """Newer SQLite opens a WAL file without its side files read-only; the one in macOS's Python does not.
    So check the copy's mode rather than rely on this machine's SQLite to fail."""
    path = tmp_path / "m.db"
    app = sqlite3.connect(path)
    app.execute("PRAGMA journal_mode=WAL")
    app.executescript(SCHEMA)
    app.execute("INSERT INTO contacts (id, display_name, updated_at) VALUES ('c1','A','2025-01-01')")
    app.commit()
    if not app_is_open:
        app.close()
    before = digest(path)
    into = tmp_path / "copy"
    into.mkdir()
    conn = sync.open_readonly(sync.snapshot(path, into))
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    assert conn.execute("SELECT count(*) FROM contacts").fetchone()[0] == 1
    conn.close()
    assert digest(path) == before
    app.close()


def test_every_contact_batch_goes_before_any_opportunity_and_files_are_private(macdb, tmp_path, monkeypatch):
    import os
    conn = sqlite3.connect(macdb)
    conn.executemany("INSERT INTO contacts (id, display_name, email, updated_at) VALUES (?,?,?,?)",
                     [(f"x{i}", "N", f"n{i}@example.com", "2025-05-01") for i in range(sync.BATCH + 5)])
    conn.commit()
    conn.close()
    sent = []

    def fake_call(base, token, method, path, body=None):
        if method == "POST":
            sent.append((len(body["contacts"]), len(body["opportunities"])))
            return {"contacts_created": len(body["contacts"])}
        return {"cursor": "c", "contacts": [], "opportunities": []}
    monkeypatch.setattr(sync, "call", fake_call)
    assert sync.run(args(tmp_path, macdb, url="https://example.com"), {"MAILROOM_WEB_TOKEN": "mrw_t"}) == 0
    contact_batches = [s for s in sent if s[0]]
    assert sent.index(contact_batches[-1]) < sent.index((0, 1)) and len(contact_batches) == 2
    assert oct(os.stat(tmp_path / "state.json").st_mode)[-3:] == "600"
    assert oct(os.stat(tmp_path / "changes.json").st_mode)[-3:] == "600"


def test_contacts_waiting_for_apply_are_sent_once_with_their_opportunities(tmp_path):
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE contacts (id TEXT PRIMARY KEY);
        CREATE TABLE pending (kind TEXT, key TEXT, payload TEXT, updated_at TEXT);
        CREATE TABLE opportunities (id TEXT, contact_id TEXT, title TEXT, organisation TEXT, notes TEXT, next_step TEXT,
            due TEXT, stage TEXT, outcome TEXT, rank REAL, archived_at TEXT, closed_at TEXT, updated_at TEXT);
        INSERT INTO contacts VALUES ('already-applied');
        INSERT INTO opportunities (id, contact_id, title, stage) VALUES ('o1', 'w1', 'One', 'open'), ('o2', 'w1', 'Two', 'open');
    """)
    person = {"display_name": "Ana Example", "email": "ana@example.org", "kind": "person", "discipline": "Music",
              "phone": ["+351000000000"], "links": ["https://maps.apple.com/?ll=1.5", "-8.5&q=Met", "https://example.org/"]}
    for kind, key in (("added", "w1"), ("added", "already-applied"), ("handled", "m1")):
        db.execute("INSERT INTO pending VALUES (?, ?, ?, '')", (kind, key, json.dumps(person)))
    contacts, opps, sent = sync.read_waiting(db, {}, {"o2"})
    assert [c["external_id"] for c in contacts] == ["w1"]
    assert contacts[0]["phone"] == "+351000000000" and contacts[0]["tags"] == ["Music"]
    assert contacts[0]["links"] == ["https://maps.apple.com/?ll=1.5,-8.5&q=Met", "https://example.org/"]
    assert [o["external_id"] for o in opps] == ["o1"]                  # o2 was edited on the web: left alone
    db.execute("UPDATE pending SET updated_at = 'later'")
    assert sync.read_waiting(db, {"waiting_sent": sent})[:2] == ([], [])
    db.execute("UPDATE pending SET payload = ? WHERE key = 'w1'", (json.dumps({**person, "notes": "New"}),))
    contacts, opps, _ = sync.read_waiting(db, {"waiting_sent": sent})
    assert [c["notes"] for c in contacts] == ["New"] and opps == []
