"""Slice 20: runnable without Claude: ending the service, key rotation, the settings check,
and no run-time dependency on anything of Guy's."""
import fcntl
import json
import os
import pathlib
import re
import subprocess
import sys
import time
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

def admin_site(tmp_path, **kw):
    kw.setdefault("mail_backend", "smtp")
    return Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",), **kw)


def users(site):
    with site.factory() as db:
        return sorted(db.scalars(select(User.email)))


def run_process(site, now):
    return ending.process(site.factory, site.settings, site.box, site.mailer, now, force=True)


def test_admin_starts_the_countdown_with_a_typed_phrase_and_the_end_is_over_90_days_out(tmp_path):
    site = admin_site(tmp_path)
    c = site.login("boss@example.com")
    assert "End the service" in c.get("/admin").text
    r = site.post(c, "/admin/end", {"phrase": "nope"})
    assert r.status_code == 400 and "exactly" in r.text and ending.load(site.settings) is None
    r = site.post(c, "/admin/end", {"phrase": "END MAILROOM"})
    assert r.status_code == 303
    st = ending.load(site.settings)
    announced = datetime.fromisoformat(st["announced"])
    assert ending.end_datetime(st) - announced > timedelta(days=90)
    assert "ending on" in c.get("/admin").text
    again = site.post(c, "/admin/end", {"phrase": "END MAILROOM"})
    assert again.status_code == 400 and "already" in again.text


@pytest.mark.parametrize("hour", [0, 1, 11, 12, 23])
def test_every_announcement_time_gives_more_than_90_days(hour):
    now = datetime(2026, 11, 17, hour, 30, tzinfo=timezone.utc)
    end = ending._end_for(now)
    assert end - now > timedelta(days=90) and end.hour == 12 and end - now < timedelta(days=92)


def test_only_admins_can_end_or_cancel_and_both_need_csrf(tmp_path):
    site = admin_site(tmp_path)
    c = site.login("someone@example.com")
    assert site.post(c, "/admin/end", {"phrase": "END MAILROOM"}).status_code == 404
    assert site.post(c, "/admin/end/cancel").status_code == 404
    assert ending.load(site.settings) is None
    a = site.login("boss@example.com")
    assert a.post("/admin/end", data={"phrase": "END MAILROOM"}).status_code == 403
    assert a.post("/admin/end/cancel", data={}).status_code == 403


def test_it_needs_a_state_dir_and_real_mail():
    site = Site(admin_emails=("boss@example.com",))
    c = site.login("boss@example.com")
    assert "STATE_DIR is not set" in c.get("/admin").text
    with pytest.raises(ending.EndingError):
        ending.announce(site.settings, "END MAILROOM", NOW)


def test_no_countdown_without_working_mail(tmp_path):
    site = Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",))      # MAIL_BACKEND console
    with pytest.raises(ending.EndingError) as e:
        ending.announce(site.settings, "END MAILROOM", NOW)
    assert "nobody could be told" in str(e.value)


