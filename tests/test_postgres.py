"""The same app on a real Postgres (a throwaway local cluster; skipped if unavailable)."""

import re
import zipfile, io
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text

from mailroom_web import backup, db as dbmod, sync
from mailroom_web.db import Base
from mailroom_web.models import Mailbox, Message, Outbox, User, UserDay, utcnow

from .conftest import Site
from .fakeimap import FakeServer, make_raw
from .pgfixture import pg_cluster, pg_url  # noqa: F401  (fixtures)
from .test_hosting import PASS, alembic_cfg


def test_migrations_build_the_schema_on_postgres(pg_url):
    command.upgrade(alembic_cfg(pg_url), "head")
    eng = create_engine(pg_url)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], diff
    assert set(inspect(eng).get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
    eng.dispose()


def test_startup_on_a_migrated_postgres_is_a_no_op_and_create_all_also_works(pg_url):
    command.upgrade(alembic_cfg(pg_url), "head")
    eng = dbmod.make_engine(pg_url)
    dbmod.init_db(eng)                      # the ALTER shortcuts must see the columns and do nothing
    eng.dispose()
    fresh = pg_url + "_x"
    from sqlalchemy.engine import make_url
    u = make_url(pg_url)
    admin = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{u.database}_x"'))
    try:
        e2 = dbmod.make_engine(u.set(database=u.database + "_x").render_as_string(hide_password=False))
        dbmod.init_db(e2)                   # the development path on Postgres
        assert "users" in inspect(e2).get_table_names()
        e2.dispose()
    finally:
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{u.database}_x" WITH (FORCE)'))
        admin.dispose()


def pg_site(pg_url):
    s = Site(database_url=pg_url)
    return s


def test_the_whole_flow_runs_on_postgres(pg_url):
    site = pg_site(pg_url)
    c = site.login("owner@example.com")
    assert site.add_mailbox(c, username="me@example.com").status_code == 303
    # Mail dated by the real clock, which the pages use: "waiting on you" only looks 30 days back.
    now = datetime.now(timezone.utc).replace(microsecond=0)
    three_days_ago, yesterday = now - timedelta(days=3), now - timedelta(days=1)
    srv = FakeServer()
    srv.add("INBOX", 1, make_raw("Pat <pat@x.org>", "me@example.com", "Hello there", "Body text", three_days_ago, "p1@x"),
            three_days_ago)
    srv.add("Sent", 1, make_raw("me@example.com", "lee@y.org", "Hi", "x", yesterday, "s1@me"), yesterday)
    site.imap = srv
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).one().id
    assert sync.sync_mailbox(site.factory, mb, site.settings, site.box, srv.connect)
    with site.factory() as db:
        mid = db.scalars(select(Message).where(Message.direction == "inbox")).one().id
        m = db.get(Message, mid)
        assert m.date.tzinfo is not None and m.date == three_days_ago   # tz-aware round trip
    today = c.get("/").text
    assert "Hello there" in today and re.search(r"waiting \d+ days", today)
    assert c.get(f"/messages/{mid}").status_code == 200                  # live read
    # reply + undo + journal
    r = site.post(c, f"/messages/{mid}/reply/send", {"body": "Thanks", "confirm": "yes", "cc": []})
    assert r.status_code == 303
    with site.factory() as db:
        o = db.scalars(select(Outbox)).one()
        assert o.status == "queued"
    site.post(c, f"/outbox/{o.id}/undo")
    assert "Undone" in c.get("/data/changes").text
    # later, piles, export, settings, legal, health
    assert site.post(c, f"/messages/{mid}/later", {"choice": "tomorrow"}).status_code == 303
    assert c.get("/piles/people").status_code == 200
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    assert "pat@x.org" in z.read("contacts.csv").decode()
    assert site.post(c, "/settings", {"morning_enabled": "yes", "morning_time": "07:30", "timezone": "Europe/Lisbon"}).status_code == 303
    assert site.client().get("/health").json() == {"status": "ok"} and site.client().get("/privacy").status_code == 200
    # opens are counted once a day even when two requests race the unique index
    c.get("/"), c.get("/")
    with site.factory() as db:
        assert len(db.scalars(select(UserDay)).all()) == 1
    # delete everything
    assert site.post(c, "/data/delete", {"confirm": "delete"}).status_code == 200
    with site.factory() as db:
        assert db.scalars(select(User)).all() == [] and db.scalars(select(Message)).all() == []


