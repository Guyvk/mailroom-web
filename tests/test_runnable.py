"""Slice 20: runnable without Claude: ending the service, key rotation, the settings check,
and no run-time dependency on anything of Guy's."""
import json
import os
import pathlib
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mailroom_web import check, ending, rotate
from mailroom_web.models import Mailbox, OAuthState, User
from mailroom_web.worker import sweep

from .conftest import Site
from .helpers import make_mailbox

ROOT = pathlib.Path(__file__).resolve().parent.parent
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


def admin_site(tmp_path, **kw):
    site = Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",), **kw)
    return site


def users(site):
    with site.factory() as db:
        return sorted(db.scalars(select(User.email)))


# --- ending the service -------------------------------------------------------------------------

def test_admin_starts_the_countdown_with_a_typed_phrase_and_the_date_is_90_days_out(tmp_path):
    site = admin_site(tmp_path)
    c = site.login("boss@example.com")
    assert "End the service" in c.get("/admin").text
    r = site.post(c, "/admin/end", {"phrase": "nope"})
    assert r.status_code == 400 and "exactly" in r.text and ending.load(site.settings) is None
    r = site.post(c, "/admin/end", {"phrase": "END MAILROOM"})
    assert r.status_code == 303
    st = ending.load(site.settings)
    announced = datetime.fromisoformat(st["announced"])
    assert (datetime.fromisoformat(st["end"]).replace(tzinfo=timezone.utc) - announced).days in (89, 90)
    assert "ending on" in c.get("/admin").text
    again = site.post(c, "/admin/end", {"phrase": "END MAILROOM"})
    assert again.status_code == 400 and "already" in again.text


def test_only_admins_can_end_or_cancel_and_both_need_csrf(tmp_path):
    site = admin_site(tmp_path)
    c = site.login("someone@example.com")
    assert site.post(c, "/admin/end", {"phrase": "END MAILROOM"}).status_code == 404
    assert site.post(c, "/admin/end/cancel").status_code == 404
    assert ending.load(site.settings) is None
    a = site.login("boss@example.com")
    assert a.post("/admin/end", data={"phrase": "END MAILROOM"}).status_code == 403
    assert site.client().post("/admin/end", data={"phrase": "END MAILROOM"}).status_code in (303, 403)


def test_without_a_state_dir_the_button_is_not_offered():
    site = Site(admin_emails=("boss@example.com",))
    c = site.login("boss@example.com")
    assert "STATE_DIR is not set" in c.get("/admin").text
    with pytest.raises(ending.EndingError):
        ending.announce(site.settings, "END MAILROOM", NOW)


def run_process(site, now):
    return ending.process(site.factory, site.settings, site.box, site.mailer, now)


