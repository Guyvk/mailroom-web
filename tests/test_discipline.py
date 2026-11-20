"""Slice 56: an opportunity carries a discipline (one of the user's tags); the card's colour line comes from it."""
from sqlalchemy import select

from mailroom_web.models import Contact, Project

from .test_boards import new_card, pipe, post
from .test_contacts import seed


def setup(site):
    c = site.login("owner@example.com")
    seed(site)
    post(site, c, "/m/api/tags", {"name": "Music", "color": "#22d3ee"})
    post(site, c, "/m/api/tags", {"name": "PR", "color": "#f59e0b"})
    return c


def test_new_card_defaults_to_the_contacts_tag_and_edit_changes_it_with_undo(site):
    c = setup(site)
    cid = c.get("/m/api/contacts").json()["contacts"][0]["id"]
    with site.factory() as db:
        db.get(Contact, cid).tags = "Music"
        db.commit()
    p = new_card(site, c)
    assert p["discipline"] == "Music"
    r = post(site, c, f"/m/api/projects/{p['id']}/edit", {"discipline": "PR", "set_discipline": "1"}).json()
    assert r["project"]["discipline"] == "PR"
    post(site, c, r["undo"])
    assert pipe(c)["projects"][0]["discipline"] == "Music"
    r = post(site, c, f"/m/api/projects/{p['id']}/edit", {"discipline": "", "set_discipline": "1"}).json()
    assert r["project"]["discipline"] == ""


def test_typed_discipline_wins_and_is_trimmed(site):
    c = setup(site)
    cid = c.get("/m/api/contacts").json()["contacts"][0]["id"]
    r = post(site, c, "/m/api/projects", {"title": "T", "contact_id": str(cid), "discipline": "  PR   ", "set_discipline": "1"})
    assert r.json()["project"]["discipline"] == "PR"


def test_renaming_a_tag_renames_it_on_cards_and_undo_puts_it_back(site):
    c = setup(site)
    p = new_card(site, c)
    post(site, c, f"/m/api/projects/{p['id']}/edit", {"discipline": "Music", "set_discipline": "1"})
    tid = next(t["id"] for t in c.get("/m/api/tags").json()["tags"] if t["name"] == "Music")
    r = post(site, c, f"/m/api/tags/{tid}", {"name": "Audio"}).json()
    assert pipe(c)["projects"][0]["discipline"] == "Audio"
    post(site, c, r["undo"])
    assert pipe(c)["projects"][0]["discipline"] == "Music"


def test_removing_a_tag_leaves_the_word_with_a_hashed_colour(site):
    c = setup(site)
    p = new_card(site, c)
    post(site, c, f"/m/api/projects/{p['id']}/edit", {"discipline": "PR", "set_discipline": "1"})
    tid = next(t["id"] for t in c.get("/m/api/tags").json()["tags"] if t["name"] == "PR")
    post(site, c, f"/m/api/tags/{tid}/delete", {})
    d = pipe(c)
    assert d["projects"][0]["discipline"] == "PR"
    assert d["disc_colors"]["pr"].startswith("#") and len(d["disc_colors"]["pr"]) == 7


def test_discipline_is_per_user(site):
    c = setup(site)
    p = new_card(site, c)
    b = site.login("other@example.com")
    assert post(site, b, f"/m/api/projects/{p['id']}/edit", {"discipline": "PR", "set_discipline": "1"}).status_code == 404
    with site.factory() as db:
        assert db.scalar(select(Project.discipline)) == ""


def test_script_wires_the_discipline_colour_and_filter():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "mailroom_web/static/m/pipeline.js").read_text()
    assert "discOf(o)" in js and "oppOk(o, dq)" in js and "data-odisc" in js and "opp_disc" in js



def test_discipline_is_in_the_export(site):
    c = setup(site)
    p = new_card(site, c)
    post(site, c, f"/m/api/projects/{p['id']}/edit", {"discipline": "PR", "set_discipline": "1"})
    with site.factory() as db:
        from mailroom_web.tenant import TenantScope
        from mailroom_web.models import User
        s = TenantScope(db, db.scalar(select(User).where(User.email == "owner@example.com")), site.settings, site.box)
        assert s.project_book()[0]["discipline"] == "PR"


def test_undo_of_a_rename_also_carries_back_cards_renamed_since(site):
    c = setup(site)
    p = new_card(site, c)
    tid = next(t["id"] for t in c.get("/m/api/tags").json()["tags"] if t["name"] == "Music")
    r = post(site, c, f"/m/api/tags/{tid}", {"name": "Audio"}).json()
    post(site, c, f"/m/api/projects/{p['id']}/edit", {"discipline": "Audio", "set_discipline": "1"})
    post(site, c, r["undo"])
    assert pipe(c)["projects"][0]["discipline"] == "Music"
