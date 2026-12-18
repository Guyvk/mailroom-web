"""Digest parity fixes of 13 Dec (Mac behaviour copied): Handled per message, handled-on-send stored, classifier order,
Needs you = people you wrote to, handled mail findable, reminders at 07:00, starter piles only for new accounts,
cache-busting links, calendar, + Opp on the message page."""
import json
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from mailroom_web import classify, conversations, today
from mailroom_web.models import Category, Message, Outbox, User, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox
from .test_replies import seed, send
from .test_today import add, build


def _scope(site, db, email="owner@example.com"):
    user = db.scalar(select(User).where(User.email == email))
    return TenantScope(db, user, site.settings, site.box)


def _items(c):
    return [r for b in c.get("/m/api/digest").json()["buckets"] for r in b["items"]]


# 1. Handled covers what was there; a later reply in the thread is new (Mac HANDLED per message)
def test_handled_hides_only_what_was_there_a_later_reply_shows_as_new(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    first = add(site, u, mb, "pat@x.org", 3, "Plan")
    with site.factory() as db:
        db.get(Message, first).thread_id = "tt"
        db.commit()
    tok = site.csrf(c)
    assert c.post(f"/m/api/messages/{first}/done", data={"csrf_token": tok}).status_code == 200
    assert [r["id"] for r in _items(c) if not r["done"]] == []
    reply = add(site, u, mb, "pat@x.org", 0, "Re: Plan")
    with site.factory() as db:
        db.get(Message, reply).thread_id = "tt"
        db.commit()
    live = [r["id"] for r in _items(c) if not r["done"]]
    assert live == [reply]
    assert [r["id"] for r in _items(c) if r["done"]] == [first]


# 2. Handled on send is stored server-side and Undo send brings it back
def test_a_sent_reply_stays_handled_after_reload_and_undo_send_brings_it_back(site):
    with_smtp = None
    c, mbid, mid = seed(site)
    with site.factory() as db:
        mb = db.get(__import__("mailroom_web.models", fromlist=["Mailbox"]).Mailbox, mbid)
        mb.smtp_host, mb.smtp_port = "smtp.example.com", 587
        db.commit()
        u = mb.user_id
        db.add(Message(user_id=u, mailbox_id=mbid, direction="sent", uid=99, thread_id="old", from_addr="me@example.com",
                       to_json=json.dumps([{"name": "", "email": "friend@x.org"}]), subject="hi",
                       date=utcnow() - timedelta(days=100)))
        db.commit()
    assert any(r["id"] == mid and not r["done"] for r in _items(c))
    r = c.post("/m/api/messages/%d/reply/send" % mid, data={"csrf_token": site.csrf(c), "body": "ok", "confirm": "yes", "cc": []})
    j = r.json()
    assert j["ok"], j
    assert not any(r["id"] == mid and not r["done"] for r in _items(c))            # a fresh load: still handled
    assert c.post(j["undo"], data={"csrf_token": site.csrf(c)}).json()["ok"]
    assert any(r["id"] == mid and not r["done"] for r in _items(c))                # Undo send: back


# 3. classifier order and lists
def test_security_money_events_come_before_list_mail_and_noreply():
    assert classify.classify("no-reply@accounts.google.com", "Security alert", "", False)[0] == "security"
    assert classify.classify("noreply@paypal.com", "Your receipt", "", False)[0] == "money"
    assert classify.classify("billing@stripe.com", "Payment failed", "", True)[0] == "money"
    assert classify.classify("x@y.com", "Uitnodiging festival weekend", "", False)[0] == "events"
    assert classify.classify("x@y.com", "Aangifte belasting", "", False)[0] == "money"
    assert classify.classify("news@y.com", "Hello", "", True)[0] == "newsletters"
    assert classify.classify("noreply@y.com", "Hello", "", False)[0] == "automated"
    assert classify.classify("a@y.com", "Hello", "", False)[0] == "people"


# 6. Needs you = people you have written to
def test_needs_you_is_people_you_have_written_to(site):
    u, mb = make_mailbox(site)
    add(site, u, mb, "friend@x.org", 1)                        # known (an older mail of yours is seeded)
    add(site, u, mb, "cold@pitch.org", 1, known=False)
    t = build(site)
    assert [r.from_addr for r in t["waiting"]] == ["friend@x.org"]
    assert "cold@pitch.org" in [r.from_addr for rows in t["pile_rows"].values() for r in rows]
    assert classify.is_correspondent("info@shop.org", 1) is False and classify.is_correspondent("info@shop.org", 2)


# 5. handled mail is found by search: it is sent flagged, and counted
def test_handled_rows_are_sent_flagged_and_counted_after_reload(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    news = add(site, u, mb, "news@x.org", 3, "Weekly", bulk=True)
    c.post(f"/m/api/messages/{news}/done", data={"csrf_token": site.csrf(c)})
    d = c.get("/m/api/digest").json()
    assert d["total"] == 1                                       # "All 1 messages are handled", not 0
    assert [r["done"] for b in d["buckets"] for r in b["items"]] == [True]
    js = open("mailroom_web/static/m/digest.js").read()
    assert "isDone" in js and "mr-show-handled" in js


# 9. reminders return at 07:00 in the user's zone; today is pickable before that
def test_reminders_come_back_at_seven_local():
    zone = "Europe/Lisbon"
    day = datetime(2026, 12, 14, tzinfo=timezone.utc)
    assert not today.is_back(day, datetime(2026, 12, 14, 6, 59, tzinfo=timezone.utc), zone)
    assert today.is_back(day, datetime(2026, 12, 14, 7, 0, tzinfo=timezone.utc), zone)
    assert not today.is_back(day, datetime(2026, 12, 14, 0, 30, tzinfo=timezone.utc), zone)
    now = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)
    assert today.parse_later("date", "2026-12-14", now, zone) is not None              # still before 07:00: today is fine
    assert today.parse_later("date", "2026-12-14", datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc), zone) is None


