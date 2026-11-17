"""Slice 19: off-server copies, the restore drill, rebuilding on a new server."""
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from mailroom_web import alerts, backup, offsite
from mailroom_web.mailer import MemoryMailer

from .conftest import make_settings
from .fakes3 import ACCESS, BUCKET, SECRET, FakeS3

PASS = "a-long-test-passphrase"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def s3():
    s = FakeS3()
    yield s
    s.close()


def cfg_of(s3, **over):
    return offsite.from_env(s3.env(**over))


def make_db(path, rows=1):
    con = sqlite3.connect(path)
    con.execute("create table users (id integer, email text)")
    con.execute("create table mailboxes (id integer)")
    for i in range(rows):
        con.execute("insert into users values (?, 'u@example.com')", (i,))
    con.commit()
    con.close()
    return f"sqlite:///{path}"


def backup_at(url, directory, when):
    return backup.make_backup(url, directory, PASS, now=when)


# --- the signature ----------------------------------------------------------------------------

def test_signature_matches_the_published_aws_example():
    """The GET Object example from the AWS Signature V4 documentation."""
    headers = {"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9",
               "x-amz-content-sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
               "x-amz-date": "20130524T000000Z"}
    auth = offsite.sign("GET", "/test.txt", {}, headers, headers["x-amz-content-sha256"],
                        "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "us-east-1", "20130524T000000Z")
    assert auth.endswith("Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
    assert "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date" in auth


def test_a_wrong_key_is_refused_by_the_storage_without_leaking_it(s3):
    cfg = cfg_of(s3, OFFSITE_SECRET_KEY="the-wrong-secret")
    with pytest.raises(offsite.OffsiteError) as e:
        offsite.S3(cfg).list("mailroom/")
    assert "403" in str(e.value) and "wrong-secret" not in str(e.value) and ACCESS not in str(e.value)


# --- configuration ----------------------------------------------------------------------------------

def test_off_until_all_four_settings_exist_and_https_is_required():
    assert offsite.from_env({}) is None
    assert offsite.from_env({"OFFSITE_ENDPOINT": "https://s3.example.test", "OFFSITE_BUCKET": "b"}) is None
    full = {"OFFSITE_ENDPOINT": "https://s3.example.test", "OFFSITE_BUCKET": "b",
            "OFFSITE_ACCESS_KEY": "a", "OFFSITE_SECRET_KEY": "s"}
    c = offsite.from_env(full)
    assert c.region == "eu-central-1" and c.prefix == "mailroom/"
    with pytest.raises(offsite.OffsiteError):
        offsite.from_env({**full, "OFFSITE_ENDPOINT": "http://s3.example.test"})
    assert offsite.from_env({**full, "OFFSITE_PREFIX": "x"}).prefix == "x/"


# --- copying and rotation ------------------------------------------------------------------------------

def test_new_backups_are_uploaded_once_and_rotation_matches_the_local_30_days(s3, tmp_path):
    url = make_db(tmp_path / "app.db")
    d = tmp_path / "bk"
    new = backup_at(url, d, NOW - timedelta(hours=3))
    cfg = cfg_of(s3)
    assert offsite.sync(d, cfg, NOW) == {"uploaded": 1, "deleted": 0}
    assert s3.objects[f"mailroom/{new.name}"] == new.read_bytes()
    assert b"u@example.com" not in new.read_bytes()                # only encrypted bytes leave the server
    assert offsite.sync(d, cfg, NOW) == {"uploaded": 0, "deleted": 0}
    # a remote copy older than 30 days is deleted, a 29-day-old one stays
    s3.objects["mailroom/mailroom-20261020T031500Z.bak"] = b"old"      # 28 days
    s3.objects["mailroom/mailroom-20261001T031500Z.bak"] = b"older"    # 47 days
    s3.objects["mailroom/notes.txt"] = b"not ours"
    assert offsite.sync(d, cfg, NOW)["deleted"] == 1
    assert "mailroom/mailroom-20261001T031500Z.bak" not in s3.objects
    assert "mailroom/mailroom-20261020T031500Z.bak" in s3.objects and "mailroom/notes.txt" in s3.objects


def test_a_half_uploaded_copy_is_uploaded_again(s3, tmp_path):
    url = make_db(tmp_path / "app.db")
    d = tmp_path / "bk"
    f = backup_at(url, d, NOW)
    s3.objects[f"mailroom/{f.name}"] = f.read_bytes()[:10]
    assert offsite.sync(d, cfg_of(s3), NOW)["uploaded"] == 1
    assert s3.objects[f"mailroom/{f.name}"] == f.read_bytes()


def test_listing_follows_continuation_pages(s3, tmp_path):
    s3.page_size = 2
    for i in range(1, 6):
        s3.objects[f"mailroom/mailroom-202611{i:02d}T031500Z.bak"] = b"x" * i
    assert len(offsite._backups(offsite.S3(cfg_of(s3)), cfg_of(s3))) == 5


def test_an_unreachable_storage_is_a_plain_error(tmp_path):
    cfg = offsite.from_env({"OFFSITE_ENDPOINT": "http://127.0.0.1:1", "OFFSITE_BUCKET": "b", "OFFSITE_ACCESS_KEY": "a",
                            "OFFSITE_SECRET_KEY": "s", "OFFSITE_ALLOW_HTTP": "1"})
    with pytest.raises(offsite.OffsiteError) as e:
        offsite.sync(tmp_path, cfg, NOW)
    assert "Could not reach" in str(e.value)


# --- the drill and the rebuild ---------------------------------------------------------------------------

def test_drill_restores_the_newest_offsite_copy_into_a_scratch_database(s3, tmp_path):
    url = make_db(tmp_path / "app.db", rows=3)
    d = tmp_path / "bk"
    backup_at(url, d, NOW - timedelta(days=1))
    offsite.sync(d, cfg_of(s3), NOW)
    out = offsite.drill(cfg_of(s3), PASS, url)
    assert out["users"] == 3 and out["backup"].startswith("mailroom-")
    with pytest.raises(backup.BackupError):                          # the passphrase must open the copy
        offsite.drill(cfg_of(s3), "not-the-passphrase", url)
    s3.objects.clear()
    with pytest.raises(offsite.OffsiteError):
        offsite.drill(cfg_of(s3), PASS, url)


def test_a_cut_short_download_is_refused(s3, tmp_path, monkeypatch):
    url = make_db(tmp_path / "app.db")
    f = backup_at(url, tmp_path / "bk", NOW)
    offsite.sync(tmp_path / "bk", cfg_of(s3), NOW)
    real = offsite.S3.get_file
    def short(self, key, dest):
        real(self, key, dest)
        open(dest, "r+b").truncate(5)
    monkeypatch.setattr(offsite.S3, "get_file", short)
    with pytest.raises(offsite.OffsiteError):
        offsite.fetch_latest(cfg_of(s3), tmp_path / "dl")


def test_rebuild_on_a_new_server_from_the_offsite_copy_alone(s3, tmp_path, monkeypatch, capsys):
    """The path in docs/OPERATIONS.md: the old server is gone, only the storage, the settings
    secrets and the passphrase remain."""
    old = make_db(tmp_path / "old.db", rows=4)
    backup_at(old, tmp_path / "oldbk", NOW)
    offsite.sync(tmp_path / "oldbk", cfg_of(s3), NOW)
    # a brand-new server: empty directories, same OFFSITE_* and BACKUP_PASSPHRASE
    new_db = tmp_path / "new.db"
    for k, v in s3.env().items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{new_db}")
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "newbk"))
    monkeypatch.setenv("BACKUP_PASSPHRASE", PASS)
    assert backup.main(["fetch", str(tmp_path / "dl")]) == 0
    got = next((tmp_path / "dl").glob("mailroom-*.bak"))
    assert backup.main(["restore", str(got)]) == 0
    con = sqlite3.connect(new_db)
    assert con.execute("select count(*) from users").fetchone()[0] == 4
    con.close()


