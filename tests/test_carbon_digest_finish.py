"""Slice 38e: Digest finished (reply box extras, reminder toasts, old undo bars, Today switched on)."""
import pathlib
import re

from sqlalchemy import select

from mailroom_web import providers
from mailroom_web.models import Outbox, User

from .conftest import Site
from .test_ai import FakeAi, draft, setup, user_row
from .test_carbon import make_mailbox
from .test_today import add

JS = (pathlib.Path(__file__).resolve().parents[1] / "mailroom_web/static/m/digest.js").read_text()


def mdraft(site, c, mid):
    return site.post(c, f"/m/api/messages/{mid}/ai-draft")


def test_today_is_on_by_default_and_can_be_switched_off():
    from mailroom_web.config import load_settings
    base = {"MAILROOM_SECRET_KEY": "k" * 32}
    assert load_settings(base).carbon_views == ("today", "crm", "pipeline")
    assert load_settings({**base, "CARBON_VIEWS": ""}).carbon_views == ()


def test_message_json_tells_the_reply_box_whether_ai_is_on():
    site, c, mid, ai = setup(turn_on=False)
    assert c.get(f"/m/api/messages/{mid}").json()["reply"]["ai"] is False
    site.post(c, "/settings/ai", {"ai_enabled": "yes"})
    r = c.get(f"/m/api/messages/{mid}").json()["reply"]
    assert r["ai"] is True and r["ai_limit"] == 100 and r["ai_used"] == 0


def test_m_ai_draft_is_off_until_switched_on_and_counts_nothing_then():
    site, c, mid, ai = setup(turn_on=False)
    r = mdraft(site, c, mid)
    assert r.status_code == 200 and "switched off" in r.json()["error"]
    assert ai.calls == [] and user_row(site).ai_count == 0


def test_m_ai_draft_returns_redacted_text_only_and_sends_nothing():
    site, c, mid, ai = setup()
    r = mdraft(site, c, mid).json()
    assert r["body"] == "Thanks, I will send it Friday." and r["used"] == 1 and r["limit"] == 100
    assert "written by an AI" in r["note"]
    (subject, text), = ai.calls
    for secret in ("12345678", "ABNA 0417", "abc123xyz"):
        assert secret not in subject + text
    with site.factory() as db:
        assert db.scalars(select(Outbox)).all() == []


def test_m_ai_draft_needs_csrf_is_tenant_scoped_and_refunds_failures():
    site, c, mid, ai = setup()
    assert c.post(f"/m/api/messages/{mid}/ai-draft").status_code == 403
    b = site.login("b@example.com")
    site.post(b, "/settings/ai", {"ai_enabled": "yes"})
    assert mdraft(site, b, mid).status_code == 404
    assert ai.calls == [] and user_row(site).ai_count == 0
    ai.error = RuntimeError("boom secret-detail")
    r = mdraft(site, c, mid)
    assert "secret-detail" not in r.text and "error" in r.json() and user_row(site).ai_count == 0


def test_m_ai_draft_is_refused_for_the_demo():
    from .test_demo import start_demo
    site = Site(ai=FakeAi())
    c = start_demo(site)
    mid = next(m["id"] for b in c.get("/m/api/digest").json()["buckets"] for m in b["items"])
    assert site.post(c, f"/m/api/messages/{mid}/ai-draft").status_code == 403


def test_a_new_account_gets_the_macs_product_pile_and_not_classified_stays(site):
    # Simple start a15: Music industry no longer comes with a NEW account's plain set; it comes with the Music & creative
    # starter set (an older account keeps it: tests/test_simple_start.py).
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    ids = [b["id"] for b in c.get("/m/api/digest").json()["buckets"]]
    assert ids == ["needsyou", "money", "security", "events", "product", "people", "newsletters", "other"]
    names = {b["id"]: b["name"] for b in c.get("/m/api/digest").json()["buckets"]}
    assert names["other"] == "Not classified"


def test_an_account_made_before_simple_start_keeps_the_macs_music_and_product_piles(site):
    from datetime import timedelta
    from mailroom_web.models import User, utcnow
    with site.factory() as db:
        db.add(User(email="owner@example.com", created_at=utcnow() - timedelta(days=40)))
        db.commit()
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    ids = [b["id"] for b in c.get("/m/api/digest").json()["buckets"]]
    assert ids == ["needsyou", "money", "security", "events", "music", "product", "people", "newsletters", "other"]


