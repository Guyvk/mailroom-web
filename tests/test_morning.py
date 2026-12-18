import json
import logging
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from mailroom_web import auth, morning, worker
from mailroom_web.mailer import ConsoleMailer, MemoryMailer
from mailroom_web.models import Message, User

from .fakeimap import FakeServer
from .helpers import make_mailbox

# Tuesday 17 Nov 2026, 07:00 UTC = 08:00 in Amsterdam (CET, UTC+1)
TUE = datetime(2026, 11, 17, 7, 5, tzinfo=timezone.utc)
_n = [0]


def add_waiting(site, u, mb, addr, days, subject, name="", now=TUE, to="me@example.com"):
    _n[0] += 1
    from .helpers import wrote_to
    wrote_to(site, u, mb, addr, uid=500000 + _n[0] * 10)
    with site.factory() as db:
        m = Message(user_id=u, mailbox_id=mb, direction="inbox", uid=_n[0],
                    thread_id=f"t{_n[0]}", from_addr=addr, from_name=name,
                    to_json=json.dumps([{"name": "", "email": to}]),
                    subject=subject, date=now - timedelta(days=days))
        db.add(m)
        db.commit()
        return m.id


def set_user(site, email="owner@example.com", **kw):
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        for k, v in kw.items():
            setattr(user, k, v)
        db.commit()


def run(site, mailer, now):
    return morning.send_due(site.factory, site.settings, site.box, mailer, now)


def test_sends_top_five_longest_waiting_with_deep_links_and_unsubscribe(site):
    u, mb = make_mailbox(site)
    set_user(site, timezone="Europe/Amsterdam")
    ids = [add_waiting(site, u, mb, f"p{i}@x.org", i + 1, f"Subject{i}", name=f"Pat{i}") for i in range(7)]
    mailer = MemoryMailer()
    assert run(site, mailer, TUE) == 1
    (mail,) = mailer.outbox
    body = mail["body"]
    assert mail["to"] == "owner@example.com" and mail["subject"] == "7 people are waiting on you"
    assert body.index("Pat6") < body.index("Pat5") < body.index("Pat2")          # longest first
    assert "Pat1" not in body and "Pat0" not in body and "and 2 more" in body
    assert f"http://testserver/messages/{ids[6]}" in body and "waiting 7 days" in body
    assert "/auth/" not in body and "token" not in body.replace("/unsubscribe?u=", "")  # no login in links
    m = re.search(r"http://testserver/unsubscribe\?u=(\d+)&t=([0-9a-f]+)", body)
    assert m and mail["headers"]["List-Unsubscribe"].startswith("<http://testserver/unsubscribe")


def test_sends_nothing_when_nobody_is_waiting_and_only_once_a_day(site):
    u, mb = make_mailbox(site)
    set_user(site, timezone="Europe/Amsterdam")
    mailer = MemoryMailer()
    assert run(site, mailer, TUE) == 0 and mailer.outbox == []
    add_waiting(site, u, mb, "a@x.org", 2, "S")
    assert run(site, mailer, TUE + timedelta(minutes=10)) == 0        # today already handled
    assert run(site, mailer, TUE + timedelta(days=1)) == 1            # tomorrow it goes
    assert run(site, mailer, TUE + timedelta(days=1, minutes=5)) == 0


def test_time_timezone_weekdays_and_late_runs(site):
    u, mb = make_mailbox(site)
    add_waiting(site, u, mb, "a@x.org", 2, "S")
    set_user(site, timezone="Europe/Amsterdam", morning_time="08:00")
    mailer = MemoryMailer()
    before = datetime(2026, 11, 17, 6, 55, tzinfo=timezone.utc)       # 07:55 local
    assert run(site, mailer, before) == 0
    sat = datetime(2026, 11, 21, 7, 5, tzinfo=timezone.utc)
    assert run(site, mailer, sat) == 0 and run(site, mailer, sat + timedelta(days=1)) == 0
    assert run(site, mailer, TUE) == 1                                # on time
    # another user: worker was away and comes back far too late -> skipped, not mailed late
    set_user(site, morning_last_date=None)
    assert run(site, mailer, TUE + timedelta(hours=8)) == 0 and len(mailer.outbox) == 1
    set_user(site, morning_last_date=None, timezone="America/New_York", morning_time="08:00")
    assert run(site, mailer, TUE) == 0                                # 02:05 in New York
    assert run(site, mailer, TUE + timedelta(hours=6)) == 1           # 08:05 there


def test_disabled_users_get_nothing_and_each_user_is_independent(site):
    u1, mb1 = make_mailbox(site)
    u2, mb2 = make_mailbox(site, email="b@example.com", username="b@example.com")
    set_user(site, timezone="Europe/Amsterdam")
    set_user(site, "b@example.com", timezone="Europe/Amsterdam", morning_enabled=False)
    add_waiting(site, u1, mb1, "a@x.org", 2, "ONLY-MINE")
    add_waiting(site, u2, mb2, "z@x.org", 2, "ONLY-B", to="b@example.com")
    mailer = MemoryMailer()
    assert run(site, mailer, TUE) == 1
    (mail,) = mailer.outbox
    assert mail["to"] == "owner@example.com" and "ONLY-B" not in mail["body"]


