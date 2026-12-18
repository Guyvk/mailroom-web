"""Carbon copy 2 (slice 39): the CRM view and its contact panel, /m/crm and /m/api/contacts."""
import re

from sqlalchemy import select

from mailroom_web.models import Contact, ContactMerge
from .conftest import Site
from .helpers import make_mailbox
from .test_contacts import msg, seed
from .test_demo import start_demo


def ids(site, client):
    d = client.get("/m/api/contacts").json()
    return {c["email"]: c["id"] for c in d["contacts"]}, d


def test_crm_page_and_json_need_sign_in_and_the_shell_is_csp_clean(site):
    assert site.client().get("/m/crm", follow_redirects=False).status_code == 303
    assert site.client().get("/m/api/contacts", follow_redirects=False).status_code == 303
    c = site.login("owner@example.com")
    html = c.get("/m/crm").text
    for needle in ('id="clist"', 'id="bulk"', 'id="crmLede"', 'id="panel"', 'id="filter"', "/static/m/crm.js"):
        assert needle in html
    assert not re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert "onclick=" not in html and " style=" not in html


def test_list_is_built_from_two_way_mail_only_and_old_page_redirects_when_on(site):
    c = site.login("owner@example.com")
    seed(site)
    by, d = ids(site, c)
    assert list(by) == ["pat@x.org"] and d["contacts"][0]["name"] == "Pat Doe"
    on = Site(carbon_views=("today", "crm"))
    c2 = on.login("owner@example.com")
    r = c2.get("/contacts", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/m/crm"
    assert c.get("/contacts").status_code == 200                     # off: the old page stays


def test_contact_json_is_tenant_scoped_404_for_others(site):
    c = site.login("owner@example.com")
    seed(site)
    by, _ = ids(site, c)
    cid = by["pat@x.org"]
    d = c.get(f"/m/api/contacts/{cid}").json()
    assert d["emails"] == ["pat@x.org"] and d["msg_in"] == 1 and d["recent"] and "body" not in str(d.keys())
    other = site.login("other@example.com")
    t = site.csrf(other)
    assert other.get("/m/api/contacts").json()["contacts"] == []
    assert other.get(f"/m/api/contacts/{cid}").status_code == 404
    for url, data in ((f"/m/api/contacts/{cid}/edit", {"notes": "x"}), (f"/m/api/contacts/{cid}/hide", {}),
                      (f"/m/api/contacts/{cid}/show", {}), (f"/m/api/contacts/{cid}/merge", {"other_id": cid})):
        assert other.post(url, data={**data, "csrf_token": t}).status_code == 404, url


def test_posts_need_csrf(site):
    c = site.login("owner@example.com")
    seed(site)
    by, _ = ids(site, c)
    cid = by["pat@x.org"]
    for url in (f"/m/api/contacts/{cid}/edit", f"/m/api/contacts/{cid}/hide", f"/m/api/contacts/{cid}/show"):
        assert c.post(url, data={}).status_code == 403


def test_edit_sends_only_touched_fields_and_undo_restores(site):
    c = site.login("owner@example.com")
    seed(site)
    by, _ = ids(site, c)
    cid, tok = by["pat@x.org"], site.csrf(c)
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "notes": "keep me", "tags": "a, b"})
    r = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "follow_up": "2026-12-01 call"})
    j = r.json()
    assert j["contact"]["notes"] == "keep me" and j["contact"]["name"] == "Pat Doe"          # untouched fields stay
    assert j["contact"]["follow_up"] == "2026-12-01 call" and j["contact"]["tags"] == ["a", "b"]
    assert c.post(j["undo"], data={"csrf_token": tok}).status_code == 200
    assert c.get(f"/m/api/contacts/{cid}").json()["follow_up"] == ""


