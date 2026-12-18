"""Slice 44: your own tags and contact fields. Managed per user, tenant-scoped, every change undoable, limits hold on
undo, migration both ways, nothing logged."""
import io
import json
import re
import time
import zipfile
from datetime import timedelta
from pathlib import Path

from alembic import command
from sqlalchemy import create_engine, inspect, select, text

from mailroom_web import demo, tags as tg
from mailroom_web.models import (CategoryRule, Contact, ContactField, ContactFieldValue, Tag, TagEdit, User, utcnow)
from mailroom_web.tenant import TenantScope

from .test_categories import mk as mk_category, rule as add_rule
from .helpers import first, first_id, make_mailbox, rows, the
from .test_contacts import msg
from .test_demo import start_demo
from .test_hosting import alembic_cfg

ROOT = Path(__file__).resolve().parents[1]


def scope_of(site, db, email="owner@example.com"):
    return TenantScope(db, first(db, User, email=email), site.settings, site.box)


def api(site, c, url, data=None):
    return site.post(c, url, data or {})


def state(c):
    return c.get("/m/api/tags").json()


def tag_names(c):
    return [t["name"] for t in state(c)["tags"]]


def mkt(site, c, name, color=""):
    r = api(site, c, "/m/api/tags", {"name": name, "color": color})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def mkf(site, c, label, ftype="text", choices=""):
    r = api(site, c, "/m/api/contact-fields", {"label": label, "type": ftype, "choices": choices})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def contact_id(site, c, email="owner@example.com"):
    u, mb = make_mailbox(site, email=email)
    msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 5, "Quote")
    msg(site, u, mb, "sent", "pat@x.org", "Pat Doe", 4, "Re: Quote")
    return {x["email"]: x["id"] for x in c.get("/m/api/contacts").json()["contacts"]}["pat@x.org"]


def edit(site, c, cid, data):
    return api(site, c, f"/m/api/contacts/{cid}/edit", data)


def contact(c, cid):
    return c.get(f"/m/api/contacts/{cid}").json()


# --- tags: create, rename, recolour, move, merge, delete, each undoable ---------------------------

def test_tags_are_made_renamed_recoloured_and_moved_with_undo(site):
    c = site.login("owner@example.com")
    a, b = mkt(site, c, "Press", "#112233"), mkt(site, c, "Clients")
    assert tag_names(c) == ["Press", "Clients"]
    assert state(c)["tags"][0]["color"] == "#112233"
    assert state(c)["tags"][1]["color"] == tg.default_color("Clients")           # never coloured by hand: the Pipeline's hue
    r = api(site, c, f"/m/api/tags/{a}", {"name": "Journalists", "color": "#ff0000"})
    assert [(t["name"], t["color"]) for t in state(c)["tags"]][0] == ("Journalists", "#ff0000")
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert [(t["name"], t["color"]) for t in state(c)["tags"]][0] == ("Press", "#112233")
    r = api(site, c, f"/m/api/tags/{b}/move", {"direction": "up"})
    assert tag_names(c) == ["Clients", "Press"]
    assert api(site, c, r.json()["undo"]).status_code == 200 and tag_names(c) == ["Press", "Clients"]
    assert api(site, c, r.json()["undo"]).status_code == 409                    # once only


def test_a_name_must_be_new_short_and_plain(site):
    c = site.login("owner@example.com")
    mkt(site, c, "Press")
    for bad in ("press", "  PRESS ", "", "x" * 41, "a,b", "a;b"):
        assert api(site, c, "/m/api/tags", {"name": bad}).status_code == 400, bad
    assert api(site, c, "/m/api/tags", {"name": "Ok", "color": "red"}).status_code == 400
    assert api(site, c, "/m/api/tags", {"name": "x" * 70000}).status_code == 413
    other = mkt(site, c, "Other")
    assert api(site, c, f"/m/api/tags/{other}", {"name": "pRESs"}).status_code == 400


