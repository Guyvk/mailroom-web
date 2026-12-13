"""The phone's "Add contact" page (/m/add): home-screen icon, hand-over link, quick add with undo, More menu."""
from sqlalchemy import select

from mailroom_web.models import Contact

from .test_intake import turn_on


def contacts(site):
    with site.factory() as db:
        return list(db.scalars(select(Contact).order_by(Contact.id)))


def test_page_has_home_screen_icon_and_asks_to_switch_on_the_form(site):
    c = site.login("owner@example.com")
    r = c.get("/m/add")
    assert r.status_code == 200
    assert 'rel="apple-touch-icon" href="/static/icons/add-180.png"' in r.text
    assert 'rel="manifest" href="/m/add.webmanifest"' in r.text
    assert "/settings?intake=1" in r.text                       # form off: no hand-over link yet
    for size in (180, 192, 512):
        assert c.get(f"/static/icons/add-{size}.png").status_code == 200
    m = c.get("/m/add.webmanifest")
    assert m.headers["content-type"].startswith("application/manifest+json")
    assert m.json()["start_url"] == "/m/add" and m.json()["display"] == "browser"


def test_hand_over_link_is_the_users_own_intake_link(site):
    c, link = turn_on(site)
    r = c.get("/m/add")
    assert link in r.text and "Hand my phone over" in r.text
    form = site.client().get(link)                              # the public form carries its own icon
    assert 'apple-touch-icon' in form.text and 'content="Add me"' in form.text


def test_quick_add_saves_with_country_code_and_undo_takes_it_back(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/m/add", {"name": "Ada Lovelace", "email": "ada@example.org", "country": "NL",
                                "phone": "06 12345678", "company": "Analytical", "role": "Engineer", "note": "Met at ADE"})
    assert r.status_code == 303 and r.headers["location"].startswith("/m/add?added=")
    [ada] = contacts(site)
    assert (ada.name, ada.phone, ada.org_name, ada.job_title, ada.source) == (
        "Ada Lovelace", "+31612345678", "Analytical", "Engineer", "manual")
    page = c.get(r.headers["location"])
    assert "Ada Lovelace" in page.text and f"/m/add/{ada.id}/undo" in page.text
    u = site.post(c, f"/m/add/{ada.id}/undo")
    assert u.status_code == 303 and contacts(site) == []


def test_quick_add_refuses_empty_bad_phone_and_known_address_keeping_what_was_typed(site):
    c = site.login("owner@example.com")
    assert site.post(c, "/m/add", {"name": ""}).status_code == 422
    r = site.post(c, "/m/add", {"name": "Bob", "phone": "abc", "country": "NL"})
    assert r.status_code == 400 and 'value="Bob"' in r.text
    assert site.post(c, "/m/add", {"name": "Ann", "email": "ann@example.org"}).status_code == 303
    r = site.post(c, "/m/add", {"name": "Ann again", "email": "ann@example.org"})
    assert r.status_code == 409 and 'value="Ann again"' in r.text
    assert len(contacts(site)) == 1


def test_other_peoples_contacts_stay_out_of_reach(site):
    a = site.login("a@example.com")
    site.post(a, "/m/add", {"name": "Private Person"})
    [p] = contacts(site)
    b = site.login("b@example.com")
    assert "Private Person" not in b.get(f"/m/add?added={p.id}").text
    assert site.post(b, f"/m/add/{p.id}/undo").status_code == 404
    assert len(contacts(site)) == 1


def test_needs_sign_in_and_csrf(site):
    assert site.client().get("/m/add").status_code in (303, 401)
    c = site.login("owner@example.com")
    assert c.post("/m/add", data={"name": "X"}).status_code in (400, 403)


def test_more_menu_has_settings_and_add_contact(site):
    c = site.login("owner@example.com")
    page = c.get("/m/crm").text
    panel = page.split('class="mpanel"')[1].split("</div>")[0]
    assert 'href="/settings"' in panel and 'href="/m/add"' in panel
