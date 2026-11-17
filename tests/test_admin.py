import json
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import admin
from mailroom_web.config import load_settings
from mailroom_web.models import Mailbox, Message, Outbox, User, UserDay, utcnow

from .conftest import SECRET, Site
from .helpers import make_mailbox

SECRETS = ["SECRET-SUBJECT-ZZ", "Secret Person Name", "secret.person@leak.example", "MAILBOX-LABEL-ZZ",
           "imap.leak.example", "PREVIEW-ZZ", "secret-mailbox-login@leak.example"]


def admin_site():
    return Site(admin_emails=("boss@example.com",))


def fill(site, email="owner@example.com"):
    u, mb = make_mailbox(site, email=email, username="secret-mailbox-login@leak.example", label="MAILBOX-LABEL-ZZ")
    with site.factory() as db:
        box = db.get(Mailbox, mb)
        box.imap_host = "imap.leak.example"
        box.last_error = "the server rejected the login (secret.person@leak.example said no)"
        db.add(Message(user_id=u, mailbox_id=mb, direction="inbox", uid=1, thread_id="t1",
                       from_addr="secret.person@leak.example", from_name="Secret Person Name",
                       to_json=json.dumps([{"name": "", "email": "secret-mailbox-login@leak.example"}]),
                       subject="SECRET-SUBJECT-ZZ", preview="PREVIEW-ZZ", date=utcnow() - timedelta(days=6)))
        db.add(Outbox(user_id=u, mailbox_id=mb, status="failed", send_after=utcnow(), error_class="SendRefused"))
        db.commit()
    return u, mb


def test_only_listed_admins_can_open_it_and_others_get_a_404():
    site = admin_site()
    anon = site.client()
    assert anon.get("/admin").status_code == 303
    user = site.login("owner@example.com")
    assert user.get("/admin").status_code == 404
    boss = site.login("boss@example.com")
    r = boss.get("/admin")
    assert r.status_code == 200 and "Admin" in r.text
    assert 'href="/admin"' in boss.get("/").text and 'href="/admin"' not in user.get("/").text


def test_nobody_is_admin_by_default(site):
    c = site.login("boss@example.com")
    assert c.get("/admin").status_code == 404


def test_no_mail_names_subjects_or_addresses_can_appear():
    site = admin_site()
    fill(site)
    boss = site.login("boss@example.com")
    page = boss.get("/admin").text
    for secret in SECRETS + ["owner@example.com"]:
        assert secret not in page, secret
    assert "login rejected" in page and "SendRefused" in page         # classes only


def test_collect_output_holds_only_numbers_ids_and_fixed_labels():
    site = admin_site()
    fill(site)
    with site.factory() as db:
        data = admin.collect(db, site.settings, site.box, utcnow())
    blob = json.dumps(data, default=str)
    for secret in SECRETS + ["owner@example.com"]:
        assert secret not in blob, secret
    assert data["counts"]["users"] == 1 and data["counts"]["mailboxes_failing"] == 1


def test_error_class_never_returns_the_text():
    assert admin.error_class("the server rejected the login (me@x.org: nope)") == "login rejected"
    assert admin.error_class("could not connect to imap.x.org:993 (timed out)") == "cannot connect"
    assert admin.error_class("Unexpected problem while syncing (ValueError).") == "unexpected: valueerror"
    assert admin.error_class("something with secret words") == "other"


def test_measures_days_in_third_week_oldest_waiting_and_minutes_to_first_today():
    site = admin_site()
    u, mb = fill(site)
    with site.factory() as db:
        user = db.get(User, u)
        user.created_at = utcnow() - timedelta(days=15)
        db.add_all([UserDay(user_id=u, day=(user.created_at + timedelta(days=d)).strftime("%Y-%m-%d"))
                    for d in (3, 13, 14, 16, 20, 21, 30)])             # only days 14, 16, 20 count
        user.first_today_at = user.created_at + timedelta(minutes=9, seconds=20)
        mbx = db.get(Mailbox, mb)
        mbx.last_error = None
        db.commit()
    with site.factory() as db:
        row = admin.collect(db, site.settings, site.box, utcnow())["users"][0]
    assert row["third_week_days"] == 3 and row["minutes_to_first_today"] == 9
    assert row["oldest_waiting_days"] == 6 and row["id"] == u


def test_opening_today_records_the_day_once_and_the_first_time_with_data():
    site = admin_site()
    c = site.login("owner@example.com")
    c.get("/")                                                      # no mailbox: a day, but no data yet
    with site.factory() as db:
        assert len(db.scalars(select(UserDay)).all()) == 1 and db.scalar(select(User)).first_today_at is None
    u, mb = make_mailbox(site)
    c.get("/")
    with site.factory() as db:
        assert db.scalar(select(User)).first_today_at is None       # mailbox not synced yet
        db.get(Mailbox, mb).last_sync_at = utcnow()
        db.commit()
    c.get("/"), c.get("/")
    with site.factory() as db:
        user = db.scalar(select(User))
        first = user.first_today_at
        assert first is not None and len(db.scalars(select(UserDay)).all()) == 1
    c.get("/")
    with site.factory() as db:
        assert db.scalar(select(User)).first_today_at == first       # the first time stays the first


def test_delete_everything_removes_the_open_days(site):
    c = site.login("a@example.com")
    c.get("/")
    with site.factory() as db:
        assert db.scalars(select(UserDay)).all()
    site.post(c, "/data/delete", {"confirm": "delete"})
    with site.factory() as db:
        assert db.scalars(select(UserDay)).all() == []


def test_admin_emails_come_from_the_environment():
    s = load_settings({"MAILROOM_SECRET_KEY": SECRET, "ADMIN_EMAILS": " Boss@Example.com , second@x.org ,"})
    assert s.admin_emails == ("boss@example.com", "second@x.org")
    assert load_settings({"MAILROOM_SECRET_KEY": SECRET}).admin_emails == ()


def test_admin_shows_every_user_but_only_by_id():
    site = admin_site()
    fill(site)
    make_mailbox(site, email="two@example.com", username="two@example.com")
    boss = site.login("boss@example.com")
    page = boss.get("/admin").text
    assert "#1" in page and "#2" in page and "two@example.com" not in page


def test_old_database_gets_the_first_today_column(tmp_path):
    from sqlalchemy import text
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/old.db"
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).begin() as c:
        c.execute(text("ALTER TABLE users DROP COLUMN first_today_at"))
        c.execute(text("INSERT INTO users (id,email,created_at) VALUES (1,'u@x','2026-01-01')"))
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).connect() as c:
        assert tuple(c.execute(text("select first_today_at from users")).one()) == (None,)
