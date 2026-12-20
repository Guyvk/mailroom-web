import logging
from datetime import timedelta

from sqlalchemy import select, text

from mailroom_web import notify, sync, timeago, worker
from mailroom_web.mailer import MemoryMailer
from mailroom_web.models import Mailbox, Message

from .conftest import NOW, Site, d
from .fakeimap import FakeServer, make_raw
from .helpers import make_mailbox

ME = "me@example.com"


def sweep(site, server, now, mailer=None, **kw):
    return worker.sweep(site.factory, site.settings, site.box, server.connect, now=now,
                        mailer=mailer, **kw)


def mb_row(site, mb):
    with site.factory() as db:
        return db.get(Mailbox, mb)


def big_server():
    s = FakeServer()
    for i, days in enumerate((3, 20, 45, 75, 400), start=1):
        s.add("INBOX", i, make_raw(f"p{i}@x.org", ME, f"Subj{i}", "x", d(days), f"m{i}@x"), d(days))
    return s


def test_first_sync_reads_newest_month_then_one_older_month_per_pass(site):
    _, mb = make_mailbox(site)
    s = big_server()
    assert sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    with site.factory() as db:
        subjects = sorted(m.subject for m in db.scalars(select(Message)))
    assert subjects == ["Subj1", "Subj2"] and mb_row(site, mb).months_read == 1
    for _ in range(2):
        assert sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    with site.factory() as db:
        subjects = sorted(m.subject for m in db.scalars(select(Message)))
    assert subjects == ["Subj1", "Subj2", "Subj3", "Subj4"] and mb_row(site, mb).months_read == 3
    # new mail still arrives by UID while history fills in
    s.add("INBOX", 6, make_raw("n@x.org", ME, "Fresh", "x", d(0), "n@x"), d(0))
    assert sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    with site.factory() as db:
        assert "Fresh" in {m.subject for m in db.scalars(select(Message))}


def test_history_stops_at_twelve_months_and_stays_read_only(site):
    _, mb = make_mailbox(site)
    s = big_server()
    for _ in range(15):
        sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    assert mb_row(site, mb).months_read == site.settings.history_months
    with site.factory() as db:
        assert "Subj5" not in {m.subject for m in db.scalars(select(Message))}   # 400 days old
    from .fakeimap import FORBIDDEN
    assert not ({c[0] for c in s.commands} & FORBIDDEN)


def test_worker_keeps_going_while_history_is_filling_then_waits(site):
    _, mb = make_mailbox(site)
    s = big_server()
    ok, _ = sweep(site, s, NOW)
    assert ok == 1
    ok, _ = sweep(site, s, NOW + timedelta(seconds=5))        # history pending: no waiting
    assert ok == 1
    for i in range(12):
        sweep(site, s, NOW + timedelta(seconds=10 + i))
    assert mb_row(site, mb).months_read == 12
    assert sweep(site, s, NOW + timedelta(seconds=60)) == (0, 0)       # idle until the interval
    assert sweep(site, s, NOW + timedelta(seconds=site.settings.sync_interval_seconds + 100))[0] == 1


def test_failures_back_off_and_sync_now_overrides(site):
    _, mb = make_mailbox(site)
    s = big_server()
    s.fail_login = True
    iv = site.settings.sync_interval_seconds
    t = NOW
    assert sweep(site, s, t) == (0, 1)
    assert mb_row(site, mb).fail_count == 1
    assert sweep(site, s, t + timedelta(seconds=iv - 5)) == (0, 0)     # backing off
    t2 = t + timedelta(seconds=iv + 1)
    assert sweep(site, s, t2) == (0, 1)
    assert mb_row(site, mb).fail_count == 2
    assert sweep(site, s, t2 + timedelta(seconds=iv + 1)) == (0, 0)    # now waits twice as long
    assert sweep(site, s, t2 + timedelta(seconds=2 * iv + 2)) == (0, 1)
    with site.factory() as db:
        db.get(Mailbox, mb).sync_requested = True
        db.commit()
    assert sweep(site, s, t2 + timedelta(seconds=2 * iv + 3)) == (0, 1)
    assert mb_row(site, mb).fail_count == 4
    for _ in range(12):
        t2 += timedelta(seconds=site.settings.max_backoff_seconds + 1)
        sweep(site, s, t2)
    s.fail_login = False                                               # backoff is capped
    assert sweep(site, s, t2 + timedelta(seconds=site.settings.max_backoff_seconds + 1))[0] == 1
    assert mb_row(site, mb).fail_count == 0 and mb_row(site, mb).failing_since is None


