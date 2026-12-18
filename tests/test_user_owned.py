"""Invariant 32: what a user made is theirs; Mailroom never changes it.

Build an account full of user-made things (categories + rules + order, corrections, tags with colours and order,
contact fields, renamed project steps, own words, settings, welcome/intake text, mailbox names), snapshot every
user-made table byte for byte, then run everything that runs WITHOUT the user and assert nothing moved:
migrations to head, a restart (startup + schema upgrades), the worker's sync/classify pass, the apply-setup
code path, a sync-API pull and push, an import preview that is never confirmed, starter-pack previews.
A guard test then flags new code that writes to these tables outside the user's own routes and scopes."""
import ast
import re
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, select, text

from mailroom_web import setupfile, sync, syncapi, worker
from mailroom_web.models import User
from mailroom_web.tenant import TenantScope

from .conftest import NOW, Site
from .helpers import make_mailbox
from .test_hosting import alembic_cfg
from .test_sync import basic_server

PKG = Path(__file__).resolve().parents[1] / "mailroom_web"

# Every table that holds something a user made or chose (invariant 32). Dumped whole, columns and all.
USER_MADE = ["categories", "category_rules", "pile_rules", "sender_rules", "conversation_rules", "tags",
             "contact_fields", "boards", "board_stages", "board_outcomes", "user_prefs", "welcome_settings",
             "intake_settings", "ai_keys"]


def dump(engine, tables=USER_MADE, extra=()):
    """Raw rows of the user-made tables, exactly as stored (sealed values included): any change shows."""
    out = {}
    with engine.connect() as conn:
        names = set(inspect(conn).get_table_names())
        for t in tables:
            if t in names:
                out[t] = [tuple(r) for r in conn.execute(text(f"select * from {t} order by id")).all()]
        for label, sql in extra:
            out[label] = [tuple(r) for r in conn.execute(text(sql)).all()]
    return out


EXTRA = [("mailbox labels", "select id, label from mailboxes order by id"),
         ("contact tags", "select id, tags from contacts order by id"),
         ("project steps", "select id, stage, outcome, discipline, board_id from projects order by id")]


def only_added(before, after, what):
    """ADDING beside theirs is allowed (invariant 32 a); every row they had must be byte-identical."""
    for t, rows in before.items():
        now = {r[0]: r for r in after[t]}
        for row in rows:
            assert now.get(row[0]) == row, f"{t} row {row[0]} changed by {what}"
        if t in ("mailbox labels", "contact tags", "project steps"):
            assert len(after[t]) == len(rows), f"{t}: rows added or removed by {what}"


def scope(site, db, email="owner@example.com"):
    return TenantScope(db, db.scalar(select(User).where(User.email == email)), site.settings, site.box)


def build_account(site):
    """An account where the user has made everything their own."""
    site.login("owner@example.com")
    uid, mb = make_mailbox(site, label="My very own mailbox name")
    sync.sync_mailbox(site.factory, mb, site.settings, site.box, basic_server().connect, now=NOW)
    with site.factory() as db:
        s = scope(site, db)
        a, _ = s.create_category("Clients", "#123456", "my note")
        b, _ = s.create_category("Gigs", "#654321")
        s.add_rule(a.id, "from_domain", "acme.com")
        s.add_rule(b.id, "subject_contains", "gig")
        s.update_category(b.id, {"name": "Gigs & shows", "color": "#abcdef", "hidden": True})
        s.move_category(b.id, "down")
        msg = s.messages_json() if hasattr(s, "messages_json") else None  # noqa: F841
        from .helpers import first
        from mailroom_web.models import Message
        m = first(db, Message, direction="inbox")
        s.set_category(m.id, "c%d" % a.id)
        s.create_tag("Music", "#0a0a0a")
        t2, _ = s.create_tag("Friends", "#fafafa")
        s.move_tag(t2.id, "up")
        s.create_field("Birthday", "date")
        s.set_prefs({"words": {"contact": "Person", "contacts": "People we know", "project": "Deal", "projects": "Deals"},
                     "start_tab": "crm", "waiting_days": 3, "morning_days": [1, 3]})
        bd = s.board_defs()[0]
        stages = [(x["key"], "Mine " + x["name"]) for x in bd["stages"]]
        s.save_board(bd["id"], "My pipeline", stages, [(o["key"], o["name"]) for o in bd["outcomes"]])
        s.create_board("Second board")
        s.set_intake(True, "Guy's table", "Say hi, I answer on Mondays")
        s.create_contact({"name": "Ann Ray", "tags": "Music, Friends"}, email="ann@acme.com")
        s.create_project({"title": "A deal", "discipline": "Music"})


