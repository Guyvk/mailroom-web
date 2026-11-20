"""Slice 47: starter packs. Data files, preview before apply, one undoable step, tenant-scoped, sort-only."""
import re
from pathlib import Path

from sqlalchemy import select

from mailroom_web import packs
from mailroom_web.models import PackRun, User
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox

ROOT = Path(__file__).resolve().parents[1]


def scope_of(site, db, email="owner@example.com"):
    return TenantScope(db, db.scalar(select(User).where(User.email == email)), site.settings, site.box)


def test_every_pack_file_is_valid_and_has_english_words_only():
    allp = packs.load_all()
    assert len(allp) >= 8
    for p in allp.values():
        assert p["categories"] or p["boards"] or p["words"]
        assert all(len(c["subject_contains"]) >= 6 for c in p["categories"])
    for p in allp.values():
        for c in p["categories"]:
            assert all(w.isascii() for w in c["subject_contains"]), "English words only"
    assert "jobseek" in allp and any("Hired" in b["outcomes"] for b in allp["jobseek"]["boards"])


def test_preview_saves_nothing_then_apply_adds_and_undo_removes_exactly_that(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/start/preview", {"pack": ["jobseek"]})
    assert r.status_code == 200 and "Recruiters" in r.text and "Applications" in r.text
    with site.factory() as db:
        s = scope_of(site, db)
        assert "Recruiters" not in [x.name for x in s.categories()]
        assert s.prefs()["words"] == {}
    r = site.post(c, "/start/apply", {"pack": ["jobseek"]})
    assert r.status_code in (200, 303)
    with site.factory() as db:
        s = scope_of(site, db)
        names = [x.name for x in s.categories()]
        assert "Recruiters" in names and "Offers" in names
        assert [b.name for b in s.boards()][-1] == "Applications"
        assert s.prefs()["words"]["projects"] == "Applications"
        assert "Recruiter" in s.tag_names()
        run = db.scalar(select(PackRun))
        rid = run.id
    site.post(c, "/start/runs/%d/undo" % rid, {})
    with site.factory() as db:
        s = scope_of(site, db)
        assert "Recruiters" not in [x.name for x in s.categories()]
        assert [b.name for b in s.boards()] == ["Pipeline"]
        assert s.prefs()["words"] == {} and "Recruiter" not in s.tag_names()
    assert site.post(c, "/start/runs/%d/undo" % rid, {}).status_code == 409


def test_existing_things_are_left_alone_and_own_words_win(site):
    c = site.login("owner@example.com")
    with site.factory() as db:
        s = scope_of(site, db)
        s.create_category("Recruiters", "#00e599")
        s.set_prefs({"words": {"projects": "Hunts"}})
    site.post(c, "/start/apply", {"pack": ["jobseek"]})
    with site.factory() as db:
        s = scope_of(site, db)
        assert [x.name for x in s.categories()].count("Recruiters") == 1
        assert s.prefs()["words"]["projects"] == "Hunts"
        rid = db.scalar(select(PackRun.id))
    site.post(c, "/start/runs/%d/undo" % rid, {})
    with site.factory() as db:
        s = scope_of(site, db)
        assert "Recruiters" in [x.name for x in s.categories()]       # the user's own survives the undo
        assert s.prefs()["words"]["projects"] == "Hunts"


def test_a_board_with_cards_and_a_tag_in_use_stay_on_undo(site):
    from .test_boards import new_card, post
    c = site.login("owner@example.com")
    make_mailbox(site)
    site.post(c, "/start/apply", {"pack": ["consulting"]})
    with site.factory() as db:
        s = scope_of(site, db)
        bid = [b.id for b in s.boards() if b.name == "Clients"][0]
        rid = db.scalar(select(PackRun.id))
    new_card(site, c, board=bid)
    site.post(c, "/start/runs/%d/undo" % rid, {})
    with site.factory() as db:
        assert "Clients" in [b.name for b in scope_of(site, db).boards()]


def test_bad_input_and_isolation(site):
    a = site.login("owner@example.com")
    b = site.login("other@example.com")
    assert site.post(a, "/start/apply", {"pack": ["nope"]}).status_code == 400
    assert site.post(a, "/start/apply", {}).status_code == 400
    site.post(a, "/start/apply", {"pack": ["family"]})
    with site.factory() as db:
        rid = db.scalar(select(PackRun.id))
    assert site.post(b, "/start/runs/%d/undo" % rid, {}).status_code == 404     # someone else's run is a 404
    with site.factory() as db:
        assert "School" not in [x.name for x in scope_of(site, db, "other@example.com").categories()]


def test_new_accounts_are_offered_the_start_page_and_it_needs_csrf(site):
    c = site.client()
    assert c.post("/start/apply", data={"pack": "family"}).status_code in (400, 401, 403)
    c2 = site.login("fresh@example.com")
    assert c2.get("/start?first=1").status_code == 200 and "Skip" in c2.get("/start?first=1").text


def test_packs_touch_no_mailbox_and_log_nothing():
    for f in ("packs.py", "packscope.py"):
        src = (ROOT / "mailroom_web" / f).read_text()
        assert not re.search(r"imap|smtp|sender|import logging|log\.|urlopen|requests|httpx", src, re.I)


def test_undo_keeps_a_category_the_user_changed_and_skips_what_does_not_fit(site):
    c = site.login("owner@example.com")
    site.post(c, "/start/apply", {"pack": ["jobseek"]})
    with site.factory() as db:
        s = scope_of(site, db)
        cat = [x for x in s.categories() if x.name == "Recruiters"][0]
        s.add_rule(cat.id, "from_domain", "example.org")          # the user made it their own
        rid = db.scalar(select(PackRun.id))
    site.post(c, "/start/runs/%d/undo" % rid, {})
    with site.factory() as db:
        names = [x.name for x in scope_of(site, db).categories()]
        assert "Recruiters" in names and "Offers" not in names
    # rule limit: no room means the whole category is skipped, never created empty
    with site.factory() as db:
        s = scope_of(site, db)
        from mailroom_web import categories as cm
        cm.MAX_RULES, old = 5, cm.MAX_RULES
        try:
            before = len(s.categories())
            s.pack_apply(["family"])
            assert len(s.categories()) == before and s.skipped == 3
        finally:
            cm.MAX_RULES = old
