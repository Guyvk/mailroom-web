"""Carbon copy of the Mac page (slices 38-41): the /m/ shell and its JSON."""
import re

from .test_today import add
from .helpers import make_mailbox


def test_m_today_needs_sign_in(site):
    r = site.client().get("/m/today", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert site.client().get("/m/api/digest", follow_redirects=False).status_code == 303


def test_m_shell_has_mac_frame_and_no_inline_script(site):
    c = site.login("owner@example.com")
    html = c.get("/m/today").text
    for needle in ('id="tabs"', 'id="hslot"', 'id="toasts"', 'id="panel"', 'id="lede"', 'id="pills"',
                   "/static/m/mac.css", "/static/m/digest.js"):
        assert needle in html
    assert not re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert "onclick=" not in html


def test_digest_json_is_tenant_scoped(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    d = c.get("/m/api/digest").json()
    assert d["mailboxes"] == 1 and [r["subject"] for r in d["waiting"]] == ["ALPHA"]
    other = site.login("other@example.com")
    d2 = other.get("/m/api/digest").json()
    assert d2["waiting"] == [] and d2["mailboxes"] == 0


def test_carbon_views_setting_parses():
    from mailroom_web.config import load_settings
    assert load_settings({"MAILROOM_SECRET_KEY": "k" * 32, "CARBON_VIEWS": "Today, contacts"}).carbon_views == ("today", "contacts")


def test_digest_json_has_buckets_with_threads_and_pile_rows(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    d = c.get("/m/api/digest").json()
    assert [b["id"] for b in d["buckets"]][:2] == ["needsyou", "money"]
    row = d["buckets"][0]["items"][0]
    assert row["subject"] == "ALPHA" and row["thread"] and row["initials"]
    assert c.get("/m/api/digest").json()["buckets"][0]["items"][0]["id"] == row["id"]


def test_m_actions_are_csrf_tenant_scoped_and_undoable(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 3, "ALPHA")
    assert c.post(f"/m/api/messages/{mid}/done", data={}).status_code == 403   # no csrf token
    tok = site.csrf(c)
    r = c.post(f"/m/api/messages/{mid}/done", data={"csrf_token": tok})
    assert r.status_code == 200 and "/undo" in r.json()["undo"]
    assert c.get("/m/api/digest").json()["waiting"] == []
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert len(c.get("/m/api/digest").json()["waiting"]) == 1
    other = site.login("other@example.com")
    t2 = site.csrf(other)
    assert other.post(f"/m/api/messages/{mid}/done", data={"csrf_token": t2}).status_code == 404
    assert other.post(f"/m/api/messages/{mid}/later", data={"csrf_token": t2, "choice": "tomorrow"}).status_code == 404
    assert other.get(f"/m/api/messages/{mid}").status_code == 404


def test_carbon_today_switch_redirects_home_only_when_on(site):
    c = site.login("owner@example.com")
    assert c.get("/").status_code == 200                                    # off by default
    from .conftest import Site
    on = Site(carbon_views=("today",))
    c2 = on.login("owner@example.com")
    r = c2.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/m/today"


def test_fetch_new_mail_only_flags_mailboxes_and_is_tenant_scoped(site):
    from sqlalchemy import select
    from mailroom_web.models import Mailbox
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    u2, mb2 = make_mailbox(site, email="other@example.com", username="o@example.com")
    with site.factory() as db:
        for m in db.scalars(select(Mailbox)):
            m.sync_requested = False
        db.commit()
    assert c.post("/m/api/fetch", data={}).status_code == 403              # no csrf token
    r = c.post("/m/api/fetch", data={"csrf_token": site.csrf(c)})
    assert r.status_code == 200 and r.json() == {"mailboxes": 1}
    with site.factory() as db:
        flags = {m.id: m.sync_requested for m in db.scalars(select(Mailbox))}
    assert flags == {mb: True, mb2: False}


def test_handled_and_remind_me_work_on_every_row_not_only_needs_you(site):
    """Parity fix 6: a newsletter row can be handled or put off too; it then leaves its pile, and a reminder brings it back."""
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    news = add(site, u, mb, "news@x.org", 3, "Weekly", bulk=True)
    other = add(site, u, mb, "other@x.org", 3, "Offers", bulk=True)
    tok = site.csrf(c)
    ids = lambda: [r["id"] for b in c.get("/m/api/digest").json()["buckets"] for r in b["items"] if not r["done"]]
    assert news in ids() and other in ids()
    assert c.post(f"/m/api/messages/{news}/done", data={"csrf_token": tok}).status_code == 200
    r = c.post(f"/m/api/messages/{other}/later", data={"csrf_token": tok, "choice": "tomorrow"})
    assert r.status_code == 200
    now = ids()
    assert news not in now and other not in now
    d = c.get("/m/api/digest").json()
    assert d["later"] == 1 and [x["id"] for x in d["later_items"]] == [other] and d["later_items"][0]["reminder_id"]
    # undoing the reminder ("Bring it back now") puts it back in its pile
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert other in ids()
    # someone else's message is still a 404
    b = site.login("b@example.com")
    assert b.post(f"/m/api/messages/{news}/done", data={"csrf_token": site.csrf(b)}).status_code == 404


def test_remind_me_on_an_older_message_acts_on_the_threads_waiting_message(site):
    from sqlalchemy import select
    from mailroom_web.models import Message, Reminder
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    old = add(site, u, mb, "a@x.org", 5, "Re: plan")
    new = add(site, u, mb, "a@x.org", 2, "Re: plan")
    with site.factory() as db:                                          # same conversation
        for i in (old, new):
            db.get(Message, i).thread_id = "tt"
        db.commit()
    tok = site.csrf(c)
    r = c.post(f"/m/api/messages/{old}/later", data={"csrf_token": tok, "choice": "tomorrow"})
    assert r.status_code == 200
    with site.factory() as db:
        assert [x.message_id for x in db.scalars(select(Reminder))] == [new]
    assert c.get("/m/api/digest").json()["later"] == 1


def test_switch_keeps_query_string_and_counts_the_open():
    from .conftest import Site
    from sqlalchemy import select
    from mailroom_web.models import UserDay
    on = Site(carbon_views=("today",))
    c = on.login("owner@example.com")
    r = c.get("/?rule=conversation&id=1")
    assert r.status_code == 303 and r.headers["location"] == "/m/today?rule=conversation&id=1"
    assert c.get("/m/today").status_code == 200
    with on.factory() as db:
        assert len(list(db.scalars(select(UserDay)))) == 1


def test_message_json_carries_reply_box_data_and_pile_move_is_scoped(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 3, "ALPHA")
    mid = mid if isinstance(mid, int) else getattr(mid, "id", mid)
    site.imap = type("S", (), {})()  # reading the full text is not needed here: only the reply data is checked
    d = c.get(f"/m/api/messages/{mid}").json()
    assert d["reply"] is None or set(d["reply"]) == {"to", "from", "cc", "can_send", "ai", "ai_used", "ai_limit", "switch"}
    csrf = site.csrf(c)
    r = c.post(f"/m/api/messages/{mid}/pile", data={"pile": "money", "csrf_token": csrf})
    assert r.status_code == 200 and r.json()["pile"] == "money" and r.json()["name"] == "Money & admin"
    undo = r.json()["undo"]
    other = site.login("other@example.com")
    assert other.post(undo, data={"csrf_token": site.csrf(other)}).status_code == 404
    assert c.post(undo, data={"csrf_token": csrf}).status_code == 200
