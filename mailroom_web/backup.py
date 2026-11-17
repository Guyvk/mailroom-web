"""Encrypted backups, restore, and the restore test.

    python -m mailroom_web.backup backup   # DATABASE_URL, BACKUP_DIR, BACKUP_PASSPHRASE
    python -m mailroom_web.backup verify   # restores the newest backup into a scratch database and checks it
    python -m mailroom_web.backup restore FILE   # into DATABASE_URL (empty or --force)

A backup is the whole database (pg_dump custom format for Postgres, a consistent
copy for SQLite), encrypted with AES-256-GCM under a key derived (scrypt) from
BACKUP_PASSPHRASE. Backups older than KEEP_DAYS (30) are deleted on every run:
that is the "backups are gone 30 days after you delete your data" promise made on
/privacy and /data. The passphrase and the database password are never logged
and never put on a command line (the password goes in PGPASSWORD).
"""

import argparse
import logging
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

log = logging.getLogger("mailroom_web.backup")

KEEP_DAYS = 30
MAGIC = b"MRBK1"
NAME_RE = re.compile(r"^mailroom-(\d{8}T\d{6}Z)\.bak$")


class BackupError(Exception):
    """The message is safe to print."""


def _key(passphrase: str, salt: bytes) -> bytes:
    return Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.encode())


def encrypt_bytes(data: bytes, passphrase: str) -> bytes:
    if len(passphrase) < 12 or "change-me" in passphrase.lower():
        raise BackupError("BACKUP_PASSPHRASE must be a real passphrase of at least 12 characters.")
    salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
    return MAGIC + salt + nonce + AESGCM(_key(passphrase, salt)).encrypt(nonce, data, MAGIC)