def test_user_gets_one_mail_after_an_hour_of_failure_and_one_when_it_works(site):
    uid, mb = make_mailbox(site, label="Work")
    s = big_server()
    s.fail_login = True
    mailer = MemoryMailer()
    iv = site.settings.sync_interval_seconds
    sweep(site, s, NOW, mailer)
    sweep(site, s, NOW + timedelta(minutes=59), mailer, force=True)
    assert mailer.outbox == []                                         # not yet an hour
    sweep(site, s, NOW + timedelta(minutes=61), mailer, force=True)
    sweep(site, s, NOW + timedelta(minutes=90), mailer, force=True)
    to_user = [m for m in mailer.outbox if m["to"] == "owner@example.com"]
    assert len(to_user) == 1 and "Work" in to_user[0]["body"]
    assert "imap-pass-xyz" not in to_user[0]["body"]
    s.fail_login = False
    sweep(site, s, NOW + timedelta(minutes=100), mailer, force=True)
    sweep(site, s, NOW + timedelta(minutes=110), mailer, force=True)
    to_user = [m for m in mailer.outbox if m["to"] == "owner@example.com"]
    assert [m["subject"] for m in to_user] == ["Mailroom cannot read your mailbox",
                                               "Mailroom can read your mailbox again"]


def test_no_recovery_mail_if_no_failure_mail_was_sent(site):
    make_mailbox(site)
    s = big_server()
    mailer = MemoryMailer()
    s.fail_login = True
    sweep(site, s, NOW, mailer)
    s.fail_login = False
    sweep(site, s, NOW + timedelta(minutes=5), mailer, force=True)
    assert mailer.outbox == []


def test_operator_alert_once_per_episode_with_log_and_optional_mail(caplog):
    site = Site(operator_email="ops@example.org")
    uid, mb = make_mailbox(site)
    s = big_server()
    s.fail_login = True
    mailer = MemoryMailer()
    caplog.set_level(logging.INFO)
    sweep(site, s, NOW, mailer)
    with site.factory() as db:                       # created long ago, never synced
        db.get(Mailbox, mb).created_at = NOW - timedelta(hours=3)
        db.commit()
    sweep(site, s, NOW + timedelta(minutes=1), mailer, force=True)
    sweep(site, s, NOW + timedelta(minutes=2), mailer, force=True)
    ops = [m for m in mailer.outbox if m["to"] == "ops@example.org"]
    assert len(ops) == 1 and "imap-pass-xyz" not in ops[0]["body"]
    assert "owner@example.com" not in ops[0]["body"] and "Main" not in ops[0]["body"]
    alerts = [r for r in caplog.records if "operator alert" in r.getMessage()]
    assert len(alerts) == 1
    s.fail_login = False
    sweep(site, s, NOW + timedelta(minutes=3), mailer, force=True)
    assert mb_row(site, mb).operator_alerted is False


def test_notices_never_log_content_or_addresses(site, caplog):
    make_mailbox(site, label="Work")
    s = big_server()
    s.fail_login = True
    caplog.set_level(logging.DEBUG)
    mailer = MemoryMailer()
    sweep(site, s, NOW, mailer)
    sweep(site, s, NOW + timedelta(hours=2), mailer, force=True)
    text_ = "\n".join(r.getMessage() for r in caplog.records)
    for secret in ("imap-pass-xyz", "owner@example.com", "me@example.com", "Subj1", "Work"):
        assert secret not in text_


def test_timeago_plain_words():
    assert timeago.ago(NOW, NOW) == "just now"
    assert timeago.ago(NOW - timedelta(minutes=3), NOW) == "3 minutes ago"
    assert timeago.ago(NOW - timedelta(minutes=1), NOW) == "1 minute ago"
    assert timeago.ago(NOW - timedelta(hours=5), NOW) == "5 hours ago"
    assert timeago.ago(NOW - timedelta(days=4), NOW) == "4 days ago"
    assert timeago.ago(None, NOW) == "not yet"


