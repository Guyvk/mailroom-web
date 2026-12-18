"""b1: a reply the mail server refuses is no longer lost without a word (owner decision 18 Dec 2026: its text is
kept, sealed, for at most 7 days). Invented data only; no network."""
import json
import logging
import re
from datetime import timedelta

from sqlalchemy import select, text

from mailroom_web import sender
from mailroom_web.models import ConversationRule, Outbox, User, utcnow
from mailroom_web.sender import SendRefused, SendUncertain
from mailroom_web.tenant import TenantScope

from .conftest import Site
from .fakesend import FakeTransport
from .helpers import rows
from .test_demo import start_demo
from .test_replies import outbox, run_worker, seed, send

WORDS = "Yes please, Tuesday at noon works for me."


def fail_one(site, body=WORDS, **kw):
    c, mbid, mid = seed(site, **kw)
    send(site, c, mid, body=body)
    tr = FakeTransport(); tr.send_error = SendRefused("auth")
    run_worker(site, tr)
    return c, mid, tr


def rules(site):
    with site.factory() as db:
        return rows(db, ConversationRule)


def digest(site, c):
    r = c.get("/m/api/digest")
    assert r.status_code == 200
    return r.json()


# 1. the Handled mark this reply made comes off -------------------------------------------------------------------
def test_failed_reply_takes_its_handled_mark_off(site):
    c, mbid, mid = seed(site)
    send(site, c, mid)
    assert len(rules(site)) == 1 and rules(site)[0].outbox_id is not None      # handled when sent
    tr = FakeTransport(); tr.send_error = SendRefused("auth")
    run_worker(site, tr)
    assert outbox(site)[0].status == "failed" and rules(site) == []


def test_only_its_own_untouched_mark_comes_off(site):
    # a mark the person made by hand before is not the reply's: it stays
    c, mbid, mid = seed(site)
    site.post(c, f"/m/api/messages/{mid}/done")
    send(site, c, mid)
    tr = FakeTransport(); tr.send_error = SendRefused("auth")
    run_worker(site, tr)
    assert len(rules(site)) == 1 and rules(site)[0].outbox_id is None


def test_a_mark_the_person_changed_since_stays(site):
    c, mbid, mid = seed(site)
    send(site, c, mid)
    with site.factory() as db:                      # the person marked newer mail in the conversation handled
        r = db.scalars(select(ConversationRule)).one()
        r.through_id = (r.through_id or 0) + 50
        db.commit()
    tr = FakeTransport(); tr.send_error = SendRefused("auth")
    run_worker(site, tr)
    assert len(rules(site)) == 1


# 2. the warning comes from stored state and stays ------------------------------------------------------------------
def test_warning_stays_on_every_digest_load_until_dealt_with(site):
    c, mid, _ = fail_one(site)
    for _i in range(3):
        d = digest(site, c)
        assert len(d["failed_replies"]) == 1
    f = d["failed_replies"][0]
    assert f["to"] == ["friend@x.org"] and f["can_retry"] and "mail server" in f["reason"]
    assert "auth" not in f["reason"].lower() and "SendRefused" not in json.dumps(f)       # no raw server text


def test_old_failed_rows_without_text_raise_no_warning_and_put_nothing_back(site):
    c, mbid, mid = seed(site)
    send(site, c, mid)
    with site.factory() as db:                      # a failure from before this change: the text was wiped
        db.execute(Outbox.__table__.update().values(
            status="failed", started_at=utcnow(), error_class="SendRefused:x", body_text="", to_json="[]", subject=""))
        db.commit()
    assert digest(site, c)["failed_replies"] == []
    assert len(rules(site)) == 1                    # untouched (rule 32)


# 3. sealed, kept, wiped at the right moments ---------------------------------------------------------------------
def test_kept_text_is_sealed_in_the_database(site):
    fail_one(site)
    with site.factory() as db:
        raw = db.execute(text("SELECT body_text, to_json, subject FROM outbox")).one()
    assert all(v.startswith("mre1:") for v in raw)
    assert WORDS not in "".join(raw) and "friend@x.org" not in "".join(raw)
    assert outbox(site)[0].body_text == WORDS


def test_seven_day_wipe_runs_in_the_worker_at_the_boundary(site):
    fail_one(site)
    started = outbox(site)[0].started_at
    tr = FakeTransport()
    import mailroom_web.worker as w
    from .fakeimap import FakeServer
    def sweep(at):
        return w.sweep(site.factory, site.settings, site.box, FakeServer().connect, now=at, transport=tr)
    sweep(started + timedelta(days=7) - timedelta(seconds=1))
    assert outbox(site)[0].body_text == WORDS
    sweep(started + timedelta(days=7))
    row = outbox(site)[0]
    assert row.body_text == "" and row.to_json == "[]" and row.subject == "" and row.status == "failed"
    assert row.body_len == len(WORDS) and row.body_hash                      # the journal stays