def decrypt_bytes(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28:
        raise BackupError("This is not a Mailroom backup file.")
    salt = blob[len(MAGIC):len(MAGIC) + 16]
    nonce = blob[len(MAGIC) + 16:len(MAGIC) + 28]
    try:
        return AESGCM(_key(passphrase, salt)).decrypt(nonce, blob[len(MAGIC) + 28:], MAGIC)
    except InvalidTag:
        raise BackupError("Wrong passphrase, or the backup file is damaged.")


def _pg_env(url):
    env = dict(os.environ)
    if url.password:
        env["PGPASSWORD"] = url.password
    return env


def _pg_args(url):
    args = []
    if url.host:
        args += ["--host", url.host]
    if url.port:
        args += ["--port", str(url.port)]
    if url.username:
        args += ["--username", url.username]
    return args


def dump_database(database_url: str) -> bytes:
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        if not url.database or url.database == ":memory:":
            raise BackupError("Cannot back up an in-memory database.")
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "copy.db"
            src, dst = sqlite3.connect(url.database), sqlite3.connect(target)
            try:
                src.backup(dst)                       # a consistent copy, safe while the app runs
            finally:
                dst.close()
                src.close()
            return target.read_bytes()
    if url.get_backend_name() == "postgresql":
        cmd = ["pg_dump", "--format=custom", "--no-owner", "--no-privileges", *_pg_args(url), url.database]
        done = subprocess.run(cmd, env=_pg_env(url), capture_output=True)
        if done.returncode != 0:
            raise BackupError("pg_dump failed (exit code %d)." % done.returncode)
        return done.stdout
    raise BackupError("Only SQLite and Postgres can be backed up.")


def restore_database(plain: bytes, database_url: str, force: bool = False):
    """Restore into an EMPTY database (or replace one with force=True). A restore
    never merges into a database that has data, and a failed restore changes nothing
    (one transaction)."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        if not url.database or url.database == ":memory:":
            raise BackupError("Cannot restore into an in-memory database.")
        target = Path(url.database)
        if target.exists() and target.stat().st_size and not force:
            raise BackupError("The target database already exists. Use --force to replace it.")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".restoring")
        tmp.write_bytes(plain)
        for suffix in ("-wal", "-shm", "-journal"):          # stale files of the replaced database
            target.with_name(target.name + suffix).unlink(missing_ok=True)
        tmp.replace(target)                                   # atomic
        return
    if url.get_backend_name() == "postgresql":
        if not force:
            eng = create_engine(url)
            try:
                with eng.connect() as c:
                    n = c.execute(text("select count(*) from information_schema.tables "
                                       "where table_schema not in ('pg_catalog','information_schema')")).scalar()
            finally:
                eng.dispose()
            if n:
                raise BackupError("The target database is not empty. Restore into an empty database, "
                                  "or use --force to replace its contents.")
        fd, name = tempfile.mkstemp(suffix=".dump")
        try:
            with os.fdopen(fd, "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(plain)
            if force:
                _force_restore_pg(url, name)
                return
            cmd = ["pg_restore", "--no-owner", "--no-privileges", "--single-transaction", "--exit-on-error",
                   *_pg_args(url), "--dbname", url.database, name]
            done = subprocess.run(cmd, env=_pg_env(url), capture_output=True)
            if done.returncode != 0:
                raise BackupError("pg_restore failed (exit code %d); nothing was changed." % done.returncode)
        finally:
            Path(name).unlink(missing_ok=True)
        return
    raise BackupError("Only SQLite and Postgres can be restored.")


def _force_restore_pg(url, dump_path):
    """Replace the whole database with the dump, in ONE transaction: the public schema is dropped
    and the dump replayed, so tables a newer migration added (and anything else not in the dump)
    are gone too, and a failed replay leaves the database exactly as it was."""
    env = _pg_env(url)
    script = subprocess.run(["pg_restore", "--no-owner", "--no-privileges", "--exit-on-error", "-f", "-", dump_path],
                            env=env, capture_output=True)
    if script.returncode != 0:
        raise BackupError("pg_restore failed (exit code %d); nothing was changed." % script.returncode)
    done = subprocess.run(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction", *_pg_args(url),
                           "-d", url.database, "-c", "DROP SCHEMA IF EXISTS public CASCADE",
                           "-c", "CREATE SCHEMA public", "-f", "-"],
                          input=script.stdout, env=env, capture_output=True)
    if done.returncode != 0:
        raise BackupError("The restore failed (exit code %d); nothing was changed." % done.returncode)


def _stamp(now):
    return now.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def list_backups(directory):
    out = []
    for p in Path(directory).glob("mailroom-*.bak"):
        m = NAME_RE.match(p.name)
        if m:
            out.append((datetime.strptime(m.group(1), "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc), p))
    return sorted(out)


def prune(directory, now, keep_days=KEEP_DAYS) -> int:
    removed = 0
    for stale in Path(directory).glob("mailroom-*.bak.part"):        # an interrupted earlier run
        if now.timestamp() - stale.stat().st_mtime > 3600:
            stale.unlink(missing_ok=True)
    for when, path in list_backups(directory):
        if now - when > timedelta(days=keep_days):
            path.unlink()
            removed += 1
    return removed


def make_backup(database_url, directory, passphrase, now=None, keep_days=KEEP_DAYS) -> Path:
    now = now or datetime.now(timezone.utc)
    blob = encrypt_bytes(dump_database(database_url), passphrase)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"mailroom-{_stamp(now)}.bak"
    tmp = directory / (final.name + ".part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)       # private from the first byte
    with os.fdopen(fd, "wb") as f:
        f.write(blob)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(final)                                  # never a half-written backup under the real name
    removed = prune(directory, now, keep_days)
    log.info("backup written bytes=%d pruned=%d", final.stat().st_size, removed)
    return final


def verify_backup(path, passphrase, database_url, prefix="mailroom_restore_test_") -> dict:
    """The restore test: restore into a scratch database and read it back.
    Returns counts of users and mailboxes. Never touches the live database."""
    plain = decrypt_bytes(Path(path).read_bytes(), passphrase)
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        with tempfile.TemporaryDirectory() as tmp:
            scratch = Path(tmp) / "restore-test.db"
            scratch.write_bytes(plain)
            con = sqlite3.connect(scratch)
            try:
                return {"users": con.execute("select count(*) from users").fetchone()[0],
                        "mailboxes": con.execute("select count(*) from mailboxes").fetchone()[0]}
            finally:
                con.close()
    name = prefix + secrets.token_hex(4)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as c:
            # A crashed earlier run would leave a full copy of customer data behind: sweep it.
            for (old,) in c.execute(text("select datname from pg_database where datname like :p"),
                                    {"p": prefix.replace("_", "\\_") + "%"}).all():
                c.execute(text(f'DROP DATABASE IF EXISTS "{old}" WITH (FORCE)'))
            c.execute(text(f'CREATE DATABASE "{name}"'))
        try:
            restore_database(plain, url.set(database=name).render_as_string(hide_password=False))
            scratch = create_engine(url.set(database=name))
            with scratch.connect() as c:
                out = {"users": c.execute(text("select count(*) from users")).scalar(),
                       "mailboxes": c.execute(text("select count(*) from mailboxes")).scalar()}
            scratch.dispose()
            return out
        finally:
            with admin.connect() as c:
                c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mailroom_web.backup")
    parser.add_argument("--env-file", help="read settings from this file (KEY=VALUE lines, as systemd does)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("backup")
    sub.add_parser("verify")
    sub.add_parser("offsite")          # copy new backups to the off-server storage, rotate it
    sub.add_parser("drill")            # restore the newest off-server copy into a scratch database
    f = sub.add_parser("fetch")        # download an off-server copy (rebuilding a server)
    f.add_argument("dest", nargs="?")
    f.add_argument("--name", help="a specific backup file name (default: the newest)")
    f.add_argument("--list", action="store_true", help="only list the backups on the storage")
    r = sub.add_parser("restore")
    r.add_argument("file")
    r.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.env_file:
        _load_env_file(args.env_file)
    url = os.environ.get("DATABASE_URL", "")
    directory = os.environ.get("BACKUP_DIR", "")
    passphrase = os.environ.get("BACKUP_PASSPHRASE", "")
    if not (url and passphrase and (directory or args.cmd in ("restore", "drill", "fetch"))):
        print("Set DATABASE_URL, BACKUP_DIR and BACKUP_PASSPHRASE.", file=sys.stderr)
        return 2
    if args.cmd in ("offsite", "drill") and not _offsite_wanted():
        print("The off-server copy is off (OFFSITE_* not set). Nothing to do.")
        return 0
    tracked = args.cmd in ("backup", "verify", "offsite", "drill") and bool(directory)
    try:
        rc = _run(args, url, directory, passphrase)
    except Exception as e:
        if tracked:
            write_status(directory, args.cmd, False, type(e).__name__)
        raise
    if tracked:
        write_status(directory, args.cmd, rc == 0, "" if rc == 0 else "BackupFailed")
    return rc


def _load_env_file(path):
    """KEY=VALUE lines the way systemd reads them (a value may hold spaces, <> or $); never run as shell."""
    try:
        lines = Path(path).read_text().splitlines()
    except OSError as e:
        raise SystemExit(f"Cannot read {path} ({type(e).__name__}).")
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            if len(value) >= 2 and value[0] == value[-1] == '"':
                value = value[1:-1]
            os.environ[key] = value


def _offsite_wanted() -> bool:
    return all(os.environ.get(k, "").strip() for k in (
        "OFFSITE_ENDPOINT", "OFFSITE_BUCKET", "OFFSITE_ACCESS_KEY", "OFFSITE_SECRET_KEY"))


def write_status(directory, kind, ok, error_class=""):
    """status.json next to the backups: the alert check reads it (class names only)."""
    import json
    try:
        p = Path(directory)
        if not p.is_dir():
            return                                  # never create the backup directory just to say it failed
        name = "status.json" if kind in ("backup", "verify") else f"{kind}-status.json"
        tmp = p / (name + ".tmp")
        tmp.write_text(json.dumps(
            {"kind": kind, "ok": ok, "at": datetime.now(timezone.utc).isoformat(), "error_class": error_class}))
        tmp.replace(p / name)                       # readers never see a half-written file
    except OSError:
        pass


def _run(args, url, directory, passphrase):
    try:
        if args.cmd == "backup":
            print("wrote", make_backup(url, directory, passphrase).name)
        elif args.cmd in ("offsite", "drill", "fetch"):
            from . import offsite
            try:
                cfg = offsite.from_env()
                if cfg is None:
                    raise offsite.OffsiteError("Off-server storage is not set up (OFFSITE_* settings).")
                if args.cmd == "offsite":
                    print("offsite ok:", offsite.sync(directory, cfg))
                elif args.cmd == "drill":
                    print("restore drill ok:", offsite.drill(cfg, passphrase, url))
                elif args.list:
                    print("\n".join(offsite.list_names(cfg)) or "(no backups)")
                elif not args.dest:
                    raise offsite.OffsiteError("Say where to put it: backup fetch DIR [--name FILE].")
                else:
                    print("fetched", offsite.fetch_latest(cfg, args.dest, name=args.name))
            except offsite.OffsiteError as e:
                raise BackupError(str(e))
        elif args.cmd == "verify":
            found = list_backups(directory)
            if not found:
                raise BackupError("No backups found.")
            print("restore test ok:", verify_backup(found[-1][1], passphrase, url), found[-1][1].name)
        else:
            restore_database(decrypt_bytes(Path(args.file).read_bytes(), passphrase), url, args.force)
            print("restored")
            try:
                from .sender import settle_restored
                n = settle_restored(url)
                if n:
                    print(f"{n} reply(ies) that were waiting to be sent when the backup was made were set aside "
                          "(not sent again; the person can write them again).")
            except Exception as e:                    # an older schema without the table, say
                log.warning("restored replies not settled error_type=%s", type(e).__name__)
    except BackupError as e:
        print(str(e), file=sys.stderr)
        return 1
    except OSError as e:
        print(f"Backup failed: {type(e).__name__} (check the backup directory and its permissions).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
