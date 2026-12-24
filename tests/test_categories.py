"""Slice 43: your own categories. Sorting only; tenant-scoped; every change undoable; starter set = today's piles."""
import json
import re
import time
from datetime import timedelta
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, select, text

from mailroom_web import categories as cm, classify, today
from mailroom_web.digest import Row
from mailroom_web.models import Category, CategoryEdit, CategoryRule, Contact, ContactEmail, PileRule, User, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import first, first_id, make_mailbox, rows, the
from .test_demo import start_demo
from .test_hosting import alembic_cfg
from .test_today import add as _add, build


def add(site, u, mb, addr, days, subject="s", **kw):
    """List mail, so it is not "waiting on you" and shows in a category (person mail that waits is Needs you)."""
    kw.setdefault("bulk", True)
    return _add(site, u, mb, addr, days, subject, **kw)

ROOT = Path(__file__).resolve().parents[1]


def scope_of(site, db, email="owner@example.com"):
    user = first(db, User, email=email)
    return TenantScope(db, user, site.settings, site.box)


def api(site, c, url, data=None):
    return site.post(c, url, data or {})


def cats(c):
    return c.get("/m/api/categories").json()["categories"]


def by_name(c, name):
    return next(x for x in cats(c) if x["name"] == name)


def setup(site, email="owner@example.com"):
    c = site.login(email)
    u, mb = make_mailbox(site, email=email)
    return c, u, mb


# --- the starter set: nothing changes for anyone who never edits -------------------------

def test_a_new_user_gets_todays_piles_as_the_starter_set(site):
    # Simple start a15: a NEW account's set leaves Music industry out (it comes with the Music & creative set).
    c = site.login("owner@example.com")
    got = cats(c)
    assert [x["bid"] for x in got] == ["needsyou", "money", "security", "events", "product", "people", "newsletters", "other"]
    assert [x["kind"] for x in got] == ["needs_you", "normal", "normal", "normal", "normal", "normal", "normal", "catch_all"]
    assert got[1]["name"] == "Money & admin" and got[1]["color"] == "#f5c563"
    # a second read does not seed twice
    assert len(cats(c)) == 8


def test_an_account_made_before_simple_start_keeps_the_full_starter_set(site):
    from .helpers import old_account
    c = old_account(site, "old@example.com")
    got = cats(c)
    assert [x["bid"] for x in got] == ["needsyou", "money", "security", "events", "music", "product", "people", "newsletters", "other"]
    assert len(cats(c)) == 9


def test_starter_sorting_is_exactly_the_old_classifier(site):
    c, u, mb = setup(site)
    samples = [("a@x.org", "hello", False), ("news@x.org", "weekly", True), ("noreply@x.org", "x", False),
               ("b@x.org", "Your invoice", False), ("b@x.org", "invoice from a newsletter", True),
               ("sec@x.org", "New login attempt", False), ("e@x.org", "You're invited", False),
               ("noreply@x.org", "Security alert", False), ("c@x.org", "Webinar registration", True),
               ("d@x.org", "Payment overdue: security alert", False), ("alerts@x.org", "invoice", False),
               ("f@x.org", "", False), ("g@x.org", "Rechnung 123", False), ("h@x.org", "Tax return", True)]
    with site.factory() as db:
        sorter = scope_of(site, db).sorter()
        seen = set()
        for addr, subj, bulk in samples:
            bucket, _ = classify.classify(addr, subj, "", bulk)
            row = Row(1, "", "", addr, subj, None, False, bucket, "", "", bulk=bulk)
            assert sorter.bucket_for(row) == classify.pile_for(bucket), (addr, subj)
            seen.add(sorter.bucket_for(row))
        assert seen == {"people", "money", "security", "events", "newsletters", "other"}


def test_existing_pile_corrections_still_apply_by_old_key(site):
    c, u, mb = setup(site)
    add(site, u, mb, "shop@x.org", 2, "hello")
    with site.factory() as db:
        db.add(PileRule(user_id=u, address="shop@x.org", pile="money"))
        db.commit()
    data = build(site)
    assert [r.from_addr for r in data["pile_rows"]["money"]] == ["shop@x.org"]