def test_reminder_cards_are_not_capped_at_ten(site):
    assert "[:10]" not in open("mailroom_web/app.py").read().split("def m_api_due")[1].split("def _opened_extras")[0]


# 9. Product only for NEW accounts; Music industry comes with the Music & creative set (simple start a15)
def test_music_and_product_piles_only_for_new_accounts(site):
    c = site.login("new@example.com")
    site.add_mailbox(c)
    names = [b["name"] for b in c.get("/m/api/digest").json()["buckets"]]
    assert "Music industry" not in names and "Product & service mail" in names
    # an account that already has its categories is never given them
    with site.factory() as db:
        scope = _scope(site, db, "new@example.com")
        for cat in scope.categories():
            if cat.key in ("music", "product"):
                db.delete(cat)
        db.commit()
    names = [b["name"] for b in c.get("/m/api/digest").json()["buckets"]]
    assert "Music industry" not in names and "Product & service mail" not in names


def test_an_older_account_keeps_music_and_product(site):
    from .helpers import old_account
    c = old_account(site, "older@example.com")
    site.add_mailbox(c)
    names = [b["name"] for b in c.get("/m/api/digest").json()["buckets"]]
    assert "Music industry" in names and "Product & service mail" in names


# 10. cache busting
def test_static_links_carry_the_release(site):
    c = site.login("owner@example.com")
    site.add_mailbox(c)
    page = c.get("/m/today").text
    links = re.findall(r'(?:href|src)="(/static/[^"]+\.(?:css|js)[^"]*)"', page)
    assert links and all(re.search(r"\?v=[A-Za-z0-9._-]+$", x) for x in links)


# 4. + Opp on the opened-mail page runs the Digest's steps
def test_message_page_opp_button_uses_the_same_seed_check(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "pat@x.org", 1, "Plan")
    page = c.get(f"/messages/{mid}").text
    assert 'id="oppBtn"' in page and "messageopp.js" in page and f"/messages/{mid}/track" not in page
    seed_ = c.get(f"/m/api/messages/{mid}/opp-seed").json()
    assert seed_["opp_id"] == 0 and "contact_id" in seed_


# 7. Calendar: rules fill the dialog, the answer is a .ics, and "not an invitation" is stored
def test_calendar_dialog_ics_and_not_an_invitation(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "ev@x.org", 1, "Invitation: launch 12 September 20:00-23:30")
    tok = site.csrf(c)
    j = c.post(f"/m/api/messages/{mid}/calendar", data={"csrf_token": tok}).json()
    assert j["ok"] and j["fields"]["date"].endswith("-09-12") and j["fields"]["start"] == "20:00"
    j = c.post(f"/m/api/messages/{mid}/calendar", data={"csrf_token": tok, "title": "Launch", "date": "2026-09-12",
                                                        "start": "20:00", "end": "23:30"}).json()
    assert "BEGIN:VEVENT" in j["ics"] and "SUMMARY:Launch" in j["ics"]
    assert c.post(f"/m/api/messages/{mid}/calendar", data={"csrf_token": tok, "date": "nope"}).status_code == 400
    c.post("/m/api/calendar/skip", data={"csrf_token": tok, "kind": "sender", "match": "ev@x.org"})
    assert "from:ev@x.org" in c.get("/m/api/digest").json()["calendar_skips"]
    c.post("/m/api/calendar/skip", data={"csrf_token": tok, "kind": "sender", "match": "ev@x.org", "clear": "yes"})
    assert c.get("/m/api/digest").json()["calendar_skips"] == []
    other = site.login("b@example.com")
    assert other.post(f"/m/api/messages/{mid}/calendar", data={"csrf_token": site.csrf(other)}).status_code == 404