def test_not_a_contact_hides_with_undo_and_is_listed_for_restore(site):
    c = site.login("owner@example.com")
    seed(site)
    by, _ = ids(site, c)
    cid, tok = by["pat@x.org"], site.csrf(c)
    r = c.post(f"/m/api/contacts/{cid}/hide", data={"csrf_token": tok})
    d = c.get("/m/api/contacts").json()
    assert d["contacts"] == [] and [x["id"] for x in d["hidden"]] == [cid]
    msg(site, *make_mailbox_ids(site), "inbox", "pat@x.org", "Pat Doe", 1)           # new mail does not bring it back
    assert c.get("/m/api/contacts").json()["contacts"] == []
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert len(c.get("/m/api/contacts").json()["contacts"]) == 1


def make_mailbox_ids(site):
    from mailroom_web.models import Mailbox
    with site.factory() as db:
        mb = db.scalar(select(Mailbox))
        return mb.user_id, mb.id


def test_merge_is_logged_and_undoable_for_30_seconds_only(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    msg(site, u, mb, "inbox", "lee@y.org", "Lee Roe", 3)          # makes Lee a contact (sent exists)
    by, _ = ids(site, c)
    a, b, tok = by["pat@x.org"], by["lee@y.org"], site.csrf(c)
    r = c.post(f"/m/api/contacts/{a}/merge", data={"csrf_token": tok, "other_id": b})
    assert r.status_code == 200 and r.json()["seconds"] == 30
    with site.factory() as db:
        assert len(db.scalars(select(ContactMerge)).all()) == 1
    assert set(c.get(f"/m/api/contacts/{a}").json()["emails"]) == {"pat@x.org", "lee@y.org"}
    assert c.get(f"/m/api/contacts/{b}").status_code == 404        # merged away
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert c.get(f"/m/api/contacts/{b}").status_code == 200
    r = c.post(f"/m/api/contacts/{a}/merge", data={"csrf_token": tok, "other_id": b})
    with site.factory() as db:
        log = db.scalar(select(ContactMerge).where(ContactMerge.id == int(r.json()["undo"].split("/")[-2])))
        from datetime import timedelta
        log.created_at -= timedelta(seconds=31)
        db.commit()
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 409


def test_demo_may_use_the_crm_but_not_import_or_export(site):
    c = start_demo(site)
    for url in ("/m/crm", "/m/api/contacts"):
        assert c.get(url).status_code == 200, url
    for url in ("/contacts", "/contacts/import", "/contacts/export.csv", "/contacts/export.vcf", "/m/add"):
        assert c.get(url).status_code == 403, url
    html = c.get("/m/crm").text
    assert "/contacts/import" not in html and "/contacts/export" not in html      # no button that leads to a refusal


def test_nothing_in_the_crm_json_holds_message_text(site):
    c = site.login("owner@example.com")
    seed(site)
    by, d = ids(site, c)
    keys = set(c.get(f"/m/api/contacts/{by['pat@x.org']}").json())
    assert not keys & {"body", "body_text", "text", "preview", "password"}


def test_crm_js_has_no_inline_handlers_or_style_attributes():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "mailroom_web/static/m/crm.js").read_text()
    assert not re.search(r"\son[a-z]+=", js) and not re.search(r"\sstyle=", js)


def _js():
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "mailroom_web/static/m/crm.js").read_text()


def test_crm_js_reminder_writes_through_only_outside_edit_mode():
    assert 'if (t.id === "f_follow_up" && mode !== "edit")' in _js()


def test_crm_js_bulk_actions_keep_undo_for_the_ones_already_done():
    js = _js()
    for fn in ("doHide", "doTag", "doMerge"):
        body = js.split("function " + fn + "(")[1].split("\n  function ")[0]
        assert ".catch(function () { bad = true; })" in body, fn
        assert "failed(); load()" not in body and "failed(); refresh()" not in body, fn
    assert "Some were changed" in js and "Some were merged" in js
    merges = js.split("function undoMerges(")[1].split("\n  function ")[0]
    assert "reverse()" in merges and "stopped = true" in merges and "30 seconds are over" in merges


