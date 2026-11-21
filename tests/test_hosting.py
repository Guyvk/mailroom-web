import logging
import os
import pathlib
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, select, text

from mailroom_web import backup
from mailroom_web.db import Base
from mailroom_web.models import Mailbox, User

ROOT = pathlib.Path(__file__).resolve().parent.parent
PASS = "a-long-test-passphrase"


def alembic_cfg(url):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


# --- health ----------------------------------------------------------------------

def test_health_is_public_and_holds_no_data(site):
    r = site.client().get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_health_says_down_with_a_503_when_the_database_fails(site, monkeypatch):
    from sqlalchemy.orm import Session

    def boom(self, *a, **k):
        raise RuntimeError("db gone with secret-detail")
    monkeypatch.setattr(Session, "execute", boom)
    r = site.client().get("/health")
    assert r.status_code == 503 and r.json() == {"status": "down"} and "secret" not in r.text


# --- migrations -------------------------------------------------------------------

def test_baseline_migration_builds_exactly_the_models_schema(tmp_path):
    url = f"sqlite:///{tmp_path}/m.db"
    command.upgrade(alembic_cfg(url), "head")
    eng = create_engine(url)
    with eng.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diff == [], diff                     # fails when models.py changed without a new migration
    assert set(inspect(eng).get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}


def test_a_database_made_by_create_all_can_be_stamped_and_then_upgraded(tmp_path):
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/d.db"
    dbmod.init_db(dbmod.make_engine(url))
    command.stamp(alembic_cfg(url), "head")
    command.upgrade(alembic_cfg(url), "head")           # nothing to do, and no error