# --- the commands, their status files and the alerts -----------------------------------------------------

def set_env(monkeypatch, tmp_path, s3=None, **over):
    monkeypatch.setenv("DATABASE_URL", make_db(tmp_path / "app.db"))
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setenv("BACKUP_PASSPHRASE", PASS)
    (tmp_path / "bk").mkdir(exist_ok=True)
    for k in list(__import__("os").environ):
        if k.startswith("OFFSITE_"):
            monkeypatch.delenv(k)
    for k, v in (s3.env(**over) if s3 else {}).items():
        monkeypatch.setenv(k, v)


def test_commands_do_nothing_and_write_no_status_while_the_feature_is_off(monkeypatch, tmp_path, capsys):
    set_env(monkeypatch, tmp_path)
    assert backup.main(["offsite"]) == 0 and backup.main(["drill"]) == 0
    assert "off" in capsys.readouterr().out
    assert list((tmp_path / "bk").glob("*-status.json")) == []


def test_offsite_and_drill_commands_record_success_and_failure(monkeypatch, tmp_path, s3):
    set_env(monkeypatch, tmp_path, s3)
    assert backup.main(["backup"]) == 0
    assert backup.main(["offsite"]) == 0
    assert json.loads((tmp_path / "bk" / "offsite-status.json").read_text())["ok"] is True
    assert backup.main(["drill"]) == 0
    assert json.loads((tmp_path / "bk" / "drill-status.json").read_text())["ok"] is True
    monkeypatch.setenv("OFFSITE_SECRET_KEY", "wrong")
    assert backup.main(["offsite"]) == 1
    st = json.loads((tmp_path / "bk" / "offsite-status.json").read_text())
    assert st["ok"] is False and "wrong" not in json.dumps(st)
    assert json.loads((tmp_path / "bk" / "status.json").read_text())["ok"] is True       # the local backup status is its own


