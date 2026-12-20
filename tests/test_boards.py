"""Slice 45: your own pipelines. Per-user boards with their own stages and outcomes, tenant-scoped, every change
undoable, cards never stranded, nothing touches a mailbox."""
import io
import zipfile
from pathlib import Path

from sqlalchemy import select

from mailroom_web import boardscope
from mailroom_web.models import Board, BoardEdit, BoardOutcome, BoardStage, Project, User
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox
from .test_demo import start_demo

ROOT = Path(__file__).resolve().parents[1]


def scope_of(site, db, email="owner@example.com"):
    return TenantScope(db, db.scalar(select(User).where(User.email == email)), site.settings, site.box)


def post(site, c, url, data=None):
    return site.post(c, url, data or {})


def pipe(c, **q):
    return c.get("/m/api/pipeline", params=q).json()


def new_card(site, c, title="Deal", board=""):
    """A card through the same route the page uses."""
    from .test_contacts import seed
    if not c.get("/m/api/contacts").json()["contacts"]:
        seed(site)
    cid = c.get("/m/api/contacts").json()["contacts"][0]["id"]
    r = post(site, c, "/m/api/projects", {"title": title, "contact_id": str(cid), "board_id": str(board)})
    assert r.status_code == 200, r.text
    return r.json()["project"]


def mkboard(site, c, name="Job hunt"):
    r = post(site, c, "/m/api/boards", {"name": name})
    assert r.status_code == 200, r.text
    return r.json()["board"]


def defn(site, board_id, email="owner@example.com"):
    with site.factory() as db:
        return scope_of(site, db, email).board_def(board_id)


def save(site, c, bid, name, stages, outcomes):
    d = {"name": name, "stage_key": [k for k, _ in stages], "stage_name": [n for _, n in stages],
         "stage_order": [str(i + 1) for i in range(len(stages))],
         "outcome_key": [k for k, _ in outcomes], "outcome_name": [n for _, n in outcomes]}
    return post(site, c, f"/settings/boards/{bid}/save", d)


def rows(d):
    return [(s["key"], s["name"]) for s in d["stages"]], [(o["key"], o["name"]) for o in d["outcomes"]]


def test_a_user_who_never_opens_this_gets_todays_five_stages(site):
    c = site.login("owner@example.com")
    d = pipe(c)
    assert [s[1] for s in d["stages"]] == ["Open", "Talking", "Waiting on them", "Active", "Closed"]
    assert [o[1] for o in d["outcomes"]] == ["Won", "Lost", "Not now"] and d["final"] == "closed"
    assert len(d["boards"]) == 1


def test_new_board_cards_land_in_its_first_stage_and_close_with_its_outcomes(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c)
    d = pipe(c, board=b)
    assert [s[1] for s in d["stages"]] == list(boardscope.NEW_BOARD_STAGES)
    card = new_card(site, c, "Role", board=b)
    assert card["stage"] == d["stages"][0][0] and card["board_id"] == b
    final = d["final"]
    assert post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": final}).status_code == 400   # needs an outcome
    won = d["outcomes"][0][0]
    r = post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": final, "outcome": won})
    assert r.status_code == 200 and r.json()["project"]["outcome_name"] == "Won"
    assert post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": "talking"}).status_code == 400  # another board's key
    assert post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": d["stages"][1][0]}).json()["project"]["outcome"] == ""


def test_rename_reorder_add_and_remove_stages_with_undo(site):
    c = site.login("owner@example.com")
    b = mkboard(site, c)
    stages, outs = rows(defn(site, b))
    new = [(stages[0][0], "Applied"), (stages[1][0], "Interview"), ("", "Offer"), (stages[2][0], "Done")]
    r = save(site, c, b, "Applications", new, [(outs[0][0], "Hired"), ("", "Rejected")] + outs[1:2])
    assert r.status_code == 303
    d = defn(site, b)
    assert [s["name"] for s in d["stages"]] == ["Applied", "Interview", "Offer", "Done"] and d["name"] == "Applications"
    assert d["stages"][-1]["final"] and d["final"] == stages[2][0] and [o["name"] for o in d["outcomes"]][:2] == ["Hired", "Rejected"]
    with site.factory() as db:
        eid = db.scalars(select(BoardEdit).where(BoardEdit.kind == "def").order_by(BoardEdit.id.desc())).first().id
    assert post(site, c, f"/m/api/boards/edits/{eid}/undo").status_code == 200
    d = defn(site, b)
    assert [s["name"] for s in d["stages"]] == list(boardscope.NEW_BOARD_STAGES) and d["name"] == "Job hunt"
    assert post(site, c, f"/m/api/boards/edits/{eid}/undo").status_code == 404                          # spent


