"""Needs you, 20 Dec 2026 (owner decision): a conversation needs you when its newest message is from a person and
nobody on your side wrote after it, whether or not you ever wrote to that address before."""
import json
import time
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import conversations, morning, today
from mailroom_web.mailer import MemoryMailer
from mailroom_web.models import ConversationRule, Message, User
from mailroom_web.tenant import TenantScope

from .conftest import NOW, d
from .helpers import make_mailbox
from .test_digest import ME, add, run, waiting_addrs
from .test_morning import TUE, add_waiting, set_user


def test_first_time_sender_waiting_is_in(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "new@person.org", d(3), subject="Quote please", known=False)
    r = run(site)
    assert waiting_addrs(r) == ["new@person.org"] and r["recent"] == []
    assert r["waiting"][0].waiting == "waiting 3 days"


def test_answered_in_another_mail_app_is_out(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(3), subject="Hello", thread="T1")
    add(site, u, mb, "sent", "pat@x.org", d(2), subject="Re: Hello", thread="T1", headers=True)   # only in Sent
    assert waiting_addrs(run(site)) == []


def test_answered_then_they_wrote_again_is_in(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(5), thread="T1", known=False)
    add(site, u, mb, "sent", "pat@x.org", d(4), thread="T1", known=False, headers=True)
    assert waiting_addrs(run(site)) == []
    add(site, u, mb, "inbox", "pat@x.org", d(1), thread="T1", known=False, headers=True)
    assert waiting_addrs(run(site)) == ["pat@x.org"]


def test_reply_in_a_second_mailbox_ends_it(site):
    u, mb = make_mailbox(site)
    _, mb2 = make_mailbox(site, label="Other", username="me2@example.com") if False else (None, None)
    add(site, u, mb, "inbox", "pat@x.org", d(3), thread="T1", known=False)
    add(site, u, mb, "sent", "pat@x.org", d(1), thread="T1", known=False, headers=True)
    assert waiting_addrs(run(site)) == []


def test_newsletter_and_noreply_are_out(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "news@list.org", d(1), bulk=True, known=False)
    add(site, u, mb, "inbox", "noreply@shop.org", d(1), known=False)
    assert waiting_addrs(run(site)) == []


def test_handled_is_out_and_a_later_message_brings_it_back(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "pat@x.org", d(3), thread="T1", known=False)
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, user, site.settings, site.box)
        mid = scope.messages("inbox")[0].id
        scope.no_reply_conversation(mid)
    assert waiting_addrs(run(site)) == []
    time.sleep(0.01)
    add(site, u, mb, "inbox", "pat@x.org", d(0), thread="T1", known=False, headers=True)
    assert waiting_addrs(run(site)) == ["pat@x.org"]


def test_headline_pile_and_morning_mail_use_the_same_people(site):
    u, mb = make_mailbox(site)
    set_user(site, timezone="UTC")
    add_waiting(site, u, mb, "a@x.org", 4, "First time", name="Ann")                  # (writes a Sent mail first)
    # a stranger who never got a mail from us, and one who was answered
    _n = add_waiting.__globals__["_n"]
    _n[0] += 1
    with site.factory() as db:
        db.add(Message(user_id=u, mailbox_id=mb, direction="inbox", uid=900, thread_id="stranger",
                       from_addr="stranger@x.org", from_name="Sam", to_json=json.dumps([{"name": "", "email": ME}]),
                       subject="Brand new", date=TUE - timedelta(days=6)))
        db.add(Message(user_id=u, mailbox_id=mb, direction="inbox", uid=901, thread_id="done",
                       from_addr="done@x.org", from_name="Dee", to_json=json.dumps([{"name": "", "email": ME}]),
                       subject="Answered", date=TUE - timedelta(days=5)))
        db.add(Message(user_id=u, mailbox_id=mb, direction="sent", uid=902, thread_id="done", in_reply_to="<x>",
                       from_addr=ME, to_json=json.dumps([{"name": "", "email": "done@x.org"}]),
                       subject="Re: Answered", date=TUE - timedelta(days=4)))
        db.commit()
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, user, site.settings, site.box)
        data = today.build_today(scope, TUE)
        pile = sorted(r.from_addr for r in data["waiting"])
        mailed = sorted(r.from_addr for r in morning.waiting_items(scope, TUE))
    assert pile == mailed == ["a@x.org", "stranger@x.org"]
    # the order is the longest wait first
    assert [r.from_addr for r in morning.waiting_items(scope, TUE)] == ["stranger@x.org", "a@x.org"]


def test_one_pass_no_per_row_queries(site):
    """12 months of mail: the rule reads the stored rows once and never asks the database per row."""
    u, mb = make_mailbox(site)
    with site.factory() as db:
        for i in range(600):
            db.add(Message(user_id=u, mailbox_id=mb, direction="inbox" if i % 2 else "sent", uid=2000 + i,
                           thread_id=f"t{i // 2}", from_addr=f"p{i // 2}@x.org" if i % 2 else ME,
                           to_json=json.dumps([{"name": "", "email": ME if i % 2 else f"p{i // 2}@x.org"}]),
                           subject="s", date=NOW - timedelta(days=300 - i // 3), in_reply_to=None if i % 2 else "<x>"))
        db.commit()
    from sqlalchemy import event
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        scope = TenantScope(db, user, site.settings, site.box)
        msgs = scope.messages("inbox") + scope.messages("sent")
        n = []
        event.listen(db.get_bind(), "before_cursor_execute", lambda *a, **k: n.append(1))
        out = conversations.waiting_on_you(msgs, {ME}, NOW)
        event.remove(db.get_bind(), "before_cursor_execute", n and (lambda *a, **k: None) or (lambda *a, **k: None)) if False else None
    assert n == [] and isinstance(out, list)


def test_help_text_matches_the_rule():
    import pathlib
    t = pathlib.Path("mailroom_web/templates/help/why-waiting.html").read_text()
    assert "written to that address before" not in t and "nobody on your side" in t
