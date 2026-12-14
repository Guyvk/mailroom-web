"""Slice 17: operator alerts. Every alert has a test with fakes; none holds mail content."""
import json
import logging
from datetime import datetime, timedelta, timezone

import pytest

from mailroom_web import alerts, backup, payments
from mailroom_web.mailer import MemoryMailer
from mailroom_web.worker import sweep

from .conftest import Site, make_settings

T0 = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)      # a Tuesday


@pytest.fixture
def env(tmp_path):
    mailer = MemoryMailer()
    st = tmp_path / "state"
    bk = tmp_path / "bk"
    bk.mkdir()
    s = make_settings(state_dir=str(st), backup_dir=str(bk), operator_email="ops@example.test",
                      base_url="https://app.example.test")
    return s, mailer, st, bk


def run(s, mailer, now=T0, **kw):
    kw.setdefault("fetch", lambda url: True)
    kw.setdefault("expiry", lambda h, p: now + timedelta(days=60))
    kw.setdefault("usage", lambda p: 10)
    return alerts.run_checks(s, mailer, now, force=True, **kw)


def subjects(mailer):
    return [m["subject"] for m in mailer.outbox]


def test_all_well_sends_nothing(env):
    s, m, st, bk = env
    alerts.write_heartbeat(st, T0)
    run(s, m)
    assert m.outbox == []


def test_one_mail_when_a_problem_opens_one_when_it_clears_nothing_between(env):
    s, m, st, bk = env
    for i in range(3):                                           # not answering, checked 3 times
        run(s, m, now=T0 + timedelta(minutes=i), fetch=lambda url: False)
    assert subjects(m) == ["Mailroom problem: the web app is not answering"]
    for i in range(5, 9):                                        # still down: no more mail
        run(s, m, now=T0 + timedelta(minutes=i), fetch=lambda url: False)
    assert len(m.outbox) == 1
    run(s, m, now=T0 + timedelta(minutes=10))
    assert subjects(m)[-1] == "Mailroom cleared: the web app is not answering" and len(m.outbox) == 2
    run(s, m, now=T0 + timedelta(minutes=11))
    assert len(m.outbox) == 2
    assert m.outbox[0]["to"] == "ops@example.test"


def test_a_single_failed_health_check_is_a_blip(env):
    s, m, st, bk = env
    run(s, m, fetch=lambda url: False)
    run(s, m)
    assert m.outbox == []


def test_dedup_survives_a_restart_because_state_is_on_disk(env):
    s, m, st, bk = env
    for i in range(3):
        run(s, m, fetch=lambda url: False)
    m2 = MemoryMailer()
    run(s, m2, fetch=lambda url: False)                          # "restarted" worker, same state
    assert len(m.outbox) == 1 and m2.outbox == []


def test_worker_heartbeat_old_is_an_alert_checked_by_the_watchdog(env):
    s, m, st, bk = env
    alerts.write_heartbeat(st, T0 - timedelta(minutes=11))
    run(s, m, only={"heartbeat"})
    assert subjects(m) == ["Mailroom problem: the sync worker has stopped"]
    assert "11 minutes" in m.outbox[0]["body"]
    alerts.write_heartbeat(st, T0)
    run(s, m, only={"heartbeat"})
    assert subjects(m)[-1].startswith("Mailroom cleared")
    # a fresh install with no heartbeat yet is not an outage
    s2 = make_settings(state_dir=str(st) + "2", operator_email="ops@example.test")
    m2 = MemoryMailer()
    alerts.run_checks(s2, m2, T0, force=True, only={"heartbeat"})
    assert m2.outbox == []


def test_the_worker_writes_a_heartbeat_each_sweep(env, tmp_path):
    s, m, st, bk = env
    site = Site(state_dir=str(st))
    sweep(site.factory, site.settings, site.box, None, now=T0)
    assert alerts.read_heartbeat(st) == T0