def test_alerts_for_a_failing_old_or_missing_offsite_copy_and_drill(tmp_path):
    bk, st = tmp_path / "bk", tmp_path / "st"
    bk.mkdir()
    s = make_settings(state_dir=str(st), backup_dir=str(bk), operator_email="ops@example.test", offsite_on=True)
    m = MemoryMailer()
    kw = dict(fetch=lambda u: True, expiry=lambda h, p: NOW + timedelta(days=90), usage=lambda p: 1)

    def run(now, only=("offsite",)):
        alerts.run_checks(s, m, now, force=True, only=set(only), **kw)

    def stamp(name, ok, when, cls=""):
        (bk / name).write_text(json.dumps({"ok": ok, "at": when.isoformat(), "error_class": cls}))

    run(NOW)                                                          # just switched on: grace
    assert m.outbox == []
    run(NOW + timedelta(hours=40))                                    # never copied in 40 hours
    assert [x["subject"] for x in m.outbox] == ["Mailroom problem: the off-server backup copy is failing or old"]
    t = NOW + timedelta(hours=41)
    stamp("offsite-status.json", True, t)
    run(t)
    assert m.outbox[-1]["subject"].startswith("Mailroom cleared")
    stamp("offsite-status.json", False, t, "OffsiteError")
    n = len(m.outbox)
    run(t)
    assert "OffsiteError" in m.outbox[n]["body"]
    stamp("offsite-status.json", True, t)
    run(t)
    # the drill: overdue after 40 days of no success, failing at once when it fails
    later = NOW + timedelta(days=45)
    stamp("offsite-status.json", True, later)
    run(later)
    assert any("restore drill" in x["subject"] for x in m.outbox)
    stamp("drill-status.json", True, later)
    run(later)
    assert m.outbox[-1]["subject"].startswith("Mailroom cleared") and "restore drill" in m.outbox[-1]["subject"]
    stamp("drill-status.json", False, later, "BackupError")
    run(later)
    assert "BackupError" in m.outbox[-1]["body"]


def test_alerts_ignore_offsite_when_it_is_off(tmp_path):
    bk = tmp_path / "bk"
    bk.mkdir()
    s = make_settings(state_dir=str(tmp_path / "st"), backup_dir=str(bk), operator_email="ops@example.test")
    m = MemoryMailer()
    alerts.run_checks(s, m, NOW + timedelta(days=400), force=True, only={"offsite"})
    assert m.outbox == []


def test_no_key_or_backup_content_in_the_logs(monkeypatch, tmp_path, s3, caplog):
    set_env(monkeypatch, tmp_path, s3)
    with caplog.at_level(logging.DEBUG):
        backup.main(["backup"])
        backup.main(["offsite"])
        monkeypatch.setenv("OFFSITE_SECRET_KEY", "wrong")
        backup.main(["offsite"])
    text = caplog.text
    assert SECRET not in text and "wrong" not in text and PASS not in text and "u@example.com" not in text


def test_settings_know_when_offsite_is_on():
    from mailroom_web.config import load_settings
    base = {"MAILROOM_SECRET_KEY": "k" * 32}
    assert load_settings(base).offsite_on is False
    assert load_settings({**base, "OFFSITE_ENDPOINT": "https://s", "OFFSITE_BUCKET": "b",
                          "OFFSITE_ACCESS_KEY": "a", "OFFSITE_SECRET_KEY": "s"}).offsite_on is True


