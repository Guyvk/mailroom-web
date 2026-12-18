"""The phone's "Add contact" page (/m/add): the home-screen icon opens the Mac's phone form, for the owner typing
someone in. Saves straight into the CRM (contact + optional project) with Undo."""
from sqlalchemy import select

from mailroom_web.models import Contact, Project

from .test_intake import turn_on
from .test_phone_form import D1, FETCH, MAC_FORM, PROJECT, contacts, entries, projects


def test_m_add_is_the_same_form_with_the_icon_and_manifest(site):
    c = site.login("owner@example.com")
    r = c.get("/m/add")
    t = r.text
    assert r.status_code == 200 and "<h1>Let's stay in touch!</h1>" in t and "We talked about a project" in t
    assert 'rel="apple-touch-icon" href="/static/icons/add-180.png"' in t and 'rel="manifest" href="/m/add.webmanifest"' in t
    assert 'name="csrf_token"' in t and "Hand my phone" not in t and "Let them type it" not in t
    assert '<select id="project_discipline"' in t                                      # the owner's own tags
    assert site.client().get("/m/add").status_code in (303, 401, 403)                 # signed in only
    m = c.get("/m/add.webmanifest")
    assert m.json()["start_url"] == "/m/add"


def test_m_add_saves_straight_into_the_crm_with_project_and_undo(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/m/add", {**MAC_FORM, **PROJECT}, headers=FETCH)
    assert r.status_code == 200, r.text
    out = r.json()
    [k] = contacts(site)
    assert (k.name, k.phone, k.location, k.org_name, k.job_title, k.follow_up, k.source) == (
        "Ada Lovelace", "+31612345678", "Lisbon, Portugal", "Analytical", "Engineer", D1, "manual")
    [p] = projects(site)
    assert p.contact_id == k.id and p.title == "Album launch" and out["project_id"] == p.id
    assert entries(site) == []                                                        # no entry row: straight in
    u = site.post(c, out["undo_url"], {"project": str(p.id)}, headers=FETCH)
    assert u.status_code == 200 and contacts(site) == [] and projects(site) == []


def test_m_add_needs_csrf_and_refuses_with_the_macs_words(site):
    c = site.login("owner@example.com")
    assert c.post("/m/add", data=MAC_FORM, headers=FETCH).status_code == 403
    r = site.post(c, "/m/add", {**MAC_FORM, "name": ""}, headers=FETCH)
    assert r.status_code == 400 and r.json()["error"] == "Please fill in your name."
    assert site.post(c, "/m/add", MAC_FORM, headers=FETCH).status_code == 200
    r = site.post(c, "/m/add", {**MAC_FORM, "name": "Ann again"}, headers=FETCH)
    assert r.status_code == 409 and "already belongs" in r.json()["error"]
    assert len(contacts(site)) == 1


def test_m_add_without_js_still_saves_and_shows_thanks(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/m/add", {"name": "Bob", "email": "bob@example.org"})
    assert r.status_code == 303 and r.headers["location"] == "/m/add?done=1"
    assert "Thanks — you're added." in c.get("/m/add?done=1").text and contacts(site)[0].name == "Bob"


def test_m_add_undo_of_someone_elses_contact_is_a_404(site):
    c = site.login("owner@example.com")
    site.post(c, "/m/add", MAC_FORM, headers=FETCH)
    o = site.login("other@example.com")
    assert site.post(o, f"/m/add/{contacts(site)[0].id}/undo", headers=FETCH).status_code == 404


def test_m_add_keeps_a_small_link_to_the_owners_own_guest_form_when_it_is_on(site):
    c, link = turn_on(site)
    t = c.get("/m/add").text
    assert link in t and "Your form for guests" in t and "<h1>Let's stay in touch!</h1>" in t


def test_icons_are_served(site):
    c = site.login("owner@example.com")
    for size in (180, 192, 512):
        assert c.get(f"/static/icons/add-{size}.png").status_code == 200


FIX = {"latitude": "52.36433", "longitude": "4.88330", "accuracy_m": "35"}


def test_m_add_notes_where_we_met_with_a_maps_pin_like_the_mac(site):
    c = site.login("owner@example.com")
    page = c.get("/m/add").text
    assert 'id="where" hidden' in page and "Where we met is noted too" in page
    r = site.post(c, "/m/add", {**MAC_FORM, **FIX}, headers=FETCH)
    assert r.status_code == 200, r.text
    [k] = contacts(site)
    assert "at 52.36433, 4.88330 (to within 35 m)." in k.notes
    assert k.links.strip() == "https://maps.apple.com/?ll=52.36433,4.88330&q=Where%20we%20met"


def test_m_add_without_or_with_a_vague_fix_notes_no_place(site):
    c = site.login("owner@example.com")
    site.post(c, "/m/add", {**MAC_FORM, "latitude": "52.3", "longitude": "4.8"}, headers=FETCH)   # half a position
    site.post(c, "/m/add", {**MAC_FORM, "name": "Vague", "email": "vague@example.org", **FIX,
                            "accuracy_m": "200000"}, headers=FETCH)                              # vaguer than 100 km
    for k in contacts(site):
        assert "maps.apple.com" not in (k.links or "") and "to within" not in (k.notes or "")


def test_the_guest_form_never_asks_for_or_keeps_a_place(site):
    c, link = turn_on(site)
    page = site.client().get(link).text
    assert 'id="where"' not in page
    site.client().post(link, data={**MAC_FORM, **FIX})
    assert all("52.36433" not in repr(vars(e)) for e in entries(site))


# --- simple start b8: the owner's page has a way back and says why the location is asked ------------------
def test_owner_page_has_back_link_and_location_line_but_the_guest_form_has_neither(site):
    from .test_intake import turn_on
    owner = site.login("owner@example.com")
    t = owner.get("/m/add").text
    assert 'href="/m/today"' in t and "Back to Mailroom" in t
    assert "ask to share its location" in t and "where you met" in t
    c, link = turn_on(site)
    g = site.client().get(link).text
    assert "Back to Mailroom" not in g and "share its location" not in g
    assert "<h1>Let's stay in touch!</h1>" in g and "Your details go to" in g