def test_watchdog_entry_point_checks_only_the_heartbeat(env, monkeypatch):
    s, m, st, bk = env
    alerts.write_heartbeat(st, datetime.now(timezone.utc) - timedelta(hours=1))
    monkeypatch.setenv("MAILROOM_SECRET_KEY", "k" * 32)
    monkeypatch.setenv("STATE_DIR", str(st))
    monkeypatch.setenv("OPERATOR_EMAIL", "ops@example.test")
    sent = []
    monkeypatch.setattr("mailroom_web.mailer.make_mailer", lambda settings: type("M", (), {"send": lambda self, *a, **k: sent.append(a)})())
    assert alerts.main(["watchdog"]) == 0
    assert len(sent) == 1 and "worker has stopped" in sent[0][1]
    assert alerts.main(["nope"]) == 2


def test_backup_failure_and_old_backup(env):
    s, m, st, bk = env
    backup.write_status(bk, "backup", False, "BackupError")
    run(s, m, only={"backup"})
    assert subjects(m) == ["Mailroom problem: the nightly backup or restore test is failing"]
    assert "BackupError" in m.outbox[0]["body"]
    backup.write_status(bk, "backup", True)
    (bk / "mailroom-20261101T031500Z.bak").write_bytes(b"x")     # 16 days old: too old
    run(s, m, only={"backup"})
    assert len(m.outbox) == 1                                    # still the same open problem, text changed
    (bk / "mailroom-20261117T031500Z.bak").write_bytes(b"x")
    run(s, m, only={"backup"})
    assert subjects(m)[-1].startswith("Mailroom cleared")


def test_backup_main_writes_status(env, monkeypatch, tmp_path):
    s, m, st, bk = env
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "nope.db"))
    monkeypatch.setenv("BACKUP_DIR", str(bk))
    monkeypatch.setenv("BACKUP_PASSPHRASE", "pass-phrase-123456")
    assert backup.main(["verify"]) == 1                           # no backups yet
    st_json = json.loads((bk / "status.json").read_text())
    assert st_json["ok"] is False and st_json["kind"] == "verify"
    run(s, m, only={"backup"})
    assert len(m.outbox) == 1 and "verify" in m.outbox[0]["body"]


def test_disk_over_80_percent(env):
    s, m, st, bk = env
    run(s, m, only={"disk"}, usage=lambda p: 91)
    assert subjects(m) == ["Mailroom problem: the disk is almost full"] and "91%" in m.outbox[0]["body"]
    run(s, m, only={"disk"}, usage=lambda p: 50)
    assert subjects(m)[-1].startswith("Mailroom cleared")


def test_tls_certificate_within_14_days(env):
    s, m, st, bk = env
    run(s, m, only={"tls"}, expiry=lambda h, p: T0 + timedelta(days=13, hours=1))
    assert subjects(m) == ["Mailroom problem: the web certificate is about to expire"]
    run(s, m, only={"tls"}, expiry=lambda h, p: T0 + timedelta(days=80))
    assert subjects(m)[-1].startswith("Mailroom cleared")


def test_tls_check_failure_is_reported_by_class_only(env):
    s, m, st, bk = env
    def boom(h, p):
        raise OSError("host app.example.test refused")
    run(s, m, only={"tls"}, expiry=boom)
    assert "OSError" in m.outbox[0]["body"] and "example.test" not in m.outbox[0]["body"]
    # plain http (dev): not checked at all
    s2 = make_settings(state_dir=str(st) + "x", operator_email="o@example.test")
    m2 = MemoryMailer()
    alerts.run_checks(s2, m2, T0, force=True, only={"tls"}, expiry=boom)
    assert m2.outbox == []


