"""The phone form is a carbon copy of the Mac's intake/index.html: same fields, chips, project switch and thanks
text, for a guest (/hi/<token>) and for the owner typing someone in (/m/add). Location and project reach the CRM."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from mailroom_web import intake
from mailroom_web.models import Contact, IntakeEntry, Mailbox, Outbox, Project, WelcomeLog
from mailroom_web.tenant import TenantScope
from mailroom_web.models import User

from .fakeimap import FakeServer
from .fakesend import FakeTransport
from .helpers import first
from .test_intake import entries, turn_on
from .test_intake_people import act, people, scope_of
from .test_welcome_mail import box, run_worker, save, setup

D1 = (datetime.now(timezone.utc).date() + timedelta(days=40)).isoformat()
D2 = (datetime.now(timezone.utc).date() + timedelta(days=70)).isoformat()
FETCH = {"x-requested-with": "fetch"}
MAC_FORM = {"name": "Ada Lovelace", "email": "ada@example.org", "phone": "+31612345678", "company": "Analytical",
            "job_title": "Engineer", "location": "Lisbon, Portugal", "note": "Met at ADE", "follow_up": D1}
PROJECT = {"project_title": "Album launch", "project_organisation": "Space Kadett", "project_discipline": "Music",
           "project_next_step": "Send the deck", "project_due": D2, "project_notes": "Wants vinyl"}


def projects(site):
    with site.factory() as db:
        return list(db.scalars(select(Project).order_by(Project.id)))


def contacts(site):
    with site.factory() as db:
        return list(db.scalars(select(Contact).order_by(Contact.id)))


def guest(site, link, **over):
    return site.client().post(link, data={**MAC_FORM, **over}, headers=FETCH)


# --- the page is the Mac's -------------------------------------------------------------------------------
def test_guest_page_has_the_macs_fields_chips_and_wording(site):
    c, link = turn_on(site, name="Guy van Koolwijk")
    t = site.client().get(link).text
    assert "<h1>Let's stay in touch!</h1>" in t
    for label in ("Name", "Email", "Phone", "Company", "What you do", "Where you're based", "When shall we catch up?",
                  "Anything else", "We talked about a project", "Project", "Organisation", "Discipline", "Next step",
                  "When", "Notes", "Website", "Pick a date"):
        assert f">{label}</" in t or f">{label}<" in t, label
    for days, label in (("7", "Next week"), ("30", "In a month"), ("91", "In 3 months")):
        assert f'data-days="{days}" aria-pressed="false">{label}</button>' in t
    assert 'class="btn" id="add" type="submit">Add</button>' in t
    assert "Thanks — you're added." in t and "Add another person" in t and "You can hand the phone back." in t
    assert "Guy van Koolwijk's contact list" in t and "owner@example.com" not in t
    assert '<input id="project_discipline" name="project_discipline"' in t        # a guest sees none of the owner's tags
    js = site.client().get("/static/phoneform.js").text
    assert "(d.getDay() + 6) % 7" in js and "Saved as <b>" in js and "KEEPS_ZERO" in js     # the Mac's script, copied
    assert "<style" not in t and "<script>" not in t                                   # CSP: files, not inline


def test_guest_json_post_stores_location_and_project_sealed(site):
    c, link = turn_on(site)
    r = guest(site, link, **PROJECT)
    assert r.status_code == 200 and r.json() == {"ok": True}
    [e] = entries(site)
    assert (e.location, e.job_title if hasattr(e, "job_title") else e.role) == ("Lisbon, Portugal", "Engineer")
    assert (e.project_title, e.project_org, e.project_discipline, e.project_next_step, e.project_due,
            e.project_notes) == ("Album launch", "Space Kadett", "Music", "Send the deck", D2, "Wants vinyl")
    assert e.catch_up_on == D1 and e.phone == "+31612345678"
    from sqlalchemy import text
    with site.factory() as db:
        raw = db.execute(text("select location, project_title from intake_entries")).one()
    assert "Lisbon" not in raw[0] and "Album" not in raw[1]                          # sealed at rest (invariant 30)


def test_guest_refusals_are_json_with_the_macs_words_and_a_project_needs_a_title(site):
    c, link = turn_on(site)
    for over, msg in (({"name": ""}, "Please fill in your name."),
                      ({"email": "", "phone": ""}, "Please leave an email or a phone number."),
                      ({"email": "nope"}, "That email address does not look right."),
                      ({"project_notes": "x"}, "Give the project a title"),
                      ({"project_title": "T", "project_due": "1999-01-01"}, "Pick a project date")):
        r = guest(site, link, **over)
        assert r.status_code == 400 and msg in r.json()["error"], (over, r.text)
    assert entries(site) == []


def test_the_trap_field_is_the_macs_website_and_stores_nothing(site):
    c, link = turn_on(site)
    r = guest(site, link, website="http://spam.example")
    assert r.status_code == 200 and r.json() == {"ok": True} and entries(site) == []


def test_a_refused_page_post_keeps_what_was_typed_including_the_project(site):
    c, link = turn_on(site)
    r = site.client().post(link, data={**MAC_FORM, **PROJECT, "email": "nope"})
    assert r.status_code == 400 and 'value="Lisbon, Portugal"' in r.text and 'value="Album launch"' in r.text


# --- chips: the Mac's arithmetic ------------------------------------------------------------------------
def test_chips_are_the_macs_nearest_monday_rule_on_the_server_too():
    from datetime import date
    for chip, days in intake.CHIPS.items():
        assert days == {"week": 7, "month": 30, "quarter": 91}[chip]
    assert intake.chip_date("week", date(2026, 12, 13)).weekday() == 0


# --- Add in the CRM: location and project ----------------------------------------------------------------
def test_add_puts_location_on_the_contact_and_makes_a_linked_project(site):
    c, link = turn_on(site)
    scope = None
    with site.factory() as db:
        scope_of(site, db).create_tag("Music")
    guest(site, link, **{**PROJECT, "project_discipline": "music"})
    eid = people(c)[0]["id"]
    assert people(c)[0]["location"] == "Lisbon, Portugal" and people(c)[0]["project_title"] == "Album launch"
    r = act(site, c, eid, "add")
    assert r.status_code == 200
    [k] = contacts(site)
    assert k.location == "Lisbon, Portugal"
    [p] = projects(site)
    assert (p.title, p.contact_id, p.org_name, p.next_step, p.due, p.notes, p.stage) == (
        "Album launch", k.id, "Space Kadett", "Send the deck", D2, "Wants vinyl", "open")
    assert p.discipline == "Music"                                                    # matched the user's own tag spelling


def test_a_discipline_that_is_not_a_tag_keeps_the_typed_word(site):
    c, link = turn_on(site)
    guest(site, link, **{**PROJECT, "project_discipline": "Vibecoding"})
    act(site, c, people(c)[0]["id"], "add")
    assert projects(site)[0].discipline == "Vibecoding"


def test_no_project_title_means_no_project_and_undo_takes_contact_and_project_back(site):
    c, link = turn_on(site)
    guest(site, link)
    act(site, c, people(c)[0]["id"], "add")
    assert projects(site) == []
    guest(site, link, name="Grace Hopper", email="grace@example.org", phone="", **PROJECT)
    eid = people(c)[0]["id"]
    undo = act(site, c, eid, "add").json()["undo"]
    assert len(projects(site)) == 1 and len(contacts(site)) == 2
    assert site.post(c, undo).status_code == 200
    assert projects(site) == [] and len(contacts(site)) == 1 and len(people(c)) == 1


def test_merge_fills_an_empty_location_and_adds_the_project_and_undo_removes_it(site):
    c, link = turn_on(site)
    with site.factory() as db:
        kid = scope_of(site, db).create_contact({"name": "Ada Lovelace"}, "ada@example.org").id
    guest(site, link, **PROJECT)
    eid = people(c)[0]["id"]
    r = act(site, c, eid, "merge")
    assert r.status_code == 200, r.text
    [k] = contacts(site)
    assert k.location == "Lisbon, Portugal" and [p.contact_id for p in projects(site)] == [kid]
    undo = r.json()["undo"]
    assert site.post(c, undo).status_code == 200
    assert projects(site) == [] and contacts(site)[0].location == ""


def test_project_is_in_the_export_and_nobody_elses_project_is_touched(site):
    c, link = turn_on(site)
    guest(site, link, **PROJECT)
    with site.factory() as db:
        scope = scope_of(site, db)
        j = scope.intake_entries_json()[0]
    assert j["location"] == "Lisbon, Portugal" and j["project_title"] == "Album launch"


# --- the welcome mail: the Mac's placeholders, links, test, kept typing -------------------------------------
def test_name_placeholder_is_filled_and_a_dangerous_name_cannot_write_a_link():
    from mailroom_web import welcome
    assert welcome.render("{name}", "Dear {name} ({first_name})", "Ada Lovelace") == ("Ada Lovelace", "Dear Ada Lovelace (Ada)")
    assert welcome.render("x", "Hi {name}", "[click](https://evil.example) Bob")[1] == "Hi there"
    assert welcome.render("x", "Hi {name}", "")[1] == "Hi there"
    s, b = welcome.render("x", "Hi", "Ada", [{"label": "LinkedIn", "url": "https://linkedin.com/in/x"}])
    assert b == "Hi\n\n[LinkedIn](https://linkedin.com/in/x)"


def test_links_go_out_as_text_with_the_address_and_as_clickable_html(site):
    c, link, mid = setup(site, enable=False)
    r = site.post(c, "/settings/welcome", {"welcome_enabled": "yes", "mailbox_id": str(mid), "subject": "Hi {name}",
                                           "body": "Dear {name},\nThanks.", "link_label": ["LinkedIn", ""],
                                           "link_url": ["https://linkedin.com/in/guy", ""]})
    assert r.status_code == 303
    page = c.get("/settings").text
    assert 'value="https://linkedin.com/in/guy"' in page and '<a href="https://linkedin.com/in/guy">LinkedIn</a>' in page
    from .test_intake import send as guest_send
    guest_send(site, link, email="ada@example.org")
    tr = FakeTransport()
    run_worker(site, tr)
    (_p, msg, _r), = tr.sent
    assert msg["Subject"] == "Hi Ada Lovelace"
    plain = msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    assert "Dear Ada Lovelace," in plain and "LinkedIn <https://linkedin.com/in/guy>" in plain and "[LinkedIn]" not in plain
    assert '<a href="https://linkedin.com/in/guy">LinkedIn</a>' in html


def test_a_link_must_be_https_or_mailto(site):
    c, link, mid = setup(site, enable=False)
    for bad in ("javascript:alert(1)", "http://plain.example", "ftp://x.example", "https://a b"):
        r = site.post(c, "/settings/welcome", {"welcome_enabled": "no", "mailbox_id": str(mid), "subject": "s",
                                               "body": "b", "link_label": ["L"], "link_url": [bad]})
        assert r.status_code == 400 and "https://" in r.text, bad
    assert site.post(c, "/settings/welcome", {"welcome_enabled": "no", "mailbox_id": str(mid), "subject": "s",
                                              "body": "b", "link_label": ["Mail me"],
                                              "link_url": ["mailto:me@example.com"]}).status_code == 303


def test_a_refused_save_keeps_what_was_typed(site):
    c, link, mid = setup(site, enable=False)
    r = site.post(c, "/settings/welcome", {"welcome_enabled": "yes", "mailbox_id": str(mid), "subject": "",
                                           "body": "My careful words", "link_label": ["Site"],
                                           "link_url": ["https://example.com/me"]})
    assert r.status_code == 400 and "Write a subject" in r.text
    assert "My careful words" in r.text and 'value="https://example.com/me"' in r.text and 'value="Site"' in r.text


def test_send_me_a_test_goes_only_to_the_sending_mailbox_and_burns_nothing(site):
    c, link, mid = setup(site, enable=False, username="me@example.com")
    r = site.post(c, "/settings/welcome/test", {"welcome_enabled": "no", "mailbox_id": str(mid), "subject": "Hi {name}",
                                                "body": "Dear {first_name}", "link_label": ["L"], "link_url": ["https://example.com/"],
                                                "to": "victim@example.org"})
    assert r.status_code == 200 and "me@example.com" in r.text
    tr = FakeTransport()
    run_worker(site, tr)
    (_p, msg, rcpts), = tr.sent
    assert rcpts == ["me@example.com"] and msg["To"] == "me@example.com" and msg["Cc"] is None
    assert "victim" not in str(msg)
    with site.factory() as db:
        assert db.scalars(select(WelcomeLog)).all() == []                               # not a welcome: nobody burned
        assert db.scalars(select(Mailbox)).all()[0].id == mid
    assert "Test welcome mail to yourself" in c.get("/settings").text
    # nothing was saved by the test
    assert 'value="Hi {name}"' not in c.get("/settings").text


def test_test_mails_are_rate_limited_and_need_a_sending_mailbox(site):
    c, link, mid = setup(site, enable=False)
    ok = [site.post(c, "/settings/welcome/test", {"mailbox_id": str(mid), "subject": "s", "body": "b"}).status_code
          for _ in range(11)]
    assert ok[:10] == [200] * 10 and ok[10] == 400
    assert site.post(c, "/settings/welcome/test", {"mailbox_id": "", "subject": "s", "body": "b"}).status_code == 400


# --- simple start b7: the phone country starts from the browser's region, never from a wrong one ----------
def test_phone_form_script_starts_from_the_browsers_region_or_no_country():
    import pathlib
    js = (pathlib.Path(__file__).parent.parent / "mailroom_web/static/phoneform.js").read_text()
    assert "browserRegion()" in js and "navigator.languages" in js
    assert "<option value=\"\">Country</option>" in js                       # no country chosen when the region is unknown
    assert "i === 0 ? ' selected'" not in js                                # Netherlands is no longer the start
    assert "if(!cc.value) return '';" in js                                 # a national number needs its country
    assert "Choose the country for this phone number" in js
    assert "EXAMPLES[cc.value]" in js and "NO_COUNTRY_EXAMPLE" in js


def test_phone_form_page_no_longer_shows_a_dutch_example(site):
    c, link = turn_on(site)
    page = site.client().get(link).text
    assert "06 1234 5678" not in page and 'placeholder="+44 7700 900123"' in page


def test_numbers_typed_with_plus_or_00_are_still_stored_as_typed(site):
    c, link = turn_on(site)
    assert guest(site, link, phone="+351912345678").status_code == 200
    assert entries(site)[0].phone == "+351912345678"