def test_failing_mailer_is_retried_later_not_every_pass_and_other_users_still_get_theirs(site):
    u1, mb1 = make_mailbox(site)
    u2, mb2 = make_mailbox(site, email="b@example.com", username="b@example.com")
    for e in ("owner@example.com", "b@example.com"):
        set_user(site, e, timezone="Europe/Amsterdam")
    add_waiting(site, u1, mb1, "a@x.org", 2, "S1")
    add_waiting(site, u2, mb2, "z@x.org", 2, "S2", to="b@example.com")

    class Flaky(MemoryMailer):
        tries = 0
        def send(self, to, subject, body, headers=None):
            Flaky.tries += 1
            if to == "owner@example.com":
                raise OSError("relay down")
            super().send(to, subject, body, headers)
    m = Flaky()
    assert run(site, m, TUE) == 1 and [x["to"] for x in m.outbox] == ["b@example.com"]
    run(site, m, TUE + timedelta(minutes=1))
    assert Flaky.tries == 2                                            # not retried at once
    assert run(site, m, TUE + timedelta(minutes=20)) == 0 and Flaky.tries == 3


def test_console_backend_never_prints_names_or_subjects(site, caplog):
    u, mb = make_mailbox(site)
    set_user(site, timezone="Europe/Amsterdam")
    add_waiting(site, u, mb, "secret-person@x.org", 2, "SECRET-SUBJECT", name="Secret Name")
    caplog.set_level(logging.DEBUG)
    assert run(site, ConsoleMailer(), TUE) == 0
    text = "\n".join(r.getMessage() for r in caplog.records)
    for s in ("secret-person", "SECRET-SUBJECT", "Secret Name", "owner@example.com", "DEV MAIL"):
        assert s not in text
    assert "items=1" in text


def test_real_sends_log_ids_and_counts_only(site, caplog):
    u, mb = make_mailbox(site)
    set_user(site, timezone="Europe/Amsterdam")
    add_waiting(site, u, mb, "secret-person@x.org", 2, "SECRET-SUBJECT")
    caplog.set_level(logging.DEBUG)
    run(site, MemoryMailer(), TUE)
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "SECRET-SUBJECT" not in text and "secret-person" not in text and "morning mail sent" in text


def test_worker_sweep_sends_the_morning_mail(site):
    u, mb = make_mailbox(site)
    set_user(site, timezone="Europe/Amsterdam")
    add_waiting(site, u, mb, "a@x.org", 2, "S")
    mailer = MemoryMailer()
    worker.sweep(site.factory, site.settings, site.box, FakeServer().connect, now=TUE, mailer=mailer)
    assert [m["subject"] for m in mailer.outbox if m["to"] == "owner@example.com"] == ["1 person is waiting on you"]


# --- unsubscribe -------------------------------------------------------------

def test_unsubscribe_is_one_button_a_post_and_needs_a_valid_token(site):
    u, mb = make_mailbox(site)
    c = site.client()
    url = morning.unsubscribe_url(site.settings, u).replace("http://testserver", "")
    page = c.get(url)
    assert page.status_code == 200 and "Stop the morning mail" in page.text
    with site.factory() as db:
        assert db.scalar(select(User)).morning_enabled is True       # GET changed nothing
    assert c.post("/unsubscribe", data={"u": str(u), "t": "x"}).status_code == 403        # csrf
    assert site.post(c, "/unsubscribe", {"u": str(u), "t": "forged"}).status_code == 400
    assert site.post(c, "/unsubscribe", {"u": "999", "t": "forged"}).status_code == 400
    assert c.get(f"/unsubscribe?u={u}&t=forged").status_code == 400
    t = re.search(r"t=([0-9a-f]+)", url).group(1)
    r = site.post(c, "/unsubscribe", {"u": str(u), "t": t})
    assert r.status_code == 200 and "You will not get" in r.text
    with site.factory() as db:
        assert db.scalar(select(User)).morning_enabled is False
    set_user(site, timezone="Europe/Amsterdam")
    add_waiting(site, u, mb, "a@x.org", 2, "S")
    m = MemoryMailer()
    assert run(site, m, TUE) == 0 and m.outbox == []


def test_one_users_token_does_not_work_for_another(site):
    u1, _ = make_mailbox(site)
    u2, _ = make_mailbox(site, email="b@example.com", username="b@example.com")
    t1 = re.search(r"t=([0-9a-f]+)", morning.unsubscribe_url(site.settings, u1)).group(1)
    c = site.client()
    assert site.post(c, "/unsubscribe", {"u": str(u2), "t": t1}).status_code == 400


# --- settings ----------------------------------------------------------------