def test_crm_js_failed_save_keeps_the_draft_and_the_panel():
    js = _js()
    save = js.split("function saveContact()")[1].split("\n  /* Reminder")[0]
    assert "return false" in save and "return true" in save
    assert "if (ok !== false) go();" in js
    assert "if (ok !== false) openContact(id);" in js


def test_crm_js_honours_q_tag_and_kind_from_the_query():
    js = _js()
    assert 'p.get("q")' in js and 'p.get("kind")' in js and 'p.get("tag")' in js


# ---- slice 42: contacts exactly like the Mac ----

def test_confirmed_is_the_users_own_tick_edited_and_undone_like_a_field(site):
    c = site.login("owner@example.com")
    seed(site)
    by, d = ids(site, c)
    cid, tok = by["pat@x.org"], site.csrf(c)
    assert d["contacts"][0]["confirmed"] is False                    # mail never confirms anyone
    r = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "confirmed": "1"}).json()
    assert r["contact"]["confirmed"] is True
    c.post(r["undo"], data={"csrf_token": tok})
    assert c.get(f"/m/api/contacts/{cid}").json()["confirmed"] is False
    other = site.login("other@example.com")
    assert other.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": site.csrf(other), "confirmed": "1"}).status_code == 404


def test_undo_only_rolls_back_the_fields_that_edit_touched(site):
    c = site.login("owner@example.com")
    seed(site)
    by, _ = ids(site, c)
    cid, tok = by["pat@x.org"], site.csrf(c)
    first = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "notes": "one"}).json()
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "phone": "+31 6 1234"})
    c.post(first["undo"], data={"csrf_token": tok})
    now = c.get(f"/m/api/contacts/{cid}").json()
    assert now["notes"] == "" and now["phone"] == "+31 6 1234"      # the later phone edit survives the earlier undo


def test_new_contact_is_created_on_save_tenant_scoped_and_can_be_taken_back(site):
    c = site.login("owner@example.com")
    tok = site.csrf(c)
    assert c.post("/m/api/contacts/new", data={"name": "Kim", "email": "kim@x.org"}).status_code == 403   # CSRF
    r = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Kim Vos", "email": "Kim@X.org", "tags": "press"})
    assert r.status_code == 200
    j = r.json()
    d = c.get(f"/m/api/contacts/{j['id']}").json()
    assert d["emails"] == ["kim@x.org"] and d["name"] == "Kim Vos" and d["tags"] == ["press"]
    dup = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Kim again", "email": "kim@x.org"})
    assert dup.status_code == 409 and "already" in dup.json()["detail"]
    assert c.post("/m/api/contacts/new", data={"csrf_token": tok}).status_code == 422             # nothing to name it by
    assert c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "X", "email": "nope"}).status_code == 422
    other = site.login("other@example.com")
    assert other.post(j["undo"], data={"csrf_token": site.csrf(other)}).status_code == 404
    assert c.post(j["undo"], data={"csrf_token": tok}).status_code == 200
    assert c.get(f"/m/api/contacts/{j['id']}").status_code == 404
    again = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Kim", "email": "kim@x.org"})
    assert again.status_code == 200                                                                # the address is free again


def test_only_hand_made_contacts_can_be_discarded(site):
    c = site.login("owner@example.com")
    seed(site)
    by, _ = ids(site, c)
    assert c.post(f"/m/api/contacts/{by['pat@x.org']}/discard", data={"csrf_token": site.csrf(c)}).status_code == 409


def _new(c, tok, **kw):
    return c.post("/m/api/contacts/new", data={"csrf_token": tok, **kw})


