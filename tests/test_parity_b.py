"""Parity fixes B: reminders (Remind me sheet, toasts, cards, Settings > Reminders). Browser run: test_browser_reminders.py."""
import pathlib
from datetime import timedelta

from mailroom_web.models import utcnow

from .helpers import make_mailbox
from .test_carbon import make_mailbox as carbon_mailbox  # noqa: F401
from .test_today import add

ROOT = pathlib.Path(__file__).resolve().parents[1] / "mailroom_web"
JS = (ROOT / "static/m/digest.js").read_text()
RJS = (ROOT / "static/m/reminders.js").read_text()


def _later(site, c, mid, days=3):
    day = (utcnow() + timedelta(days=days)).date().isoformat()
    r = site.post(c, f"/m/api/messages/{mid}/later", {"choice": "date", "date": day})
    assert r.status_code == 200
    return day, r.json()


def test_digest_json_carries_the_reminder_day_for_the_sheet_and_the_tags(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 2, "ALPHA")
    day, out = _later(site, c, mid)
    d = c.get("/m/api/digest?q=1").json()
    row = d["later_items"][0]
    assert row["reminder_id"] and row["remind_date"] == day and row["remind_at"] == utcnow().date().isoformat()


def test_undo_of_a_clear_restores_a_day_that_has_already_come_but_a_plain_past_day_is_refused(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 5, "ALPHA")
    past = (utcnow() - timedelta(days=2)).date().isoformat()
    assert site.post(c, f"/m/api/messages/{mid}/later", {"choice": "date", "date": past}).status_code == 400
    r = site.post(c, f"/m/api/messages/{mid}/later", {"choice": "date", "date": past, "restore": "yes"})
    assert r.status_code == 200 and r.json()["date"] == past
    far = (utcnow() - timedelta(days=900)).date().isoformat()
    assert site.post(c, f"/m/api/messages/{mid}/later", {"choice": "date", "date": far, "restore": "yes"}).status_code == 400
    # someone else's message is a 404 either way
    other = site.login("other@example.com")
    assert site.post(other, f"/m/api/messages/{mid}/later", {"choice": "date", "date": past, "restore": "yes"}).status_code == 404


def test_settings_lists_waiting_and_back_mail_with_the_mac_buttons_and_stays_private(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    waits = add(site, u, mb, "a@x.org", 2, "WAITS FOR TOMORROW")
    came = add(site, u, mb, "b@x.org", 2, "CAME BACK ALREADY")
    _later(site, c, waits, 3)
    site.post(c, f"/m/api/messages/{came}/later", {"choice": "date", "date": (utcnow() - timedelta(days=1)).date().isoformat(), "restore": "yes"})
    html = c.get("/m/today").text
    sec = html[html.index('id="list-reminders"'):html.index('id="list-handled"')]
    assert "WAITS FOR TOMORROW" in sec and "CAME BACK ALREADY" in sec
    assert "Bring it back" in sec and ">Clear<" in sec and "Already back in the digest" in sec
    assert "in 3 days" in sec and "came back " in sec and "put off " in sec
    assert "Reminders <b>1</b>" in html
    assert sec.index("WAITS FOR TOMORROW") < sec.index("Already back in the digest") < sec.index("CAME BACK ALREADY")
    assert "WAITS FOR TOMORROW" not in site.login("other@example.com").get("/m/today").text


def test_settings_empty_states_use_the_mac_words(site):
    c = site.login("owner@example.com")
    html = c.get("/m/today").text
    assert "No contact has a date on it." in html and "Nothing is put off. Press" in html and "Reminders <b>0</b>" in html


def test_settings_people_rows_have_open_mail_and_done_and_say_how_late(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    cid = site.post(c, "/m/api/contacts/new", {"name": "Ann Lee", "email": "ann@x.org", "follow_up": "2020-01-02"}).json()["id"]
    html = c.get("/m/today").text
    sec = html[html.index('id="list-reminders"'):html.index('id="list-handled"')]
    assert "Ann Lee" in sec and "days overdue" in sec and f'data-rem-done="{cid}"' in sec
    assert "Nothing in the archive was ever sent to this address" in sec        # no sent mail yet: the button is grey
    assert site.login("other@example.com").get("/m/today").text.count("Ann Lee") == 0


def test_due_cards_are_the_macs_contact_and_opportunity_cards_not_mail(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "ann@x.org", 2, "Re: plan", known=False)
    cid = site.post(c, "/m/api/contacts/new", {"name": "Ann", "email": "ann@x.org", "follow_up": "2020-01-02"}).json()["id"]
    pid = site.post(c, "/m/api/projects", {"title": "Catalogue", "contact_id": str(cid), "next_step": "Send the quote", "due": "2020-01-03"}).json()
    items = {i["key"]: i for i in c.get("/m/api/due").json()["items"]}
    assert not [i for i in items.values() if i["kind"] == "mail"]
    card = items[f"contact-{cid}"]
    assert card["when"] == "2020-01-02" and card["open_title"] == "Nothing in the archive was ever sent to this address" and card["open"] == ""
    opp = [i for i in items.values() if i["kind"] == "opp"][0]
    assert opp["who"] == "Ann" and opp["text"] == "Catalogue" and opp["next"] == "Send the quote" and opp["show"].startswith("/m/pipeline?opp=")
    assert pid


def test_js_has_the_macs_words_and_stays_safe():
    for part in ('"Put off until "', "in the same place.", '"Reminder cleared"', "Back in the digest now.", '"Not put off"',
                 "The message is still in the digest.", '"No day picked"', "Nothing was put off \\u2014 pick a day in the calendar",
                 "Currently due back ", "It came back on ", "Picking a date puts it off again.", '"Bring it back now"',
                 "That morning has already gone by", "The month before", "The month after", '"Until "', "You put this off on ",
                 "Only a search shows it before then.", 'restore: "yes"', "weeks start Monday"):
        assert part in JS, part
    for part in ('"Reminder cleared"', '"Open mail"', '"New date"', '"Show card"', "had ",
                 "data-rem-clear", "data-rem-done", "Back in the digest now."):
        assert part in RJS, part
    assert ".innerHTML" not in RJS and ".innerHTML" not in JS and "eval(" not in RJS
    assert 'input.type = "date"' not in JS and "rmdate" not in RJS