def test_limits_names_and_cards_never_stranded(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c)
    st, outs = rows(defn(site, b))
    assert save(site, c, b, "x", st[:1], outs).status_code == 400                                          # 2 stages minimum
    assert save(site, c, b, "x", st + [("", f"S{i}") for i in range(10)], outs).status_code == 400         # 12 maximum
    assert save(site, c, b, "x", [(st[0][0], "Same"), (st[1][0], "same"), st[2]], outs).status_code == 400
    assert save(site, c, b, "x", st, []).status_code == 400                                                # an outcome is needed
    assert save(site, c, b, "x", st, outs + [("", f"O{i}") for i in range(6)]).status_code == 400          # 6 maximum
    assert save(site, c, b, "x", [("bogus", "A")] + st[1:], outs).status_code == 400
    card = new_card(site, c, "Held", board=b)
    r = save(site, c, b, "x", st[1:], outs)                                                                 # drop the stage it is in
    assert r.status_code == 409 and "Move the cards out" in r.text
    assert defn(site, b)["stages"][0]["key"] == st[0][0]
    post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": st[2][0], "outcome": outs[0][0]})
    assert save(site, c, b, "x", st, outs[1:]).status_code == 409                                           # outcome in use
    assert save(site, c, b, "x", [st[0], st[2], st[1]], outs).status_code == 409                            # changes which is final
    assert save(site, c, b, "x", [st[0], st[1], st[2]], [(outs[0][0], "Won it")] + outs[1:]).status_code == 303