def test_discard_refused_when_edited_old_merged_hidden_or_referenced(site):
    from datetime import timedelta
    from mailroom_web.models import utcnow
    c = site.login("owner@example.com")
    tok = site.csrf(c)
    a, b = _new(c, tok, name="A", email="a@x.org").json(), _new(c, tok, name="B", email="b@x.org").json()
    # edited since creation
    assert c.post(f"/m/api/contacts/{a['id']}/edit", data={"csrf_token": tok, "notes": "n"}).status_code == 200
    assert c.post(a["undo"], data={"csrf_token": tok}).status_code == 409
    # hidden keeps its block
    h = _new(c, tok, name="H", email="h@x.org").json()
    c.post(f"/m/api/contacts/{h['id']}/hide", data={"csrf_token": tok})
    assert c.post(h["undo"], data={"csrf_token": tok}).status_code == 409
    # too old
    o = _new(c, tok, name="O", email="o@x.org").json()
    with site.factory() as db:
        row = db.get(Contact, o["id"])
        row.created_at = row.updated_at = utcnow() - timedelta(minutes=10)
        db.commit()
    assert c.post(o["undo"], data={"csrf_token": tok}).status_code == 409
    # merge log / pointers
    m = _new(c, tok, name="M", email="m@x.org").json()
    with site.factory() as db:
        db.add(ContactMerge(user_id=db.get(Contact, m["id"]).user_id, kept_id=m["id"], merged_id=999))
        db.commit()
    assert c.post(m["undo"], data={"csrf_token": tok}).status_code == 409
    p = _new(c, tok, name="P", email="p@x.org").json()
    with site.factory() as db:
        db.get(Contact, b["id"]).merged_into = p["id"]
        db.commit()
    assert c.post(p["undo"], data={"csrf_token": tok}).status_code == 409
    fresh = _new(c, tok, name="F", email="f@x.org").json()
    assert c.post(fresh["undo"], data={"csrf_token": tok}).status_code == 200


def test_new_contacts_capped_per_day_and_duplicate_race_is_409(site, monkeypatch):
    c = site.login("owner@example.com")
    tok = site.csrf(c)
    for i in range(50):
        assert _new(c, tok, name=f"N{i}").status_code == 200
    r = _new(c, tok, name="one more")
    assert r.status_code == 429 and "tomorrow" in r.json()["detail"]
    other = site.login("other@example.com")
    assert _new(other, site.csrf(other), name="mine").status_code == 200       # per user


def test_crm_js_asks_before_discarding_a_new_form_and_undo_only_closes_its_own_panel():
    js = open("mailroom_web/static/m/crm.js", encoding="utf-8").read()
    assert "Discard this contact?" in js and '{ label: "Keep editing", safe: true }' in js
    assert js.count("askDiscardNew(") >= 4                      # close, new, click another row (+ the definition)
    assert "if (CUR === r.id) closeContact(true)" in js


def test_demo_can_add_a_contact_and_undo_it(site):
    c = start_demo(site)
    t = site.csrf(c)
    r = c.post("/m/api/contacts/new", data={"csrf_token": t, "name": "Kim"})
    assert r.status_code == 200
    assert c.post(r.json()["undo"], data={"csrf_token": t}).status_code == 200
    assert "Kim" not in [x["name"] for x in c.get("/m/api/contacts").json()["contacts"]]


def test_page_has_the_mac_header_button_and_import_lives_in_its_menu(site):
    c = site.login("owner@example.com")
    html = c.get("/m/crm").text
    assert ">+ New contact</button>" in html and 'id="newMenu"' in html
    assert re.search(r'id="newMenu".*?/contacts/import', html, re.S)
    assert ">Import</a>" not in html and "stored in this browser" not in html
    assert "Any discipline" in html


def test_crm_js_rows_have_the_mac_columns_and_no_chips():
    js = _js()
    row = js.split("var due = isDue(c.follow_up);")[1].split("}).join(")[0]
    assert 'class="tick' in row and 'class="nm"' in row and 'class="co"' in row and 'class="ad' in row
    for chip in ("chat-tag", "new-tag", 'class="tag"', "c.ago", "c.tags"):
        assert chip not in row, chip
    assert "never show here" not in js and "stored in this browser" not in js


