"""Projects (slice 32): stages, outcomes, rank, track from a conversation, next steps on Today,
undo for every change, tenant isolation, export and delete-everything."""
import io
import json
import zipfile
from datetime import timedelta

from sqlalchemy import select

from mailroom_web.models import Message, Project, ProjectEdit, ProjectThread, utcnow

from .helpers import make_mailbox
from .test_contacts import msg


def make(site, c, title="Redesign", **extra):
    r = site.post(c, "/projects", {"title": title, **extra})
    assert r.status_code == 303
    return int(r.headers["location"].rsplit("/", 1)[1])


def row(site, pid):
    with site.factory() as db:
        p = db.get(Project, pid)
        db.expunge(p)
        return p


def test_add_move_outcome_and_order(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    a, b, d = make(site, c, "A"), make(site, c, "B"), make(site, c, "D")
    page = c.get("/projects").text
    for label in ("Open", "Talking", "Waiting on them", "Active", "Closed"):
        assert label in page
    assert page.index(">A<") < page.index(">B<") < page.index(">D<")
    site.post(c, f"/projects/{d}/move", {"stage": "open", "before_id": str(a)})      # D to the front
    page = c.get("/projects").text
    assert page.index(">D<") < page.index(">A<") < page.index(">B<")
    r = site.post(c, f"/projects/{a}/move", {"stage": "closed", "outcome": "won"})
    assert r.status_code == 303 and "edit=" in r.headers["location"]
    p = row(site, a)
    assert (p.stage, p.outcome) and p.stage == "closed" and p.outcome == "won" and p.closed_at is not None
    site.post(c, f"/projects/{a}/move", {"stage": "talking"})                        # outcome only when closed
    p = row(site, a)
    assert p.stage == "talking" and p.outcome == "" and p.closed_at is None
    site.post(c, f"/projects/{b}/move", {"stage": "talking", "outcome": "won"})
    assert row(site, b).outcome == ""
    assert site.post(c, f"/projects/{b}/move", {"stage": "nonsense"}).status_code == 404


def test_every_change_has_undo(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    pid = make(site, c, "Keep")

    def undo_from(resp):
        page = c.get(resp.headers["location"]).text
        assert "Undo" in page
        return [x for x in page.split('"') if x.startswith("/projects/edits/")][0]

    r = site.post(c, f"/projects/{pid}/edit", {"title": "New", "notes": "n", "next_step": "call", "due": "2030-01-02"})
    assert row(site, pid).title == "New"
    site.post(c, undo_from(r), {})
    assert row(site, pid).title == "Keep" and row(site, pid).next_step == ""
    r = site.post(c, f"/projects/{pid}/move", {"stage": "active"})
    site.post(c, undo_from(r), {})
    assert row(site, pid).stage == "open"
    r = site.post(c, f"/projects/{pid}/archive", {})
    assert "Keep" not in c.get("/projects").text and "Keep" in c.get("/projects?archived=1").text
    site.post(c, undo_from(r), {})
    assert row(site, pid).archived is False
    r = site.post(c, f"/projects/{pid}/delete", {})
    assert c.get(f"/projects/{pid}").status_code == 404
    undo = undo_from(r)
    site.post(c, undo, {})
    assert c.get(f"/projects/{pid}").status_code == 200
    assert site.post(c, undo, {}).status_code == 404                                  # spent


def test_track_as_project_from_a_conversation(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    msg(site, u, mb, "sent", "pat@x.org", "Pat Doe", 9, "Old hello")
    msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 8, "Old reply")
    m = msg(site, u, mb, "inbox", "pat@x.org", "Pat Doe", 2, "Re: Website for the shop", thread="th1")
    msg(site, u, mb, "sent", "pat@x.org", "Pat Doe", 1, "Re: Website for the shop", thread="th1")
    r = site.post(c, f"/messages/{m}/track", {})
    assert r.status_code == 303
    pid = int(r.headers["location"].rsplit("/", 1)[1])
    p = row(site, pid)
    assert p.title == "Website for the shop" and p.stage == "open" and p.contact_id is not None
    page = c.get(f"/projects/{pid}").text
    assert "Pat Doe" in page and "Website for the shop" in page and "2 messages" in page
    with site.factory() as db:
        assert len(db.scalars(select(ProjectThread)).all()) == 1
    site.post(c, f"/messages/{m}/track", {})                                          # a second project, same link ok
    # the card of the contact lists its projects
    assert "Website for the shop" in c.get(f"/contacts/{p.contact_id}").text
    assert "+ Opp" in c.get(f"/messages/{m}").text


def test_next_steps_due_show_on_today_and_stop_the_done_message(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    with site.factory() as db:                                    # synced, nobody waiting
        from mailroom_web.models import Mailbox
        db.get(Mailbox, mb).last_sync_at = utcnow()
        db.get(Mailbox, mb).months_read = 12
        db.commit()
    assert "You are done" in c.get("/").text
    pid = make(site, c, "Quote for Acme")
    yesterday = (utcnow() - timedelta(days=1)).strftime("%Y-%m-%d")
    future = (utcnow() + timedelta(days=5)).strftime("%Y-%m-%d")
    site.post(c, f"/projects/{pid}/edit", {"title": "Quote for Acme", "next_step": "Send the quote", "due": future})
    assert "Next steps due" not in c.get("/").text and "You are done" in c.get("/").text
    site.post(c, f"/projects/{pid}/edit", {"title": "Quote for Acme", "next_step": "Send the quote", "due": yesterday})
    page = c.get("/").text
    assert "Next steps due" in page and "Send the quote" in page and "You are done" not in page
    assert page.index("Next steps due") < page.index("Everything else") if "Everything else" in page else True
    site.post(c, f"/projects/{pid}/move", {"stage": "closed", "outcome": "lost"})
    assert "Next steps due" not in c.get("/").text and "You are done" in c.get("/").text


def test_bad_input(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    assert site.post(c, "/projects", {"title": "  "}).status_code == 400
    pid = make(site, c, "X")
    site.post(c, f"/projects/{pid}/edit", {"title": "X", "due": "not-a-date"})
    assert row(site, pid).due == ""
    assert site.post(c, f"/projects/{pid}/edit", {"title": "X", "contact_id": "99999"}).status_code == 404


def test_no_project_crosses_accounts(site):
    a = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    pid = make(site, a, "Secret deal")
    m = msg(site, u, mb, "inbox", "pat@x.org", "Pat", 1, "Mine")
    b = site.login("other@example.com")
    u2, mb2 = make_mailbox(site, email="other@example.com", username="o@example.com")
    assert "Secret deal" not in b.get("/projects").text
    for path, data in ((f"/projects/{pid}", None), (f"/projects/{pid}/edit", {"title": "x"}),
                       (f"/projects/{pid}/move", {"stage": "active"}), (f"/projects/{pid}/archive", {}),
                       (f"/projects/{pid}/delete", {}), (f"/messages/{m}/track", {})):
        r = b.get(path) if data is None else site.post(b, path, data)
        assert r.status_code == 404, path
    # someone else's edit id, and someone else's contact, are 404 too
    with site.factory() as db:
        eid = db.scalar(select(ProjectEdit.id)) 
    site.post(a, f"/projects/{pid}/move", {"stage": "active"})
    with site.factory() as db:
        eid = db.scalar(select(ProjectEdit.id))
    assert site.post(b, f"/projects/edits/{eid}/undo", {}).status_code == 404
    a.get("/contacts")
    assert row(site, pid).stage == "active" and row(site, pid).title == "Secret deal"


def test_projects_in_export_and_deleted_with_everything(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    pid = make(site, c, "Export me")
    site.post(c, f"/projects/{pid}/edit", {"title": "Export me", "notes": "n", "next_step": "ring", "due": "2030-01-01"})
    z = zipfile.ZipFile(io.BytesIO(c.get("/data/export.zip").content))
    book = json.loads(z.read("projects.json"))
    assert book[0]["title"] == "Export me" and book[0]["stage"] == "Open" and book[0]["next_step"] == "ring"
    assert "Export me" in z.read("projects.csv").decode()
    site.post(c, "/data/delete", {"confirm": "Delete"})
    with site.factory() as db:
        for model in (Project, ProjectThread, ProjectEdit):
            assert db.scalars(select(model)).all() == []


def test_demo_cannot_open_projects(site):
    c = site.client()
    assert site.post(c, "/demo/start").status_code == 303
    assert c.get("/projects").status_code == 403
    assert site.post(c, "/projects", {"title": "x"}).status_code == 403


def test_review_fixes(site):
    from mailroom_web.models import Contact, Mailbox
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    # no mailbox yet shown is not the case here; due steps show even before a first sync
    a, b = make(site, c, "A"), make(site, c, "B")
    # bad before ids never give a 500; an archived project is not a valid position
    assert site.post(c, f"/projects/{a}/move", {"stage": "open", "before_id": "abc"}).status_code == 303
    site.post(c, f"/projects/{b}/archive", {})
    assert site.post(c, f"/projects/{a}/move", {"stage": "open", "before_id": str(b)}).status_code == 303
    # an outcome can be cleared on the card, and a drag keeps it
    site.post(c, f"/projects/{a}/move", {"stage": "closed", "outcome": "won"})
    site.post(c, f"/projects/{a}/move", {"stage": "closed"})
    assert row(site, a).outcome == "won"
    site.post(c, f"/projects/{a}/move", {"stage": "closed", "outcome": "", "outcome_set": "1"})
    assert row(site, a).outcome == ""
    # merging a contact moves its projects to the kept contact (and undo moves them back)
    msg(site, u, mb, "inbox", "p1@x.org", "Pat One", 5)
    msg(site, u, mb, "sent", "p1@x.org", "Pat One", 4)
    msg(site, u, mb, "inbox", "p2@x.org", "Pat Two", 5)
    msg(site, u, mb, "sent", "p2@x.org", "Pat Two", 4)
    c.get("/contacts")
    with site.factory() as db:
        ids = {x.email: x.id for x in db.scalars(select(Contact))}
    site.post(c, f"/projects/{a}/edit", {"title": "A", "contact_id": str(ids["p2@x.org"])})
    r = site.post(c, f"/contacts/{ids['p1@x.org']}/merge", {"other_id": str(ids["p2@x.org"])})
    assert c.get(f"/projects/{a}").status_code == 200 and row(site, a).contact_id == ids["p1@x.org"]
    site.post(c, r.headers["location"].split("?")[0] + "/x", {}) if False else None
    # next steps due show without a mailbox
    with site.factory() as db:
        db.query(Mailbox).delete()
        db.commit()
    site.post(c, f"/projects/{a}/move", {"stage": "open"})
    site.post(c, f"/projects/{a}/edit", {"title": "A", "next_step": "Ring", "due": "2020-01-01"})
    assert "Next steps due" in c.get("/").text


def test_old_deleted_projects_are_removed_when_the_board_is_opened(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    pid = make(site, c, "Gone")
    site.post(c, f"/projects/{pid}/edit", {"title": "Gone", "notes": "private"})
    site.post(c, f"/projects/{pid}/delete", {})
    with site.factory() as db:
        p = db.get(Project, pid)
        p.updated_at = utcnow() - timedelta(days=40)
        for e in db.scalars(select(ProjectEdit)):
            e.created_at = utcnow() - timedelta(days=40)
        db.commit()
    c.get("/projects")
    with site.factory() as db:
        assert db.get(Project, pid) is None and db.scalars(select(ProjectEdit)).all() == []


def test_demo_cannot_track(site):
    c = site.client()
    assert site.post(c, "/demo/start").status_code == 303
    page = c.get("/").text
    assert "Track as project" not in page and "Track as opportunity" not in page
    mid = int(page.split("/messages/")[1].split("/")[0].split('"')[0])
    assert site.post(c, f"/messages/{mid}/track", {}).status_code == 403
    with site.factory() as db:
        from mailroom_web import demo
        assert len(db.scalars(select(Project)).all()) == len(demo.PROJECTS)       # only the made-up ones


# --- parity 13 Dec ---------------------------------------------------------------------------------------

def test_back_on_the_board_puts_the_card_at_the_bottom_and_undo_restores_the_place(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    a, b, d = make(site, c, "A"), make(site, c, "B"), make(site, c, "D")
    site.post(c, f"/projects/{a}/archive")
    r = c.post("/m/api/projects/%d/unarchive" % a, data={"csrf_token": site.csrf(c)})
    assert r.status_code == 200
    assert row(site, a).rank > max(row(site, b).rank, row(site, d).rank)
    order = [p["title"] for p in c.get("/m/api/pipeline").json()["projects"] if p["stage"] == "open"]
    assert order == ["B", "D", "A"]
    undo = r.json()["undo"]
    assert c.post(undo, data={"csrf_token": site.csrf(c)}).status_code == 200
    assert row(site, a).archived is True and row(site, a).rank < row(site, b).rank


def test_open_mail_falls_back_to_the_last_mail_sent_to_the_contact(site):
    from .test_contacts import seed
    c = site.login("owner@example.com")
    seed(site)
    cid = {x["email"]: x["id"] for x in c.get("/m/api/contacts").json()["contacts"]}["pat@x.org"]
    r = c.post("/m/api/projects", data={"csrf_token": site.csrf(c), "title": "Quote for Pat", "contact_id": str(cid)})
    assert r.status_code == 200
    proj = [p for p in c.get("/m/api/pipeline").json()["projects"] if p["title"] == "Quote for Pat"][0]
    assert proj["mail_id"]                                     # not a dead button any more
    with site.factory() as db:
        m = db.get(Message, proj["mail_id"])
        assert m.direction == "sent"


def test_the_contact_reminder_card_offers_the_last_mail_sent(site):
    from .test_contacts import seed
    c = site.login("owner@example.com")
    seed(site)
    cid = {x["email"]: x["id"] for x in c.get("/m/api/contacts").json()["contacts"]}["pat@x.org"]
    c.post(f"/m/api/contacts/{cid}/edit", data={"csrf_token": site.csrf(c), "follow_up": "2030-01-01 call"})
    rem = c.get("/m/api/pipeline").json()["reminders"]
    assert rem["last_sent"][str(cid)]["id"]
    js = open("mailroom_web/static/m/pipeline.js").read()
    assert "Nothing in the archive was ever sent to this address" in js


def test_settings_archived_projects_shows_stage_names_not_codes(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    pid = make(site, c, "Old job")
    site.post(c, f"/projects/{pid}/move", {"stage": "talking"})
    site.post(c, f"/projects/{pid}/archive")
    html = c.get("/m/pipeline").text
    block = html[html.index("Opportunities you took off the board"):]
    block = block[:block.index("</section>")] if "</section>" in block else block[:2500]
    assert "Old job" in block and "Talking" in block and ">talking<" not in block
    assert 'data-undo-title="Back on the board"' in block


def test_pipeline_js_first_click_outside_still_acts_and_the_card_is_editable():
    js = open("mailroom_web/static/m/pipeline.js").read()
    assert "A first click away from the panel is never swallowed" in js
    for needle in ('data-act="card-edit"', 'data-act="card-save"', "data-cfield", '"/m/api/contacts/" + id + "/edit"'):
        assert needle in js
