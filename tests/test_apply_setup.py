"""Slice 55: apply a setup file to one account: dry run first, same names updated not doubled, one undoable step."""
import json
from pathlib import Path

from sqlalchemy import select

from mailroom_web import setupfile
from mailroom_web.models import PackRun, User
from mailroom_web.tenant import TenantScope

FILE = Path(__file__).resolve().parents[1] / "docs/mac-mailroom/guy-setup.json"


def scope(site, db, email="owner@example.com"):
    return TenantScope(db, db.scalar(select(User).where(User.email == email)), site.settings, site.box)


def go(site, email, apply, data=None):
    return setupfile.run(site.factory, site.settings, email, data or json.loads(FILE.read_text()), apply)


def test_file_has_no_addresses_and_the_agreed_content():
    d = json.loads(FILE.read_text())
    assert "@" not in "".join(c["name"] + c["note"] + str(c["rules"]) for c in d["categories"]).replace("&", "")
    assert [c["name"] for c in d["categories"]][0] == "Needs you" and d["categories"][-1]["kind"] == "catch_all"
    assert [t["name"] for t in d["tags"]] == ["Music", "PR", "PR.co", "web3", "regen", "Vibecoding"]


def test_dry_run_saves_nothing_then_apply_then_undo(site):
    site.login("owner@example.com")
    with site.factory() as db:
        before = [(c.name, c.color, c.position) for c in scope(site, db).categories()]
    plan = go(site, "owner@example.com", False)
    assert "Music industry" in plan["categories_new"] and "Music" in plan["tags_new"]
    with site.factory() as db:
        assert [(c.name, c.color, c.position) for c in scope(site, db).categories()] == before
        assert scope(site, db).tag_names() == [] and db.scalar(select(PackRun)) is None
    out = go(site, "owner@example.com", True)
    with site.factory() as db:
        s = scope(site, db)
        cats = s.categories()
        names = [c.name for c in cats]
        assert names[0] == "Needs you" and names[-1] == "Not classified"
        assert names[1:7] == ["Money & admin", "Security & account alerts", "Events & invitations",
                              "Music industry", "Product & service mail", "Newsletters & reading"]
        assert names.count("Money & admin") == 1 and "People" in names
        music = next(c for c in cats if c.name == "Music industry")
        assert [(r.field, r.value) for r in s.category_rules()[music.id]] == [("contact_tag", "Music")]
        assert {t.name: t.color for t in s.tags()}["PR.co"] == "#f97316"
        assert next(c for c in cats if c.name == "Not classified").color == "#6b7280"
    # idempotent: a second run creates nothing new
    again = go(site, "owner@example.com", False)
    assert again["categories_new"] == [] and again["tags_new"] == []
    with site.factory() as db:
        rid = out["run_id"]
        assert scope(site, db).pack_undo(rid)["kept"] == []
    with site.factory() as db:
        s = scope(site, db)
        names = [c.name for c in s.categories()]
        assert "Music industry" not in names and "Product & service mail" not in names
        assert s.tag_names() == []
        assert next(c for c in s.categories() if c.name == "Newsletters & reading").color == "#86efac"


def test_existing_tag_and_unrelated_things_are_left_alone(site):
    site.login("owner@example.com")
    with site.factory() as db:
        s = scope(site, db)
        s.create_tag("music", "#111111")
        s.create_tag("Other", "#222222")
        s.create_category("Mine", "#333333")
    go(site, "owner@example.com", True)
    with site.factory() as db:
        s = scope(site, db)
        tags = {t.name: t.color for t in s.tags()}
        assert tags["music"] == "#22d3ee" and "Music" not in tags and tags["Other"] == "#222222"
        assert "Mine" in [c.name for c in s.categories()]


def test_one_account_only_and_bad_input(site):
    site.login("owner@example.com")
    site.login("other@example.com")
    go(site, "owner@example.com", True)
    with site.factory() as db:
        assert "Music industry" not in [c.name for c in scope(site, db, "other@example.com").categories()]
        assert scope(site, db, "other@example.com").tag_names() == []
    import pytest
    with pytest.raises(ValueError):
        go(site, "nobody@example.com", True)
    with pytest.raises(ValueError):
        go(site, "owner@example.com", True, {"categories": [{"name": "A", "color": "red", "kind": "normal", "rules": []}]})