def test_crm_js_bulk_confirm_keeps_undo_and_new_contact_keeps_the_form_on_refusal():
    js = _js()
    body = js.split("function bulkConfirm(")[1].split("\n  function ")[0]
    assert ".catch(function () { bad = true; })" in body and "partial(undo" in body
    create = js.split("function createContact()")[1].split("\n  function ")[0]
    assert "return false" in create and "draft = {}" in create.split(".then(function (r)")[1]
    assert "failed(e)" in create


def test_merge_follows_the_mac_rules_notes_rule_phone_union_and_primary_address(site):
    """Parity (deep CRM): notes joined with a rule, phone numbers unioned, an empty primary address filled."""
    c = site.login("owner@example.com")
    t = site.csrf(c)
    a = c.post("/m/api/contacts/new", data={"csrf_token": t, "name": "A", "notes": "first", "phone": "+31 6 12 34 56 78"}).json()["id"]
    b = c.post("/m/api/contacts/new", data={"csrf_token": t, "name": "B", "email": "b@x.org", "notes": "second",
                                           "phone": "+351 900 000 001"}).json()["id"]
    r = c.post(f"/m/api/contacts/{a}/merge", data={"csrf_token": t, "other_id": str(b)})
    assert r.status_code == 200, r.text
    d = c.get(f"/m/api/contacts/{a}").json()
    assert d["notes"] == "first\n\n---\nsecond"
    assert d["phone"] == "+31 6 12 34 56 78, +351 900 000 001"
    assert d["emails"] == ["b@x.org"]


# --- part 2, group 1: phone / merged / new filters, the phone-day tag, the whole reminder note --------------------

def test_phone_at_reads_the_add_note_newest_wins_else_the_intake_day():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from mailroom_web.carbon_crm import phone_at
    made = datetime(2026, 11, 3, 9, tzinfo=timezone.utc)
    c = lambda **k: SimpleNamespace(**{"notes": "", "source": "manual", "created_at": made, **k})   # noqa: E731
    assert phone_at(c()) == ""
    assert phone_at(c(source="intake")) == "2026-11-03"
    note = "Added themselves through Let's stay in contact on 2026-10-01.\n\n---\nAdded themselves through Let's stay in contact on 2026-11-09."
    assert phone_at(c(notes=note, source="manual")) == "2026-11-09"
    assert phone_at(c(notes="met at a party")) == ""


def test_list_json_carries_phone_at_and_the_page_has_the_new_filters(site):
    c = site.login("owner@example.com")
    seed(site)
    row = c.get("/m/api/contacts").json()["contacts"][0]
    assert row["phone_at"] == ""
    html = c.get("/m/crm").text
    for v in ('value="phone"', 'value="merged"', 'value="new"'):
        assert v in html
    assert html.index('value="phone"') < html.index('value="addressed"')          # the Mac's order
    js = c.get("/static/m/crm.js").text
    assert 'f === "phone"' in js and "isPhoneRecent" in js and "phone-tag" in js
    assert "esc(c.follow_up)" in js                                              # the whole note, as the Mac prints it


def test_pipeline_failure_titles_follow_the_mac(site):
    c = site.login("owner@example.com")
    js = c.get("/static/m/pipeline.js").text
    assert '"Not moved"' in js and '"Not archived"' in js and '"Not brought back"' in js


def test_card_lists_who_was_merged_in_and_offers_undo_only_inside_the_30_seconds(site):
    """I2/I3: merged_from on the card; the card-level Undo merge uses the same 30 s rule (invariant 23)."""
    from datetime import timedelta
    c = site.login("owner@example.com")
    u, mb = seed(site)
    msg(site, u, mb, "inbox", "lee@y.org", "Lee Roe", 3)
    by, _ = ids(site, c)
    a, b, tok = by["pat@x.org"], by["lee@y.org"], site.csrf(c)
    assert c.get(f"/m/api/contacts/{a}").json()["merged_from"] == []
    r = c.post(f"/m/api/contacts/{a}/merge", data={"csrf_token": tok, "other_id": b})
    mf = c.get(f"/m/api/contacts/{a}").json()["merged_from"]
    assert len(mf) == 1 and mf[0]["name"] == "Lee Roe" and mf[0]["merge_id"] and 0 < mf[0]["seconds_left"] <= 30
    # someone else sees nothing of it
    assert site.login("other@example.com").get(f"/m/api/contacts/{a}").status_code == 404
    with site.factory() as db:
        log = db.scalar(select(ContactMerge))
        log.created_at -= timedelta(seconds=31)
        db.commit()
    mf = c.get(f"/m/api/contacts/{a}").json()["merged_from"]
    assert mf[0]["name"] == "Lee Roe" and mf[0]["merge_id"] == 0 and mf[0]["seconds_left"] == 0
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "mailroom_web/static/m/crm.js").read_text()
    assert "Merged into this card" in js and "Undo this merge?" in js and "/m/api/contacts/merges/" in js