# --- review fixes --------------------------------------------------------------------------------------

def test_restore_never_sends_a_reply_that_may_already_have_gone_out(monkeypatch, tmp_path, capsys):
    from sqlalchemy import select
    from mailroom_web.models import Outbox
    from .conftest import Site
    from .helpers import make_mailbox
    db_file = tmp_path / "live.db"
    site = Site(database_url=f"sqlite:///{db_file}")
    uid, mb = make_mailbox(site)
    with site.factory() as db:
        for st in ("queued", "sending", "sent"):
            db.add(Outbox(user_id=uid, mailbox_id=mb, status=st, send_after=NOW, body_text="SECRET BODY",
                          to_json='["a@example.org"]', subject="s"))
        db.commit()
    url = f"sqlite:///{db_file}"
    f = backup_at(url, tmp_path / "bk", NOW)
    new = tmp_path / "new.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{new}")
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "bk"))
    monkeypatch.setenv("BACKUP_PASSPHRASE", PASS)
    assert backup.main(["restore", str(f)]) == 0
    assert "2 reply" in capsys.readouterr().out
    con = sqlite3.connect(new)
    rows = con.execute("select status, body_text, to_json from outbox order by id").fetchall()
    con.close()
    assert rows == [("uncertain", "", "[]"), ("uncertain", "", "[]"), ("sent", "SECRET BODY", '["a@example.org"]')][:2] + [rows[2]]
    assert rows[2][0] == "sent"


def test_fetch_can_list_and_pick_a_file_and_an_env_file_is_read_like_systemd(monkeypatch, tmp_path, s3, capsys):
    s3.objects["mailroom/mailroom-20261110T031500Z.bak"] = b"old-one"
    s3.objects["mailroom/mailroom-20261117T031500Z.bak"] = b"newest"
    envf = tmp_path / "env"
    lines = [f"{k}={v}" for k, v in s3.env().items()]
    lines += [f"DATABASE_URL=sqlite:///{tmp_path}/x.db", 'BACKUP_PASSPHRASE="has spaces & <angle> $dollar"', "# comment"]
    envf.write_text("\n".join(lines))
    for k in list(__import__("os").environ):
        if k.startswith(("OFFSITE_", "BACKUP_", "DATABASE_URL")):
            monkeypatch.delenv(k)
    assert backup.main(["--env-file", str(envf), "fetch", "--list"]) == 0
    out = capsys.readouterr().out.split()
    assert out == ["mailroom-20261110T031500Z.bak", "mailroom-20261117T031500Z.bak"]
    assert backup.main(["--env-file", str(envf), "fetch", str(tmp_path / "dl"), "--name", "mailroom-20261110T031500Z.bak"]) == 0
    assert (tmp_path / "dl" / "mailroom-20261110T031500Z.bak").read_bytes() == b"old-one"
    assert __import__("os").environ["BACKUP_PASSPHRASE"] == "has spaces & <angle> $dollar"
    assert backup.main(["--env-file", str(envf), "fetch", str(tmp_path / "dl"), "--name", "nope.bak"]) == 1


def test_an_incomplete_listing_is_an_error_not_a_shorter_list(s3):
    import xml.etree.ElementTree as ET
    client = offsite.S3(cfg_of(s3))
    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return (b'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><IsTruncated>true</IsTruncated>'
                    b'<Contents><Key>mailroom/a</Key><Size>1</Size></Contents></ListBucketResult>')
    client._request = lambda *a, **k: R()
    with pytest.raises(offsite.OffsiteError):
        client.list("mailroom/")


def test_the_drill_and_the_nightly_check_use_different_scratch_databases(tmp_path, s3, monkeypatch):
    seen = []
    real = backup.verify_backup
    monkeypatch.setattr(backup, "verify_backup", lambda path, pw, url, prefix="mailroom_restore_test_": seen.append(prefix) or {"users": 0, "mailboxes": 0})
    url = make_db(tmp_path / "a.db")
    backup_at(url, tmp_path / "bk", NOW)
    offsite.sync(tmp_path / "bk", cfg_of(s3), NOW)
    offsite.drill(cfg_of(s3), PASS, url)
    assert seen == ["mailroom_drill_test_"]


def test_status_files_are_replaced_atomically(tmp_path):
    backup.write_status(tmp_path, "offsite", True)
    assert json.loads((tmp_path / "offsite-status.json").read_text())["ok"] is True
    assert not list(tmp_path.glob("*.tmp"))
