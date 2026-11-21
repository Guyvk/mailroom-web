"""Parity fixes B: CRM, Pipeline, card style."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "mailroom_web" / "static" / "m"


def classes(css):
    return set(re.findall(r"\.([a-zA-Z][\w-]*)", css))


def test_new_people_classes_do_not_collide_with_pipeline_cards():
    web, mac, crm = [(ROOT / n).read_text() for n in ("web.css", "mac.css", "crm.js")]
    # the CRM block of web.css must not touch the pipeline card's class names
    block = web.split("New people from", 1)[1].split("More menu in the Mac bar", 1)[0]
    assert not re.search(r"\.(pcard|pname|pmeta|pnote|pdup|pact)\b", block)
    assert ".pcard{" in mac
    for old in ("pcard", "pname", "pmeta", "pnote", "pdup", "pact"):
        assert 'class="%s"' % old not in crm
    assert 'class="npcard"' in crm and ".npcard{" in web


from .test_contacts import seed


def test_crm_status_column_is_filled_and_sorts_by_marks(site):
    c = site.login("owner@example.com")
    seed(site)
    d = c.get("/m/api/contacts").json()
    assert d["contacts"]
    for r in d["contacts"]:
        assert isinstance(r["status"], list) and r["st_rank"] == len(r["status"])
        assert all(s["k"] in ("new", "dup", "merge", "edited") for s in r["status"])
    # contacts made just now carry the Mac's "new" mark
    assert any(s["k"] == "new" for r in d["contacts"] for s in r["status"])
    js = (ROOT / "crm.js").read_text()
    assert "c.st_rank" in js and "Date.parse(c.last)" not in js.split("st: function")[1].split("\n")[0]
    assert "c.status" in js and "new-tag" in js and "dup-tag" in js and "merge-tag" in js


def _edit(c, tok, cid, **f):
    return c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, **f})


def test_contact_addresses_can_be_added_fixed_removed_primary_chosen_and_undone(site):
    c = site.login("owner@example.com")
    seed(site)
    tok = site.csrf(c)
    cid = c.get("/m/api/contacts").json()["contacts"][0]["id"]
    d0 = c.get(f"/m/api/contacts/{cid}").json()
    first = d0["emails"][0]
    # add a second address
    r = _edit(c, tok, cid, emails=first + "\nSecond@Example.org")
    assert r.status_code == 200, r.text
    d = r.json()["contact"]
    assert d["emails"] == [first, "second@example.org"] and d["email"] == first
    undo = r.json()["undo"]
    # choose the second one as the primary
    r2 = _edit(c, tok, cid, emails="second@example.org\n" + first)
    d = r2.json()["contact"]
    assert d["email"] == "second@example.org" and d["emails"][0] == "second@example.org"
    # fix a typo and remove the first
    r3 = _edit(c, tok, cid, emails="second@example.com")
    assert r3.json()["contact"]["emails"] == ["second@example.com"]
    # undo restores the earlier list exactly
    assert c.post(r3.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert c.get(f"/m/api/contacts/{cid}").json()["emails"] == ["second@example.org", first]
    # an older undo is refused while a newer address change exists (409), nothing half-done
    assert c.post(undo, data={"csrf_token": tok}).status_code == 409
    assert c.post(r2.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert c.post(undo, data={"csrf_token": tok}).status_code == 200
    assert c.get(f"/m/api/contacts/{cid}").json()["emails"] == [first]


def test_contact_address_edit_refuses_bad_and_foreign_addresses(site):
    c = site.login("owner@example.com")
    seed(site)
    tok = site.csrf(c)
    nb = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Other Person", "email": "other.person@example.net"})
    assert nb.status_code == 200, nb.text
    cs = c.get("/m/api/contacts").json()["contacts"]
    a = [x for x in cs if x["id"] != nb.json()["id"]][0]
    b = [x for x in cs if x["id"] == nb.json()["id"]][0]
    assert _edit(c, tok, a["id"], emails="not-an-address").status_code == 422
    assert _edit(c, tok, a["id"], emails=b["email"]).status_code == 409
    assert c.get(f"/m/api/contacts/{a['id']}").json()["emails"] == a["emails"]
    # someone else's contact is a 404 even for this field
    o = site.login("other@example.com")
    assert _edit(o, site.csrf(o), a["id"], emails="x@example.org").status_code == 404


def test_contact_card_has_an_address_editor():
    js = (ROOT / "crm.js").read_text()
    assert 'field("emails"' in js and "Addresses come from your mail and are not edited here" not in js


def test_pipeline_outside_click_saves_and_closes_and_contact_opens_beside_the_board():
    js = (ROOT / "pipeline.js").read_text()
    # outside the panel: flush the typed field, wait for saves, then close (closeOpp does all three)
    assert 'addEventListener("pointerdown"' in js and "function outsidePanel" in js
    assert "DOWN_OUTSIDE && outsidePanel(t)" in js
    body = js.split("function closeOpp(force)")[1].split("function flushActive")[0]
    assert "flushActive()" in body and "settle()" in body
    # contacts open in the panel beside the board, not by leaving for the CRM page
    assert "function openContactCard" in js and "function drawCard" in js
    assert 'window.location.href = "/m/crm?open="' not in js
    assert js.count('data-contact="') >= 5          # card names, With link, Contact buttons all carry it
    assert "e.preventDefault(); openContactCard(" in js
    assert "Edit in Contacts" in js and "function backToOpp" in js


def test_pipeline_page_still_has_the_panel_shell(site):
    c = site.login("owner@example.com")
    html = c.get("/m/pipeline").text
    for needle in ('id="panel"', 'id="dBack"', 'id="dBody"', "/static/m/pipeline.js"):
        assert needle in html