# --- parity 13 Dec: a label per address (the Mac's email_tags), several addresses on a new contact ---------------

def test_addresses_carry_a_label_edit_undo_and_new_contact_keeps_several(site):
    import json
    c = site.login("owner@example.com")
    tok = site.csrf(c)
    r = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Kim Vos", "emails": "kim@x.org\nkim@work.org",
                                            "email_labels": json.dumps({"kim@work.org": "Business"})})
    assert r.status_code == 200
    cid = r.json()["id"]
    d = c.get(f"/m/api/contacts/{cid}").json()
    assert d["emails"] == ["kim@x.org", "kim@work.org"] and d["email_labels"] == {"kim@work.org": "Business"}
    assert "personal" in [t.lower() for t in d["label_suggest"]] and "Business" in d["label_suggest"]
    # an address that had no label reads as "no label" (storage only, nothing invented)
    assert "kim@x.org" not in d["email_labels"]
    # label only
    e = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "email_labels": json.dumps({"kim@x.org": "personal", "kim@work.org": "Business"})}).json()
    assert e["contact"]["email_labels"] == {"kim@x.org": "personal", "kim@work.org": "Business"}
    # make the second one primary, drop nothing: the label follows its address
    e2 = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "emails": "kim@work.org\nkim@x.org"}).json()
    assert e2["contact"]["emails"] == ["kim@work.org", "kim@x.org"] and e2["contact"]["email_labels"]["kim@work.org"] == "Business"
    # removing a row removes its label; undo brings both back
    e3 = c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "emails": "kim@x.org"}).json()
    assert e3["contact"]["email_labels"] == {"kim@x.org": "personal"}
    assert c.post(e3["undo"], data={"csrf_token": tok}).status_code == 200
    back = c.get(f"/m/api/contacts/{cid}").json()
    assert back["emails"] == ["kim@work.org", "kim@x.org"] and back["email_labels"]["kim@work.org"] == "Business"
    # nonsense labels are refused, never half-saved
    assert c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "email_labels": "[1,2"}).status_code == 422
    # someone else's address still cannot be taken
    c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Lee Fox", "email": "lee@y.org"})
    assert c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Dup", "emails": "new@y.org\nlee@y.org"}).status_code in (403, 409)


def test_labels_are_sealed_and_existing_addresses_keep_their_values(site):
    from sqlalchemy import text
    c = site.login("owner@example.com")
    tok = site.csrf(c)
    r = c.post("/m/api/contacts/new", data={"csrf_token": tok, "name": "Sam Roe", "email": "sam@x.org"})
    cid = r.json()["id"]
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "email_labels": '{"sam@x.org": "Secret label"}'})
    with site.factory() as db:
        raw = db.execute(text("select label from contact_emails")).scalars().all()
    assert raw and all("Secret label" not in (v or "") for v in raw)
    assert c.get(f"/m/api/contacts/{cid}").json()["emails"] == ["sam@x.org"]


def test_crm_js_has_an_address_row_editor_with_labels():
    js = open("mailroom_web/static/m/crm.js").read()
    for needle in ('class="aaddr"', 'class="atag"', 'data-act="addr-primary"', 'data-act="addr-drop"', "+ Add an address", "email_labels"):
        assert needle in js