def test_isolation_and_unique_constraints_hold_on_postgres(pg_url):
    site = pg_site(pg_url)
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    site.add_mailbox(a, username="a@a.org")
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).one().id
    assert b.get(f"/mailboxes/{mb}/edit").status_code == 404
    assert site.post(b, f"/mailboxes/{mb}/delete").status_code == 404
    # six mailboxes at most, enforced server side
    for i in range(6):
        site.add_mailbox(a, username=f"x{i}@a.org", label=f"L{i}")
    with site.factory() as db:
        assert len(db.scalars(select(Mailbox)).all()) == 6


def test_backup_and_restore_test_on_postgres(pg_url, tmp_path):
    site = pg_site(pg_url)
    c = site.login("owner@example.com")
    site.add_mailbox(c)
    path = backup.make_backup(pg_url, tmp_path / "bk", PASS)
    assert path.read_bytes().startswith(b"MRBK1") and b"owner@example.com" not in path.read_bytes()
    assert backup.verify_backup(path, PASS, pg_url) == {"users": 1, "mailboxes": 1}
    # a real restore into a second empty database
    from sqlalchemy.engine import make_url
    u = make_url(pg_url)
    admin = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as cn:
        cn.execute(text(f'CREATE DATABASE "{u.database}_r"'))
    try:
        target = u.set(database=u.database + "_r").render_as_string(hide_password=False)
        backup.restore_database(backup.decrypt_bytes(path.read_bytes(), PASS), target)
        e = create_engine(target)
        with e.connect() as cn:
            assert cn.execute(text("select count(*) from users")).scalar() == 1
        e.dispose()
    finally:
        with admin.connect() as cn:
            cn.execute(text(f'DROP DATABASE IF EXISTS "{u.database}_r" WITH (FORCE)'))
        admin.dispose()


def test_restore_never_merges_into_a_database_that_has_data_and_a_failed_restore_changes_nothing(pg_url, tmp_path):
    command.upgrade(alembic_cfg(pg_url), "head")
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("insert into users (id,email,created_at) values (1,'old@example.com', now())"))
    path = backup.make_backup(pg_url, tmp_path / "bk", PASS)
    plain = backup.decrypt_bytes(path.read_bytes(), PASS)
    with eng.begin() as c:
        c.execute(text("delete from users"))
        c.execute(text("insert into users (id,email,created_at) values (2,'new@example.com', now())"))
    with pytest.raises(backup.BackupError):
        backup.restore_database(plain, pg_url)                       # not empty: refused, no merge
    with eng.connect() as c:
        assert [r[0] for r in c.execute(text("select email from users order by id"))] == ["new@example.com"]
    # forced restore replaces the contents, in one transaction
    backup.restore_database(plain, pg_url, force=True)
    with eng.connect() as c:
        assert [r[0] for r in c.execute(text("select email from users order by id"))] == ["old@example.com"]
    # a broken dump fails and leaves the live data as it was
    with pytest.raises(backup.BackupError):
        backup.restore_database(b"not a pg dump", pg_url, force=True)
    with eng.connect() as c:
        assert [r[0] for r in c.execute(text("select email from users order by id"))] == ["old@example.com"]
    eng.dispose()


def test_managed_startup_does_not_race_the_migration_on_postgres(pg_url):
    eng = dbmod.make_engine(pg_url)
    with pytest.raises(dbmod.SchemaNotReady):
        dbmod.init_db(eng, managed=True)
    command.upgrade(alembic_cfg(pg_url), "head")                    # still works: nothing was pre-created
    dbmod.init_db(eng, managed=True)
    eng.dispose()


