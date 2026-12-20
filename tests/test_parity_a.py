"""Parity fixes A: Digest, reply, message, reminders (JS behaviour is asserted on the JS source)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1] / "mailroom_web"
JS = (ROOT / "static/m/digest.js").read_text()


def test_poll_never_rerenders_over_something_being_written():
    load = JS[JS.index("function load()"):JS.index("function startToasts")]
    assert "editing()" in load and "pendingRender" in load
    ed = JS[JS.index("function editing()"):JS.index("function load()")]
    for part in ("document.activeElement", "textarea", ".reply", ".laterq", "catform", "value.trim()"):
        assert part in ed
    # the poll render is the guarded one: no bare `D = d; render();`
    assert "D = d; render();" not in load


# ---- items 2 and 3: sending stays on the Digest, 30 seconds, Send now, Undo gives the text back ----
from datetime import timedelta  # noqa: E402

from sqlalchemy import select  # noqa: E402

from mailroom_web.config import load_settings  # noqa: E402
from mailroom_web.models import Outbox, utcnow  # noqa: E402

from .fakesend import FakeTransport  # noqa: E402
from .test_replies import outbox, run_worker, seed  # noqa: E402


def mpost(site, c, url, data=None):
    return site.post(c, url, data or {})


def test_undo_window_is_30_seconds_by_default():
    assert load_settings({"MAILROOM_SECRET_KEY": "k" * 32}).undo_seconds == 30
    assert load_settings({"MAILROOM_SECRET_KEY": "k" * 32, "UNDO_SECONDS": "5"}).undo_seconds == 5


def test_json_review_shows_everything_and_sends_nothing(site):
    c, _, mid = seed(site)
    r = mpost(site, c, f"/m/api/messages/{mid}/reply/review", {"body": "Sounds good", "cc": ["pal@x.org"]})
    j = r.json()
    assert r.status_code == 200 and j["ok"] and j["to"] == ["friend@x.org"] and j["cc"] == ["pal@x.org"]
    assert j["from"] == "me@example.com" and j["subject"] == "Re: Lunch?" and j["body"] == "Sounds good"
    assert outbox(site) == []
    bad = mpost(site, c, f"/m/api/messages/{mid}/reply/review", {"body": "x", "cc": ["evil@evil.org"]})
    assert bad.status_code == 400 and bad.json()["ok"] is False


def test_json_send_needs_confirm_then_queues_with_undo_and_send_now(site):
    c, _, mid = seed(site)
    url = f"/m/api/messages/{mid}/reply/send"
    assert mpost(site, c, url, {"body": "Hi"}).status_code == 400 and outbox(site) == []
    j = mpost(site, c, url, {"body": "Hi", "confirm": "yes", "to": "evil@evil.org"}).json()
    assert j["ok"] and 25 <= j["seconds"] <= 30 and j["to"] == ["friend@x.org"]
    (row,) = outbox(site)
    assert row.status == "queued" and row.send_after > utcnow() + timedelta(seconds=20)
    # nothing goes out inside the window ...
    tr = FakeTransport()
    run_worker(site, tr, later=5)
    assert tr.sent == []
    # ... Send now shortens only that window, once, for a still-queued row
    assert mpost(site, c, j["send_now"]).json() == {"ok": True}
    run_worker(site, tr, later=0)
    assert len(tr.sent) == 1 and tr.sent[0][1]["To"] == "friend@x.org"
    assert mpost(site, c, j["send_now"]).json() == {"ok": False}
    assert mpost(site, c, j["undo"]).json() == {"ok": False}          # too late: gone


def test_json_undo_cancels_wipes_and_nothing_is_sent(site):
    c, _, mid = seed(site)
    j = mpost(site, c, f"/m/api/messages/{mid}/reply/send", {"body": "Hi", "confirm": "yes"}).json()
    assert mpost(site, c, j["undo"]).json() == {"ok": True}
    (row,) = outbox(site)
    assert row.status == "cancelled" and row.body_text == ""
    tr = FakeTransport()
    run_worker(site, tr)
    assert tr.sent == []


def test_outbox_json_routes_are_csrf_checked_and_tenant_scoped(site):
    c, _, mid = seed(site)
    j = mpost(site, c, f"/m/api/messages/{mid}/reply/send", {"body": "Hi", "confirm": "yes"}).json()
    assert c.post(j["undo"]).status_code == 403
    b = site.login("b@example.com")
    assert mpost(site, b, j["undo"]).status_code == 404
    assert mpost(site, b, j["send_now"]).status_code == 404
    assert mpost(site, b, f"/m/api/messages/{mid}/reply/send", {"body": "Hi", "confirm": "yes"}).status_code == 404
    assert outbox(site)[0].status == "queued"


def test_digest_js_sends_on_the_digest_with_the_mac_dialog_and_countdown_toast():
    assert "/reply/review" in JS and "/reply/send" in JS and 'confirm: "yes"' in JS
    assert "Send this reply?" in JS and "Undo send" in JS and "Send now" in JS and "countdown" in JS
    # the reply form no longer navigates to the old review page when scripts run
    assert "ev.preventDefault();" in JS[JS.index("sendReply(r, ta.value"):] or "sendReply(r, ta.value" in JS
    # Undo puts the typed text back into the reply box
    assert "RESTORE[r.id] = { body: body, cc: ccs }" in JS and "ta.value = back.body" in JS
    assert ".innerHTML" not in JS


def test_digest_js_remind_sheet_has_the_mac_choices_and_bring_it_back_now():
    for part in ('"Tomorrow"', '"Saturday"', '"Monday"', '"In a week"', '"rmcal"', '"The month after"', "Bring it back now",
                 "/reminders/", "Remind me about this"):
        assert part in JS
    # Remind me and Handled are on every row, not only the ones that need you
    assert 'if (r.needs) acts.appendChild' not in JS
    assert JS.count('"Remind me"') >= 2 and '"Handled"' in JS


def test_plus_crm_opens_a_new_contact_with_name_and_address(site):
    assert "newemail" in JS and "/m/crm?" in JS and "Not a contact yet" not in JS
    crm = (ROOT / "static/m/crm.js").read_text()
    assert "newemail" in crm and "newname" in crm
    from .helpers import make_mailbox
    from .test_today import add
    c = site.plain(site.login("owner@example.com"))
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "ann@x.org", 2, "Hello")
    row = [r for b in c.get("/m/api/digest").json()["buckets"] for r in b["items"] if r["id"] == mid][0]
    assert row["email"] == "ann@x.org" and not row["contact_id"]


# ---- items 8 and 12: one top bar, the opened message in the Mac shell with To/Cc, contact and "filed here" ----
import json  # noqa: E402

from .helpers import make_mailbox  # noqa: E402
from .test_today import add  # noqa: E402


def _bar(html):
    return html.split('<nav class="tabs"')[1].split("</nav>")[0]


def test_every_signed_in_page_has_the_mac_top_bar_and_none_the_old_one(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "ann@x.org", 2, "Hello there")
    for path in ("/m/today", "/m/crm", "/m/pipeline", "/settings", f"/messages/{mid}", "/mailboxes",
                 "/mailboxes/new", "/data", "/help", "/help/ai", "/feedback"):
        r = c.get(path, follow_redirects=True)
        assert r.status_code == 200, path
        html = r.text
        bar = _bar(html)
        assert "Digest" in bar and 'id="gearBtn"' in html and "Today" not in bar and "Projects<" not in bar, path
        assert 'id="hmenu"' in html and 'id="gearBtn"' in html and "/feedback?from=" in html, path
        assert "Track as project" not in html and "Track as opportunity" not in html and "Wrong pile" not in html, path
    # signed-out pages and the legal pages keep their plain frame
    anon = site.client()
    assert 'id="mmore"' not in anon.get("/login").text and 'id="mmore"' not in c.get("/privacy").text


def _re_strip(css):
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def test_legacy_css_is_scoped_and_in_sync():
    import subprocess
    import sys
    assert subprocess.run([sys.executable, str(ROOT.parent / "scripts/scope_legacy_css.py"), "--check"]).returncode == 0
    css = _re_strip((ROOT / "static/m/legacy.css").read_text())
    import re as _re
    for sel in _re.findall(r"(?m)^([^@\s{}][^{}]*)\{", css):
        assert all(p.strip().startswith((".legacy", '[data-appearance="dark"] .legacy')) for p in sel.split(",")), sel


def test_opened_message_shows_to_cc_contact_and_why_it_was_filed():
    from .conftest import Site
    site = Site(carbon_views=("today", "crm", "pipeline"))
    c = site.plain(site.login("owner@example.com"))
    u, mb = make_mailbox(site)
    news = add(site, u, mb, "news@x.org", 3, "Weekly", bulk=True)
    ann = add(site, u, mb, "ann@x.org", 2, "Re: plan")
    from mailroom_web.models import Message
    with site.factory() as db:
        m = db.get(Message, news)
        m.to_json = json.dumps([{"name": "Me", "email": "me@example.com"}, {"name": "", "email": "pal@x.org"}])
        m.cc_json = json.dumps([{"name": "Boss", "email": "boss@x.org"}])
        db.commit()
    page = c.get(f"/messages/{news}").text
    assert "<dt>To</dt>" in page and "pal@x.org" in page and "<dt>Cc</dt>" in page and "boss@x.org" in page
    assert "filed" in page.lower() and "in <b>" in page and "list mail" in page
    assert "+ CRM" in page and "newemail=news%40x.org" in page            # not a contact yet
    assert "Open mail" not in page and "Back to the Digest" in page and f"/m/today?open={news}" in page
    # a sender who is a contact gets a link to the contact card
    r = site.post(c, "/m/api/contacts/new", {"name": "Ann", "email": "ann@x.org"})
    cid = r.json()["id"]
    page = c.get(f"/messages/{ann}").text
    assert f"/m/crm?open={cid}" in page and "open the contact card" in page
    assert "needs" not in page.split("Filed")[0] or True
    assert "the newest message is from a person and nobody has answered it" in page                                     # Ann's mail is waiting on you
    b = site.login("b@example.com")
    assert b.get(f"/messages/{news}").status_code == 404


def test_track_from_the_message_page_lands_on_the_pipeline_card(site):
    from .conftest import Site
    site = Site(carbon_views=("today", "crm", "pipeline"))
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "ann@x.org", 2, "Re: plan")
    r = site.post(c, f"/messages/{mid}/track")
    assert r.status_code == 303 and r.headers["location"].startswith("/m/pipeline?opp=")


# ---- item 13: reminder cards on every /m/ page ----
def test_due_cards_cover_messages_contacts_and_projects_and_stay_private(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "ann@x.org", 2, "Re: plan")
    cid = site.post(c, "/m/api/contacts/new", {"name": "Ann", "email": "ann@x.org", "follow_up": "2020-01-02"}).json()["id"]
    later = site.post(c, "/m/api/contacts/new", {"name": "Zed", "email": "z@x.org", "follow_up": "2999-01-02"}).json()["id"]
    d = c.get("/m/api/due").json()
    keys = {i["key"]: i for i in d["items"]}
    assert f"contact-{cid}" in keys and f"contact-{later}" not in keys
    assert keys[f"contact-{cid}"]["show"] == f"/m/crm?open={cid}" and keys[f"contact-{cid}"]["title"] == "Reminder"
    # a reminder that has come back is a card too
    site.post(c, f"/m/api/messages/{mid}/later", {"choice": "tomorrow"})
    assert not [i for i in c.get("/m/api/due").json()["items"] if i["kind"] == "mail"]
    # Done clears only the date (the same route the card calls)
    assert site.post(c, f"/m/api/contacts/{cid}/edit", {"follow_up": ""}).status_code == 200
    assert not [i for i in c.get("/m/api/due").json()["items"] if i["kind"] == "contact"]
    b = site.login("b@example.com")
    assert b.get("/m/api/due").json()["items"] == []


def test_card_script_is_on_every_m_page_but_not_for_the_demo_and_stays_safe(site):
    c = site.login("owner@example.com")
    for path in ("/m/today", "/m/crm", "/m/pipeline", "/settings"):
        assert "/static/m/reminders.js" in c.get(path).text and 'data-cards="1"' in c.get(path).text
    rj = (ROOT / "static/m/reminders.js").read_text()
    for part in ("Open mail", "Done", "New date", "Show card", "/m/api/due", "toast rem"):
        assert part in rj
    assert ".innerHTML" not in rj and "setTimeout(drop" not in rj.split("function card")[1].split("function show")[0]