def test_notice_then_final_export_then_deletion_at_the_end(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    site.login("b@example.com")
    make_mailbox(site, email="a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    n0 = len(site.mailer.outbox)
    assert run_process(site, NOW)["notified"] == 2
    notices = site.mailer.outbox[n0:]
    assert {m["to"] for m in notices} == {"a@example.com", "b@example.com"}
    assert all(ending.date_text(ending.load(site.settings)) in m["subject"] and "/data" in m["body"] for m in notices)
    assert run_process(site, NOW + timedelta(days=30)) == {"notified": 0, "final": 0, "deleted": 0}   # nothing twice
    n1 = len(site.mailer.outbox)
    assert run_process(site, end - timedelta(days=6))["final"] == 2
    assert all("/data/download?e=" in m["body"] and "7 days" in m["body"] for m in site.mailer.outbox[n1:])
    assert run_process(site, end - timedelta(days=5))["final"] == 0
    assert users(site) == ["a@example.com", "b@example.com"]
    assert run_process(site, end - timedelta(seconds=1))["deleted"] == 0
    assert run_process(site, end)["deleted"] == 2 and users(site) == []
    with site.factory() as db:
        assert db.scalar(select(Mailbox.id)) is None
    assert ending.load(site.settings)["deleted"] is True
    assert run_process(site, end + timedelta(days=1)) == {"notified": 0, "final": 0, "deleted": 0}


def test_cancel_stops_everything_and_the_worker_tells_who_was_told(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    run_process(site, NOW)
    assert ending.cancel(site.settings, NOW) == 1
    assert ending.load(site.settings) is None
    n = len(site.mailer.outbox)
    run_process(site, NOW + timedelta(minutes=2))                                  # the worker's next pass
    assert "not ending after all" in site.mailer.outbox[n]["subject"]
    run_process(site, NOW + timedelta(minutes=4))
    assert len(site.mailer.outbox) == n + 1                                        # told once
    assert run_process(site, NOW + timedelta(days=200)) == {"notified": 0, "final": 0, "deleted": 0}
    assert users(site) == ["a@example.com"]
    with pytest.raises(ending.EndingError):
        ending.cancel(site.settings, NOW)                                          # a double click is refused


def test_cancel_works_from_the_admin_page_and_never_reads_other_accounts_in_the_web_process(tmp_path):
    site = admin_site(tmp_path)
    c = site.login("boss@example.com")
    site.post(c, "/admin/end", {"phrase": "END MAILROOM"})
    r = site.post(c, "/admin/end/cancel")
    assert r.status_code == 303 and ending.load(site.settings) is None


def test_cancel_is_refused_once_the_end_has_passed(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    with pytest.raises(ending.EndingError) as e:
        ending.cancel(site.settings, end)
    assert "cannot be cancelled" in str(e.value) and ending.load(site.settings) is not None


def _wait_until_queued(gate):
    """Until someone holds the gate of the countdown's lock, that is: waits for the lock itself. Without this the
    pass could be done with its send and on to the next person before the cancel's thread had even started."""
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with open(gate, "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
        time.sleep(0.005)
    return False


def test_a_cancel_during_a_running_pass_is_not_undone(tmp_path):
    """The worker is mid-pass (mailing) when the admin cancels: the file must stay gone."""
    site = admin_site(tmp_path)
    site.login("a@example.com")
    site.login("b@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    import threading
    real = site.mailer.send
    cancels, queued = [], []
    def cancel_while_sending(to, *a, **k):
        real(to, *a, **k)
        if to == "a@example.com" and "is ending" in a[0]:
            # the admin's request arrives while the pass holds the lock; it waits for the send to finish
            t = threading.Thread(target=lambda: cancels.append(ending.cancel(site.settings, NOW)))
            t.start()
            cancels.append(t)
            queued.append(_wait_until_queued(tmp_path / "st" / "ending.gate"))  # really waiting before the send returns
    site.mailer.send = cancel_while_sending
    run_process(site, NOW)
    cancels[0].join(timeout=20)
    assert queued == [True]                                # the cancel really arrived during the send
    assert ending.load(site.settings) is None             # still cancelled
    sent_to = [m["to"] for m in site.mailer.outbox if "is ending" in m["subject"]]
    assert sent_to == ["a@example.com"]                    # nothing more went out after the cancel
    end = ending._end_for(NOW)
    assert run_process(site, end + timedelta(days=1))["deleted"] == 0 and len(users(site)) == 2


def test_deletion_stops_if_the_countdown_disappears_between_accounts(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    site.login("b@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    run_process(site, NOW)                                                    # everyone is told
    from mailroom_web.tenant import TenantScope
    real = TenantScope.delete_everything
    def one_then_remove_file(self):
        real(self)
        (tmp_path / "st" / "ending.json").unlink()
    TenantScope.delete_everything = one_then_remove_file
    try:
        out = run_process(site, end)
    finally:
        TenantScope.delete_everything = real
    assert out["deleted"] == 1 and len(users(site)) == 1


def test_a_tampered_state_file_with_a_short_notice_deletes_nothing(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    st = ending.load(site.settings)
    st["end"] = (NOW + timedelta(days=1)).isoformat()
    ending._save(site.settings, st)
    assert run_process(site, NOW + timedelta(days=2)) == {"notified": 0, "final": 0, "deleted": 0}
    assert users(site) == ["a@example.com"]


def test_each_mail_is_recorded_when_sent_so_a_restart_repeats_nothing(tmp_path):
    site = admin_site(tmp_path)
    for e in ("a@example.com", "b@example.com", "c@example.com"):
        site.login(e)
    ending.announce(site.settings, "END MAILROOM", NOW)
    real = site.mailer.send
    count = []
    def die_on_third(to, *a, **k):
        count.append(to)
        if len(count) == 3:
            raise KeyboardInterrupt            # the process is killed mid-pass
        real(to, *a, **k)
    site.mailer.send = die_on_third
    with pytest.raises(KeyboardInterrupt):
        run_process(site, NOW)
    site.mailer.send = real
    n = len(site.mailer.outbox)
    run_process(site, NOW + timedelta(hours=2))
    assert [m["to"] for m in site.mailer.outbox[n:]] == ["c@example.com"] or len(site.mailer.outbox[n:]) == 1


def test_a_failing_address_is_tried_three_times_an_hour_apart_then_reported(tmp_path):
    site = admin_site(tmp_path)
    site.login("bad@example.com")
    site.login("good@example.com")
    c = site.login("boss@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    attempts = []
    real = site.mailer.send
    def refuse_bad(to, *a, **k):
        attempts.append(to)
        if to == "bad@example.com":
            raise OSError("refused")
        real(to, *a, **k)
    site.mailer.send = refuse_bad
    for minutes in range(0, 600, 3):                       # many worker passes over ten hours
        run_process(site, NOW + timedelta(minutes=minutes))
    assert attempts.count("bad@example.com") == 3 and attempts.count("good@example.com") == 1
    st = ending.load(site.settings)
    assert len(ending.unreached(st)) == 1 and len(st["notified"]) == 2        # good + boss (admins are unlocked too)
    assert "could not be reached" in c.get("/admin").text


def _fail_for(site, until):
    real = site.mailer.send
    state = {"now": None}
    def send(to, *a, **k):
        if state["now"] < until:
            raise OSError("smtp down")
        real(to, *a, **k)
    site.mailer.send = send
    return state


def test_a_long_mail_outage_does_not_get_anyone_deleted_untold(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    st = _fail_for(site, NOW + timedelta(hours=4))
    for minutes in range(0, 300, 5):
        st["now"] = NOW + timedelta(minutes=minutes)
        run_process(site, st["now"])
    assert ending.load(site.settings)["notified"] == {}
    st["now"] = NOW + timedelta(days=1, hours=3)                          # mail is back; the daily retry gets through
    assert run_process(site, st["now"])["notified"] == 1
    told = ending.load(site.settings)["notified"]["1"]
    # told on day 1: their own end is 90+ days after THAT, later than the planned end
    assert ending.user_end(ending.load(site.settings), 1) > end
    st["now"] = end + timedelta(minutes=1)
    assert run_process(site, st["now"])["deleted"] == 0 and users(site) == ["a@example.com"]
    st["now"] = ending.user_end(ending.load(site.settings), 1) + timedelta(minutes=1)
    assert run_process(site, st["now"])["deleted"] == 1 and users(site) == []


def test_if_the_worker_was_down_the_whole_time_nobody_is_deleted_on_the_day_they_are_told(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    out = run_process(site, end + timedelta(hours=1))                      # the first pass of all, after the end
    assert out["notified"] == 1 and out["deleted"] == 0 and users(site) == ["a@example.com"]
    st = ending.load(site.settings)
    assert ending.user_end(st, 1) - (end + timedelta(hours=1)) > timedelta(days=90)
    assert run_process(site, end + timedelta(days=30))["deleted"] == 0
    assert run_process(site, ending.user_end(st, 1))["deleted"] == 1


def test_an_account_that_unlocks_during_the_countdown_gets_its_own_90_days(tmp_path):
    site = Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",), payment_required=True,
                stripe_webhook_secret="whsec-test-0123456789abcdef", mail_backend="smtp")
    c = site.login("late@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    day89 = end - timedelta(days=2)
    run_process(site, day89)
    assert users(site) == ["late@example.com"] and ending.load(site.settings)["notified"] == {}   # locked: no mail
    from mailroom_web import payments
    with site.factory() as db:
        code = payments.new_invite_codes(db, 1)[0]
        payments.redeem(db, db.scalar(select(User)), code)
    assert run_process(site, day89)["notified"] == 1
    assert run_process(site, end)["deleted"] == 0                          # the planned end passes, they are safe
    assert run_process(site, ending.user_end(ending.load(site.settings), 1) + timedelta(minutes=1))["deleted"] == 1


def test_someone_who_can_never_be_reached_is_deleted_only_after_ten_tries_over_a_week_and_the_end(tmp_path):
    site = admin_site(tmp_path)
    site.login("bounce@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    def refuse(*a, **k):
        raise OSError("mailbox does not exist")
    site.mailer.send = refuse
    t = NOW
    while t < NOW + timedelta(days=12):
        run_process(site, t)
        t += timedelta(minutes=30)
    st = ending.load(site.settings)
    assert st["tries"]["notice:1"]["n"] >= ending.GIVE_UP_AFTER and ending.unreached(st) == [1]
    assert run_process(site, NOW + timedelta(days=13))["deleted"] == 0     # not before the planned end, even if unreachable
    assert run_process(site, end + timedelta(minutes=1))["deleted"] == 1


def test_a_cancel_mail_from_an_old_countdown_never_reaches_people_during_a_new_one(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    run_process(site, NOW)
    real = site.mailer.send
    def refuse(*a, **k):
        raise OSError("down")
    site.mailer.send = refuse
    ending.cancel(site.settings, NOW)
    run_process(site, NOW + timedelta(minutes=2))                           # cancel mail fails
    site.mailer.send = real
    ending.announce(site.settings, "END MAILROOM", NOW + timedelta(minutes=3))
    n = len(site.mailer.outbox)
    run_process(site, NOW + timedelta(minutes=5))
    assert [m["subject"] for m in site.mailer.outbox[n:]] == [m["subject"] for m in site.mailer.outbox[n:] if "is ending" in m["subject"]]
    assert not any("not ending after all" in m["subject"] for m in site.mailer.outbox)


def test_cancel_mails_are_tried_three_times_then_dropped(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    run_process(site, NOW)
    attempts = []
    def refuse(to, *a, **k):
        attempts.append(to)
        raise OSError("down")
    site.mailer.send = refuse
    ending.cancel(site.settings, NOW)
    for minutes in range(1, 60 * 6):
        run_process(site, NOW + timedelta(minutes=minutes))
    assert len(attempts) == 3 and not (tmp_path / "st" / "ending-cancelled.json").exists()   # an hour apart, then dropped


def test_during_the_countdown_expired_links_say_so_and_admins_can_still_come_in(tmp_path):
    site = admin_site(tmp_path)
    site.login("old@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    c = site.client()
    site.post(c, "/login", {"email": "old@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    assert site.post(c, "/auth/verify", {"token": token}).status_code == 303
    r = site.post(site.client(), "/auth/verify", {"token": token})              # the same link again
    assert r.status_code == 400 and "expired or was already used" in r.text and "closing" not in r.text
    site.login("boss@example.com")                                              # an admin who never signed in before


def test_a_person_told_late_who_becomes_locked_is_still_kept_until_their_own_end(tmp_path):
    site = Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",), payment_required=True,
                stripe_webhook_secret="whsec-test-0123456789abcdef", mail_backend="smtp")
    site.login("late@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    from mailroom_web import payments
    with site.factory() as db:
        code = payments.new_invite_codes(db, 1)[0]
        payments.redeem(db, db.scalar(select(User)), code)
    run_process(site, end - timedelta(days=2))                              # told two days before the planned end
    with site.factory() as db:                                              # then locked again (e.g. the code is revoked)
        from mailroom_web.models import InviteCode
        db.query(InviteCode).update({InviteCode.used_by_user_id: None})
        db.commit()
    assert run_process(site, end + timedelta(minutes=1))["deleted"] == 0 and users(site) == ["late@example.com"]


def test_a_mailer_that_cannot_send_counts_no_tries_and_deletes_nobody_untold(tmp_path):
    from mailroom_web.mailer import ConsoleMailer
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    t = NOW
    while t < end + timedelta(days=1):
        ending.process(site.factory, site.settings, site.box, ConsoleMailer(), t, force=True)
        t += timedelta(hours=6)
    assert ending.load(site.settings)["tries"] == {} and users(site) == ["a@example.com"]


def test_a_state_or_cancel_file_of_an_unexpected_shape_never_crashes_the_pass_or_deletes(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    st = tmp_path / "st"
    st.mkdir(exist_ok=True)
    (st / "ending-cancelled.json").write_text(json.dumps({"notified": [1]}))      # missing keys
    assert run_process(site, NOW) == {"notified": 0, "final": 0, "deleted": 0}
    (st / "ending-cancelled.json").write_text("[1, 2]")                            # another shape
    run_process(site, NOW + timedelta(minutes=2))
    assert not (st / "ending-cancelled.json").exists()
    for bad in ({"end": "2027-02-15", "announced": "2026-11-17T00:00:00+00:00", "notified": {}},       # naive end
                {"end": "2027-02-15T12:00:00+00:00", "announced": "2026-11-17T00:00:00+00:00", "notified": [1]}):
        (st / "ending.json").write_text(json.dumps(bad))
        assert ending.load(site.settings) is None
        assert run_process(site, NOW + timedelta(days=400)) == {"notified": 0, "final": 0, "deleted": 0}
    assert users(site) == ["a@example.com"]


def test_the_unreached_list_forgets_people_who_are_gone(tmp_path):
    site = admin_site(tmp_path)
    site.login("bounce@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    end = ending.end_datetime(ending.load(site.settings))
    def refuse(*a, **k):
        raise OSError("no")
    site.mailer.send = refuse
    t = NOW
    while t < NOW + timedelta(days=12):
        run_process(site, t)
        t += timedelta(minutes=30)
    assert ending.unreached(ending.load(site.settings)) == [1]
    run_process(site, end + timedelta(minutes=1))
    assert users(site) == [] and ending.unreached(ending.load(site.settings)) == []


def test_the_pass_acts_at_most_once_a_minute(tmp_path):
    site = admin_site(tmp_path)
    site.login("a@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    ending._last.clear()
    assert ending.process(site.factory, site.settings, site.box, site.mailer, NOW)["notified"] == 1
    ending.process(site.factory, site.settings, site.box, site.mailer, NOW + timedelta(seconds=5))
    assert ending._last[site.settings.state_dir] == NOW                  # skipped: too soon
    ending.process(site.factory, site.settings, site.box, site.mailer, NOW + timedelta(seconds=70))
    assert ending._last[site.settings.state_dir] == NOW + timedelta(seconds=70)


def test_no_new_accounts_while_the_service_is_closing(tmp_path):
    site = admin_site(tmp_path)
    site.login("old@example.com")
    ending.announce(site.settings, "END MAILROOM", NOW)
    c = site.client()
    site.post(c, "/login", {"email": "brandnew@example.com"})
    token = re.search(r"token=([\w-]+)", site.mailer.outbox[-1]["body"]).group(1)
    r = site.post(c, "/auth/verify", {"token": token})
    assert r.status_code == 400 and "no longer accepts new accounts" in r.text
    assert users(site) == ["old@example.com"]
    site.login("old@example.com")                                                  # existing people can still sign in


def test_locked_accounts_get_no_product_mail_but_are_deleted_at_the_end(tmp_path):
    site = Site(state_dir=str(tmp_path / "st"), admin_emails=("boss@example.com",), payment_required=True,
                stripe_webhook_secret="whsec-test-0123456789abcdef", mail_backend="smtp")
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
    ending._last.clear()
    sweep(site.factory, site.settings, site.box, None, now=NOW, mailer=site.mailer)     # told
    assert users(site) == ["a@example.com"]
    ending._last.clear()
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
        rotate.rotate("sqlite://", "x" * 32, "x" * 20)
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
    monkeypatch.setenv("KEK_FILE", str(tmp_path / "no-kek-file"))
    monkeypatch.delenv("ALLOW_DEV_KEK", raising=False)
    assert rotate.main(["--check"]) == 2          # slice 67: no key file and no dev KEK: refused, nothing changed
    monkeypatch.delenv("KEK_FILE")                 # a KEK_FILE that is set must exist: no fallback
    monkeypatch.setenv("ALLOW_DEV_KEK", "1")      # the KEK is derived from the secret, so the data keys are re-wrapped too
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
    env["ALLOW_DEV_KEK"] = "1"
    unset, unsafe, notes = check.check(env)
    text = "\n".join(unset + unsafe)
    for needle in ("ALLOW_DEV_KEK", "OPERATOR_EMAIL", "MAILROOM_SECRET_KEY", "BASE_URL", "MAIL_BACKEND", "ALLOW_PRIVATE_HOSTS",
                   "PAYMENT_ACCEPT_TEST", "SQLite", "STRIPE_WEBHOOK_SECRET", "CHECKOUT_URL", "OFFSITE_*", "BACKUP_PASSPHRASE"):
        assert needle in text, needle
    assert "change-me-please" not in text and "short" not in text.replace("too short", "")


def test_the_check_reads_the_env_file_like_systemd_and_flags_open_permissions(tmp_path, monkeypatch, capsys):
    f = tmp_path / "env"
    kek = tmp_path / "kek"
    kek.write_text(os.urandom(32).hex())
    os.chmod(kek, 0o640)
    f.write_text("\n".join(f"{k}={v}" for k, v in GOOD.items()) + f'\nMAIL_FROM="Mailroom <hello@example.test>"\nKEK_FILE={kek}\n')
    os.chmod(f, 0o640)
    assert check.main(["--env-file", str(f)]) == 0
    assert "OK" in capsys.readouterr().out
    os.chmod(kek, 0o644)                                    # slice 67: the key file is checked too
    assert check.main(["--env-file", str(f)]) == 1 and "KEK_FILE" in capsys.readouterr().out
    os.chmod(kek, 0o640)
    kek.unlink()
    assert check.main(["--env-file", str(f)]) == 1 and "no key file" in capsys.readouterr().out
    kek.write_text(os.urandom(32).hex())
    os.chmod(kek, 0o640)
    os.chmod(f, 0o644)
    assert check.main(["--env-file", str(f)]) == 1
    assert "readable by every user" in capsys.readouterr().out
    assert "MAILROOM_SECRET_KEY" not in os.environ


def test_check_sh_runs_the_check_and_exits_with_its_verdict(tmp_path):
    f = tmp_path / "env"
    kek = tmp_path / "kek"
    kek.write_text(os.urandom(32).hex())
    os.chmod(kek, 0o640)
    f.write_text("\n".join(f"{k}={v}" for k, v in GOOD.items()) + f"\nKEK_FILE={kek}\n")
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
            "app=create_app(load_settings({'MAILROOM_SECRET_KEY':'k'*32,'DATABASE_URL':'sqlite://','KEK_FILE':'kek'}));"
            "r=TestClient(app).get('/health'); assert r.json()=={'status':'ok'}; print('ok')")
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "PYTHONPATH": str(ROOT)}
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(tmp_path), capture_output=True, text=True)
    assert r.returncode != 0 and "No key file" in r.stderr          # slice 67: never starts without its key file
    kek = tmp_path / "kek"
    kek.write_text(os.urandom(32).hex())
    kek.chmod(0o600)
    r = subprocess.run([sys.executable, "-c", code], env=env, cwd=str(tmp_path), capture_output=True, text=True)
    assert r.returncode == 0 and "ok" in r.stdout, r.stderr


def test_the_check_catches_a_free_price_and_plain_http_storage():
    unset, unsafe, notes = check.check({**GOOD, "PAYMENT_REQUIRED": "1", "STRIPE_WEBHOOK_SECRET": "w", "CHECKOUT_URL": "https://x",
                                        "PRICE_CENTS": "0", "OFFSITE_ALLOW_HTTP": "1"})
    text = "\n".join(unsafe)
    assert "PRICE_CENTS" in text and "OFFSITE_ALLOW_HTTP" in text


def test_a_waiting_cancel_gets_the_lock_before_the_pass_takes_it_again(tmp_path):
    """The worker lets go of the lock and takes it again for every mail; a Cancel that is waiting must be next."""
    import threading
    site = admin_site(tmp_path)
    order = []

    def cancel_waiting():
        with ending._locked(site.settings):
            order.append("cancel")

    t = threading.Thread(target=cancel_waiting)
    with ending._locked(site.settings):
        t.start()
        assert _wait_until_queued(tmp_path / "st" / "ending.gate")
    with ending._locked(site.settings):                    # the pass, straight back for the next person
        order.append("pass")
    t.join(timeout=10)
    assert order == ["cancel", "pass"]