def test_migrations_need_a_database_url(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    done = subprocess.run([sys.executable, "-m", "alembic", "current"], cwd=ROOT, env=env,
                          capture_output=True, text=True)
    assert done.returncode != 0 and "DATABASE_URL" in (done.stderr + done.stdout)


# --- backups ----------------------------------------------------------------------

def make_db(tmp_path, n=2):
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/live.db"
    eng = dbmod.make_engine(url)
    dbmod.init_db(eng)
    from mailroom_web import crypto
    from .conftest import make_settings
    with dbmod.make_session_factory(eng, crypto.load_kek(make_settings()))() as db:
        for i in range(n):
            u = User(email=f"u{i}@example.com")
            db.add(u)
            db.flush()
            db.add(Mailbox(user_id=u.id, label="L", imap_host="h", imap_port=993, username="x",
                           password_enc="enc", smtp_host="", smtp_port=587))
        db.commit()
    eng.dispose()
    return url


def test_backup_is_encrypted_and_round_trips(tmp_path):
    url = make_db(tmp_path)
    path = backup.make_backup(url, tmp_path / "bk", PASS)
    blob = path.read_bytes()
    assert blob.startswith(b"MRBK1") and b"SQLite" not in blob and b"u0@example.com" not in blob
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert backup.verify_backup(path, PASS, url) == {"users": 2, "mailboxes": 2}
    target = f"sqlite:///{tmp_path}/restored.db"
    backup.restore_database(backup.decrypt_bytes(blob, PASS), target)
    con = create_engine(target).connect()
    assert con.execute(text("select count(*) from users")).scalar() == 2


def test_wrong_passphrase_damage_and_short_passphrase_are_refused(tmp_path):
    url = make_db(tmp_path)
    path = backup.make_backup(url, tmp_path / "bk", PASS)
    with pytest.raises(backup.BackupError):
        backup.decrypt_bytes(path.read_bytes(), "another-long-passphrase")
    damaged = bytearray(path.read_bytes())
    damaged[-5] ^= 1
    with pytest.raises(backup.BackupError):
        backup.decrypt_bytes(bytes(damaged), PASS)
    with pytest.raises(backup.BackupError):
        backup.decrypt_bytes(b"not a backup", PASS)
    with pytest.raises(backup.BackupError):
        backup.make_backup(url, tmp_path / "bk2", "short")


def test_restore_never_overwrites_without_force(tmp_path):
    url = make_db(tmp_path)
    path = backup.make_backup(url, tmp_path / "bk", PASS)
    plain = backup.decrypt_bytes(path.read_bytes(), PASS)
    with pytest.raises(backup.BackupError):
        backup.restore_database(plain, url)
    backup.restore_database(plain, url, force=True)


def test_thirty_day_rotation_deletes_older_backups_and_keeps_newer(tmp_path):
    url = make_db(tmp_path)
    d = tmp_path / "bk"
    now = datetime(2026, 12, 31, 3, 0, tzinfo=timezone.utc)
    old = backup.make_backup(url, d, PASS, now - timedelta(days=31))
    edge = backup.make_backup(url, d, PASS, now - timedelta(days=29))
    assert old.exists()
    new = backup.make_backup(url, d, PASS, now)                 # the run prunes
    assert not old.exists() and edge.exists() and new.exists()
    assert backup.KEEP_DAYS == 30 and [p.name for _, p in backup.list_backups(d)] == [edge.name, new.name]


def test_no_half_written_backup_and_nothing_secret_is_logged(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    url = make_db(tmp_path)
    backup.make_backup(url, tmp_path / "bk", PASS)
    assert not list((tmp_path / "bk").glob("*.part"))
    text_ = "\n".join(r.getMessage() for r in caplog.records)
    assert PASS not in text_ and "u0@example.com" not in text_ and str(tmp_path) not in text_


def test_cli_backup_verify_and_restore(tmp_path):
    url = make_db(tmp_path)
    env = dict(os.environ, DATABASE_URL=url, BACKUP_DIR=str(tmp_path / "bk"), BACKUP_PASSPHRASE=PASS,
               PYTHONPATH=str(ROOT))
    run = lambda *a: subprocess.run([sys.executable, "-m", "mailroom_web.backup", *a], env=env,
                                    capture_output=True, text=True, cwd=ROOT)
    assert run("backup").returncode == 0
    ver = run("verify")
    assert ver.returncode == 0 and "restore test ok" in ver.stdout and "'users': 2" in ver.stdout
    assert PASS not in ver.stdout + ver.stderr
    bak = next((tmp_path / "bk").glob("*.bak"))
    env2 = dict(env, DATABASE_URL=f"sqlite:///{tmp_path}/new.db")
    done = subprocess.run([sys.executable, "-m", "mailroom_web.backup", "restore", str(bak)], env=env2,
                          capture_output=True, text=True, cwd=ROOT)
    assert done.returncode == 0 and (tmp_path / "new.db").exists()
    bad = subprocess.run([sys.executable, "-m", "mailroom_web.backup", "backup"],
                         env={k: v for k, v in env.items() if k != "BACKUP_PASSPHRASE"},
                         capture_output=True, text=True, cwd=ROOT)
    assert bad.returncode == 2


# --- deploy files -----------------------------------------------------------------

def test_deploy_files_exist_and_hold_no_real_secrets():
    for name in ("Dockerfile", "docker-compose.yml", "Caddyfile", "env.example", "README.md",
                 "systemd/mailroom-web.service", "systemd/mailroom-worker.service",
                 "systemd/mailroom-backup.service", "systemd/mailroom-backup.timer"):
        assert (ROOT / "deploy" / name).exists(), name
    docker = (ROOT / "deploy/Dockerfile").read_text()
    assert "USER mailroom" in docker and "uvicorn" in docker
    compose = (ROOT / "deploy/docker-compose.yml").read_text()
    assert "${POSTGRES_PASSWORD" in compose and "env_file: .env" in compose
    assert "BACKUP_DIR: /backups" in compose and "mailroom_web.worker" in compose
    assert "app.mailroom.studio" in (ROOT / "deploy/Caddyfile").read_text()
    web = (ROOT / "deploy/systemd/mailroom-web.service").read_text()
    assert "alembic upgrade head" in web and "NoNewPrivileges=true" in web
    assert "mailroom_web.backup verify" in (ROOT / "deploy/systemd/mailroom-backup.service").read_text()
    for p in (ROOT / "deploy").rglob("*"):
        if p.is_file() and p.name != "env.example":
            body = p.read_text()
            assert not re.search(r"(?i)(password|secret|passphrase)\s*[:=]\s*[A-Za-z0-9]{12,}", body) is not None, str(p)


def test_env_example_lists_what_production_needs():
    text_ = (ROOT / "deploy/env.example").read_text()
    for var in ("MAILROOM_SECRET_KEY", "BASE_URL", "MAIL_SMTP_HOST", "BACKUP_PASSPHRASE", "ADMIN_EMAILS",
                "POSTGRES_PASSWORD"):
        assert var in text_
    assert ".env" in (ROOT / ".gitignore").read_text().split()
    assert ".env" in (ROOT / ".dockerignore").read_text().split()           # secrets never enter an image


# --- review findings ------------------------------------------------------------------

def test_placeholder_secrets_are_refused():
    from mailroom_web.config import ConfigError, load_settings
    with pytest.raises(ConfigError):
        load_settings({"MAILROOM_SECRET_KEY": "change-me-at-least-32-random-characters"})
    with pytest.raises(backup.BackupError):
        backup.encrypt_bytes(b"x", "change-me-a-long-passphrase-kept-offline-too")


def test_managed_schema_mode_never_creates_tables_and_needs_a_migrated_database(tmp_path):
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/m.db"
    eng = dbmod.make_engine(url)
    with pytest.raises(dbmod.SchemaNotReady):
        dbmod.init_db(eng, managed=True)
    assert inspect(eng).get_table_names() == []                 # nothing was created behind Alembic's back
    command.upgrade(alembic_cfg(url), "head")
    dbmod.init_db(eng, managed=True)                           # fine once migrated
    eng.dispose()


def test_managed_mode_comes_from_the_environment(tmp_path, monkeypatch):
    from mailroom_web import db as dbmod
    monkeypatch.setenv("SCHEMA_MANAGED", "alembic")
    with pytest.raises(dbmod.SchemaNotReady):
        dbmod.init_db(dbmod.make_engine(f"sqlite:///{tmp_path}/e.db"))
    for name in ("docker-compose.yml", "env.example"):
        assert "SCHEMA_MANAGED" in (ROOT / "deploy" / name).read_text()


def test_sqlite_force_restore_is_atomic_and_drops_stale_journal_files(tmp_path):
    url = make_db(tmp_path)
    path = backup.make_backup(url, tmp_path / "bk", PASS)
    plain = backup.decrypt_bytes(path.read_bytes(), PASS)
    live = tmp_path / "live.db"
    (tmp_path / "live.db-wal").write_bytes(b"stale")
    backup.restore_database(plain, url, force=True)
    assert not (tmp_path / "live.db-wal").exists() and not (tmp_path / "live.db.restoring").exists()
    assert live.read_bytes() == plain


def test_backup_files_are_private_from_the_first_byte_and_stale_parts_are_swept(tmp_path):
    url = make_db(tmp_path)
    d = tmp_path / "bk"
    d.mkdir()
    stale = d / "mailroom-20200101T000000Z.bak.part"
    stale.write_bytes(b"junk")
    os.utime(stale, (0, 0))
    old_umask = os.umask(0o000)
    try:
        path = backup.make_backup(url, d, PASS)
    finally:
        os.umask(old_umask)
    assert oct(path.stat().st_mode & 0o777) == "0o600" and not stale.exists()


def test_docker_image_keeps_secrets_out_and_matches_the_server_version():
    ignore = (ROOT / ".dockerignore").read_text().split()
    for entry in (".git", "venv", ".env", "deploy/.env", "*.db"):
        assert entry in ignore, entry
    docker = (ROOT / "deploy/Dockerfile").read_text()
    assert "postgresql-client-16" in docker and "chown mailroom /backups" in docker
    compose = (ROOT / "deploy/docker-compose.yml").read_text()
    assert "|| true" not in compose and "backup verify" in compose