def test_payment_webhook_failures_from_the_real_webhook(tmp_path):
    secret = "whsec-test-0123456789abcdef"
    site = Site(payment_required=True, stripe_webhook_secret=secret, state_dir=str(tmp_path / "s"),
                operator_email="ops@example.test")
    c = site.client()
    for _ in range(4):
        assert c.post(payments.WEBHOOK_PATH, content=b"{}", headers={"Stripe-Signature": "t=1,v1=" + "0" * 64}).status_code == 401
    assert c.post(payments.WEBHOOK_PATH, content=b"{}").status_code == 401   # no header: a scanner, not counted
    al = alerts.run_checks(site.settings, site.mailer, utc_now(), force=True, only={"webhook"})
    assert site.mailer.outbox == []
    c.post(payments.WEBHOOK_PATH, content=b"{}", headers={"Stripe-Signature": "t=1,v1=" + "1" * 64})
    alerts.run_checks(site.settings, site.mailer, utc_now(), force=True, only={"webhook"})
    assert subjects(site.mailer) == ["Mailroom problem: payment webhook calls are being rejected"]
    # an hour later the failures have aged out
    alerts.run_checks(site.settings, site.mailer, utc_now() + timedelta(hours=2), force=True, only={"webhook"})
    assert subjects(site.mailer)[-1].startswith("Mailroom cleared")


def utc_now():
    return datetime.now(timezone.utc)


def test_a_mail_that_fails_is_retried_not_forgotten(env):
    s, m, st, bk = env

    class Flaky(MemoryMailer):
        ok = False
        def send(self, *a, **k):
            if not self.ok:
                raise OSError("smtp down")
            super().send(*a, **k)
    f = Flaky()
    run(s, f, only={"disk"}, usage=lambda p: 95)
    assert f.outbox == []
    f.ok = True
    run(s, f, only={"disk"}, usage=lambda p: 95)
    assert len(f.outbox) == 1


def test_without_operator_email_problems_go_to_the_log(env, caplog):
    s, m, st, bk = env
    s2 = make_settings(state_dir=str(st), operator_email="")
    with caplog.at_level(logging.WARNING):
        alerts.run_checks(s2, m, T0, force=True, only={"disk"}, usage=lambda p: 99)
    assert m.outbox == [] and "operator alert" in caplog.text


def test_alerts_are_off_without_a_state_dir():
    m = MemoryMailer()
    assert alerts.run_checks(make_settings(), m, T0, force=True) is None


def test_runs_at_most_once_a_minute(env):
    s, m, st, bk = env
    calls = []
    kw = dict(fetch=lambda u: calls.append(1) or True, expiry=lambda h, p: T0 + timedelta(days=90), usage=lambda p: 1)
    alerts.run_checks(s, m, T0, _last={}, **kw)
    n = len(calls)
    shared = {}
    alerts.run_checks(s, m, T0, _last=shared, **kw)
    alerts.run_checks(s, m, T0 + timedelta(seconds=30), _last=shared, **kw)
    assert len(calls) == n + 1


# --- the weekly mail -----------------------------------------------------------------------

MONDAY_0800_LISBON = datetime(2026, 11, 23, 8, 0, tzinfo=timezone.utc)      # Lisbon is UTC in winter


def test_weekly_mail_all_fine_then_only_once_that_day(env):
    s, m, st, bk = env
    site = Site(state_dir=str(st), operator_email="ops@example.test")
    assert alerts.send_weekly(site.factory, site.settings, site.box, m, T0) is False                      # a Tuesday
    assert alerts.send_weekly(site.factory, site.settings, site.box, m, MONDAY_0800_LISBON - timedelta(minutes=5)) is False
    assert alerts.send_weekly(site.factory, site.settings, site.box, m, MONDAY_0800_LISBON) is True
    assert alerts.send_weekly(site.factory, site.settings, site.box, m, MONDAY_0800_LISBON + timedelta(hours=1)) is False
    (mail,) = m.outbox
    assert mail["subject"] == "Mailroom weekly: all fine" and "All fine" in mail["body"]
    assert "First Today screen within 10 minutes" in mail["body"]
    # next Monday again
    assert alerts.send_weekly(site.factory, site.settings, site.box, m, MONDAY_0800_LISBON + timedelta(days=7)) is True