def test_rename_changes_every_contact_and_category_rule_and_undo_puts_back_only_that(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Press, VIP"})
    press = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    cat = mk_category(site, c, "Reporters")
    assert add_rule(site, c, cat, "contact_tag", "press").status_code == 200       # spelt as the list spells it
    r = api(site, c, f"/m/api/tags/{press}", {"name": "Media"})
    assert contact(c, cid)["tags"] == ["Media", "VIP"]
    with site.factory() as db:
        assert getattr(first(db, CategoryRule, field="contact_tag"), "value", None) == "Media"
    edit(site, c, cid, {"notes": "later note"})                                    # a different field, edited since
    assert api(site, c, r.json()["undo"]).status_code == 200
    d = contact(c, cid)
    assert d["tags"] == ["Press", "VIP"] and d["notes"] == "later note"
    with site.factory() as db:
        assert getattr(first(db, CategoryRule, field="contact_tag"), "value", None) == "Press"


def test_undo_rename_refused_when_renamed_again_or_the_name_is_taken(site):
    c = site.login("owner@example.com")
    t = mkt(site, c, "One")
    r1 = api(site, c, f"/m/api/tags/{t}", {"name": "Two"})
    api(site, c, f"/m/api/tags/{t}", {"name": "Three"})
    assert api(site, c, r1.json()["undo"]).status_code == 409                     # a newer change exists
    t2 = mkt(site, c, "Alpha")
    r2 = api(site, c, f"/m/api/tags/{t2}", {"name": "Beta"})
    mkt(site, c, "Alpha")                                                         # the old name is taken now
    assert api(site, c, r2.json()["undo"]).status_code == 409
    assert "Beta" in tag_names(c)
    t3 = mkt(site, c, "Red", "#ff0000")
    r3 = api(site, c, f"/m/api/tags/{t3}", {"color": "#00ff00"})
    api(site, c, f"/m/api/tags/{t3}", {"color": "#0000ff"})
    assert api(site, c, r3.json()["undo"]).status_code == 409


def test_undo_move_refused_when_the_order_changed_again(site):
    c = site.login("owner@example.com")
    a, b, d = mkt(site, c, "A"), mkt(site, c, "B"), mkt(site, c, "C")
    r = api(site, c, f"/m/api/tags/{b}/move", {"direction": "up"})
    api(site, c, f"/m/api/tags/{d}/move", {"direction": "up"})
    assert api(site, c, r.json()["undo"]).status_code == 409


def test_delete_takes_the_tag_off_contacts_and_undo_puts_it_back_only_where_it_was(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Press, VIP"})
    press = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    r = api(site, c, f"/m/api/tags/{press}/delete")
    assert contact(c, cid)["tags"] == ["VIP"] and "Press" not in tag_names(c)
    mkt(site, c, "Press")                                                         # the name is taken again
    assert api(site, c, r.json()["undo"]).status_code == 409
    t = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    api(site, c, f"/m/api/tags/{t}/delete")
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert sorted(contact(c, cid)["tags"]) == ["Press", "VIP"]
    assert api(site, c, r.json()["undo"]).status_code == 409


def test_merge_moves_contacts_to_the_other_tag_and_undo_restores_both(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Journo, Press"})
    j = next(t["id"] for t in state(c)["tags"] if t["name"] == "Journo")
    p = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    assert api(site, c, f"/m/api/tags/{j}/merge", {"into": j}).status_code == 400
    r = api(site, c, f"/m/api/tags/{j}/merge", {"into": p})
    assert contact(c, cid)["tags"] == ["Press"] and tag_names(c) == ["Press"]
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert sorted(contact(c, cid)["tags"]) == ["Journo", "Press"] and sorted(tag_names(c)) == ["Journo", "Press"]
    # a contact that only got "Press" because of the merge loses it again on undo
    edit(site, c, cid, {"tags": "Journo"})
    j = next(t["id"] for t in state(c)["tags"] if t["name"] == "Journo")
    p = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    r = api(site, c, f"/m/api/tags/{j}/merge", {"into": p})
    assert contact(c, cid)["tags"] == ["Press"]
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert contact(c, cid)["tags"] == ["Journo"]


def test_undo_merge_refused_when_the_target_tag_changed(site):
    c = site.login("owner@example.com")
    a, b = mkt(site, c, "A"), mkt(site, c, "B")
    r = api(site, c, f"/m/api/tags/{a}/merge", {"into": b})
    api(site, c, f"/m/api/tags/{b}", {"name": "Bee"})
    assert api(site, c, r.json()["undo"]).status_code == 409


# --- limits hold on every path, undo included ----------------------------------------------------

def fill_tags(site, email, n):
    with site.factory() as db:
        u = first_id(db, User, email=email)
        for i in range(n):
            db.add(Tag(user_id=u, name=f"t{i}", name_key=f"t{i}", color="#000000", position=i + 1))
        db.commit()


def test_at_most_100_tags_also_on_a_card_and_when_undoing_a_delete_or_merge(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Gone"})
    gone = next(t["id"] for t in state(c)["tags"] if t["name"] == "Gone")
    d = api(site, c, f"/m/api/tags/{gone}/delete")
    keep = mkt(site, c, "Keep")
    other = mkt(site, c, "Other")
    m = api(site, c, f"/m/api/tags/{other}/merge", {"into": keep})
    fill_tags(site, "owner@example.com", tg.MAX_TAGS - 1)                          # one short of full: Keep + 99
    assert len(state(c)["tags"]) == tg.MAX_TAGS
    assert api(site, c, "/m/api/tags", {"name": "One too many"}).status_code == 400
    assert edit(site, c, cid, {"tags": "Brand new"}).status_code == 422             # a card cannot pass it either
    assert api(site, c, d.json()["undo"]).status_code == 409                         # nor an undo
    assert api(site, c, m.json()["undo"]).status_code == 409
    assert len(state(c)["tags"]) == tg.MAX_TAGS
    assert len(contact(c, cid)["tags"]) == 0


def test_tags_typed_on_a_card_join_your_list_spelt_alike_and_a_long_list_is_refused(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    mkt(site, c, "Press")
    assert edit(site, c, cid, {"tags": "press, PRESS, New one"}).status_code == 200
    assert contact(c, cid)["tags"] == ["Press", "New one"] and tag_names(c) == ["Press", "New one"]
    assert edit(site, c, cid, {"tags": ", ".join(f"tag-number-{i:02d}-xxxxxxxx" for i in range(30))}).status_code == 422


def test_undoing_a_card_edit_never_passes_the_tag_limit(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Old"})
    r = edit(site, c, cid, {"tags": "Newer"})                       # undo of this would bring "Old" back
    old = next(t["id"] for t in state(c)["tags"] if t["name"] == "Old")
    api(site, c, f"/m/api/tags/{old}/delete")
    with site.factory() as db:
        n = db.scalar(select(text("count(*)")).select_from(Tag).where(Tag.user_id == 1))
    fill_tags(site, "owner@example.com", tg.MAX_TAGS - n)
    assert len(state(c)["tags"]) == tg.MAX_TAGS
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert len(state(c)["tags"]) == tg.MAX_TAGS                      # the restored name found no room and was left off
    assert "Old" not in contact(c, cid)["tags"]


def test_import_and_apps_only_add_tags_while_there_is_room(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    fill_tags(site, "owner@example.com", tg.MAX_TAGS)
    with site.factory() as db:
        s = scope_of(site, db)
        assert s.fit_tags("brand new, t1, T2") == "t1, t2"
        assert s.fit_tags("brand new, t1") == "t1"                                    # known name kept, surplus dropped
        assert first(db, Tag, name="brand new") is None
        assert s._tag_count() == tg.MAX_TAGS


def test_an_existing_free_text_tag_is_registered_when_the_list_is_read(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    with site.factory() as db:
        db.execute(text("update contacts set tags='Zed, alpha' where id=:i"), {"i": cid})
        db.commit()
    assert tag_names(c) == ["alpha", "Zed"]
    assert contact(c, cid)["tags"] == ["Zed", "alpha"]
    assert state(c)["tags"][0]["count"] == 1


# --- category rule: "mail from contacts tagged X" uses your tags ----------------------------------

def test_a_contact_tag_rule_must_name_one_of_your_tags_and_the_picker_lists_them(site):
    c = site.login("owner@example.com")
    cat = mk_category(site, c, "Reporters")
    assert add_rule(site, c, cat, "contact_tag", "Nope").status_code == 400
    mkt(site, c, "Press")
    assert add_rule(site, c, cat, "contact_tag", "PRESS").status_code == 200
    assert c.get("/m/api/categories").json()["tags"] == ["Press"]


# --- contact fields ------------------------------------------------------------------------------

def test_fields_have_types_choices_and_a_limit_of_ten(site):
    c = site.login("owner@example.com")
    ids = [mkf(site, c, f"F{i}") for i in range(tg.MAX_FIELDS)]
    assert api(site, c, "/m/api/contact-fields", {"label": "Eleventh", "type": "text"}).status_code == 400
    assert api(site, c, f"/m/api/contact-fields/{ids[0]}/delete").status_code == 200
    assert api(site, c, "/m/api/contact-fields", {"label": "f1", "type": "text"}).status_code == 400     # label taken
    assert api(site, c, "/m/api/contact-fields", {"label": "X", "type": "nope"}).status_code == 400
    assert api(site, c, "/m/api/contact-fields", {"label": "Pick", "type": "choice", "choices": ""}).status_code == 400
    assert api(site, c, "/m/api/contact-fields", {"label": "Pick", "type": "choice", "choices": ",".join(f"c{i}" for i in range(21))}).status_code == 400
    assert api(site, c, "/m/api/contact-fields", {"label": "Pick", "type": "choice", "choices": "a, b, A"}).status_code == 200
    assert next(f for f in state(c)["fields"] if f["label"] == "Pick")["choices"] == ["a", "b"]


def test_values_are_checked_by_type_and_saved_with_the_card_in_one_undo(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    f = {k: mkf(site, c, k, k.lower() if k != "Pick" else "choice", "red, blue" if k == "Pick" else "")
         for k in ("Text", "Date", "Link", "Phone", "Pick")}
    f_text, f_date, f_link, f_phone, f_pick = (f[k] for k in ("Text", "Date", "Link", "Phone", "Pick"))
    for key, bad in ((f_date, "2026-13-40"), (f_date, "tomorrow"), (f_link, "javascript:alert(1)"), (f_link, "ftp://x.org"),
                     (f_phone, "call me"), (f_pick, "green"), (f_text, "x" * 501)):
        r = edit(site, c, cid, {f"cf_{key}": bad, "notes": "should not be saved"})
        assert r.status_code == 422, (key, bad)
        assert contact(c, cid)["notes"] == "", "a refused field saves nothing from the same form"
    r = edit(site, c, cid, {f"cf_{f_text}": " Hello  there ", f"cf_{f_date}": "2026-11-21", f"cf_{f_link}": "https://x.org/a",
                            f"cf_{f_phone}": "+31 6 1234", f"cf_{f_pick}": "BLUE", "notes": "n"})
    assert r.status_code == 200
    vals = {x["label"]: x["value"] for x in contact(c, cid)["cf"]}
    assert vals == {"Text": "Hello there", "Date": "2026-11-21", "Link": "https://x.org/a", "Phone": "+31 6 1234", "Pick": "blue"}
    assert api(site, c, r.json()["undo"]).status_code == 200
    d = contact(c, cid)
    assert all(x["value"] == "" for x in d["cf"]) and d["notes"] == ""
    assert api(site, c, f"/m/api/contacts/{cid}/edit", {f"cf_{f_text}": ""}).status_code == 200      # empty clears, no row


def test_undo_of_a_value_change_only_touches_what_it_changed_and_refuses_when_newer(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    a, b = mkf(site, c, "A"), mkf(site, c, "B")
    r1 = edit(site, c, cid, {f"cf_{a}": "one"})
    edit(site, c, cid, {f"cf_{b}": "bee"})
    assert api(site, c, r1.json()["undo"]).status_code == 200
    vals = {x["label"]: x["value"] for x in contact(c, cid)["cf"]}
    assert vals == {"A": "", "B": "bee"}                                                              # B survived A's undo
    r2 = edit(site, c, cid, {f"cf_{a}": "two"})
    edit(site, c, cid, {f"cf_{a}": "three"})
    assert api(site, c, r2.json()["undo"]).status_code == 409
    assert {x["label"]: x["value"] for x in contact(c, cid)["cf"]}["A"] == "three"


def test_field_label_choices_column_and_order_changes_undo_and_refuse_when_stale(site):
    c = site.login("owner@example.com")
    a = mkf(site, c, "Role", "choice", "x, y")
    b = mkf(site, c, "Born", "date")
    r = api(site, c, f"/m/api/contact-fields/{a}", {"label": "Job", "choices": "x, y, z", "column": "yes"})
    f = state(c)["fields"][0]
    assert (f["label"], f["choices"], f["column"]) == ("Job", ["x", "y", "z"], True)
    assert api(site, c, r.json()["undo"]).status_code == 200
    f = state(c)["fields"][0]
    assert (f["label"], f["choices"], f["column"]) == ("Role", ["x", "y"], False)
    r = api(site, c, f"/m/api/contact-fields/{a}", {"label": "Job"})
    api(site, c, f"/m/api/contact-fields/{a}", {"label": "Work"})
    assert api(site, c, r.json()["undo"]).status_code == 409
    assert api(site, c, f"/m/api/contact-fields/{b}", {"choices": "no"}).status_code == 400            # only a choice field has choices
    r = api(site, c, f"/m/api/contact-fields/{b}/move", {"direction": "up"})
    assert [f["label"] for f in state(c)["fields"]] == ["Born", "Work"]
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert [f["label"] for f in state(c)["fields"]] == ["Work", "Born"]


def test_deleting_a_field_and_undoing_restores_its_values_but_not_past_the_limit(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    f = mkf(site, c, "Born", "date")
    edit(site, c, cid, {f"cf_{f}": "1990-01-02"})
    d = api(site, c, f"/m/api/contact-fields/{f}/delete")
    assert contact(c, cid)["cf"] == []
    again = mkf(site, c, "Born")
    assert api(site, c, d.json()["undo"]).status_code == 409                                          # label taken
    api(site, c, f"/m/api/contact-fields/{again}/delete")
    for i in range(tg.MAX_FIELDS):
        mkf(site, c, f"Fill{i}")
    assert api(site, c, d.json()["undo"]).status_code == 409                                          # at the limit
    with site.factory() as db:
        for row in db.scalars(select(ContactField).where(ContactField.label.like("Fill%"))):
            db.delete(row)
        db.commit()
    assert api(site, c, d.json()["undo"]).status_code == 200
    assert contact(c, cid)["cf"][0]["value"] == "1990-01-02"


def test_a_new_contact_can_be_made_with_field_values_and_a_bad_one_makes_nothing(site):
    c = site.login("owner@example.com")
    f = mkf(site, c, "Born", "date")
    r = api(site, c, "/m/api/contacts/new", {"name": "Zed", "email": "zed@x.org", f"cf_{f}": "nope"})
    assert r.status_code == 422
    assert all(x["name"] != "Zed" for x in c.get("/m/api/contacts").json()["contacts"])
    r = api(site, c, "/m/api/contacts/new", {"name": "Zed", "email": "zed@x.org", f"cf_{f}": "2000-02-03"})
    assert r.status_code == 200
    assert contact(c, r.json()["id"])["cf"][0]["value"] == "2000-02-03"
    assert api(site, c, r.json()["undo"]).status_code == 200
    with site.factory() as db:
        assert db.scalar(select(ContactFieldValue)) is None                                           # taken back with the contact


def test_a_field_set_as_a_column_comes_with_the_list_and_nothing_else_does(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    f = mkf(site, c, "Born", "date")
    g = mkf(site, c, "Secret")
    edit(site, c, cid, {f"cf_{f}": "1990-01-02", f"cf_{g}": "hidden-from-list"})
    assert c.get("/m/api/contacts").json()["contacts"][0]["cols"] == {}
    api(site, c, f"/m/api/contact-fields/{f}", {"column": "yes"})
    d = c.get("/m/api/contacts").json()
    assert d["contacts"][0]["cols"] == {str(f): "1990-01-02"} and "hidden-from-list" not in json.dumps(d)


def test_merging_contacts_fills_empty_fields_and_undo_removes_only_those(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    other = api(site, c, "/m/api/contacts/new", {"name": "Pat Two", "email": "pat2@x.org"}).json()["id"]
    a, b = mkf(site, c, "A"), mkf(site, c, "B")
    edit(site, c, cid, {f"cf_{a}": "keep-a"})
    edit(site, c, other, {f"cf_{a}": "other-a", f"cf_{b}": "other-b"})
    m = api(site, c, f"/m/api/contacts/{cid}/merge", {"other_id": other})
    assert m.status_code == 200, m.text
    assert {x["label"]: x["value"] for x in contact(c, cid)["cf"]} == {"A": "keep-a", "B": "other-b"}
    assert api(site, c, m.json()["undo"]).status_code == 200
    assert {x["label"]: x["value"] for x in contact(c, cid)["cf"]} == {"A": "keep-a", "B": ""}


# --- tenant isolation: someone else's id is a 404, never a 403 ------------------------------------

def test_someone_elses_tag_field_value_and_undo_are_404(site):
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    t = mkt(site, a, "Mine")
    f = mkf(site, a, "Born", "date")
    u = api(site, a, f"/m/api/tags/{t}", {"name": "Renamed"}).json()["undo"]
    fu = api(site, a, f"/m/api/contact-fields/{f}", {"label": "Birth"}).json()["undo"]
    for url, data in ((f"/m/api/tags/{t}", {"name": "Hacked"}), (f"/m/api/tags/{t}/move", {"direction": "up"}),
                      (f"/m/api/tags/{t}/delete", {}), (f"/m/api/tags/{t}/merge", {"into": t}), (u, {}),
                      (f"/m/api/contact-fields/{f}", {"label": "Hacked"}), (f"/m/api/contact-fields/{f}/move", {"direction": "up"}),
                      (f"/m/api/contact-fields/{f}/delete", {}), (fu, {})):
        assert api(site, b, url, data).status_code == 404, url
    mine = mkt(site, b, "Theirs")
    assert api(site, b, f"/m/api/tags/{mine}/merge", {"into": t}).status_code == 404                  # nor merge into it
    assert state(b)["tags"][0]["name"] == "Theirs" and len(state(b)["tags"]) == 1 and state(b)["fields"] == []
    assert tag_names(a) == ["Renamed"] and state(a)["fields"][0]["label"] == "Birth"


def test_a_field_value_cannot_be_set_through_someone_elses_field_or_contact(site):
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    cid = contact_id(site, a, "a@example.com")
    f = mkf(site, a, "Born", "date")
    assert edit(site, b, cid, {f"cf_{f}": "2000-01-01"}).status_code == 404                          # their contact
    bid_ = api(site, b, "/m/api/contacts/new", {"name": "Mine", "email": "m@x.org"}).json()["id"]
    assert edit(site, b, bid_, {f"cf_{f}": "2000-01-01"}).status_code == 404                         # their contact, my field
    with site.factory() as db:
        assert db.scalar(select(ContactFieldValue)) is None


def test_an_undo_with_a_planted_id_never_reaches_another_users_rows(site):
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    cid = contact_id(site, a, "a@example.com")
    edit(site, a, cid, {"tags": "Press"})
    mine = mkt(site, b, "Press")
    r = api(site, b, f"/m/api/tags/{mine}", {"name": "Media"})
    with site.factory() as db:                                                                        # forge the journal to name A's contact
        e = db.scalar(select(TagEdit).where(TagEdit.id == int(r.json()["undo"].split("/")[-2])))
        j = json.loads(e.before_json)
        j["before"]["contacts"] = [cid]
        e.before_json = json.dumps(j)
        db.commit()
    assert api(site, b, r.json()["undo"]).status_code == 200
    assert contact(a, cid)["tags"] == ["Press"]


# --- CSRF, sign-in, demo --------------------------------------------------------------------------

def test_every_new_post_route_requires_csrf_and_sign_in(site):
    c = site.login("a@example.com")
    t, f = mkt(site, c, "X"), mkf(site, c, "F")
    for path in ("/m/api/tags", f"/m/api/tags/{t}", f"/m/api/tags/{t}/move", f"/m/api/tags/{t}/delete", f"/m/api/tags/{t}/merge",
                 "/m/api/tag-edits/1/undo", "/m/api/contact-fields", f"/m/api/contact-fields/{f}",
                 f"/m/api/contact-fields/{f}/move", f"/m/api/contact-fields/{f}/delete"):
        assert c.post(path, data={"name": "x"}).status_code == 403, path
        assert site.client().post(path, data={"name": "x"}).status_code in (303, 401, 403), path
    assert site.client().get("/m/api/tags").status_code == 303


def test_demo_accounts_are_refused_and_their_rows_go_with_the_nightly_purge(site):
    c = start_demo(site)
    assert c.get("/m/api/tags").status_code == 403
    for path in ("/m/api/tags", "/m/api/contact-fields", "/m/api/tag-edits/1/undo", "/m/api/tags/1/delete"):
        assert site.post(c, path, {"name": "x", "label": "x"}).status_code == 403, path
    with site.factory() as db:                                                                        # rows that exist anyway are purged
        uid = db.scalar(select(User.id).where(User.is_demo.is_(True)))
        db.add(Tag(user_id=uid, name="t", name_key="t", color="#000000", position=1))
        f = ContactField(user_id=uid, label="l", label_key="l", type="text", choices_json="[]", position=1)
        db.add(f)
        db.add(TagEdit(user_id=uid, action="create", target_id=1, before_json="{}"))
        db.commit()
        demo.purge(db, utcnow() + timedelta(days=2))
        assert db.scalar(select(Tag)) is None and db.scalar(select(ContactField)) is None and db.scalar(select(TagEdit)) is None


# --- export, delete-everything --------------------------------------------------------------------

def test_tags_and_fields_are_in_the_export_and_in_delete_everything(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Press"})
    f = mkf(site, c, "Born", "date")
    edit(site, c, cid, {f"cf_{f}": "1990-01-02"})
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    assert "Press" in z.read("tags.csv").decode() and "Born" in z.read("contact_fields.csv").decode()
    assert "1990-01-02" in z.read("address_book.json").decode()
    with site.factory() as db:
        scope_of(site, db).delete_everything()
        for m in (Tag, ContactField, ContactFieldValue, TagEdit):
            assert db.scalar(select(m)) is None, m


# --- sync API and import respect the tag list ------------------------------------------------------

def test_an_app_pushing_contacts_with_tags_gets_them_registered_and_capped(site):
    from .test_syncapi import contact as pushed, make_token, push
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    assert push(site, tok, [pushed(tags=["From app", "other"])]).status_code == 200
    assert tag_names(c) == ["From app", "other"]
    fill_tags(site, "owner@example.com", tg.MAX_TAGS - 2)
    assert push(site, tok, [pushed("c2", email="b@acme.com", tags=["From App", "Surplus tag"])]).status_code == 200
    assert "Surplus tag" not in tag_names(c) and len(state(c)["tags"]) == tg.MAX_TAGS
    with site.factory() as db:
        assert "Surplus tag" not in (getattr(first(db, Contact, external_id="c2"), "tags", None) or "")


def test_an_import_adds_tags_to_your_list_and_keeps_them_within_it(site):
    c = site.login("owner@example.com")
    with site.factory() as db:
        s = scope_of(site, db)
        rec = {"name": "Imp Orted", "emails": ["imp@x.org"], "tags": "Press, Brand New", "phone": "", "links": "",
               "location": "", "notes": "", "org_name": "", "job_title": ""}
        c1 = s._new_contact(rec, "a file", utcnow(), {})
        db.commit()
        assert c1.tags == "Press, Brand New"
    assert sorted(tag_names(c)) == ["Brand New", "Press"]


# --- invariants: no mailbox, no logging, safe client code ------------------------------------------

def test_tags_never_touch_a_mailbox_and_never_log():
    for name in ("tags.py", "tagscope.py"):
        src = (ROOT / "mailroom_web" / name).read_text()
        assert not re.search(r"^\s*(import|from)\s.*(imap|smtp|sender|logging)", src, re.I | re.M), name
        assert "log." not in src and "print(" not in src, name


def test_no_tag_or_field_content_in_logs(site, caplog):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    f = mkf(site, c, "Passport-label-xyz", "text")
    with caplog.at_level("DEBUG"):
        edit(site, c, cid, {"tags": "Secret-tag-xyz", f"cf_{f}": "secret-value-xyz"})
        edit(site, c, cid, {f"cf_{f}": "x" * 600})
        t = next(t["id"] for t in state(c)["tags"])
        api(site, c, f"/m/api/tags/{t}/delete")
    assert "xyz" not in caplog.text


def test_the_scripts_use_no_innerhtml_for_tags_and_the_page_has_no_inline_code(site):
    src = (ROOT / "mailroom_web/static/m/tags.js").read_text()
    assert not re.search(r"\.(innerHTML|outerHTML)\s*[+]?=|insertAdjacentHTML|document\.write|\beval\(", src)
    assert not re.search(r"style=\\?[\"']", src)
    c = site.login("a@example.com")
    html = c.get("/settings").text
    assert "/static/m/tags.js" in html and 'id="tagroot"' in html and 'id="fieldroot"' in html
    assert not re.search(r"<script(?![^>]*\ssrc=)|\sstyle=|\son[a-z]+=\"", html)
    crm = (ROOT / "mailroom_web/static/m/crm.js").read_text()
    assert "esc(f.label)" in crm and "esc(tagColor(t))" in crm                                         # labels and colours are escaped


def test_a_markup_label_or_tag_is_text_everywhere(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    mkt(site, c, "<img src=x onerror=alert(1)>")
    mkf(site, c, "<b>Born</b>")
    html = c.get("/settings").text + c.get("/m/crm").text
    assert "<img src=x" not in html and "<b>Born</b>" not in html
    assert contact(c, cid)["cf"][0]["label"] == "<b>Born</b>"            # data, rendered with esc()/textContent by the scripts


# --- speed: long input is refused before any pattern runs -------------------------------------------

def test_huge_values_are_refused_fast(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    f = mkf(site, c, "Site", "link")
    t0 = time.time()
    for bad in ("https://" + "a" * 5000, "https://a." + "." * 4000, "x" * 2001):
        assert edit(site, c, cid, {f"cf_{f}": bad}).status_code == 422
    assert api(site, c, "/m/api/contact-fields", {"label": "x" * 5000, "type": "text"}).status_code == 400
    assert api(site, c, "/m/api/contact-fields", {"label": "ok", "type": "choice", "choices": "a," * 5000}).status_code == 400
    assert time.time() - t0 < 3


# --- the migration, both ways ------------------------------------------------------------------------

def test_migration_turns_free_text_tags_into_managed_tags_losslessly_and_downgrades(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = alembic_cfg(url)
    command.upgrade(cfg, "0012")
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text("insert into users (id, email, created_at) values (1, 'a@example.com', '2026-01-01 00:00:00'), (2, 'b@example.com', '2026-01-01 00:00:00'), (3, 'c@example.com', '2026-01-01 00:00:00')"))
        for i, (uid, tags) in enumerate(((1, "Press, music"), (1, "press,  Zed"), (2, "Press"), (2, ""), (3, ""))):
            conn.execute(text("insert into contacts (user_id, name, kind, email, org_name, job_title, phone, links, location, tags, notes, follow_up, msg_in, msg_out, hidden, source, created_at, updated_at, imported_from, confirmed) "
                              "values (:u, 'n', 'person', :e, '', '', '', '', '', :t, '', '', 0, 0, 0, 'mail', '2026-01-01 00:00:00', '2026-01-01 00:00:00', '', 0)"),
                         {"u": uid, "e": f"x{i}@x.org", "t": tags})
        conn.execute(text("insert into categories (id, user_id, key, name, color, position, note, hidden, kind) values (50, 3, null, 'Rep', '#000000', 1, '', 0, 'normal')"))
        conn.execute(text("insert into category_rules (user_id, category_id, position, field, value) values (3, 50, 0, 'contact_tag', 'Reporters')"))
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        rows = conn.execute(text("select user_id, name, position, color from tags order by user_id, position")).all()
        assert [(r[0], r[1], r[2]) for r in rows] == [(1, "music", 1), (1, "Press", 2), (1, "Zed", 3), (2, "Press", 1), (3, "Reporters", 1)]
        assert rows[0][3] == tg.default_color("music")                       # the colour the Pipeline always gave it
        assert [r[0] for r in conn.execute(text("select tags from contacts order by id"))] == ["Press, music", "press,  Zed", "Press", "", ""]   # untouched
        names = set(inspect(conn).get_table_names())
        assert {"tags", "contact_fields", "contact_field_values", "tag_edits"} <= names
    command.downgrade(cfg, "0012")
    with eng.connect() as conn:
        assert not ({"tags", "contact_fields", "contact_field_values", "tag_edits"} & set(inspect(conn).get_table_names()))
        assert [r[0] for r in conn.execute(text("select tags from contacts order by id"))] == ["Press, music", "press,  Zed", "Press", "", ""]
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        assert conn.execute(text("select count(*) from tags")).scalar() == 5
    eng.dispose()


def test_default_colour_matches_the_pages_old_hash():
    def js(tag):                       # the formula the Pipeline script used
        h = 0
        for ch in tag.encode("utf-16-le")[::2]:
            h = (h * 31 + ch) % 360
        return h
    for name in ("Press", "music", "Zed", "VIP"):
        assert tg.js_hue(name) == js(name)
        assert re.fullmatch(r"#[0-9a-f]{6}", tg.default_color(name))


# --- review fixes: web edits count, all-or-nothing text, exact undo, stale ids ------------------------
def _contact_row(site, cid):
    with site.factory() as db:
        c = db.get(Contact, cid)
        return c.tags, c.updated_at


def test_tag_rename_delete_merge_and_their_undo_bump_updated_at(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Press, VIP"})
    with site.factory() as db:
        db.get(Contact, cid).updated_at = utcnow() - timedelta(days=2)
        db.commit()
    stamp = lambda: _contact_row(site, cid)[1]
    press = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    vip = next(t["id"] for t in state(c)["tags"] if t["name"] == "VIP")
    old = stamp()
    r = api(site, c, f"/m/api/tags/{press}", {"name": "Media"})
    s1 = stamp(); assert s1 > old
    api(site, c, r.json()["undo"]); s2 = stamp(); assert s2 > s1
    r = api(site, c, f"/m/api/tags/{vip}/delete")
    s3 = stamp(); assert s3 > s2
    api(site, c, r.json()["undo"]); s4 = stamp(); assert s4 > s3
    r = api(site, c, f"/m/api/tags/{vip}/merge", {"into": press})
    s5 = stamp(); assert s5 > s4


def test_rename_that_does_not_fit_is_refused_whole_and_undo_is_exact(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    names = ["ab"] + [("n%02d" % i) + "x" * 37 for i in range(11)]  # 464 characters; "ab" grown to 40 would not fit
    with site.factory() as db:
        db.get(Contact, cid).tags = ", ".join(names)
        db.commit()
    ids = {t["name"]: t["id"] for t in state(c)["tags"]}
    before = _contact_row(site, cid)[0]
    r = api(site, c, f"/m/api/tags/{ids[names[0]]}", {"name": "Z" * 40})
    assert r.status_code == 409 and "1 contact" in r.text
    assert _contact_row(site, cid)[0] == before and names[0] in tag_names(c)
    r = api(site, c, f"/m/api/tags/{ids[names[0]]}", {"name": "ok"})            # shorter: fine, and undo is exact
    assert r.status_code == 200
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert _contact_row(site, cid)[0] == before


def test_undo_rename_covers_contacts_tagged_with_the_new_name_since(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    edit(site, c, cid, {"tags": "Press"})
    press = next(t["id"] for t in state(c)["tags"] if t["name"] == "Press")
    r = api(site, c, f"/m/api/tags/{press}", {"name": "Media"})
    edit(site, c, cid, {"tags": "Media, Extra"})                                   # changed since
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert sorted(contact(c, cid)["tags"]) == ["Extra", "Press"] and "Media" not in tag_names(c)


def test_undo_values_survives_a_deleted_other_field_and_link_must_be_https(site):
    c = site.login("owner@example.com")
    cid = contact_id(site, c)
    a, b = mkf(site, c, "Alpha"), mkf(site, c, "Beta")
    with site.factory() as db:
        sc = scope_of(site, db)
        e = sc.set_field_values(cid, {a: "x", b: "y"})
        eid = e.id
    api(site, c, f"/m/api/contact-fields/{b}/delete")
    with site.factory() as db:
        sc = scope_of(site, db)
        sc.undo_tag_edit(eid)
        assert sc.field_values(cid).get(a) != "x"
    assert tg.clean_value("link", [], "https://a.example/x") == "https://a.example/x"
    try:
        tg.clean_value("link", [], "http://a.example/x")
        assert False
    except ValueError:
        pass


def test_undo_by_id_refuses_a_row_that_is_not_the_recorded_one(site):
    c = site.login("owner@example.com")
    t = mkt(site, c, "Temp")
    r = api(site, c, "/m/api/tags", {"name": "Second"})
    undo_create = r.json()["undo"]
    sid = r.json()["id"]
    with site.factory() as db:
        db.get(Tag, sid).name = "Imposter"
        db.get(Tag, sid).name_key = "imposter"
        db.commit()
    assert api(site, c, undo_create).status_code == 409
    assert "Imposter" in tag_names(c)


def test_tags_js_queues_a_second_edit_and_keeps_unsent_text():
    js = (ROOT / "mailroom_web/static/m/tags.js").read_text()
    assert "queue.push" in js and "saveDrafts" in js and "restoreDrafts" in js


def test_mac_five_disciplines_are_only_an_offer_in_settings():
    """Invariant 32: a new account starts with no tags; the Mac's five are one click in Settings and only add."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    js = (root / "mailroom_web/static/m/tags.js").read_text()
    assert 'MAC_FIVE = ["music", "pr", "pr_co", "web3", "regen"]' in js and "Add five starter disciplines" in js
    assert "Your own tags stay exactly as they are." in js
    from mailroom_web import tags as tg
    assert tg.MAC_DISCIPLINES == ("music", "pr", "pr_co", "web3", "regen")
    assert "new_account_defaults" not in (root / "mailroom_web/auth.py").read_text()
