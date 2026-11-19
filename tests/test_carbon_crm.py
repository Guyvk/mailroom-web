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
        log = db.scalar(select(ContactMerge).where(ContactMerge.id == r.json()["undo"].split("/")[-2]))
        from datetime import timedelta
        log.created_at -= timedelta(seconds=31)
        db.commit()
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 409


def test_demo_gets_403_on_crm_routes(site):
    c = start_demo(site)
    for url in ("/m/crm", "/m/api/contacts", "/m/api/contacts/1"):
        assert c.get(url).status_code == 403, url
    assert c.post("/m/api/contacts/1/hide", data={"csrf_token": site.csrf(c)}).status_code == 403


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