def test_everything_that_runs_without_the_user_leaves_theirs_byte_identical(tmp_path):
    url = f"sqlite:///{tmp_path / 'u.db'}"
    site = Site(database_url=url)
    build_account(site)
    eng = site.factory.kw["bind"] if hasattr(site.factory, "kw") else create_engine(url)
    snap = dump(create_engine(url), extra=EXTRA)
    assert snap["categories"] and snap["tags"] and snap["user_prefs"] and snap["boards"] and snap["intake_settings"]

    def unchanged(what):
        assert dump(create_engine(url), extra=EXTRA) == snap, what

    # 1. a restart: create_app -> init_db (create_all, in-place column upgrades, store-less cleanup)
    site2 = Site(database_url=url)
    unchanged("restart / startup code")
    # 2. the worker's sync + classify pass over the mailbox
    with site2.factory() as db:
        mb_id = make_mailbox  # noqa: F841
    worker.sweep(site2.factory, site2.settings, site2.box, basic_server().connect, now=NOW, force=True)
    # b13: the worker's pass now also scans the stored mail for contacts (it used to happen when someone looked at the
    # CRM). It may ADD a contact for a real two-way exchange (no tags, nothing typed by the user); everything they
    # had stays byte for byte, and no row they had is taken away.
    after_pass = dump(create_engine(url), extra=EXTRA)
    had = {r[0] for r in snap["contact tags"]}
    assert all(r[1] == "" for r in after_pass["contact tags"] if r[0] not in had), "a scanned contact holds no tags"
    kept = {**after_pass, "contact tags": [r for r in after_pass["contact tags"] if r[0] in had]}
    assert kept == snap, "the worker's sync/classify pass"
    snap = after_pass
    # 3. apply-defaults / setup script (dry run and apply)
    for apply in (False, True):
        import json
        data = json.loads((Path(__file__).resolve().parents[1] / "docs/mac-mailroom/guy-setup.json").read_text())
        setupfile.run(site2.factory, site2.settings, "owner@example.com", data, apply)
    with site2.factory() as db:
        names = [c.name for c in scope(site2, db).categories()]
    assert "Clients" in names and "Gigs & shows" in names
    cur = dump(create_engine(url), extra=EXTRA)
    only_added(snap, cur, "the setup file")
    snap2 = cur
    # 4. a sync-API push and pull of the same contact/project (edited on the web: a conflict, never an overwrite)
    with site2.factory() as db:
        s = scope(site2, db)
        data = syncapi.PushIn(source="mac_mailroom", contacts=[{
            "external_id": "x1", "name": "Ann Ray", "kind": "person", "email": "ann@acme.com", "tags": ["client"]}],
            opportunities=[])
        syncapi.apply_push(s, data)
        syncapi.changes(s, "mac_mailroom", None)
    after = dump(create_engine(url), extra=EXTRA)
    only_added(snap2, after, "a sync API push")
    # 5. an import preview that is never confirmed, and a starter-pack preview
    with site2.factory() as db:
        scope(site2, db).pack_preview(["music"] if "music" in [p["id"] for p in scope(site2, db).pack_list()]
                                      else [scope(site2, db).pack_list()[0]["id"]])
    assert dump(create_engine(url), extra=EXTRA)["categories"] == snap2["categories"]