def test_weekly_mail_lists_open_problems_and_holds_no_content(env):
    s, m, st, bk = env
    site = Site(state_dir=str(st), operator_email="ops@example.test")
    from .helpers import make_mailbox
    from mailroom_web.models import Message
    import json as _j
    uid, mb = make_mailbox(site, email="secret.person@example.com", username="mailbox-user@example.com",
                           label="PrivateLabel")
    with site.factory() as db:
        db.add(Message(user_id=uid, mailbox_id=mb, direction="inbox", uid=1, thread_id="t",
                       from_addr="friend@example.org", from_name="Friend Name",
                       to_json=_j.dumps([{"name": "", "email": "mailbox-user@example.com"}]),
                       subject="Top secret subject", date=MONDAY_0800_LISBON - timedelta(days=9)))
        # Needs you = people you have written to (the Mac's rule, PR #130): an earlier mail to the friend
        db.add(Message(user_id=uid, mailbox_id=mb, direction="sent", uid=2, thread_id="old",
                       from_addr="mailbox-user@example.com", from_name="",
                       to_json=_j.dumps([{"name": "", "email": "friend@example.org"}]),
                       subject="Earlier", date=MONDAY_0800_LISBON - timedelta(days=40)))
        db.commit()
    run(site.settings, m, only={"disk"}, usage=lambda p: 93)
    n = len(m.outbox)
    assert alerts.send_weekly(site.factory, site.settings, site.box, m, MONDAY_0800_LISBON) is True
    body = m.outbox[-1]["body"]
    assert m.outbox[-1]["subject"] == "Mailroom weekly: 1 open"
    assert "disk is almost full" in body and "Oldest waiting item over 7 days old: 1 of 1" in body
    for word in ("secret", "Secret", "PrivateLabel", "Friend", "example.org", "mailbox-user"):
        assert word not in "".join(x["subject"] + x["body"] for x in m.outbox), word


def test_the_weekly_mail_rides_on_the_sweep(env):
    s, m, st, bk = env
    site = Site(state_dir=str(st), operator_email="ops@example.test")
    sweep(site.factory, site.settings, site.box, None, now=MONDAY_0800_LISBON, mailer=m)
    assert "Mailroom weekly: all fine" in subjects(m)


def test_alert_titles_are_fixed_plain_text():
    for title in alerts.TITLES.values():
        assert "@" not in title and title.islower() or title[0].islower()


def test_unsavable_state_means_no_mail_instead_of_a_mail_every_minute(env, monkeypatch):
    s, m, st, bk = env
    def full(*a, **k):
        raise OSError(28, "No space left")
    monkeypatch.setattr(alerts, "save_state", full)
    for _ in range(4):
        run(s, m, only={"disk"}, usage=lambda p: 99)
    assert m.outbox == []


def test_a_failing_weekly_mail_is_tried_every_15_minutes_not_every_pass(env):
    s, m, st, bk = env
    site = Site(state_dir=str(st), operator_email="ops@example.test")
    alerts._weekly_try.clear()
    tries = []
    class Down(MemoryMailer):
        def send(self, *a, **k):
            tries.append(1)
            raise OSError("down")
    d = Down()
    for i in range(5):
        alerts.send_weekly(site.factory, site.settings, site.box, d, MONDAY_0800_LISBON + timedelta(seconds=3 * i))
    assert len(tries) == 1
    alerts.send_weekly(site.factory, site.settings, site.box, d, MONDAY_0800_LISBON + timedelta(minutes=16))
    assert len(tries) == 2


def test_backup_status_never_creates_the_backup_directory(tmp_path):
    backup.write_status(tmp_path / "missing", "backup", False, "X")
    assert not (tmp_path / "missing").exists()