def test_settings_page_saves_time_zone_and_switch(site):
    c = site.login("owner@example.com")
    page = c.get("/settings").text
    assert "08:00" in page and "Europe/Amsterdam" in page and "Morning mail" in page
    r = site.post(c, "/settings", {"morning_enabled": "yes", "morning_time": "07:30",
                                   "timezone": "Europe/Lisbon"})
    assert r.status_code == 303
    with site.factory() as db:
        u = db.scalar(select(User))
        assert (u.morning_time, u.timezone, u.morning_enabled) == ("07:30", "Europe/Lisbon", True)
    site.post(c, "/settings", {"morning_enabled": "no", "morning_time": "07:30", "timezone": "Europe/Lisbon"})
    with site.factory() as db:
        assert db.scalar(select(User)).morning_enabled is False
    for bad in ({"morning_time": "25:99", "timezone": "UTC"}, {"morning_time": "08:00", "timezone": "Mars/Base"},
                {"morning_time": "08:00", "timezone": "../etc/passwd"}):
        assert site.post(c, "/settings", {"morning_enabled": "yes", **bad}).status_code == 400
    assert "Lisbon" in c.get("/settings?saved=1").text and "Saved" in c.get("/settings?saved=1").text


def test_settings_are_per_user(site):
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    site.post(a, "/settings", {"morning_enabled": "no", "morning_time": "06:00", "timezone": "Asia/Tokyo"})
    with site.factory() as db:
        ub = db.scalar(select(User).where(User.email == "b@example.com"))
        assert (ub.morning_time, ub.timezone, ub.morning_enabled) == ("08:00", "UTC", False)   # a14: a new account says yes first


# --- deep links ---------------------------------------------------------------

def test_deep_link_signs_in_then_opens_the_message(site):
    u, mb = make_mailbox(site)
    mid = add_waiting(site, u, mb, "a@x.org", 2, "S")
    c = site.client()
    r = c.get(f"/messages/{mid}")
    assert r.status_code == 303 and r.headers["location"] == f"/login?next=%2Fmessages%2F{mid}"
    login = c.get(r.headers["location"]).text
    assert f'name="next" value="/messages/{mid}"' in login
    site.post(c, "/login", {"email": "owner@example.com", "next": f"/messages/{mid}"})
    link = re.search(r"http://testserver(/auth/verify\?[^\s]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert f"next=%2Fmessages%2F{mid}" in link
    page = c.get(link).text
    token = re.search(r'name="token" value="([^"]+)"', page).group(1)
    r = site.post(c, "/auth/verify", {"token": token, "next": f"/messages/{mid}"})
    assert r.status_code == 303 and r.headers["location"] == f"/messages/{mid}"


@pytest.mark.parametrize("bad", ["//evil.example", "https://evil.example", "/\\evil", "javascript:x",
                                 "/a b", "", "evil", "/" + "a" * 400])
def test_next_is_never_an_open_redirect(site, bad):
    assert auth.safe_next(bad) == ""
    c = site.login("owner@example.com")
    assert c.get("/login", params={"next": bad}).headers["location"] == "/"


def test_old_database_gets_the_settings_columns(tmp_path):
    from sqlalchemy import text
    from mailroom_web import db as dbmod
    url = f"sqlite:///{tmp_path}/old.db"
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).begin() as c:
        for col in ("morning_enabled", "morning_time", "timezone", "morning_last_date"):
            c.execute(text(f"ALTER TABLE users DROP COLUMN {col}"))
        c.execute(text("INSERT INTO users (id,email,created_at) VALUES (1,'u@x','2026-01-01')"))
    dbmod.init_db(dbmod.make_engine(url))
    with dbmod.make_engine(url).connect() as c:
        row = c.execute(text("select morning_enabled, morning_time, timezone from users")).one()
    assert tuple(row) == (1, "08:00", "UTC")


def test_non_ascii_unsubscribe_token_is_a_400_not_a_500(site):
    u, _ = make_mailbox(site)
    c = site.client()
    assert c.get(f"/unsubscribe?u={u}&t=%C3%A9").status_code == 400
    assert site.post(c, "/unsubscribe", {"u": str(u), "t": "\u00e9"}).status_code == 400
    assert c.get("/unsubscribe?u=999&t=%C3%A9").status_code == 400


def test_switching_off_and_on_again_does_not_send_a_second_mail_that_day(site):
    u, mb = make_mailbox(site)
    c = site.login("owner@example.com")
    set_user(site, timezone="Europe/Amsterdam")
    add_waiting(site, u, mb, "a@x.org", 2, "S")
    m = MemoryMailer()
    assert run(site, m, TUE) == 1
    site.post(c, "/settings", {"morning_enabled": "no", "morning_time": "08:00", "timezone": "Europe/Amsterdam"})
    site.post(c, "/settings", {"morning_enabled": "yes", "morning_time": "08:00", "timezone": "Europe/Amsterdam"})
    assert run(site, m, TUE + timedelta(hours=1)) == 0 and len(m.outbox) == 1


def test_safe_next_rejects_a_trailing_newline():
    assert auth.safe_next("/a\n") == "" and auth.safe_next("/a") == "/a"