# --- rules --------------------------------------------------------------------------------

def mk(site, c, name):
    r = api(site, c, "/m/api/categories", {"name": name, "color": "#38bdf8"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def rule(site, c, cid, field, value):
    r = api(site, c, f"/m/api/categories/{cid}/rules", {"field": field, "value": value})
    return r


def test_each_kind_of_rule_sorts_and_first_match_wins_in_position_order(site):
    c, u, mb = setup(site)
    clients = mk(site, c, "Clients")
    school = mk(site, c, "School")          # a new category goes to the top, so School is above Clients
    assert rule(site, c, clients, "from_domain", "@Client.example").status_code == 200
    assert rule(site, c, clients, "subject_contains", "Quote").status_code == 200
    assert rule(site, c, school, "from_address", "teacher@school.example").status_code == 200
    assert rule(site, c, school, "from_domain", "client.example").status_code == 200     # also matches: School is first
    assert rule(site, c, school, "to_address", "kid@example.com").status_code == 200
    add(site, u, mb, "pm@sub.client.example", 1, "hi")
    add(site, u, mb, "teacher@school.example", 1, "hi")
    add(site, u, mb, "x@y.org", 1, "A QUOTE for you")
    add(site, u, mb, "x@y.org", 1, "plain", to="kid@example.com")
    add(site, u, mb, "x@y.org", 1, "plain two")
    rows = build(site)["pile_rows"]
    name = lambda b: sorted((r.from_addr, r.subject) for r in rows.get(b, []))
    assert name(f"c{clients}") == [("x@y.org", "A QUOTE for you")]
    assert name(f"c{school}") == [("pm@sub.client.example", "hi"), ("teacher@school.example", "hi"), ("x@y.org", "plain")]
    assert name("newsletters") == [("x@y.org", "plain two")]
    # moving Clients above School changes which one wins for the shared domain, at once
    api(site, c, f"/m/api/categories/{clients}/move", {"direction": "up"})
    rows = build(site)["pile_rows"]
    assert sorted(r.from_addr for r in rows[f"c{clients}"]) == ["pm@sub.client.example", "x@y.org"]


def test_mailbox_list_mail_preview_and_contact_tag_rules(site):
    c, u, mb = setup(site)
    from mailroom_web.models import Message
    a = mk(site, c, "A")
    assert rule(site, c, a, "mailbox", str(mb)).status_code == 200
    add(site, u, mb, "x@y.org", 1, "in mailbox")
    assert [r.subject for r in build(site)["pile_rows"][f"c{a}"]] == ["in mailbox"]
    api(site, c, f"/m/api/category-rules/{by_name(c, 'A')['rules'][0]['id']}/delete")
    b = mk(site, c, "B")
    rule(site, c, b, "list_mail", "yes")
    rule(site, c, b, "preview_contains", "Ünïcode")
    rule(site, c, b, "contact_tag", "press")
    mid1 = add(site, u, mb, "l@y.org", 1, "listy", bulk=True)
    mid2 = add(site, u, mb, "p@y.org", 1, "has preview")
    mid3 = add(site, u, mb, "t@y.org", 1, "tagged")
    with site.factory() as db:
        db.get(Message, mid2).preview = "some ÜNÏCODE here"
        ct = Contact(user_id=u, name="T", email="t@y.org", tags="Press, other")
        db.add(ct)
        db.flush()
        db.add(ContactEmail(user_id=u, contact_id=ct.id, email="t@y.org"))
        db.commit()
    assert sorted(r.subject for r in build(site)["pile_rows"][f"c{b}"]) == ["has preview", "in mailbox", "listy", "tagged"]


def test_smart_rule_and_regex_characters_are_plain_text(site):
    c, u, mb = setup(site)
    a = mk(site, c, "Dots")
    rule(site, c, a, "subject_contains", "a.*b")
    add(site, u, mb, "x@y.org", 1, "aXXb")
    add(site, u, mb, "x@y.org", 1, "an a.*b literal")
    assert [r.subject for r in build(site)["pile_rows"][f"c{a}"]] == ["an a.*b literal"]


def test_a_mailbox_rule_for_someone_elses_mailbox_is_a_404(site):
    c, u, mb = setup(site)
    other = site.login("other@example.com")
    _, omb = make_mailbox(site, email="other@example.com", username="o@example.com")
    cid = mk(site, c, "A")
    assert rule(site, c, cid, "mailbox", str(omb)).status_code == 404


def test_rule_validation_and_limits(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "A")
    for field, value in (("from_address", "not an address"), ("from_domain", "nodot"), ("subject_contains", "x"),
                         ("list_mail", "maybe"), ("smart", "weather"), ("regex", ".*"), ("contact_tag", "a,b")):
        r = rule(site, c, cid, field, value)
        assert r.status_code == 400 and r.json()["ok"] is False, (field, value)
    assert rule(site, c, cid, "subject_contains", "hello").status_code == 200
    assert rule(site, c, cid, "subject_contains", "hello").status_code == 400          # duplicate
    # needs-you and the catch-all have no rules of their own
    first = cats(c)[0]["id"]
    assert rule(site, c, first, "subject_contains", "hello").status_code == 400
    # 30 categories at most (8 starter for a new account + 22 more)
    for i in range(21):
        mk(site, c, f"Cat {i}")
    assert api(site, c, "/m/api/categories", {"name": "One too many"}).status_code == 400
    # 300 rules at most
    with site.factory() as db:
        for i in range(299):
            db.add(CategoryRule(user_id=u, category_id=cid, position=100 + i, field="subject_contains", value=f"w{i}"))
        db.commit()
    assert rule(site, c, cid, "subject_contains", "one more").status_code == 400


def test_name_color_and_note_limits_and_duplicates(site):
    c, u, mb = setup(site)
    assert api(site, c, "/m/api/categories", {"name": "  "}).status_code == 400
    assert api(site, c, "/m/api/categories", {"name": "x" * 61}).status_code == 400
    assert api(site, c, "/m/api/categories", {"name": "Ok", "color": "red"}).status_code == 400
    assert api(site, c, "/m/api/categories", {"name": "Ok", "note": "n" * 201}).status_code == 400
    assert api(site, c, "/m/api/categories", {"name": "ok"}).status_code == 200
    assert api(site, c, "/m/api/categories", {"name": "OK"}).status_code == 400          # same name, any case


def test_sorting_5000_messages_stays_fast():
    rules = [CategoryRule(id=i, user_id=1, category_id=2 + i % 20, position=i, field="subject_contains", value=f"word{i}")
             for i in range(300)]
    cs = [Category(id=1, user_id=1, key="needsyou", name="N", kind="needs_you", position=0)]
    cs += [Category(id=2 + i, user_id=1, name=f"C{i}", kind="normal", position=1 + i) for i in range(20)]
    cs += [Category(id=99, user_id=1, key="other", name="O", kind="catch_all", position=50)]
    s = cm.Sorter(cs, rules, {}, {})
    rows = [Row(i, "", "", f"a{i}@d{i % 50}.example", f"subject number {i} nothing", None, False, "people", "", "",
                preview="x" * 200) for i in range(5000)]
    took = []
    for _ in range(3):                                     # best of three goes, in processor time: other work does not count
        t = time.process_time()
        for r in rows:
            s.bucket_for(r)
        took.append(time.process_time() - t)
        if took[-1] < 0.2:
            return
    raise AssertionError(f"sorting 5000 messages took {min(took):.3f} s of processor time at best (limit 0.2 s). The "
                         "margin is small (about 0.18 s alone on a cloud machine) and a fully busy machine goes over it: "
                         "run this test by itself before believing it is the code.")


# --- editing and undo ------------------------------------------------------------------------

def test_create_rename_recolour_hide_move_delete_each_undo(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "Clients")
    undo = lambda url: api(site, c, url).status_code
    r = api(site, c, "/m/api/categories", {"name": "Temp"})
    assert undo(r.json()["undo"]) == 200 and "Temp" not in [x["name"] for x in cats(c)]
    assert undo(r.json()["undo"]) == 409                                                 # only once
    r = api(site, c, f"/m/api/categories/{cid}", {"name": "Customers"})
    assert by_name(c, "Customers")["id"] == cid
    assert undo(r.json()["undo"]) == 200 and by_name(c, "Clients")["id"] == cid
    r = api(site, c, f"/m/api/categories/{cid}", {"hidden": "yes", "color": "#ff0000"})
    assert by_name(c, "Clients")["hidden"] is True
    undo(r.json()["undo"])
    assert by_name(c, "Clients")["hidden"] is False and by_name(c, "Clients")["color"] == "#38bdf8"
    other = mk(site, c, "Other")                      # new ones go to the top
    names = lambda: [x["name"] for x in cats(c)]
    assert names().index("Other") < names().index("Clients")
    r = api(site, c, f"/m/api/categories/{other}/move", {"direction": "down"})
    assert names().index("Other") > names().index("Clients")
    undo(r.json()["undo"])
    assert names().index("Other") < names().index("Clients")


def test_undo_changes_only_the_fields_that_change_touched(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "Clients")
    first = api(site, c, f"/m/api/categories/{cid}", {"name": "Customers"})
    api(site, c, f"/m/api/categories/{cid}", {"color": "#ff0000"})
    assert api(site, c, first.json()["undo"]).status_code == 200
    now = next(x for x in cats(c) if x["id"] == cid)
    assert now["name"] == "Clients" and now["color"] == "#ff0000"          # the later colour edit survives


def test_deleting_a_category_with_rules_and_corrections_undoes_completely(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "Clients")
    rule(site, c, cid, "from_domain", "client.example")
    rule(site, c, cid, "subject_contains", "quote")
    mid = add(site, u, mb, "boss@elsewhere.org", 1, "hello")
    api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{cid}"})
    assert [r.from_addr for r in build(site)["pile_rows"][f"c{cid}"]] == ["boss@elsewhere.org"]
    r = api(site, c, f"/m/api/categories/{cid}/delete")
    assert r.status_code == 200 and "Clients" not in [x["name"] for x in cats(c)]
    assert [x.from_addr for x in build(site)["pile_rows"]["newsletters"]] == ["boss@elsewhere.org"]     # sorted by what is left
    with site.factory() as db:
        assert first(db, PileRule, address="boss@elsewhere.org") is None
    assert api(site, c, r.json()["undo"]).status_code == 200
    back = by_name(c, "Clients")
    assert [x["text"] for x in back["rules"]] == ["Sender's domain is client.example", "Subject contains quote"]
    assert [x.from_addr for x in build(site)["pile_rows"][f"c{cid}"]] == ["boss@elsewhere.org"]


def test_needs_you_and_catch_all_cannot_be_deleted_or_moved_but_can_be_renamed(site):
    c, u, mb = setup(site)
    first, last = cats(c)[0], cats(c)[-1]
    for x in (first, last):
        assert api(site, c, f"/m/api/categories/{x['id']}/delete").status_code == 400
        assert api(site, c, f"/m/api/categories/{x['id']}/move", {"direction": "up"}).status_code == 400
        assert api(site, c, f"/m/api/categories/{x['id']}", {"name": x["name"] + " 2", "color": "#123456"}).status_code == 200
    assert api(site, c, f"/m/api/categories/{first['id']}", {"hidden": "yes"}).status_code == 400
    assert cats(c)[0]["name"].endswith("2") and cats(c)[-1]["kind"] == "catch_all"
    assert "Needs you 2" == next(b for b in c.get("/m/api/digest").json()["buckets"])["name"]


def test_rule_delete_undo_and_rule_add_undo(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "A")
    r = rule(site, c, cid, "from_domain", "a.example")
    assert api(site, c, r.json()["undo"]).status_code == 200 and by_name(c, "A")["rules"] == []
    r = rule(site, c, cid, "from_domain", "a.example")
    d = api(site, c, f"/m/api/category-rules/{r.json()['id']}/delete")
    assert by_name(c, "A")["rules"] == [] and api(site, c, d.json()["undo"]).status_code == 200
    assert len(by_name(c, "A")["rules"]) == 1


def test_hidden_category_leaves_today_but_its_mail_is_not_lost(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "Quiet")
    rule(site, c, cid, "from_domain", "quiet.example")
    add(site, u, mb, "a@quiet.example", 1, "shh")
    ids = lambda: [b["id"] for b in c.get("/m/api/digest").json()["buckets"]]
    assert f"c{cid}" in ids()
    api(site, c, f"/m/api/categories/{cid}", {"hidden": "yes"})
    d = c.get("/m/api/digest").json()
    assert f"c{cid}" not in ids() and d["hidden_count"] == 1 and d["total"] == 0
    assert f"c{cid}" not in today.summary_text({}, {})                  # nothing to say about it


# --- "wrong category" learns a correction, undoable and user-scoped ------------------------------

def test_wrong_category_learns_and_undo_restores_the_previous_correction(site):
    c, u, mb = setup(site)
    mid = add(site, u, mb, "who@x.org", 1, "hi")
    one = mk(site, c, "One")
    two = mk(site, c, "Two")
    r1 = api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{one}"})
    assert r1.json()["name"] == "One"
    r2 = api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{two}"})
    assert [x.from_addr for x in build(site)["pile_rows"][f"c{two}"]] == ["who@x.org"]
    assert api(site, c, r2.json()["undo"]).status_code == 200                          # back to One, not to nothing
    assert [x.from_addr for x in build(site)["pile_rows"][f"c{one}"]] == ["who@x.org"]
    assert api(site, c, r1.json()["undo"]).status_code == 200
    assert [x.from_addr for x in build(site)["pile_rows"]["newsletters"]] == ["who@x.org"]
    # the Settings list names the category, not an id
    api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{one}"})
    assert "goes in One" in c.get("/settings").text


def test_wrong_category_cannot_target_another_users_category_or_message(site):
    c, u, mb = setup(site)
    mid = add(site, u, mb, "who@x.org", 1, "hi")
    other = site.login("other@example.com")
    ocid = mk(site, other, "Theirs")
    assert api(site, c, f"/m/api/messages/{mid}/pile", {"pile": "needsyou"}).status_code == 200   # the Mac files mail into Needs you too
    assert api(site, c, f"/m/api/messages/{mid}/pile", {"pile": "money", "reach": "nonsense"}).status_code == 400
    assert api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{ocid}"}).status_code == 404
    assert api(site, other, f"/m/api/messages/{mid}/pile", {"pile": "money"}).status_code == 404


# --- tenant isolation -----------------------------------------------------------------------------

def test_someone_elses_category_rule_and_undo_are_404_never_403(site):
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    cid = mk(site, a, "Mine")
    r = rule(site, a, cid, "from_domain", "mine.example")
    d = api(site, a, f"/m/api/categories/{cid}", {"name": "Renamed"})
    for url, data in ((f"/m/api/categories/{cid}", {"name": "Hacked"}), (f"/m/api/categories/{cid}/move", {"direction": "up"}),
                      (f"/m/api/categories/{cid}/delete", {}), (f"/m/api/categories/{cid}/rules", {"field": "smart", "value": "money"}),
                      (f"/m/api/category-rules/{r.json()['id']}/delete", {}), (d.json()["undo"], {})):
        assert api(site, b, url, data).status_code == 404, url
    assert by_name(a, "Renamed")["rules"][0]["value"] == "mine.example"
    assert "Mine" not in [x["name"] for x in cats(b)] and "Renamed" not in [x["name"] for x in cats(b)]
    assert "mine.example" not in b.get("/settings").text


def test_every_new_post_route_requires_csrf_and_sign_in(site):
    c = site.login("a@example.com")
    cid = mk(site, c, "X")
    for path in ("/m/api/categories", f"/m/api/categories/{cid}", f"/m/api/categories/{cid}/move", f"/m/api/categories/{cid}/delete",
                 f"/m/api/categories/{cid}/rules", "/m/api/category-rules/1/delete", "/m/api/category-edits/1/undo"):
        assert c.post(path, data={"name": "x"}).status_code == 403, path
        assert site.client().post(path, data={"name": "x"}).status_code in (303, 401, 403), path
    assert site.client().get("/m/api/categories").status_code == 303


# --- demo, export, delete -------------------------------------------------------------------------

def test_demo_can_try_categories_but_not_the_settings_page(site):
    c = start_demo(site)
    r = site.post(c, "/m/api/categories", {"name": "Try", "color": "#38bdf8"})
    assert r.status_code == 200
    assert c.get("/m/api/categories").status_code == 200
    assert api(site, c, r.json()["undo"]).status_code == 200
    assert c.get("/settings").status_code == 403
    assert c.get("/data").status_code == 403
    from mailroom_web import demo
    with site.factory() as db:
        demo.purge(db, utcnow() + timedelta(days=2))
        assert db.scalar(select(Category)) is None and db.scalar(select(CategoryRule)) is None and db.scalar(select(CategoryEdit)) is None


def test_categories_are_in_the_export_and_in_delete_everything(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "Clients")
    rule(site, c, cid, "from_domain", "client.example")
    import io, zipfile
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    assert "Clients" in z.read("categories.csv").decode() and "client.example" in z.read("categories.json").decode()
    with site.factory() as db:
        scope_of(site, db).delete_everything()
        assert db.scalar(select(Category)) is None and db.scalar(select(CategoryRule)) is None and db.scalar(select(CategoryEdit)) is None


# --- invariants: sorting only, no content logged, client code is safe ------------------------------

def test_categories_never_touch_a_mailbox_and_never_log():
    for name in ("categories.py", "categoryscope.py"):
        src = (ROOT / "mailroom_web" / name).read_text()
        assert not re.search(r"^\s*(import|from)\s.*(imap|smtp|sender|logging)", src, re.I | re.M), name
        assert "log." not in src and "print(" not in src, name


def test_no_mail_content_in_logs_when_sorting(site, caplog):
    c, u, mb = setup(site)
    cid = mk(site, c, "Secrets")
    rule(site, c, cid, "subject_contains", "hunter2-subject")
    add(site, u, mb, "who@secret.example", 1, "hunter2-subject here")
    with caplog.at_level("DEBUG"):
        c.get("/m/api/digest")
        api(site, c, f"/m/api/categories/{cid}/delete")
    assert "hunter2" not in caplog.text and "secret.example" not in caplog.text


def test_the_scripts_use_no_innerhtml_no_inline_style_and_the_page_has_no_inline_code(site):
    for js in ("categories.js", "digest.js"):
        src = (ROOT / "mailroom_web/static/m" / js).read_text()
        assert not re.search(r"\.(innerHTML|outerHTML)\s*[+]?=|insertAdjacentHTML|document\.write|\beval\(", src)
        assert not re.search(r"style=\\?[\"']", src)
    c = site.login("a@example.com")
    html = c.get("/settings").text
    assert "/static/m/categories.js" in html and 'id="catroot"' in html
    assert not re.search(r"<script(?![^>]*\ssrc=)|\sstyle=|\son[a-z]+=\"", html)


def test_a_name_with_markup_is_stored_as_text_and_escaped_in_pages(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "<img src=x onerror=alert(1)>")
    assert "<img src=x" not in c.get("/settings").text
    mid = add(site, u, mb, "a@x.org", 1, "s")
    api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{cid}"})
    page = c.get(f"/piles/c{cid}").text
    assert "<img src=x" not in page and "&lt;img src=x" in page


# --- the migration, both ways --------------------------------------------------------------------

def test_migration_seeds_existing_users_and_downgrades_cleanly(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    cfg = alembic_cfg(url)
    command.upgrade(cfg, "0011")
    eng = create_engine(url)
    with eng.begin() as conn:
        conn.execute(text("insert into users (id, email, created_at) values (1, 'old@example.com', '2026-01-01 00:00:00'), (2, 'old2@example.com', '2026-01-01 00:00:00')"))
        conn.execute(text("insert into pile_rules (user_id, address, pile, created_at) values (1, 'a@x.org', 'money', '2026-01-01 00:00:00')"))
    command.upgrade(cfg, "head")
    with eng.connect() as conn:
        for uid in (1, 2):
            rows = conn.execute(text("select key, kind, name from categories where user_id=:u order by position"), {"u": uid}).all()
            assert [r[0] for r in rows] == ["needsyou", "money", "security", "events", "people", "newsletters", "other"]
            assert rows[0][1] == "needs_you" and rows[-1][1] == "catch_all"
            smart = conn.execute(text("select r.value from category_rules r join categories c on c.id=r.category_id "
                                      "where r.user_id=:u and c.key='money'"), {"u": uid}).scalars().all()
            assert smart == ["money"]
        assert conn.execute(text("select pile from pile_rules")).scalar() == "money"          # corrections untouched
        conn.execute(text("update pile_rules set pile='c9'"))
        conn.commit()
    command.downgrade(cfg, "0011")
    with eng.connect() as conn:
        names = set(inspect(conn).get_table_names())
        assert not ({"categories", "category_rules", "category_edits"} & names)
        assert conn.execute(text("select pile from pile_rules")).scalar() == "other"           # a custom pile falls back
    command.upgrade(cfg, "head")                                                              # and up again
    with eng.connect() as conn:
        assert conn.execute(text("select count(*) from categories")).scalar() == 14
    eng.dispose()


# --- review fixes: input size, undo guards ------------------------------------------------------

def test_long_rule_values_are_refused_fast_and_big_bodies_are_capped(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "A")
    t0 = time.time()
    for f in ("from_address", "to_address", "from_domain", "subject_contains", "contact_tag", "list_mail"):
        assert rule(site, c, cid, f, "a@" + "a." * 2500).status_code == 400
    assert rule(site, c, cid, "from_address", "x@" + "." * 400).status_code == 400
    assert time.time() - t0 < 2
    assert rule(site, c, cid, "from_address", "ok@sub.example.com").status_code == 200
    assert rule(site, c, cid, "from_address", "bad@nodot").status_code == 400
    assert api(site, c, f"/m/api/categories/{cid}", {"note": "x" * 70000}).status_code == 413


def test_undo_rename_refused_when_name_is_taken_now(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "Old")
    r = api(site, c, f"/m/api/categories/{cid}", {"name": "New"})
    mk(site, c, "Old")
    assert api(site, c, r.json()["undo"]).status_code == 409
    assert by_name(c, "New")["id"] == cid


def test_undo_rule_delete_refuses_duplicates_and_the_rule_limit(site):
    c, u, mb = setup(site)
    cid = mk(site, c, "A")
    r = rule(site, c, cid, "from_domain", "a.example")
    d = api(site, c, f"/m/api/category-rules/{r.json()['id']}/delete")
    rule(site, c, cid, "from_domain", "a.example")
    assert api(site, c, d.json()["undo"]).status_code == 409
    assert len(by_name(c, "A")["rules"]) == 1
    r = rule(site, c, cid, "from_domain", "b.example")
    d = api(site, c, f"/m/api/category-rules/{r.json()['id']}/delete")
    with site.factory() as db:
        for i in range(cm.MAX_RULES):
            db.add(CategoryRule(user_id=u, category_id=cid, position=100 + i, field="subject_contains", value=f"word{i}"))
        db.commit()
    assert api(site, c, d.json()["undo"]).status_code == 409
    # and deleting a category with rules, then undoing at the limit, is refused too
    e = api(site, c, f"/m/api/categories/{cid}/delete")
    other = mk(site, c, "B")
    with site.factory() as db:
        for i in range(cm.MAX_RULES):
            db.add(CategoryRule(user_id=u, category_id=other, position=i, field="subject_contains", value=f"w{i}"))
        db.commit()
    assert api(site, c, e.json()["undo"]).status_code == 409


def test_undo_correction_refused_when_a_newer_one_exists(site):
    c, u, mb = setup(site)
    mid = add(site, u, mb, "who@x.org", 1, "hi")
    one, two = mk(site, c, "One"), mk(site, c, "Two")
    r1 = api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{one}"})
    api(site, c, f"/m/api/messages/{mid}/pile", {"pile": f"c{two}"})
    assert api(site, c, r1.json()["undo"]).status_code == 409
    with site.factory() as db:
        assert first(db, PileRule, user_id=u).pile == f"c{two}"
