import json
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import classify, today
from mailroom_web.models import Message, PileRule, Reminder, User, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox

_n = [0]


_known = set()


def add(site, u, mb, addr, days, subject="s", bulk=False, to="me@example.com", known=True):
    # Needs you is the Mac's: mail from an address you have written to before. Each sender gets one older mail of yours.
    if known and not bulk and (id(site), addr) not in _known:
        _known.add((id(site), addr))
        _n[0] += 1
        with site.factory() as db:
            db.add(Message(user_id=u, mailbox_id=mb, direction="sent", uid=_n[0], thread_id=f"t{_n[0]}",
                           from_addr="me@example.com", from_name="", to_json=json.dumps([{"name": "", "email": addr}]),
                           subject="hello", date=utcnow() - timedelta(days=200)))
            db.commit()
    _n[0] += 1
    with site.factory() as db:
        m = Message(user_id=u, mailbox_id=mb, direction="inbox", uid=_n[0],
                    thread_id=f"t{_n[0]}", from_addr=addr, from_name="",
                    to_json=json.dumps([{"name": "", "email": to}]),
                    subject=subject, date=utcnow() - timedelta(days=days), bulk=bulk)
        db.add(m)
        db.commit()
        return m.id


def build(site, email="owner@example.com", now=None):
    with site.factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        return today.build_today(TenantScope(db, user, site.settings, site.box),
                                 now or utcnow())


def test_later_hides_then_back_today_at_old_wait_order(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    a = add(site, u, mb, "a@x.org", 5, "ALPHA")
    add(site, u, mb, "b@x.org", 2, "BRAVO")
    r = site.post(c, f"/messages/{a}/later", {"choice": "tomorrow"})
    assert r.status_code == 303 and r.headers["location"].startswith("/?later=")
    page = c.get(r.headers["location"]).text
    assert "ALPHA" not in page and "BRAVO" in page and "Undo" in page
    assert build(site)["later"] == 1
    # the day after tomorrow it is back, under Back today, still showing 5+ days
    t = build(site, now=utcnow() + timedelta(days=2))
    assert [x.subject for x in t["back"]] == ["ALPHA"]
    assert t["back"][0].days >= 5


def test_later_undo_and_new_message_brings_it_back(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    a = add(site, u, mb, "a@x.org", 5, "ALPHA")
    site.post(c, f"/messages/{a}/later", {"choice": "nextweek"})
    with site.factory() as db:
        rem = db.scalars(select(Reminder)).one()
        assert rem.remind_on.weekday() == 0 and rem.remind_on > utcnow()
        rid = rem.id
    # a newer message in the same conversation ends the postponement
    with site.factory() as db:
        old = db.get(Message, a)
        db.add(Message(user_id=u, mailbox_id=mb, direction="inbox", uid=999,
                       thread_id=old.thread_id, from_addr="a@x.org",
                       to_json=old.to_json, subject="ALPHA again", date=utcnow()))
        db.commit()
    assert [x.subject for x in build(site)["waiting"]] == ["ALPHA again"]
    assert site.post(c, f"/reminders/{rid}/undo").status_code == 303
    with site.factory() as db:
        assert db.scalars(select(Reminder)).all() == []


def test_later_rejects_bad_dates(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    a = add(site, u, mb, "a@x.org", 1)
    for bad in ("2001-01-01", "nope", ""):
        assert site.post(c, f"/messages/{a}/later", {"choice": "date", "date": bad}).status_code == 400
    ok = (utcnow() + timedelta(days=10)).strftime("%Y-%m-%d")
    assert site.post(c, f"/messages/{a}/later", {"choice": "date", "date": ok}).status_code == 303


def test_empty_today_says_done(site):
    c = site.login("owner@example.com")
    site.add_mailbox(c)
    from sqlalchemy import update
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        db.execute(update(Mailbox).values(months_read=12))
        db.commit()
    page = c.get("/").text
    assert "You are done" in page and "Digest" in page


def test_summary_line_and_piles(site):
    u, mb = make_mailbox(site)
    for i in range(3):
        add(site, u, mb, f"n{i}@list.org", 1, "News", bulk=True)
    add(site, u, mb, "bank@x.org", 1, "Your invoice", to="other@example.com", known=False, bulk=True)
    t = build(site)
    assert t["summary"] == "3 newsletters, 1 about money"
    assert set(classify.PILES) == {"people", "money", "security", "events", "newsletters", "other"}


def test_pile_correction_and_undo(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    m = add(site, u, mb, "shop@x.org", 1, "Hello there", bulk=True)
    assert build(site)["counts"] == {"newsletters": 1}
    r = site.post(c, f"/messages/{m}/pile", {"pile": "money"})
    assert r.status_code == 303 and r.headers["location"].startswith("/piles/money?pile=")
    assert "now goes in Money" in c.get(r.headers["location"]).text
    assert build(site)["counts"] == {"money": 1}
    with site.factory() as db:
        rid = db.scalars(select(PileRule)).one().id
    site.post(c, f"/pile-rules/{rid}/undo")
    assert build(site)["counts"] == {"newsletters": 1}
    assert site.post(c, f"/messages/{m}/pile", {"pile": "bogus"}).status_code == 404


def test_other_users_things_are_404(site):
    ca = site.login("a@example.com")
    ua, mba = make_mailbox(site, "a@example.com", "a@a.org")
    cb = site.login("b@example.com")
    make_mailbox(site, "b@example.com", "b@b.org")
    m = add(site, ua, mba, "x@x.org", 1, "A-ONLY")
    assert site.post(cb, f"/messages/{m}/later", {"choice": "tomorrow"}).status_code == 404
    assert site.post(cb, f"/messages/{m}/pile", {"pile": "money"}).status_code == 404
    site.post(ca, f"/messages/{m}/later", {"choice": "tomorrow"})
    with site.factory() as db:
        rid = db.scalars(select(Reminder)).one().id
    assert site.post(cb, f"/reminders/{rid}/undo").status_code == 404
    assert cb.get(f"/?later={rid}").text.count("comes back on") == 0
    assert cb.get("/piles/nonsense").status_code == 404
    assert "A-ONLY" not in cb.get("/piles/people").text


def test_today_page_has_row_actions_and_key_help(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    page = c.get("/").text
    assert "Reply" in page and "Done" in page and "Later" in page
    assert "Tomorrow" in page and "Next week" in page  and 'id="help"' not in page
    assert "<script>" not in page          # no inline scripts (CSP)


def test_rendered_forms_carry_a_csrf_token(site):
    import re
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    m = add(site, u, mb, "a@x.org", 3, "ALPHA")
    add(site, u, mb, "n@l.org", 1, "News", bulk=True)
    for url in ("/", "/piles/newsletters"):
        page = c.get(url).text
        tokens = re.findall(r'name="csrf_token" value="([^"]*)"', page)
        assert len(tokens) >= 1 and all(tokens), url
    site.post(c, f"/messages/{m}/later", {"choice": "tomorrow"})
    page = c.get(f"/?later=1").text
    assert all(re.findall(r'name="csrf_token" value="([^"]*)"', page))


def test_postponed_conversation_does_not_age_out(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    a = add(site, u, mb, "a@x.org", 26, "OLDIE")
    site.post(c, f"/messages/{a}/later", {"choice": "nextweek"})
    assert build(site)["later"] == 1
    t = build(site, now=utcnow() + timedelta(days=9))
    assert [x.subject for x in t["back"]] == ["OLDIE"]