def test_board_count_name_and_delete_rules(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    first = pipe(c)["board"]
    assert post(site, c, "/m/api/boards", {"name": "pipeline"}).status_code == 409                        # name taken
    assert post(site, c, "/m/api/boards", {"name": "  "}).status_code == 400
    assert post(site, c, f"/m/api/boards/{first}/delete").status_code == 409                               # the last board
    b = mkboard(site, c, "Temp")
    card = new_card(site, c, "In temp", board=b)
    assert post(site, c, f"/m/api/boards/{b}/delete").status_code == 409                                   # has cards
    b = mkboard(site, c, "Empty one")
    for i in range(boardscope.MAX_BOARDS - 3):
        mkboard(site, c, f"B{i}")
    assert post(site, c, "/m/api/boards", {"name": "One too many"}).status_code == 409
    r = post(site, c, f"/m/api/boards/{b}/delete")
    assert r.status_code == 200 and b not in [x["id"] for x in pipe(c)["boards"]]
    assert post(site, c, r.json()["undo"]).status_code == 200
    assert b in [x["id"] for x in pipe(c)["boards"]]


def test_moving_a_card_between_boards_maps_stages_by_position_and_undoes(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    first = pipe(c)["board"]
    b = mkboard(site, c)
    d = defn(site, b)
    card = new_card(site, c, "Walker", board=first)
    post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": "waiting"})                              # third stage
    r = post(site, c, f"/m/api/projects/{card['id']}/board", {"board_id": str(b)})
    p = r.json()["project"]
    assert p["board_id"] == b and p["stage"] == d["stages"][1]["key"]                                      # clamped before the final
    assert post(site, c, f"/m/api/projects/{card['id']}/board", {"board_id": str(b)}).status_code == 400
    assert post(site, c, r.json()["undo"]).status_code == 200
    with site.factory() as db:
        got = db.get(Project, card["id"])
        assert (got.board_id, got.stage) == (first, "waiting")
    post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": "closed", "outcome": "lost"})
    p = post(site, c, f"/m/api/projects/{card['id']}/board", {"board_id": str(b)}).json()["project"]
    assert p["stage"] == d["final"] and p["outcome_name"] == "Lost"                                        # final to final, outcome by position


def test_someone_elses_board_and_edits_are_404(site):
    a = site.login("owner@example.com")
    b = site.login("other@example.com")
    make_mailbox(site)
    mine = mkboard(site, a)
    with site.factory() as db:
        eid = db.scalars(select(BoardEdit).order_by(BoardEdit.id.desc())).first().id
    assert b.get("/m/api/pipeline", params={"board": mine}).status_code == 404
    for url in (f"/m/api/boards/{mine}/delete", f"/m/api/boards/edits/{eid}/undo",
                f"/settings/boards/{mine}/delete", f"/settings/boards/edits/{eid}/undo"):
        assert post(site, b, url).status_code == 404, url
    assert save(site, b, mine, "Hijack", [("a", "A"), ("b", "B")], [("o", "O")]).status_code == 404
    card = new_card(site, a, "Mine")
    assert post(site, b, f"/m/api/projects/{card['id']}/board", {"board_id": str(mine)}).status_code == 404
    other_own = pipe(b)["board"]
    assert post(site, b, "/m/api/projects", {"title": "t", "contact_id": "1", "board_id": str(mine)}).status_code == 404
    assert other_own != mine and len(pipe(b)["boards"]) == 1


def test_boards_are_in_the_export_and_in_delete_everything(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c, "Fundraising")
    new_card(site, c, "Seed round", board=b)
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    assert "Fundraising" in z.read("boards.json").decode() and "Fundraising" in z.read("projects.csv").decode()
    with site.factory() as db:
        scope_of(site, db).delete_everything()
        for m in (Board, BoardStage, BoardOutcome, BoardEdit, Project):
            assert db.scalar(select(m)) is None, m


def test_the_settings_page_lists_boards_and_saves_them(site):
    c = site.login("owner@example.com")
    page = c.get("/settings").text
    assert "Your own pipelines" in page and 'name="stage_name"' in page
    r = post(site, c, "/settings/boards", {"name": "Clients"})
    assert r.status_code == 303 and "board_undo=" in r.headers["location"]
    assert "Undo that change" in c.get(r.headers["location"]).text


def test_a_new_stage_typed_in_settings_goes_before_the_final_stage(site):
    c = site.login("owner@example.com")
    b = mkboard(site, c)
    st, outs = rows(defn(site, b))
    d = {"name": "Job hunt", "stage_key": [k for k, _ in st] + [""], "stage_name": [n for _, n in st] + ["Screening"],
         "stage_order": ["1", "2", "3", ""], "outcome_key": [k for k, _ in outs], "outcome_name": [n for _, n in outs]}
    assert post(site, c, f"/settings/boards/{b}/save", d).status_code == 303
    names = [s["name"] for s in defn(site, b)["stages"]]
    assert names == ["New", "In progress", "Screening", "Closed"]


def test_the_default_board_still_speaks_the_macs_fixed_words_to_the_sync_api(site):
    from .test_syncapi import make_token, push
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    opp = {"external_id": "o1", "title": "Mac deal", "stage": "closed", "outcome": "won"}
    assert push(site, tok, [], [opp]).status_code == 200
    with site.factory() as db:
        p = db.scalar(select(Project).where(Project.external_id == "o1"))
        assert (p.stage, p.outcome, p.closed_at is not None) == ("closed", "won", True)
        assert p.board_id is not None


def test_a_card_on_a_custom_board_is_told_to_the_mac_by_position(site):
    from .test_syncapi import make_token
    from mailroom_web import syncapi
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c)
    d = defn(site, b)
    card = new_card(site, c, "Custom", board=b)
    post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": d["final"], "outcome": d["outcomes"][1]["key"]})
    with site.factory() as db:
        assert syncapi._legacy(scope_of(site, db), db.get(Project, card["id"])) == ("closed", "lost")


def test_demo_accounts_may_try_boards_but_not_settings(site):
    c = start_demo(site)
    assert post(site, c, "/m/api/boards", {"name": "Play"}).status_code == 200
    assert post(site, c, "/settings/boards", {"name": "Play2"}).status_code == 403


def test_boards_never_touch_a_mailbox():
    src = (ROOT / "mailroom_web" / "boardscope.py").read_text()
    for word in ("imap", "smtplib", "sender", "logging", "logger", "print("):
        assert word not in src.lower().replace("sender-", ""), word


def test_migration_makes_the_board_tables(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect
    from .test_hosting import alembic_cfg
    url = f"sqlite:///{tmp_path / 'm.db'}"
    command.upgrade(alembic_cfg(url), "head")
    insp = inspect(create_engine(url))
    assert {"boards", "board_stages", "board_outcomes", "board_edits"} <= set(insp.get_table_names())
    assert "board_id" in {c["name"] for c in insp.get_columns("projects")}
    command.downgrade(alembic_cfg(url), "0013")
    assert "boards" not in inspect(create_engine(url)).get_table_names()


# --- review fixes -------------------------------------------------------------------------------------

def test_undo_of_a_move_never_strands_a_card_in_a_removed_stage_or_deleted_board(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c)
    st, outs = rows(defn(site, b))
    card = new_card(site, c, "Held", board=b)
    r = post(site, c, f"/m/api/projects/{card['id']}/move", {"stage": st[1][0]})
    assert save(site, c, b, "Job hunt", [st[1], st[2]], outs).status_code == 303          # stage 0 is empty now
    assert post(site, c, r.json()["undo"]).status_code == 409
    with site.factory() as db:
        assert db.get(Project, card["id"]).stage == st[1][0]
    other = mkboard(site, c, "Other")
    r = post(site, c, f"/m/api/projects/{card['id']}/board", {"board_id": str(other)})
    assert post(site, c, f"/m/api/boards/{b}/delete").status_code == 200
    assert post(site, c, r.json()["undo"]).status_code == 409                               # its board is gone


def test_a_board_with_a_deleted_but_undoable_card_cannot_be_deleted(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c)
    card = new_card(site, c, "Gone", board=b)
    post(site, c, f"/m/api/projects/{card['id']}/delete")
    assert post(site, c, f"/m/api/boards/{b}/delete").status_code == 409


def test_the_macs_stage_and_outcome_map_back_by_position_and_survive_renames(site):
    from .test_syncapi import make_token, push
    c = site.login("owner@example.com")
    first = pipe(c)["board"]
    d = defn(site, first)
    st, outs = rows(d)
    assert save(site, c, first, "Pipeline", st, [(outs[0][0], "Signed")] + outs[1:]).status_code == 303
    tok = make_token(site, c)
    assert push(site, tok, [], [{"external_id": "o2", "title": "T", "stage": "closed", "outcome": "won"}]).status_code == 200
    with site.factory() as db:
        assert db.scalar(select(Project.outcome).where(Project.external_id == "o2")) == "won"
    b = mkboard(site, c)
    with site.factory() as db:
        s = scope_of(site, db)
        bd = s.board_def(b)
        assert s.fit_stage(bd, "waiting")[0] == bd["stages"][1]["key"]
        assert s.fit_stage(bd, "closed", "lost") == (bd["final"], bd["outcomes"][1]["key"])


def test_a_deleted_board_never_breaks_the_sync_feed(site):
    from .test_syncapi import make_token, hdr
    c = site.login("owner@example.com")
    make_mailbox(site)
    b = mkboard(site, c)
    card = new_card(site, c, "Gone", board=b)
    with site.factory() as db:
        s = scope_of(site, db)
        s.board(b).deleted = True                       # as if it had been removed while the card was undoable
        db.commit()
        from mailroom_web import syncapi
        assert syncapi._legacy(s, db.get(Project, card["id"]))[0] == "open"


def test_pipeline_tab_count_is_open_cards_across_all_boards(site):
    """Slice 63: the tab number counts open cards on every board; archived and final-stage cards are not open."""
    c = site.login("owner@example.com")
    make_mailbox(site)
    first = new_card(site, c, "On the first board")
    b = mkboard(site, c)
    second = new_card(site, c, "On the second board", board=b)
    third = new_card(site, c, "Also second", board=b)
    with site.factory() as db:
        s = scope_of(site, db)
        assert s.nav_counts()["projects"] == 3
        s.set_project_archived(third["id"], True)
        assert s.nav_counts()["projects"] == 2
        s.move_project(first["id"], "closed", outcome="won")
        assert s.nav_counts()["projects"] == 1       # the second board's own card is still live
    html = c.get("/m/pipeline").text
    assert '<b class="tc">1</b>' in html