def test_warning_gone_after_seven_days_even_before_the_worker_ran(site):
    c, mid, _ = fail_one(site)
    started = outbox(site)[0].started_at
    with site.factory() as db:
        u = db.scalars(select(User)).first()
        scope = TenantScope(db, u, site.settings, site.box)
        assert len(scope.failed_replies(started + timedelta(days=7) - timedelta(seconds=1))) == 1
        assert scope.failed_replies(started + timedelta(days=7)) == []


def test_delete_wipes_and_the_warning_goes(site):
    c, mid, _ = fail_one(site)
    oid = outbox(site)[0].id
    assert site.post(c, f"/outbox/{oid}/discard", {}, headers={"Accept": "application/json"}).status_code == 200
    assert site.post(c, f"/outbox/{oid}/discard", {}, headers={"Accept": "application/json"}).status_code == 200   # twice is harmless
    row = outbox(site)[0]
    assert row.body_text == "" and row.to_json == "[]" and digest(site, c)["failed_replies"] == []


# 4. Try again only opens the box; a new row; the failed row never goes again ---------------------------------------
def test_try_again_opens_the_reply_box_filled_in_and_sends_nothing(site):
    c, mid, tr = fail_one(site)
    oid = outbox(site)[0].id
    for _i in range(2):                                               # a double press changes nothing
        r = c.get(f"/outbox/{oid}/retry")
        assert r.status_code == 200 and WORDS in r.text and f"/messages/{mid}/reply/review" in r.text
    assert len(outbox(site)) == 1 and tr.sent == []


def test_retry_goes_through_review_confirm_and_a_new_row_and_wipes_when_sent(site):
    c, mid, tr = fail_one(site)
    failed_id = outbox(site)[0].id
    assert site.post(c, f"/messages/{mid}/reply/send", {"body": WORDS, "cc": []}).status_code == 400      # confirm=yes needed
    r1 = send(site, c, mid, body=WORDS, cc=[]); r2 = send(site, c, mid, body=WORDS, cc=[])                 # a double press
    assert len(outbox(site)) == 2 and r1.headers["location"] == r2.headers["location"]
    new = outbox(site)[1]
    assert new.id != failed_id and json.loads(new.to_json) == ["friend@x.org"]
    assert outbox(site)[0].body_text == WORDS                         # kept until the new row is SENT
    tr2 = FakeTransport(); run_worker(site, tr2, later=200)
    assert len(tr2.sent) == 1 and outbox(site)[0].status == "failed"  # the failed row itself never went
    assert outbox(site)[0].body_text == "" and outbox(site)[1].status == "sent"
    assert digest(site, c)["failed_replies"] == []


def test_a_second_failure_keeps_the_text_and_shows_one_warning(site):
    c, mid, tr = fail_one(site)
    send(site, c, mid, body=WORDS + " Thanks.", cc=[])
    assert digest(site, c)["failed_replies"] == []                    # the new try is in its undo window
    run_worker(site, tr, later=200)
    a, b = outbox(site)
    assert b.status == "failed" and b.body_text == WORDS + " Thanks." and a.body_text == ""
    assert len(digest(site, c)["failed_replies"]) == 1


def test_cancelling_the_new_try_brings_the_warning_back(site):
    c, mid, tr = fail_one(site)
    send(site, c, mid, body=WORDS, cc=[])
    new = outbox(site)[1]
    site.post(c, f"/outbox/{new.id}/undo")
    assert len(digest(site, c)["failed_replies"]) == 1 and outbox(site)[0].body_text == WORDS


def test_no_request_field_adds_an_address_on_retry(site):
    c, mid, tr = fail_one(site)
    send(site, c, mid, body=WORDS, cc=[], to="evil@evil.org")
    assert json.loads(outbox(site)[1].to_json) == ["friend@x.org"]


def test_original_gone_shows_the_words_to_copy_and_no_send_button(site):
    c, mid, tr = fail_one(site)
    oid = outbox(site)[0].id
    with site.factory() as db:
        from mailroom_web.models import Message
        db.delete(db.get(Message, mid)); db.commit()
    r = c.get(f"/outbox/{oid}/retry")
    assert r.status_code == 200 and WORDS in r.text and "/reply/send" not in r.text and "/reply/review" not in r.text
    assert 'type="submit">Delete' in r.text
    f = digest(site, c)["failed_replies"][0]
    assert f["can_retry"] is False


# 5. uncertain, welcome, sent, cancelled keep today's behaviour ---------------------------------------------------
def test_uncertain_and_sent_and_cancelled_are_wiped_at_once_and_nothing_is_unhandled(site):
    c, mbid, mid = seed(site)
    send(site, c, mid)
    tr = FakeTransport(); tr.send_error = SendUncertain("OSError")
    run_worker(site, tr)
    row = outbox(site)[0]
    assert row.status == "uncertain" and row.body_text == "" and row.to_json == "[]"
    assert len(rules(site)) == 1 and digest(site, c)["failed_replies"] == []
    send(site, c, mid, body="another")
    run_worker(site, FakeTransport(), later=300)
    assert outbox(site)[1].status == "sent" and outbox(site)[1].body_text == ""
    send(site, c, mid, body="third")
    site.post(c, f"/outbox/{outbox(site)[2].id}/undo")
    assert outbox(site)[2].status == "cancelled" and outbox(site)[2].body_text == ""