def test_pages_show_checked_ago_and_months_read(site):
    from mailroom_web.models import utcnow
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site, label="Work")
    with site.factory() as db:
        m = db.get(Mailbox, mb)
        m.last_sync_at = utcnow() - timedelta(minutes=3)
        m.last_attempt_at = m.last_sync_at
        m.months_read = 3
        db.commit()
    for url in ("/settings?page=mailboxes", "/"):
        page = c.get(url).text
        assert "checked 3 minutes ago" in page and "3 of 12 months read" in page, url


def test_old_database_gets_freshness_columns(tmp_path):
    from mailroom_web import db as dbmod
    eng = dbmod.make_engine(f"sqlite:///{tmp_path}/old.db")
    dbmod.init_db(eng)
    with eng.begin() as c:
        for col in ("months_read", "fail_count", "failing_since", "failure_mail_sent",
                    "operator_alerted"):
            c.execute(text(f"ALTER TABLE mailboxes DROP COLUMN {col}"))
        c.execute(text("INSERT INTO users (id,email,created_at) VALUES (1,'u@x','2026-01-01')"))
        c.execute(text("INSERT INTO mailboxes (id,user_id,label,imap_host,imap_port,username,"
                       "password_enc,password_len,smtp_host,smtp_port,created_at,inbox_last_uid,"
                       "sent_last_uid,sync_requested,last_sync_at) VALUES (1,1,'m','h',993,'u','x',"
                       "1,'',587,'2026-01-01',5,5,0,'2026-01-02')"))
    dbmod.init_db(dbmod.make_engine(f"sqlite:///{tmp_path}/old.db"))
    with dbmod.make_engine(f"sqlite:///{tmp_path}/old.db").connect() as c:
        row = c.execute(text("select months_read, fail_count from mailboxes")).one()
    assert tuple(row) == (3, 0)


def test_moved_mailbox_starts_over_with_the_newest_month_only(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    s = big_server()
    for _ in range(3):
        sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    site.post(c, f"/mailboxes/{mb}", dict(label="Main", imap_host="imap2.example.com",
              imap_port="993", username="me@example.com", password="",
              smtp_host="", smtp_port="587"))
    assert mb_row(site, mb).months_read == 0
    s.commands.clear()
    sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    assert not [c_ for c_ in s.commands if c_[:3] == ("SEARCH", "UID", "1:*")]
    with site.factory() as db:
        assert {m.subject for m in db.scalars(select(Message))} == {"Subj1", "Subj2"}


def test_migrated_empty_folder_does_not_download_everything(site):
    _, mb = make_mailbox(site)
    with site.factory() as db:
        m = db.get(Mailbox, mb)
        m.months_read, m.inbox_last_uid, m.sent_last_uid = 3, 0, 0
        db.commit()
    s = big_server()
    sync.sync_mailbox(site.factory, mb, site.settings, site.box, s.connect, now=NOW)
    with site.factory() as db:
        subjects = {m.subject for m in db.scalars(select(Message))}
    assert "Subj5" not in subjects and mb_row(site, mb).months_read == 4


def test_console_mailer_never_logs_notices(site, caplog):
    from mailroom_web.mailer import ConsoleMailer
    make_mailbox(site, label="Work")
    s = big_server()
    s.fail_login = True
    caplog.set_level(logging.DEBUG)
    sweep(site, s, NOW, ConsoleMailer())
    sweep(site, s, NOW + timedelta(hours=2), ConsoleMailer(), force=True)
    out = "\n".join(r.getMessage() for r in caplog.records)
    assert "DEV MAIL" not in out and "owner@example.com" not in out
    assert mb_row(site, 1).failure_mail_sent is True


def test_one_broken_notice_mail_does_not_stop_others_and_is_not_retried_at_once(site):
    class Broken(MemoryMailer):
        def send(self, to, subject, body):
            self.tries = getattr(self, "tries", 0) + 1
            raise OSError("relay down")
    make_mailbox(site, label="Work")
    s = big_server()
    s.fail_login = True
    m = Broken()
    sweep(site, s, NOW, m)
    sweep(site, s, NOW + timedelta(hours=2), m, force=True)
    sweep(site, s, NOW + timedelta(hours=2, minutes=1), m, force=True)
    assert m.tries == 1                                   # not hammered every pass
    assert mb_row(site, 1).failure_mail_sent is False     # will try again later