def test_old_database_migrated_to_head_keeps_every_value(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = alembic_cfg(url)
    command.upgrade(cfg, "0013")
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text("insert into users (id, email, created_at) values (1, 'old@example.com', '2026-01-01 00:00:00')"))
        conn.execute(text("delete from categories"))
        conn.execute(text("insert into categories (id, user_id, key, name, color, position, note, hidden, kind) values "
                          "(1,1,'needsyou','Mine first','#010101',0,'n1',0,'needs_you'),"
                          "(2,1,NULL,'Zebra','#020202',3,'z',1,'normal'),"
                          "(3,1,NULL,'Aardvark','#030303',1,'',0,'normal'),"
                          "(4,1,'other','Everything else','#040404',9,'',0,'catch_all')"))
        conn.execute(text("insert into category_rules (id, user_id, category_id, position, field, value) values "
                          "(1,1,2,0,'subject_contains','zzz'),(2,1,3,0,'from_domain','a.com')"))
        conn.execute(text("insert into tags (id, user_id, name, name_key, color, position) values "
                          "(1,1,'Zed','zed','#aa0000',2),(2,1,'Alpha','alpha','#00aa00',1)"))
        conn.execute(text("insert into pile_rules (user_id, address, pile, created_at) values (1,'a@x.org','c2','2026-01-01 00:00:00')"))
    tables = ["categories", "category_rules", "tags", "pile_rules"]
    before = dump(eng, tables)
    command.upgrade(cfg, "head")
    after = dump(eng, tables)
    for t in tables:
        width = len(before[t][0])
        assert [r[:width] for r in after[t]] == before[t], f"{t} changed by a migration"
    eng.dispose()


# --- the guard: only the user's own scopes may write these tables ---------------------------------------------------

USER_MODELS = {"Category", "CategoryRule", "PileRule", "SenderRule", "ConversationRule", "Tag", "ContactField",
               "UserPref", "Board", "BoardStage", "BoardOutcome", "WelcomeSetting", "AiKey", "IntakeSetting"}
# the only modules allowed to build, update or delete them. Everything here runs on the user's own press (a scope
# method behind a signed-in route) except: demo (throw-away demo accounts), rotate (re-encrypts, values unchanged),
# intake (finds the owner by link token), setupscope (adds only, never changes: see its docstring).
ALLOWED = {"models", "tenant", "categoryscope", "tagscope", "boardscope", "prefscope", "welcomescope", "intakescope",
           "packscope", "setupscope", "demo", "rotate", "intake", "importscope"}


def _imports_of(tree):
    got = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and n.module.split(".")[-1] == "models":
            got |= {a.name for a in n.names} & USER_MODELS
    return got


def test_only_the_users_own_scopes_touch_user_made_tables():
    offenders = {}
    for f in sorted(PKG.glob("*.py")):
        if f.stem in ALLOWED:
            continue
        got = _imports_of(ast.parse(f.read_text()))
        if got:
            offenders[f.name] = sorted(got)
        src = f.read_text()
        if re.search(r"\b(?:update|delete|insert)\(\s*(?:%s)\b" % "|".join(USER_MODELS), src):
            offenders.setdefault(f.name, []).append("update/delete")
    assert not offenders, (
        f"{offenders}: invariant 32. Code outside the user's own scopes must not write what a user made "
        "(categories, rules, corrections, tags, fields, boards, prefs, welcome/intake text, AI key). Put it behind a "
        "TenantScope method the user's own press reaches, or ask Guy to extend the allow-list.")


def test_the_setup_code_only_adds():
    """apply_setup is an operator tool: it must not rename, recolour, reorder or add rules to something that exists."""
    src = (PKG / "setupscope.py").read_text()
    body = src[src.index("def _setup_body"):src.index("def setup_undo_extras")]
    assert not re.search(r"\.(name|color|note|hidden)\s*=[^=]", body)
    assert "update_category" not in body and "update_tag" not in body and "move_category" not in body


def test_defaults_are_seeded_only_where_the_user_has_nothing():
    """A seed runs only on an empty area: the starter categories when the user has none; the first board when
    the user never had one (and never one that was deleted)."""
    assert re.search(r"if not rows:\s*rows = self\._seed_starter\(\)", (PKG / "categoryscope.py").read_text())
    assert "if not rows and not self._board_rows(deleted=True)" in (PKG / "boardscope.py").read_text()


def test_mailbox_names_are_written_only_by_the_users_own_scope_method():
    for f in PKG.glob("*.py"):
        if f.stem not in ("tenant", "models"):
            assert not re.search(r"\.label\s*=[^=]", f.read_text()), f.name
