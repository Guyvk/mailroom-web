import json
import re
from datetime import timedelta

from mailroom_web import conversations, digest
from mailroom_web.models import Message, User
from mailroom_web.tenant import TenantScope
from sqlalchemy import select

from .conftest import NOW, d
from .helpers import make_mailbox

ME = "me@example.com"
_uid = [0]


def add(site, uid_user, mb, direction, addr, when, subject="s", thread=None, bulk=False,
        to=None, unread=False, cc=None, headers=False):
    _uid[0] += 1
    with site.factory() as db:
        db.add(Message(
            user_id=uid_user, mailbox_id=mb, direction=direction, uid=_uid[0],
            thread_id=thread or f"t{_uid[0]}",
            from_addr=(addr if direction == "inbox" else ME),
            to_json=json.dumps([{"name": "", "email": addr}] if direction == "sent"
                               else [{"name": "", "email": to or ME}]),
            cc_json=json.dumps([{"name": "", "email": c} for c in (cc or [])]),
            in_reply_to="<x>" if headers else None,
            subject=subject, date=when, bulk=bulk, unread=unread, preview=""))
        db.commit()


def run(site, email="owner@example.com"):
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        scope = TenantScope(db, user, site.settings, site.box)
        return digest.build_digest(scope, NOW)


def waiting_addrs(r):
    return [x.from_addr for x in r["waiting"]]


def test_waiting_when_last_message_is_from_a_person_to_you(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(2), subject="Any news?")
    r = run(site)
    assert waiting_addrs(r) == ["pat@x.org"]
    assert r["waiting"][0].waiting == "waiting 2 days" and r["recent"] == []


def test_never_written_to_still_counts(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "stranger@z.org", d(1))
    assert waiting_addrs(run(site)) == ["stranger@z.org"]


def test_cc_counts_but_not_being_addressed_does_not(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(2), to="other@x.org", cc=[ME])
    add(site, u, mb, "inbox", "lee@x.org", d(2), to="other@x.org")
    assert waiting_addrs(run(site)) == ["pat@x.org"]


def test_clears_when_a_later_sent_message_is_in_the_thread(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(3), thread="thr")
    add(site, u, mb, "sent", "colleague@x.org", d(2), thread="thr")     # any app, any recipient
    r = run(site)
    assert r["waiting"] == [] and len(r["recent"]) == 1


def test_a_sent_message_before_does_not_clear_it(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(5), thread="thr")
    add(site, u, mb, "inbox", "pat@x.org", d(2), thread="thr")
    assert waiting_addrs(run(site)) == ["pat@x.org"]


def test_reply_sent_from_another_mailbox_clears_it(site):
    u, mb1 = make_mailbox(site, username="one@example.com", label="One")
    _, mb2 = make_mailbox(site, username="two@example.com", label="Two")
    add(site, u, mb1, "inbox", "pat@x.org", d(3), thread="thr", to="one@example.com")
    assert waiting_addrs(run(site)) == ["pat@x.org"]
    add(site, u, mb2, "sent", "pat@x.org", d(1), thread="thr")
    assert run(site)["waiting"] == []


def test_subject_and_people_fallback_when_headers_are_missing(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(3), subject="Quote")
    add(site, u, mb, "sent", "pat@x.org", d(2), subject="Re: Quote")    # no threading headers
    assert run(site)["waiting"] == []
    add(site, u, mb, "inbox", "zed@x.org", d(3), subject="Lunch")
    add(site, u, mb, "sent", "other@x.org", d(2), subject="Re: Lunch")   # nobody in common
    assert waiting_addrs(run(site)) == ["zed@x.org"]


def test_waiting_spans_mailboxes_and_shows_which(site):
    u, mb1 = make_mailbox(site, username="one@example.com", label="One")
    _, mb2 = make_mailbox(site, username="two@example.com", label="Two")
    add(site, u, mb2, "inbox", "pat@x.org", d(1), to="two@example.com")
    r = run(site)
    assert [(x.from_addr, x.mailbox_label) for x in r["waiting"]] == [("pat@x.org", "Two")]


def test_list_mail_noreply_and_your_own_addresses_never_wait(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "other-me@example.com", d(10))
    add(site, u, mb, "inbox", "news@shop.com", d(2), bulk=True)
    add(site, u, mb, "inbox", "noreply@shop.com", d(2))
    add(site, u, mb, "inbox", ME, d(2))
    r = run(site)
    assert r["waiting"] == []
    assert {x.bucket for x in r["recent"]} >= {"newsletters", "automated"}


def test_longest_wait_first_one_row_per_conversation(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(5), subject="first", thread="a")
    add(site, u, mb, "inbox", "pat@x.org", d(3), subject="second", thread="a")
    add(site, u, mb, "inbox", "lee@y.org", d(1), subject="lee", thread="b")
    add(site, u, mb, "inbox", "old@y.org", d(9), subject="oldest", thread="c")
    r = run(site)
    assert [x.subject for x in r["waiting"]] == ["oldest", "second", "lee"]
    assert [x.subject for x in r["recent"]] == ["first"]
    assert conversations.waiting_text(1) == "waiting 1 day"


def test_waiting_window_and_recent_window(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(40), subject="too old to chase")
    add(site, u, mb, "inbox", "x@y.org", d(15), subject="past 14 days")
    add(site, u, mb, "inbox", "x@y.org", d(13), subject="inside 14 days")
    r = run(site)
    assert [x.subject for x in r["waiting"]] == ["past 14 days", "inside 14 days"]
    assert r["recent"] == []