def test_digest_json_carries_next_steps_due_and_mailbox_problems(site):
    from mailroom_web.models import Mailbox
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    with site.factory() as db:
        db.get(Mailbox, mb).last_error = "The server refused the login."
        db.commit()
    pid = int(site.post(c, "/projects", {"title": "Offer"}).headers["location"].rsplit("/", 1)[1])
    site.post(c, f"/projects/{pid}/edit", {"title": "Offer", "next_step": "Call back", "due": "2020-01-01"})
    d = c.get("/m/api/digest").json()
    assert d["problems"] == [{"id": mb, "label": d["problems"][0]["label"], "error": providers.plain_sync_error("The server refused the login.", "imap.example.com")}]
    assert d["problems"][0]["error"].endswith("enter the password again.") and "refused the login" not in d["problems"][0]["error"]
    assert [(p["title"], p["next_step"], p["due"]) for p in d["next_due"]] == [("Offer", "Call back", "2020-01-01")]
    other = site.login("other@example.com")
    o = other.get("/m/api/digest").json()
    assert o["problems"] == [] and o["next_due"] == []


def test_old_pages_undo_bar_comes_back_on_the_digest_and_undoes(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 3, "ALPHA")
    r = site.post(c, f"/messages/{mid}/no-reply")
    loc = r.headers["location"]
    assert loc.startswith("/?rule=conversation&id=")
    d = c.get("/m/api/digest?" + loc.split("?", 1)[1]).json()
    assert d["note"]["action"].startswith("/m/api/rules/conversation/") and d["note"]["text"]
    assert d["waiting"] == []
    assert site.post(c, d["note"]["action"]).status_code == 200
    assert len(c.get("/m/api/digest").json()["waiting"]) == 1
    assert c.get("/m/api/digest").json()["note"] is None
    other = site.login("other@example.com")                       # someone else's rule id: no bar
    assert other.get("/m/api/digest?" + loc.split("?", 1)[1]).json()["note"] is None


def test_later_and_pile_bars_use_m_api_undo_routes(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 3, "ALPHA")
    r = site.post(c, f"/messages/{mid}/later", {"choice": "tomorrow"})
    note = c.get("/m/api/digest?" + r.headers["location"].split("?", 1)[1]).json()["note"]
    assert note["action"].startswith("/m/api/reminders/")
    assert site.post(c, note["action"]).status_code == 200


def test_digest_js_has_the_mac_reply_controls_and_stays_safe():
    for needle in ("Draft a reply", "Copy text", "rlang", "Dutch", "English", "Connected",
                   "/ai-draft", "/m/api/digest"):
        assert needle in JS
    assert not re.search(r"\.innerHTML|insertAdjacentHTML", JS) and "eval(" not in JS and "document.write" not in JS
    # a draft only fills the box: nothing in the script submits the reply form by itself
    assert not re.search(r"\.submit\(\)|requestSubmit", JS)


def test_phone_css_has_no_sideways_scroll_rules_missing():
    css = (pathlib.Path(__file__).resolve().parents[1] / "mailroom_web/static/m/web.css").read_text()
    assert "@media (max-width:899px)" in css and ".pill{flex:none}" in css and "flex-wrap:wrap" in css


def test_digest_json_says_replies_are_off_and_stays_content_free(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    assert c.get("/m/api/digest").json()["replies_off"] is False
    assert c.get("/m/api/digest?connected=1&replies=off").json()["replies_off"] is True
    assert "Replies are off for now" in JS and "d.replies_off" in JS


def test_first_sync_is_reported_until_the_mailbox_has_synced(site):
    from sqlalchemy import update
    from mailroom_web.models import Mailbox
    from mailroom_web.models import utcnow
    c = site.login("owner@example.com")
    make_mailbox(site)
    d = c.get("/m/api/digest").json()
    assert [b["label"] for b in d["first_sync"]] == ["Main"] and d["months_target"] == 12
    with site.factory() as db:
        db.execute(update(Mailbox).values(last_sync_at=utcnow()))
        db.commit()
    assert c.get("/m/api/digest").json()["first_sync"] == []


def test_digest_js_reads_first_sync_polls_every_5s_and_gates_the_drafter_on_reply_ai():
    assert "Reading your mail" in JS and "d.first_sync" in JS and "}, 5000)" in JS
    assert "info && info.ai" in JS and "if (drafter) sc.appendChild(drafter)" in JS