def test_verify_sweeps_a_scratch_database_left_by_a_crashed_run(pg_url, tmp_path):
    from sqlalchemy.engine import make_url
    site = pg_site(pg_url)
    site.add_mailbox(site.login("owner@example.com"))
    u = make_url(pg_url)
    admin = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text('CREATE DATABASE "mailroom_restore_test_deadbeef"'))
    path = backup.make_backup(pg_url, tmp_path / "bk", PASS)
    backup.verify_backup(path, PASS, pg_url)
    with admin.connect() as c:
        left = c.execute(text("select count(*) from pg_database where datname like 'mailroom\\_restore\\_test\\_%'")).scalar()
    admin.dispose()
    assert left == 0


def test_forced_restore_also_removes_tables_a_newer_migration_added(pg_url, tmp_path):
    """The update rollback: tables the failed release created (even ones pointing at existing
    tables) must disappear, and the old state must come back, in one transaction."""
    command.upgrade(alembic_cfg(pg_url), "head")
    eng = create_engine(pg_url)
    with eng.begin() as c:
        c.execute(text("insert into users (id,email,created_at) values (1,'old@example.com', now())"))
    path = backup.make_backup(pg_url, tmp_path / "bk", PASS)
    plain = backup.decrypt_bytes(path.read_bytes(), PASS)
    with eng.begin() as c:                                  # what a bad release's migration might do
        c.execute(text("create table later_standalone (id int primary key)"))
        c.execute(text("create table later_child (id int primary key, user_id int references users(id))"))
        c.execute(text("insert into users (id,email,created_at) values (2,'new@example.com', now())"))
    backup.restore_database(plain, pg_url, force=True)
    with eng.connect() as c:
        assert [r[0] for r in c.execute(text("select email from users order by id"))] == ["old@example.com"]
        names = {r[0] for r in c.execute(text("select table_name from information_schema.tables where table_schema='public'"))}
    assert "later_standalone" not in names and "later_child" not in names and "users" in names
    eng.dispose()


def test_the_same_reply_pressed_twice_at_the_same_moment_is_queued_once(pg_url, monkeypatch):
    """The double-press guard reads and then writes; two requests at once must not both pass the read."""
    import threading
    import time
    from mailroom_web import sender
    from mailroom_web.tenant import TenantScope
    site = pg_site(pg_url)
    c = site.login("owner@example.com")
    assert site.add_mailbox(c, username="me@example.com").status_code == 303
    srv = FakeServer()
    when = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(days=1)
    srv.add("INBOX", 1, make_raw("Pat <pat@x.org>", "me@example.com", "Hello", "Body", when, "p1@x"), when)
    with site.factory() as db:
        mb = db.scalars(select(Mailbox)).one().id
    assert sync.sync_mailbox(site.factory, mb, site.settings, site.box, srv.connect)
    with site.factory() as db:
        mid, uid = db.scalars(select(Message)).one().id, db.scalars(select(User)).one().id
    real = sender.threading_headers                          # runs between the guard's read and the new row

    def slowly(message):
        time.sleep(0.7)
        return real(message)

    monkeypatch.setattr(sender, "threading_headers", slowly)
    ids, errors = [], []

    def press():
        try:
            with site.factory() as db:
                scope = TenantScope(db, db.get(User, uid), site.settings, site.box)
                ids.append(scope.queue_reply(mid, "Thanks", []).id)
        except Exception as e:                               # pragma: no cover - reported by the assert
            errors.append(repr(e))

    threads = [threading.Thread(target=press) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(timeout=30) for t in threads]
    with site.factory() as db:
        rows = db.scalars(select(Outbox)).all()
    assert not errors and len(rows) == 1 and ids == [rows[0].id, rows[0].id], (errors, len(rows))