def test_a_retry_that_may_have_gone_out_is_never_offered_again(site):
    c, mid, tr = fail_one(site)
    first = outbox(site)[0].id
    send(site, c, mid, body=WORDS, cc=[])
    tr2 = FakeTransport(); tr2.send_error = SendUncertain("OSError")
    run_worker(site, tr2, later=200)
    a, b = outbox(site)
    assert b.status == "uncertain" and a.status == "failed" and a.body_text == "" and b.body_text == ""
    assert digest(site, c)["failed_replies"] == [] and c.get(f"/outbox/{first}/retry").status_code == 404


def test_a_retry_interrupted_by_a_crash_is_never_offered_again(site):
    c, mid, tr = fail_one(site)
    send(site, c, mid, body=WORDS, cc=[])
    with site.factory() as db:                                       # the worker died in the middle of the hand-off
        row = db.get(Outbox, outbox(site)[1].id)
        row.status, row.started_at = "sending", utcnow() - sender.STUCK_AFTER
        db.commit()
    tr2 = FakeTransport(); run_worker(site, tr2, later=200)
    a, b = outbox(site)
    assert b.status == "uncertain" and tr2.sent == [] and a.body_text == ""
    assert digest(site, c)["failed_replies"] == []


def test_after_a_restore_from_backup_old_words_are_not_offered_for_sending(tmp_path):
    site = Site(database_url=f"sqlite:///{tmp_path / 'restored.db'}")   # a file: the restore opens it on its own
    c, mid, tr = fail_one(site)
    assert len(digest(site, c)["failed_replies"]) == 1
    sender.settle_restored(site.settings.database_url)
    assert outbox(site)[0].status == "failed" and outbox(site)[0].body_text == ""
    assert digest(site, c)["failed_replies"] == []


def test_a_failed_welcome_mail_is_still_wiped(site):
    c, mbid, mid = seed(site)
    with site.factory() as db:
        u = db.scalars(select(User)).first()
        db.add(Outbox(user_id=u.id, mailbox_id=mbid, kind="welcome", status="queued", send_after=utcnow(),
                      body_text="Welcome!", to_json=json.dumps(["a@x.org", "b@x.org"]), subject="Hi"))
        db.commit()
    run_worker(site, FakeTransport())
    row = outbox(site)[0]
    assert row.status == "failed" and row.body_text == "" and row.to_json == "[]" and row.subject == ""
    assert digest(site, c)["failed_replies"] == []


# 6. other people, CSRF, demo, export, delete-everything, logs -----------------------------------------------------
def test_another_user_cannot_see_retry_or_delete_it(site):
    c, mid, _ = fail_one(site)
    oid = outbox(site)[0].id
    other = site.login("other@example.com")
    assert digest(site, other)["failed_replies"] == []
    assert other.get(f"/outbox/{oid}/retry").status_code == 404
    assert site.post(other, f"/outbox/{oid}/discard", {}).status_code == 404
    assert outbox(site)[0].body_text == WORDS


def test_discard_needs_a_csrf_token(site):
    c, mid, _ = fail_one(site)
    oid = outbox(site)[0].id
    assert c.post(f"/outbox/{oid}/discard", data={}).status_code == 403
    assert outbox(site)[0].body_text == WORDS


def test_demo_cannot_retry_or_delete_or_send(site):
    c = start_demo(site)
    assert c.get("/outbox/1/retry").status_code == 403
    assert site.post(c, "/outbox/1/discard", {}).status_code == 403
    assert digest(site, c)["failed_replies"] == []


def test_export_holds_the_kept_words_until_they_are_wiped(site):
    c, mid, _ = fail_one(site)
    with site.factory() as db:
        u = db.scalars(select(User)).first()
        ex = TenantScope(db, u, site.settings, site.box).export_data()
    assert ex["failed_replies"][0]["text"] == WORDS
    oid = outbox(site)[0].id
    site.post(c, f"/outbox/{oid}/discard", {})
    with site.factory() as db:
        u = db.scalars(select(User)).first()
        assert TenantScope(db, u, site.settings, site.box).export_data()["failed_replies"] == []


def test_delete_everything_removes_the_kept_words(site):
    c, mid, _ = fail_one(site)
    assert site.post(c, "/data/delete", {"confirm": "Delete"}).status_code == 200
    with site.factory() as db:
        assert db.scalars(select(Outbox)).all() == []


def test_no_text_subject_or_address_in_logs(site, caplog):
    caplog.set_level(logging.DEBUG)
    c, mid, tr = fail_one(site)
    send(site, c, mid, body=WORDS, cc=[])
    site.post(c, f"/outbox/{outbox(site)[0].id}/discard", {})
    out = caplog.text
    assert WORDS not in out and "friend@x.org" not in out and "Lunch" not in out