def test_recent_is_newest_first_and_buckets_by_rules(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "billing@shop.com", d(3), subject="Your invoice is ready", bulk=True)
    add(site, u, mb, "inbox", "a@b.org", d(1), subject="Lunch?", bulk=True)
    add(site, u, mb, "inbox", "id@b.org", d(2), subject="New login attempt on your account", bulk=True)
    r = run(site)
    assert r["waiting"] == []
    assert [x.bucket for x in r["recent"]] == ["newsletters"] * 3
    assert [x.subject for x in r["recent"]][0] == "Lunch?"


def _scope(site, db, email="owner@example.com"):
    user = db.scalar(select(User).where(User.email == email))
    return TenantScope(db, user, site.settings, site.box)


def test_needs_no_reply_is_remembered_and_can_be_undone(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(2), subject="thread-one", thread="a")
    add(site, u, mb, "inbox", "lee@x.org", d(2), subject="thread-two", thread="b")
    with site.factory() as db:
        mid = [m.id for m in _scope(site, db).messages("inbox") if m.thread_id == "a"][0]
    r = site.post(c, f"/messages/{mid}/no-reply")
    assert r.status_code == 303
    page = c.get(r.headers["location"]).text
    assert "needing no reply" in page and "Undo" in page
    assert waiting_addrs(run(site)) == ["lee@x.org"]
    add(site, u, mb, "inbox", "pat@x.org", d(1), subject="again", thread="a")   # still silent
    assert waiting_addrs(run(site)) == ["lee@x.org"]
    undo = re.search(r'action="(/rules/conversation/\d+/undo)"', page).group(1)
    assert site.post(c, undo).status_code == 303
    assert sorted(waiting_addrs(run(site))) == ["lee@x.org", "pat@x.org"]


def test_never_needs_a_reply_from_sender_with_undo(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(2), thread="a")
    add(site, u, mb, "inbox", "lee@x.org", d(2), thread="b")
    with site.factory() as db:
        mid = [m.id for m in _scope(site, db).messages("inbox") if m.thread_id == "a"][0]
    r = site.post(c, f"/messages/{mid}/never-reply")
    page = c.get(r.headers["location"]).text
    assert "pat@x.org will never show" in page
    assert waiting_addrs(run(site)) == ["lee@x.org"]
    add(site, u, mb, "inbox", "pat@x.org", d(1), thread="z")
    assert waiting_addrs(run(site)) == ["lee@x.org"]
    undo = re.search(r'action="(/rules/sender/\d+/undo)"', page).group(1)
    site.post(c, undo)
    assert "pat@x.org" in waiting_addrs(run(site))


def test_rules_are_private_to_their_owner(site):
    ca = site.login("owner@example.com")
    cb = site.login("b@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(2), thread="a")
    with site.factory() as db:
        mid = _scope(site, db).messages("inbox")[0].id
    assert site.post(cb, f"/messages/{mid}/no-reply").status_code == 404
    assert site.post(cb, f"/messages/{mid}/never-reply").status_code == 404
    rule = site.post(ca, f"/messages/{mid}/never-reply").headers["location"]
    rid = re.search(r"id=(\d+)", rule).group(1)
    assert site.post(cb, f"/rules/sender/{rid}/undo").status_code == 404
    page = cb.get(f"/?rule=sender&id={rid}")
    assert page.status_code == 200 and "pat@x.org will never" not in page.text
    assert waiting_addrs(run(site, "owner@example.com")) == []


def test_digest_page_empty_states(site):
    c = site.login("new@example.com")
    page = c.get("/").text
    assert "Add your first mailbox" in page and "/mailboxes/new" in page
    site.add_mailbox(c)
    page = c.get("/").text
    assert "Waiting on you" in page and "You are done" not in page
    assert "Reading your mail" in page


def test_digest_page_shows_waiting_with_days(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    from mailroom_web.models import utcnow
    add(site, u, mb, "inbox", "pat@x.org", utcnow() - timedelta(days=4), subject="WAITING-ONE")
    add(site, u, mb, "inbox", "zed@z.org", utcnow() - timedelta(days=1), subject="OTHER-ONE", bulk=True)
    page = c.get("/").text
    assert "waiting 4 days" in page
    assert page.index("Waiting on you") < page.index("WAITING-ONE") < page.index("Everything else")
    assert "1 newsletter" in page and "OTHER-ONE" not in page     # quiet summary line only


def test_two_senders_with_headerless_replies_stay_separate(site):
    u, mb = make_mailbox(site)                    # no Sent mail at all
    add(site, u, mb, "inbox", "ann@a.org", d(3), subject="Re: invoice")
    add(site, u, mb, "inbox", "bob@b.org", d(2), subject="Re: invoice")
    assert sorted(waiting_addrs(run(site))) == ["ann@a.org", "bob@b.org"]


def test_stale_or_odd_rule_links_do_not_break_the_page(site):
    c = site.login("owner@example.com")
    site.add_mailbox(c)
    for q in ("?rule=conversation&id=99", "?rule=zzz&id=1", "?rule=sender&id=%C2%B2",
              "?rule=sender&id=99999999999999999999"):
        assert c.get("/" + q).status_code == 200
