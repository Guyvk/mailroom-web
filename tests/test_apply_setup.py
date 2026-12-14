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


def old_login(site, email):
    """An account made before the Music and Product starter piles existed (a new account is seeded with them)."""
    c = site.login(email)
    with site.factory() as db:
        s = scope(site, db, email)
        for cat in s.categories():
            if cat.key in ("music", "product"):
                for r in s.category_rules().get(cat.id, []):
                    db.delete(r)
                db.delete(cat)
        db.commit()
    return c


def go(site, email, apply, data=None):
    return setupfile.run(site.factory, site.settings, email, data or json.loads(FILE.read_text()), apply)


def test_file_has_no_addresses_and_the_agreed_content():
    d = json.loads(FILE.read_text())
    assert "@" not in "".join(c["name"] + c["note"] + str(c["rules"]) for c in d["categories"]).replace("&", "")
    assert [c["name"] for c in d["categories"]][0] == "Needs you" and d["categories"][-1]["kind"] == "catch_all"
    assert [t["name"] for t in d["tags"]] == ["Music", "PR", "PR.co", "web3", "regen", "Vibecoding"]


def test_dry_run_saves_nothing_then_apply_then_undo(site):
    old_login(site, "owner@example.com")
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
        # invariant 32: only added; the user's own keep their order, the new ones come after them
        assert names[0] == "Needs you" and names[-1] == "Not classified"
        assert names.index("Music industry") > names.index("Newsletters & reading")
        assert names.count("Money & admin") == 1 and "People" in names
        music = next(c for c in cats if c.name == "Music industry")
        assert [(r.field, r.value) for r in s.category_rules()[music.id]] == [("contact_tag", "Music")]
        assert {t.name: t.color for t in s.tags()}["PR.co"] == "#f97316"
        assert next(c for c in cats if c.name == "Newsletters & reading").color == "#86efac"   # theirs, untouched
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
    old_login(site, "owner@example.com")
    with site.factory() as db:
        s = scope(site, db)
        s.create_tag("music", "#111111")
        s.create_tag("Other", "#222222")
        s.create_category("Mine", "#333333")
    go(site, "owner@example.com", True)
    with site.factory() as db:
        s = scope(site, db)
        tags = {t.name: t.color for t in s.tags()}
        assert tags["music"] == "#111111" and "Music" not in tags   # theirs: not recoloured and tags["Other"] == "#222222"
        assert "Mine" in [c.name for c in s.categories()]


def test_one_account_only_and_bad_input(site):
    old_login(site, "owner@example.com")
    old_login(site, "other@example.com")
    go(site, "owner@example.com", True)
    with site.factory() as db:
        assert "Music industry" not in [c.name for c in scope(site, db, "other@example.com").categories()]
        assert scope(site, db, "other@example.com").tag_names() == []
    import pytest
    with pytest.raises(ValueError):
        go(site, "nobody@example.com", True)
    with pytest.raises(ValueError):
        go(site, "owner@example.com", True, {"categories": [{"name": "A", "color": "red", "kind": "normal", "rules": []}]})


def test_second_identical_apply_records_no_run_and_plan_shows_rules_and_order(site):
    import pytest
    old_login(site, "owner@example.com")
    f = {"categories": [{"name": "People", "color": "#94a3b8", "kind": "normal", "note": "",
                         "rules": [{"field": "subject_contains", "value": "hello"}]}], "tags": []}
    plan = go(site, "owner@example.com", False, f)
    assert plan["rules_added"] == [] and plan["existing"] == ["People"] and plan["reordered"] == []
    assert go(site, "owner@example.com", True, f)["run_id"] is None      # People is theirs: nothing to add
    new = {"categories": [{"name": "Fresh", "color": "#94a3b8", "kind": "normal", "note": "",
                           "rules": [{"field": "subject_contains", "value": "hello"}]}], "tags": []}
    assert go(site, "owner@example.com", False, new)["rules_added"] == ["Fresh"]
    assert go(site, "owner@example.com", True, new)["run_id"]
    assert go(site, "owner@example.com", True, new)["run_id"] is None
    with site.factory() as db:
        assert len(list(db.scalars(select(PackRun)))) == 1
    with pytest.raises(ValueError):
        go(site, "owner@example.com", False, {"categories": ["x"]})
    with pytest.raises(ValueError):
        go(site, "owner@example.com", False, {"categories": [{"name": 5, "color": "#000000", "rules": "x"}]})


def test_failure_midway_is_recorded_and_undoable_and_limits_refused_up_front(site):
    import pytest
    old_login(site, "owner@example.com")
    bad = {"categories": [
        {"name": "A1", "color": "#111111", "kind": "normal", "note": "", "rules": []},
        {"name": "A2", "color": "#111111", "kind": "normal", "note": "",
         "rules": [{"field": "mailbox", "value": "99999"}]}], "tags": [{"name": "T1", "color": "#222222"}]}
    with pytest.raises(ValueError):
        go(site, "owner@example.com", True, bad)
    with site.factory() as db:
        s = scope(site, db)
        assert "A1" in [c.name for c in s.categories()]
        rid = db.scalar(select(PackRun.id))
        assert rid is not None
        s.pack_undo(rid)
    with site.factory() as db:
        s = scope(site, db)
        assert "A1" not in [c.name for c in s.categories()] and s.tag_names() == []
    with site.factory() as db:
        s = scope(site, db)
        for i in range(23):
            s.create_category("X%d" % i, "#333333")
    with pytest.raises(ValueError):
        go(site, "owner@example.com", True)
    with site.factory() as db:
        assert "Music industry" not in [c.name for c in scope(site, db).categories()]


def test_undo_keeps_order_the_user_changed_afterwards(site):
    old_login(site, "owner@example.com")
    out = go(site, "owner@example.com", True)
    with site.factory() as db:
        s = scope(site, db)
        pid = next(c.id for c in s.categories() if c.name == "People")
        for _ in range(8):
            s.move_category(pid, "up")
        s.pack_undo(out["run_id"])
    with site.factory() as db:
        names = [c.name for c in scope(site, db).categories()]
        assert names.index("People") < names.index("Money & admin")