def test_notice_then_final_export_then_deletion_on_the_date(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    site.login("b@example.com")
    uid, mb = make_mailbox(site, email="a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    n0 = len(site.mailer.outbox)
    assert run_process(site, NOW)["notified"] == 2
    notices = site.mailer.outbox[n0:]
    assert {m["to"] for m in notices} == {"a@example.com", "b@example.com"}
    assert all(end.strftime("%d %B %Y") in m["subject"] and "/data" in m["body"] for m in notices)
    assert run_process(site, NOW + timedelta(days=30)) == {"notified": 0, "final": 0, "deleted": 0}   # nothing twice
    n1 = len(site.mailer.outbox)
    assert run_process(site, end - timedelta(days=6))["final"] == 2
    finals = site.mailer.outbox[n1:]
    assert all("/data/download?e=" in m["body"] and "7 days" in m["body"] for m in finals)
    assert run_process(site, end - timedelta(days=5))["final"] == 0
    assert users(site) == ["a@example.com", "b@example.com"]                      # still there the day before
    assert run_process(site, end - timedelta(seconds=1))["deleted"] == 0
    out = run_process(site, end)
    assert out["deleted"] == 2 and users(site) == []
    with site.factory() as db:
        assert db.scalar(select(Mailbox.id)) is None                               # really gone
    assert ending.load(site.settings)["deleted"] is True
    assert run_process(site, end + timedelta(days=1)) == {"notified": 0, "final": 0, "deleted": 0}


def test_cancel_stops_everything_and_tells_the_people_who_were_told(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    run_process(site, NOW)
    n = len(site.mailer.outbox)
    assert ending.cancel(site.factory, site.settings, site.mailer, NOW) == 1
    assert "not ending after all" in site.mailer.outbox[n]["subject"]
    assert ending.load(site.settings) is None
    assert run_process(site, NOW + timedelta(days=200)) == {"notified": 0, "final": 0, "deleted": 0}
    assert users(site) == ["a@example.com"]
    with pytest.raises(ending.EndingError):
        ending.cancel(site.factory, site.settings, site.mailer, NOW)


def test_cancel_works_from_the_admin_page(tmp_path):
    site = admin_site(tmp_path)
    c = site.login("boss@example.com")
    site.post(c, "/admin/end", {"phrase": "END MAILROOM"})
    r = site.post(c, "/admin/end/cancel")
    assert r.status_code == 303 and ending.load(site.settings) is None


def test_a_tampered_state_file_with_a_short_notice_deletes_nothing(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    st = ending.load(site.settings)
    st["end"] = (NOW + timedelta(days=1)).date().isoformat()
    ending._save(site.settings, st)
    assert run_process(site, NOW + timedelta(days=2)) == {"notified": 0, "final": 0, "deleted": 0}
    assert users(site) == ["a@example.com"]


def test_a_mail_failure_is_retried_and_never_repeats_for_those_already_told(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    site.login("b@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    real = site.mailer.send
    def flaky(to, *a, **k):
        if to == "b@example.com":
            raise OSError("down")
        real(to, *a, **k)
    site.mailer.send = flaky
    assert run_process(site, NOW)["notified"] == 1
    site.mailer.send = real
    n = len(site.mailer.outbox)
    assert run_process(site, NOW + timedelta(hours=1))["notified"] == 1
    assert [m["to"] for m in site.mailer.outbox[n:]] == ["b@example.com"]


def test_locked_accounts_get_no_product_mail_but_are_deleted_at_the_end(tmp_path):
    site = Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",), payment_required=True,
                ls_webhook_secret="whsec-test-0123456789abcdef")
    site.login("unpaid@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    n = len(site.mailer.outbox)
    assert run_process(site, NOW)["notified"] == 0 and len(site.mailer.outbox) == n
    end = ending.end_datetime(ending.load(site.settings))
    assert run_process(site, end)["deleted"] == 1 and users(site) == []


def test_the_worker_runs_the_ending_pass(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    sweep(site.factory, site.settings, site.box, None, now=end, mailer=site.mailer)
    assert users(site) == []


def test_ending_logs_hold_no_addresses(tmp_path, caplog):
    import logging
    site = admin_site(tmp_path)
    site.login("a@example.com")
    with caplog.at_level(logging.DEBUG):
        ending.announce(site.settings, "END MAILROOM", NOW)
        run_process(site, NOW)
        run_process(site, ending.end_datetime(ending.load(site.settings)))
    assert "a@example.com" not in caplog.text


# --- rotating the app key -------------------------------------------------------------------------------

def test_rotation_reencrypts_every_password_in_one_go_and_the_app_works_with_the_new_key(tmp_path):
    db_file = tmp_path / "r.db"
    site = Site(database_url=f"sqlite:///{db_file}")
    uid, mb = make_mailbox(site, password="pass-one-xyz")
    make_mailbox(site, email="two@example.com", username="two@example.com", password="pass-two-xyz")
    new_key = "a-brand-new-secret-key-0123456789"
    url = f"sqlite:///{db_file}"
    assert rotate.rotate(url, site.settings.secret_key, new_key, check_only=True) == {"mailboxes": 2, "unreadable": 0, "changed": 0}
    out = rotate.rotate(url, site.settings.secret_key, new_key)
    assert out == {"mailboxes": 2, "unreadable": 0, "changed": 2}
    from mailroom_web.security import SecretBox
    with site.factory() as db:
        rows = list(db.scalars(select(Mailbox).order_by(Mailbox.id)))
        assert [SecretBox(new_key).decrypt(r.password_enc, r.user_id) for r in rows] == ["pass-one-xyz", "pass-two-xyz"]


def test_rotation_with_the_wrong_old_key_changes_nothing(tmp_path):
    db_file = tmp_path / "r.db"
    site = Site(database_url=f"sqlite:///{db_file}")
    make_mailbox(site)
    with site.factory() as db:
        before = db.scalar(select(Mailbox.password_enc))
    out = rotate.rotate(f"sqlite:///{db_file}", "not-the-old-key-at-all-xxxxxxxx", "a-brand-new-secret-key-0123456789")
    assert out["unreadable"] == 1 and out["changed"] == 0
    with site.factory() as db:
        assert db.scalar(select(Mailbox.password_enc)) == before


def test_rotation_refuses_weak_or_same_keys_and_takes_keys_from_the_environment(tmp_path, monkeypatch, capsys):
    with pytest.raises(ValueError):
        rotate.rotate("sqlite://", "x" * 32, "short")
    with pytest.raises(ValueError):
        rotate.rotate("sqlite://", "x" * 32, "x" * 32)
    monkeypatch.delenv("OLD_SECRET_KEY", raising=False)
    assert rotate.main([]) == 2
    db_file = tmp_path / "r.db"
    site = Site(database_url=f"sqlite:///{db_file}")
    make_mailbox(site)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("OLD_SECRET_KEY", site.settings.secret_key)
    monkeypatch.setenv("NEW_SECRET_KEY", "a-brand-new-secret-key-0123456789")
    assert rotate.main(["--check"]) == 0 and rotate.main([]) == 0
    assert "a-brand-new" not in capsys.readouterr().out
    assert rotate.main([]) == 1                                                  # old key is no longer the right one


# --- the settings check ----------------------------------------------------------------------------------

GOOD = {"MAILROOM_SECRET_KEY": "k" * 40, "DATABASE_URL": "postgresql+psycopg://m:real-pass@127.0.0.1/mailroom",
        "BASE_URL": "https://app.example.test", "MAIL_BACKEND": "smtp", "MAIL_SMTP_HOST": "smtp.example.test",
        "MAIL_FROM": "Mailroom <hello@example.test>", "BACKUP_PASSPHRASE": "p" * 24, "OPERATOR_EMAIL": "o@example.test",
        "ADMIN_EMAILS": "o@example.test", "STATE_DIR": "/var/lib/mailroom", "SCHEMA_MANAGED": "alembic",
        "BACKUP_DIR": "/var/backups/mailroom"}


def test_a_clean_environment_passes_and_lists_only_notes():
    unset, unsafe, notes = check.check(GOOD)
    assert unset == [] and unsafe == []
    assert any("OFFSITE" in n for n in notes)


def test_every_problem_is_named_and_no_secret_is_printed(capsys):
    env = {**GOOD, "MAILROOM_SECRET_KEY": "change-me-please-really-now-0123456789", "BASE_URL": "http://localhost:8000",
           "MAIL_BACKEND": "console", "ALLOW_PRIVATE_HOSTS": "1", "PAYMENT_ACCEPT_TEST": "1",
           "DATABASE_URL": "sqlite:///x.db", "PAYMENT_REQUIRED": "1", "OFFSITE_BUCKET": "b",
           "BACKUP_PASSPHRASE": "short"}
    del env["OPERATOR_EMAIL"]
    unset, unsafe, notes = check.check(env)
    text = "\n".join(unset + unsafe)
    for needle in ("OPERATOR_EMAIL", "MAILROOM_SECRET_KEY", "BASE_URL", "MAIL_BACKEND", "ALLOW_PRIVATE_HOSTS",
                   "PAYMENT_ACCEPT_TEST", "SQLite", "LS_WEBHOOK_SECRET", "CHECKOUT_URL", "OFFSITE_*", "BACKUP_PASSPHRASE"):
        assert needle in text, needle
    assert "change-me-please" not in text and "short" not in text.replace("too short", "")


def test_the_check_reads_the_env_file_like_systemd_and_flags_open_permissions(tmp_path, monkeypatch, capsys):
    f = tmp_path / "env"
    f.write_text("\n".join(f"{k}={v}" for k, v in GOOD.items()) + '\nMAIL_FROM="Mailroom <hello@example.test>"\n')
    os.chmod(f, 0o640)
    assert check.main(["--env-file", str(f)]) == 0
    assert "OK" in capsys.readouterr().out
    os.chmod(f, 0o644)
    assert check.main(["--env-file", str(f)]) == 1
    assert "readable by every user" in capsys.readouterr().out
    assert "MAILROOM_SECRET_KEY" not in os.environ


def test_check_sh_runs_the_check_and_exits_with_its_verdict(tmp_path):
    f = tmp_path / "env"
    f.write_text("\n".join(f"{k}={v}" for k, v in GOOD.items()))
    os.chmod(f, 0o640)
    env = {**os.environ, "ENV_FILE": str(f), "APP_DIR": str(ROOT), "PY": sys.executable}
    r = subprocess.run(["bash", str(ROOT / "deploy" / "check.sh")], env=env, capture_output=True, text=True)
    assert r.returncode == 0 and "OK" in r.stdout
    f.write_text("MAILROOM_SECRET_KEY=short\n")
    os.chmod(f, 0o640)
    r = subprocess.run(["bash", str(ROOT / "deploy" / "check.sh")], env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "UNSET" in r.stdout
    r = subprocess.run(["bash", str(ROOT / "deploy" / "check.sh")], env={**env, "ENV_FILE": str(tmp_path / "none")},
                       capture_output=True, text=True)
    assert r.returncode == 1


def test_setup_writes_the_settings_the_check_wants():
    text = (ROOT / "deploy" / "setup.sh").read_text()
    for k in ("STATE_DIR=", "BACKUP_DIR=", "SCHEMA_MANAGED=alembic", "MAIL_FROM=", "OPERATOR_EMAIL="):
        assert k in text


# --- nothing here leans on Guy's Mac, Hestia, PressDesk or the cloud builder ------------------------------

FORBIDDEN = re.compile(r"hestia|pressdesk|/Users/|~/Mailroom|nederland\.live|DEV_MAIL|claude\.ai|BUILD-PLAN|GUY-SAID|"
                       r"REPORT-NEXT|cloud builder|\[Mailroom build\]|guyvankool|guyvk/Mailroom(?!-web)", re.I)


def test_nothing_the_server_runs_depends_on_guys_machines_or_the_builder():
    offenders = []
    for base in ("mailroom_web", "deploy", "migrations"):
        for f in (ROOT / base).rglob("*"):
            if f.is_file() and f.suffix in (".py", ".sh", ".html", ".service", ".timer", ".yml", ".example", ".md", "", ".mako", ".ini"):
                if "__pycache__" in f.parts:
                    continue
                for n, line in enumerate(f.read_text(errors="ignore").splitlines(), 1):
                    if FORBIDDEN.search(line):
                        offenders.append(f"{f.relative_to(ROOT)}:{n}")
    assert offenders == []


def test_the_app_starts_and_works_with_nothing_but_its_own_settings(tmp_path):
    """No ~/Mailroom, no .env, no other project: a bare environment is enough."""
    code = ("from mailroom_web.app import create_app; from mailroom_web.config import load_settings;"
            "from fastapi.testclient import TestClient;"
            "app=create_app(load_settings({'MAILROOM_SECRET_KEY':'k'*32,'DATABASE_URL':'sqlite://'}));"
            "r=TestClient(app).get('/health'); assert r.json()=={'status':'ok'}; print('ok')")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHONPATH": str(ROOT)}
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(tmp_path), capture_output=True, text=True)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr
