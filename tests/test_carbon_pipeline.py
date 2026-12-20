"""Carbon copy 3 (slice 40): the Pipeline board and opportunity panel, /m/pipeline and /m/api/projects."""
import re
from pathlib import Path

from sqlalchemy import select

from mailroom_web.models import Message, Reminder, utcnow
from .conftest import Site
from .test_contacts import seed
from .test_demo import start_demo
from datetime import timedelta

ROOT = Path(__file__).resolve().parents[1]


def setup(site):
    c = site.login("owner@example.com")
    seed(site)
    d = c.get("/m/api/contacts").json()
    cid = d["contacts"][0]["id"]
    return c, cid, site.csrf(c)


def make(site, c, tok, cid, title="Redesign", **extra):
    r = c.post("/m/api/projects", data={"csrf_token": tok, "title": title, "contact_id": str(cid), **extra})
    assert r.status_code == 200, r.text
    return r.json()


def board(c):
    return c.get("/m/api/pipeline").json()


def test_page_and_json_need_sign_in_and_shell_is_csp_clean(site):
    assert site.client().get("/m/pipeline", follow_redirects=False).status_code == 303
    assert site.client().get("/m/api/pipeline", follow_redirects=False).status_code == 303
    c = site.login("owner@example.com")
    html = c.get("/m/pipeline").text
    for needle in ('id="board"', 'id="pdisc"', 'id="pq"', 'id="newOpp"', 'id="panel"', 'id="dBack"', "/static/m/pipeline.js"):
        assert needle in html
    assert not re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r"\sstyle=|\son[a-z]+=\"", html)


def test_old_pages_redirect_only_when_the_view_is_on(site):
    c, cid, tok = setup(site)
    p = make(site, c, tok, cid)["project"]
    assert c.get("/projects").status_code == 200 and c.get(f"/projects/{p['id']}").status_code == 200
    on = Site(carbon_views=("today", "crm", "pipeline"))
    c2 = on.login("owner@example.com")
    r = c2.get("/projects", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/m/pipeline"
    r = c2.get("/projects/1", follow_redirects=False)
    assert r.status_code in (303, 404)
    assert "/m/pipeline" in c2.get("/m/pipeline").text and 'href="/m/pipeline"' in c2.get("/m/crm").text


def test_create_move_outcome_only_on_closed_and_undo(site):
    c, cid, tok = setup(site)
    a = make(site, c, tok, cid, "A")["project"]
    b = make(site, c, tok, cid, "B", stage="talking")["project"]
    assert (a["stage"], b["stage"]) == ("open", "talking")
    assert [x["id"] for x in board(c)["projects"]] == [a["id"], b["id"]]
    # closing needs an outcome; an outcome exists only on Closed
    assert c.post(f"/m/api/projects/{a['id']}/move", data={"csrf_token": tok, "stage": "closed"}).status_code == 400
    assert c.post(f"/m/api/projects/{a['id']}/move", data={"csrf_token": tok, "stage": "closed", "outcome": "x"}).status_code == 400
    r = c.post(f"/m/api/projects/{a['id']}/move", data={"csrf_token": tok, "stage": "closed", "outcome": "won"})
    j = r.json()
    assert j["project"]["stage"] == "closed" and j["project"]["outcome"] == "won" and j["project"]["closed"]
    r2 = c.post(f"/m/api/projects/{a['id']}/move", data={"csrf_token": tok, "stage": "active", "outcome": "won"})
    assert r2.json()["project"]["outcome"] == ""
    assert c.post(r2.json()["undo"], data={"csrf_token": tok}).status_code == 200      # undo: back to closed / won
    back = c.get(f"/m/api/projects/{a['id']}").json()
    assert back["stage"] == "closed" and back["outcome"] == "won"
    assert c.post(f"/m/api/projects/{a['id']}/move", data={"csrf_token": tok, "stage": "nonsense"}).status_code == 400
    assert c.post("/m/api/projects", data={"csrf_token": tok, "title": "x", "contact_id": str(cid), "stage": "closed"}).status_code == 400
    assert c.post("/m/api/projects", data={"csrf_token": tok, "title": "", "contact_id": str(cid)}).status_code == 400
    assert c.post("/m/api/projects", data={"csrf_token": tok, "title": "x"}).status_code == 400


def test_drag_reorder_inside_a_stage_and_undo(site):
    c, cid, tok = setup(site)
    a, b, d = (make(site, c, tok, cid, t)["project"]["id"] for t in "ABD")
    r = c.post(f"/m/api/projects/{d}/move", data={"csrf_token": tok, "stage": "open", "before_id": str(a)})
    assert [x["id"] for x in board(c)["projects"]] == [d, a, b]
    c.post(r.json()["undo"], data={"csrf_token": tok})
    assert [x["id"] for x in board(c)["projects"]] == [a, b, d]


def test_edit_sends_only_touched_fields_validates_and_undoes(site):
    c, cid, tok = setup(site)
    p = make(site, c, tok, cid, "Keep", notes="my notes")["project"]
    r = c.post(f"/m/api/projects/{p['id']}/edit", data={"csrf_token": tok, "next_step": "Call", "due": "2026-12-01"})
    j = r.json()
    assert j["project"]["notes"] == "my notes" and j["project"]["next_step"] == "Call" and j["project"]["due"] == "2026-12-01"
    assert c.post(f"/m/api/projects/{p['id']}/edit", data={"csrf_token": tok, "due": "tomorrow"}).status_code == 400
    assert c.post(f"/m/api/projects/{p['id']}/edit", data={"csrf_token": tok, "title": "  "}).status_code == 400
    assert c.post(f"/m/api/projects/{p['id']}/edit", data={"csrf_token": tok, "contact_id": "abc"}).status_code == 400
    c.post(j["undo"], data={"csrf_token": tok})
    after = c.get(f"/m/api/projects/{p['id']}").json()
    assert after["next_step"] == "" and after["due"] == "" and after["notes"] == "my notes"


def test_archive_and_unarchive_with_undo_and_creation_undo(site):
    c, cid, tok = setup(site)
    made = make(site, c, tok, cid, "Old")
    pid = made["project"]["id"]
    r = c.post(f"/m/api/projects/{pid}/archive", data={"csrf_token": tok})
    d = board(c)
    assert d["projects"] == [] and [x["id"] for x in d["archived"]] == [pid]
    assert c.get(f"/m/api/projects/{pid}").json()["archived"] is True              # still readable for the panel
    c.post(r.json()["undo"], data={"csrf_token": tok})
    assert [x["id"] for x in board(c)["projects"]] == [pid]
    r = c.post(made["undo"], data={"csrf_token": tok})                              # "On the board" Undo
    assert board(c)["projects"] == [] and board(c)["archived"] == []
    c.post(r.json()["undo"], data={"csrf_token": tok})
    assert [x["id"] for x in board(c)["projects"]] == [pid]


def test_projects_are_tenant_scoped_404_for_others(site):
    c, cid, tok = setup(site)
    pid = make(site, c, tok, cid)["project"]["id"]
    other = site.login("other@example.com")
    t = site.csrf(other)
    j = board(other)
    assert j["projects"] == [] and j["contacts"] == [] and j["archived"] == []
    assert other.get(f"/m/api/projects/{pid}").status_code == 404
    for url, data in ((f"/m/api/projects/{pid}/edit", {"notes": "x"}), (f"/m/api/projects/{pid}/move", {"stage": "talking"}),
                      (f"/m/api/projects/{pid}/archive", {}), (f"/m/api/projects/{pid}/unarchive", {}),
                      (f"/m/api/projects/{pid}/delete", {})):
        assert other.post(url, data={**data, "csrf_token": t}).status_code == 404, url
    assert other.post("/m/api/projects", data={"csrf_token": t, "title": "x", "contact_id": str(cid)}).status_code == 404
    mine = other.post("/m/api/projects/edits/1/undo", data={"csrf_token": t})
    assert mine.status_code == 404
    # a project of mine cannot be pointed at someone else's contact, and a foreign message cannot be linked
    assert c.post(f"/m/api/projects/{pid}/edit", data={"csrf_token": tok, "contact_id": "99999"}).status_code == 404
    assert c.post("/m/api/projects", data={"csrf_token": tok, "title": "x", "contact_id": str(cid), "message_id": "99999"}).status_code == 404
    assert board(c)["projects"][0]["id"] == pid and len(board(c)["projects"]) == 1


def test_posts_need_csrf(site):
    c, cid, tok = setup(site)
    pid = make(site, c, tok, cid)["project"]["id"]
    for url in ("/m/api/projects", f"/m/api/projects/{pid}/edit", f"/m/api/projects/{pid}/move",
                f"/m/api/projects/{pid}/archive", f"/m/api/projects/{pid}/unarchive", f"/m/api/projects/{pid}/delete",
                "/m/api/projects/edits/1/undo"):
        assert c.post(url, data={"title": "x"}).status_code == 403, url


def test_reminders_column_holds_follow_ups_and_put_off_mail_and_a_message_links(site):
    c, cid, tok = setup(site)
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "follow_up": "2026-12-01 call"})
    with site.factory() as db:
        m = db.scalar(select(Message).where(Message.direction == "inbox"))
        db.add(Reminder(user_id=m.user_id, thread_key="k", message_id=m.id, remind_on=utcnow() + timedelta(days=2)))
        db.commit()
        mid = m.id
    r = board(c)["reminders"]
    assert r["contacts"] == [cid] and [x["message_id"] for x in r["mails"]] == [mid]
    assert r["mails"][0]["contact_id"] == cid and r["mails"][0]["subject"] == "Quote"
    p = make(site, c, tok, cid, "From mail", message_id=str(mid))["project"]
    assert p["mail_id"] == mid
    conv = c.get(f"/m/api/projects/{p['id']}").json()["conversations"]
    assert len(conv) == 1 and conv[0]["count"] == 2 and "Quote" in conv[0]["subject"]


def test_demo_may_use_the_pipeline(site):
    c = start_demo(site)
    assert c.get("/m/pipeline").status_code == 200
    card = next(p for p in board(c)["projects"] if p["stage"] == "open")
    tok = site.csrf(c)
    r = c.post(f"/m/api/projects/{card['id']}/move", data={"csrf_token": tok, "stage": "active"})
    assert r.status_code == 200 and r.json()["project"]["stage"] == "active"
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert c.get(f"/m/api/projects/{card['id']}").json()["stage"] == "open"


def test_the_demo_board_cannot_grow_without_end(site, monkeypatch):
    from mailroom_web.tenant import TenantScope
    c = start_demo(site)
    d = board(c)
    monkeypatch.setattr(TenantScope, "DEMO_PROJECTS", len(d["projects"]) + 1)
    form = {"csrf_token": site.csrf(c), "title": "x", "contact_id": str(d["contacts"][0]["id"])}
    assert c.post("/m/api/projects", data=form).status_code == 200
    assert c.post("/m/api/projects", data=form).status_code == 429


def test_nothing_in_the_pipeline_json_holds_mail_text_or_secrets(site):
    c, cid, tok = setup(site)
    pid = make(site, c, tok, cid, notes="typed by me")["project"]["id"]
    keys = set()
    for p in board(c)["projects"] + [c.get(f"/m/api/projects/{pid}").json()]:
        keys |= set(p)
    assert not keys & {"body", "body_text", "text", "preview", "password"}
    assert not {k for m in board(c)["reminders"]["mails"] for k in m} & {"body", "body_text", "preview"}


def test_no_content_in_logs_when_projects_change(site, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    c, cid, tok = setup(site)
    make(site, c, tok, cid, "Secret title zebra", notes="private notes zebra", next_step="step zebra")
    board(c)
    assert "zebra" not in caplog.text


def test_track_goes_to_the_board_panel_when_on(site):
    on = Site(carbon_views=("today", "crm", "pipeline"))
    c = on.login("owner@example.com")
    u, mb = seed(on)
    with on.factory() as db:
        mid = db.scalar(select(Message.id).where(Message.direction == "inbox"))
    r = c.post(f"/m/api/messages/{mid}/track", data={"csrf_token": on.csrf(c)})
    assert re.fullmatch(r"/m/pipeline\?opp=\d+", r.json()["url"])
    r = c.get("/m/pipeline?opp=1")
    assert r.status_code == 200


def _js():
    return (ROOT / "mailroom_web/static/m/pipeline.js").read_text()


def test_pipeline_js_has_no_inline_handlers_or_style_attributes():
    js = _js()
    assert not re.search(r"\son[a-z]+=", js) and not re.search(r"\sstyle=", js)


def test_pipeline_js_failed_saves_keep_text_dialog_and_panel():
    js = _js()
    save = js.split("function saveField(")[1].split("\n  function changeStage")[0]
    assert "FAILED[key] = true" in save and "Your text is still in the box" in save and "drawOpp()" not in save.split(".catch")[1]
    assert "Your text is still in the dialog" in js and "oppDialog(seed);                                    // keep the draft" in js
    assert "Close without saving?" in js and "Object.keys(FAILED).length" in js
    mv = js.split("function moveOpp(")[1].split("\n  function askClosing")[0]
    assert "failed(err, \"Not moved\"); return refresh()" in mv                  # a refused move redraws from the server


def test_pipeline_js_creation_undo_keeps_both_undos_when_the_date_clear_fails():
    js = _js()
    body = js.split("function addOppFromDialog(")[1].split("\n  function promoteContact")[0]
    assert "the opportunity stands" in body and "undo.push(e.undo)" in body and "post(undo[1])" in body
    # the date is cleared only on the contact the reminder card belonged to, and only while With is unchanged
    assert "seed.fromContact === seed.contact_id" in body and 'fromContact: id' in js
    # a half-done undo says so and offers the delete's own undo
    assert "Only half undone" in body and "gone.undo" in body


def test_pipeline_js_panel_waits_for_saves_and_keeps_failed_text():
    js = _js()
    assert "function settle(" in js and "SAVING[key] = run" in js
    done = js.split('t.closest("#dSave")')[1].split('t.closest("#dBack")')[0]
    assert "settle().then" in done and "Object.keys(FAILED)" in done and "EDIT = false" in done.split("settle().then")[1]
    close = js.split("function closeOpp(")[1].split("function flushActive")[0]
    assert "settle().then" in close and "Close without saving?" in close
    draw = js.split("function drawOpp(")[1].split("/* One field")[0]
    assert "FAILED[k] || SAVING[k]" in draw and "f.value = kept[k]" in draw       # stage change, redraws keep typed text
    assert "Not archived yet" in js.split("function archive(")[1]


def test_pipeline_js_pick_is_keyed_by_contact_id_and_dialog_asks_before_discarding():
    js = _js()
    assert "PICK[c.id] = pickLabel(c)" in js and "PICK[l] = c.id" not in js and "PICK[who]" not in js
    assert "function pickId(" in js
    dm = js.split("function dismissModal(")[1].split("function addOppFromDialog")[0]
    assert "Discard this draft?" in dm and "oppDialog(d)" in dm
    assert 'dismissModal(); return; }' in js and 'if ($("modal").classList.contains("on")) dismissModal();' in js


def test_undo_restores_only_the_fields_that_action_changed(site):
    c, cid, tok = setup(site)
    p = make(site, c, tok, cid, "Old title")["project"]
    post = lambda u, **d: c.post(u, data={"csrf_token": tok, **d}).json()
    first = post(f"/m/api/projects/{p['id']}/edit", title="New title")
    post(f"/m/api/projects/{p['id']}/edit", next_step="Call them")
    post(f"/m/api/projects/{p['id']}/move", stage="talking")
    assert c.post(first["undo"], data={"csrf_token": tok}).status_code == 200
    d = c.get(f"/m/api/projects/{p['id']}").json()
    assert d["title"] == "Old title" and d["next_step"] == "Call them" and d["stage"] == "talking"
    mv = post(f"/m/api/projects/{p['id']}/move", stage="active")
    post(f"/m/api/projects/{p['id']}/edit", notes="later note")
    c.post(mv["undo"], data={"csrf_token": tok})
    d = c.get(f"/m/api/projects/{p['id']}").json()
    assert d["stage"] == "talking" and d["notes"] == "later note"
    ar = post(f"/m/api/projects/{p['id']}/archive")
    post(f"/m/api/projects/{p['id']}/unarchive")
    post(f"/m/api/projects/{p['id']}/edit", title="Final title")
    post(f"/m/api/projects/{p['id']}/archive")
    c.post(ar["undo"], data={"csrf_token": tok})        # undoing the older archive only touches `archived`
    d = c.get(f"/m/api/projects/{p['id']}").json()
    assert d["archived"] is False and d["title"] == "Final title" and d["stage"] == "talking"


def test_archived_list_is_reachable_for_contactless_projects_and_links_from_old_page(site):
    c, cid, tok = setup(site)
    p = make(site, c, tok, cid, "Gone contact")["project"]
    c.post(f"/m/api/projects/{p['id']}/archive", data={"csrf_token": tok})
    assert [o["id"] for o in board(c)["archived"]] == [p["id"]]
    other = site.login("other@example.com")
    assert board(other)["archived"] == []
    assert 'id="pArch"' in c.get("/m/pipeline").text
    js = _js()
    assert "function renderArchived(" in js and 'q.get("archived") === "1"' in js and 'data-act="unarchive"' in js
    on = Site(carbon_views=("today", "crm", "pipeline"))
    c2 = on.login("owner@example.com")
    r = c2.get("/projects?archived=1", follow_redirects=False)
    assert r.headers["location"] == "/m/pipeline?archived=1"


def test_drag_into_closed_asks_the_outcome_first():
    js = _js()
    assert 'isFinal(stage) && !isFinal(o.stage)) { askClosing' in js
    assert 'data-act="close-as"' in js and "Closed as" in js


def test_pipeline_js_second_escape_on_discard_confirm_keeps_editing():
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "mailroom_web/static/m/pipeline.js").read_text()
    body = js.split("function dismissModal()")[1].split("function addOppFromDialog")[0]
    assert "!DIALOG && modalActions.length" in body and "modalPick(safe)" in body


def test_classic_edit_undo_records_only_changed_fields(tmp_path):
    import inspect
    from mailroom_web import tenant
    src = inspect.getsource(tenant.TenantScope.update_project)
    assert "changed = {k for k, v in vals.items() if getattr(p, k) != v}" in src


def test_landed_put_off_mail_leaves_the_reminders_column(site):
    """Parity (deep CRM): the Mac lists only mail still waiting; once its morning has come it is back in the digest."""
    c, cid, tok = setup(site)
    with site.factory() as db:
        m = db.scalar(select(Message).where(Message.direction == "inbox"))
        db.add(Reminder(user_id=m.user_id, thread_key="k", message_id=m.id, remind_on=utcnow() - timedelta(hours=1)))
        db.commit()
    assert board(c)["reminders"]["mails"] == []


def test_due_cards_follow_the_date_even_with_a_note_and_without_a_next_step(site):
    c, cid, tok = setup(site)
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "follow_up": "2020-01-01 call about X"})
    make(site, c, tok, cid, "No step", due="2020-01-02")
    items = {i["kind"]: i for i in c.get("/m/api/due").json()["items"]}
    assert items["contact"]["when"] == "2020-01-01" and items["opp"]["when"] == "2020-01-02"
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": tok, "follow_up": "call about X"})
    assert "contact" not in {i["kind"] for i in c.get("/m/api/due").json()["items"]}


def test_opp_seed_for_the_digest_plus_opp_button(site):
    """H1: the digest asks before it opens the dialog: contact or not, and an existing opp is opened, never doubled."""
    from .test_contacts import msg
    c, cid, tok = setup(site)
    with site.factory() as db:
        from mailroom_web.models import Mailbox
        u, mb = db.scalar(select(Message.user_id)), db.scalar(select(Mailbox.id))
    pat = msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 1, "Re: Fwd: Brochure")
    once = msg(site, u, mb, "inbox", "once@y.org", "Once Only", 1, "Hello")
    s = c.get(f"/m/api/messages/{pat}/opp-seed").json()
    assert (s["opp_id"], s["contact_id"]) == (0, cid)
    assert s["title"].endswith("Brochure") and not s["title"].lower().startswith("re:")
    n = c.get(f"/m/api/messages/{once}/opp-seed").json()
    assert n["contact_id"] == 0 and n["sender"] == "Once Only" and (n["name"], n["email"]) == ("Once Only", "once@y.org")
    # nothing was made by asking
    assert board(c)["projects"] == []
    # once the message is on a card, the seed names it
    made = make(site, c, tok, cid, "Brochure", message_id=str(pat))["project"]
    assert c.get(f"/m/api/messages/{pat}/opp-seed").json()["opp_id"] == made["id"]
    # someone else's message is a 404
    other = site.login("other@example.com")
    assert other.get(f"/m/api/messages/{pat}/opp-seed").status_code == 404


def test_pipeline_js_new_contact_face_and_digest_dialog():
    js = (ROOT / "mailroom_web/static/m/pipeline.js").read_text()
    for needle in ("Add a new contact", "Goes into the CRM as a hand-added contact.", "Pick someone already in the CRM instead.",
                   "A new contact needs a name or an address", "Pick one from the list, or add them.", "Pick a contact from the list, or add a new one.",
                   "Contact added", "is in the CRM; the opportunity was not saved.", " was added to the CRM.", "/m/api/contacts/new",
                   'q.get("message")', "/opp-seed"):
        assert needle in js, needle
    dj = (ROOT / "mailroom_web/static/m/digest.js").read_text()
    assert "/opp-seed" in dj and "Press + CRM on the message first" not in dj          # one step: Add them and make the opportunity
    assert "Not in the CRM yet. Add puts them in the CRM and makes the opportunity, in one step." in js and "nc_email: s.email" in js


# --- simple start b11: touch screens are told about Move to..., and the help sentence is true -------------
def test_pipeline_hints_name_move_to_on_touch_screens_and_keep_drag_elsewhere():
    import pathlib
    root = pathlib.Path(__file__).parent.parent / "mailroom_web"
    js = (root / "static/m/pipeline.js").read_text()
    assert '(pointer: coarse)' in js and "Use Move to\\u2026 on a card." in js
    assert "Drag a card here." in js and "Drag to move, sideways or up and down." in js     # the Mac's wording stays for a mouse
    assert "Move to\u2026</option>" in js


def test_help_does_not_promise_the_draft_goes_below_typed_words():
    import pathlib
    t = (pathlib.Path(__file__).parent.parent / "mailroom_web/templates/help/ai_text.html").read_text()
    assert "below anything you already typed" not in t
    assert "Mailroom asks first" in t and "Replace it" in t and "Keep it" in t
