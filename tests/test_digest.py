import json
from datetime import timedelta

from mailroom_web import digest
from mailroom_web.models import Message, User
from mailroom_web.tenant import TenantScope
from sqlalchemy import select

from .conftest import NOW, d
from .helpers import make_mailbox

ME = "me@example.com"
_uid = [0]


def add(site, uid_user, mb, direction, addr, when, subject="s", thread=None, bulk=False,
        to=None, unread=False):
    _uid[0] += 1
    with site.factory() as db:
        db.add(Message(
            user_id=uid_user, mailbox_id=mb, direction=direction, uid=_uid[0],
            thread_id=thread or f"t{_uid[0]}",
            from_addr=(addr if direction == "inbox" else ME),
            to_json=json.dumps([{"name": "", "email": addr}] if direction == "sent" else []),
            subject=subject, date=when, bulk=bulk, unread=unread, body_text=""))
        db.commit()


def run(site, email="owner@example.com"):
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        scope = TenantScope(db, user, site.settings, site.box)
        return digest.build_digest(scope, NOW)


def waiting_addrs(r):
    return [x.from_addr for x in r["waiting"]]


def test_waiting_when_you_wrote_before_and_never_replied(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(10))
    add(site, u, mb, "inbox", "pat@x.org", d(2), subject="Any news?")
    add(site, u, mb, "inbox", "stranger@z.org", d(1))            # never written to
    r = run(site)
    assert waiting_addrs(r) == ["pat@x.org"]
    assert [x.from_addr for x in r["recent"]] == ["stranger@z.org"]   # not duplicated


def test_not_waiting_after_you_replied_to_that_address(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(10))
    add(site, u, mb, "inbox", "pat@x.org", d(3))
    add(site, u, mb, "sent", "pat@x.org", d(2))                  # a later mail to them
    r = run(site)
    assert r["waiting"] == []
    assert len(r["recent"]) == 1


def test_not_waiting_after_you_replied_in_the_thread_to_someone_else(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(10))
    add(site, u, mb, "inbox", "pat@x.org", d(3), thread="thr")
    add(site, u, mb, "sent", "colleague@x.org", d(2), thread="thr")
    assert run(site)["waiting"] == []


def test_a_reply_before_the_message_does_not_clear_it(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(5))
    add(site, u, mb, "inbox", "pat@x.org", d(2))
    assert waiting_addrs(run(site)) == ["pat@x.org"]


def test_reply_from_another_mailbox_counts(site):
    u, mb1 = make_mailbox(site, username="one@example.com", label="One")
    _, mb2 = make_mailbox(site, username="two@example.com", label="Two")
    add(site, u, mb1, "sent", "pat@x.org", d(10))
    add(site, u, mb1, "inbox", "pat@x.org", d(3))
    assert waiting_addrs(run(site)) == ["pat@x.org"]
    add(site, u, mb2, "sent", "pat@x.org", d(1))                # answered from the other mailbox
    assert run(site)["waiting"] == []


def test_waiting_spans_mailboxes_and_shows_which(site):
    u, mb1 = make_mailbox(site, username="one@example.com", label="One")
    _, mb2 = make_mailbox(site, username="two@example.com", label="Two")
    add(site, u, mb1, "sent", "pat@x.org", d(10))
    add(site, u, mb2, "inbox", "pat@x.org", d(1))
    r = run(site)
    assert [(x.from_addr, x.mailbox_label) for x in r["waiting"]] == [("pat@x.org", "Two")]


def test_list_mail_noreply_and_your_own_addresses_never_wait(site):
    u, mb = make_mailbox(site)
    for addr in ["news@shop.com", "noreply@shop.com", "other-me@example.com"]:
        add(site, u, mb, "sent", addr, d(10))
    add(site, u, mb, "inbox", "news@shop.com", d(2), bulk=True)
    add(site, u, mb, "inbox", "noreply@shop.com", d(2))
    add(site, u, mb, "inbox", ME, d(2))                          # you, from your own mailbox
    r = run(site)
    assert r["waiting"] == []
    assert {x.bucket for x in r["recent"]} >= {"newsletters", "automated"}


def test_role_address_needs_two_sends(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "support@shop.com", d(10))
    add(site, u, mb, "inbox", "support@shop.com", d(3))
    assert run(site)["waiting"] == []
    add(site, u, mb, "sent", "support@shop.com", d(9))
    assert waiting_addrs(run(site)) == ["support@shop.com"]


def test_collapses_to_newest_per_thread_and_orders_newest_first(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(20))
    add(site, u, mb, "sent", "lee@y.org", d(20))
    add(site, u, mb, "inbox", "pat@x.org", d(5), subject="first", thread="a")
    add(site, u, mb, "inbox", "pat@x.org", d(3), subject="second", thread="a")
    add(site, u, mb, "inbox", "lee@y.org", d(1), subject="lee", thread="b")
    r = run(site)
    assert [x.subject for x in r["waiting"]] == ["lee", "second"]
    assert [x.subject for x in r["recent"]] == ["first"]


def test_waiting_window_and_recent_window(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "sent", "pat@x.org", d(80))
    add(site, u, mb, "inbox", "pat@x.org", d(40), subject="too old to chase")
    add(site, u, mb, "inbox", "x@y.org", d(15), subject="past 14 days")
    add(site, u, mb, "inbox", "x@y.org", d(13), subject="inside 14 days")
    r = run(site)
    assert r["waiting"] == []
    assert [x.subject for x in r["recent"]] == ["inside 14 days"]


def test_recent_is_newest_first_and_buckets_by_rules(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "inbox", "billing@shop.com", d(3), subject="Your invoice is ready")
    add(site, u, mb, "inbox", "a@b.org", d(1), subject="Lunch?")
    add(site, u, mb, "inbox", "id@b.org", d(2), subject="New login attempt on your account")
    r = run(site)
    assert [x.bucket for x in r["recent"]] == ["people", "security", "money"]


def test_digest_page_empty_states(site):
    c = site.login("new@example.com")
    page = c.get("/").text
    assert "Add your first mailbox" in page and "/mailboxes/new" in page
    site.add_mailbox(c)
    page = c.get("/").text
    assert "Waiting on you" in page and "Nobody you have written to is waiting" in page
    assert "first sync is waiting" in page


def test_digest_page_shows_waiting_first(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    from mailroom_web.models import utcnow
    add(site, u, mb, "sent", "pat@x.org", utcnow() - timedelta(days=9))
    add(site, u, mb, "inbox", "pat@x.org", utcnow() - timedelta(days=2), subject="WAITING-ONE")
    add(site, u, mb, "inbox", "zed@z.org", utcnow() - timedelta(days=1), subject="OTHER-ONE")
    page = c.get("/").text
    assert page.index("WAITING-ONE") < page.index("OTHER-ONE")
    assert page.index("Waiting on you") < page.index("WAITING-ONE") < page.index("Everything else")
