"""Slice 58: new people from "Let's stay in contact" land in the CRM (invariants 23, 29)."""
import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from mailroom_web import intake, worker
from .helpers import first, first_id, rows, the  # noqa: F401
from mailroom_web.models import Contact, ContactEmail, IntakeEntry, User
from mailroom_web.tenant import TenantScope

from .test_intake import GOOD, entries, send, turn_on


def scope_of(site, db, email="owner@example.com"):
    return TenantScope(db, first(db, User, email=email), site.settings, site.box)


def make_contact(site, email="owner@example.com", name="Ada Lovelace", addr="ada@example.org", **form):
    with site.factory() as db:
        c = scope_of(site, db, email).create_contact({"name": name, **form}, addr)
        return c.id


def people(c):
    return c.get("/m/api/contacts").json()["people"]


def act(site, c, entry_id, what):
    return site.post(c, f"/m/api/people/{entry_id}/{what}")


# --- arrival -----------------------------------------------------------------------------------------------
def test_a_new_entry_waits_as_a_new_person_and_adds_nothing(site):
    c, link = turn_on(site)
    send(site, link)
    ps = people(c)
    assert len(ps) == 1 and ps[0]["name"] == "Ada Lovelace" and ps[0]["dup"] is None
    with site.factory() as db:
        assert db.scalars(select(Contact)).all() == []
    assert "1 new" in c.get("/m/crm").text            # the badge on the CRM tab
    assert "1 waiting for you in your" in c.get("/settings").text


def test_possible_duplicate_by_email_incl_alternates_phone_and_full_name(site):
    c, link = turn_on(site)
    first = make_contact(site, name="Someone Else", addr="main@example.org")
    with site.factory() as db:
        db.add(ContactEmail(user_id=db.scalar(select(User.id)), contact_id=first, email="ada@example.org"))
        db.commit()
    send(site, link)                                                        # alternate address
    other = make_contact(site, name="Grace Hopper", addr="grace@example.org", phone="+31 (0)6 12 34 56 78")
    send(site, link, name="G H", email="x@example.org", phone="06 12345678")  # same last 9 digits
    third = make_contact(site, name="  alan   TURING ", addr="alan@example.org")
    send(site, link, name="Alan Turing", email="other@example.org", phone="")  # same full name
    send(site, link, name="Alan", email="other2@example.org", phone="")         # one word never matches
    ps = people(c)
    assert [p["dup"]["id"] if p["dup"] else None for p in ps] == [first, other, third, None]


def test_duplicate_is_worked_out_once_on_arrival(site):
    c, link = turn_on(site)
    send(site, link)
    make_contact(site)                           # appears after the entry arrived
    assert people(c)[0]["dup"] is None
    with site.factory() as db:
        assert db.scalar(select(IntakeEntry.dup_contact_id)) is None


def test_hidden_or_other_users_contacts_are_never_duplicates(site):
    c, link = turn_on(site)
    site.login("other@example.com")
    make_contact(site, "other@example.com")      # same person in someone else's CRM
    hid = make_contact(site)
    with site.factory() as db:
        scope_of(site, db).set_contact_hidden(hid, True)
    send(site, link)
    assert people(c)[0]["dup"] is None


# --- Add ---------------------------------------------------------------------------------------------------
def test_add_makes_the_contact_with_reminder_note_and_links(site):
    c, link = turn_on(site)
    send(site, link, note="Loves cats https://example.org/ada and www.ada.dev.\nCall me", when="", when_date="2027-02-01")
    eid = people(c)[0]["id"]
    r = act(site, c, eid, "add")
    assert r.status_code == 200
    with site.factory() as db:
        k = db.scalar(select(Contact))
        assert (k.name, k.email, k.phone, k.org_name, k.job_title) == (
            "Ada Lovelace", "ada@example.org", "+31612345678", "Analytical", "Engineer")
        assert k.follow_up == "2027-02-01"
        today = datetime.now(timezone.utc).date().isoformat()
        assert k.notes.startswith(f"Added themselves through Let's stay in contact on {today}")
        assert "Loves cats" in k.notes and "Call me" in k.notes and "http" not in k.notes and "www" not in k.notes
        assert k.links.splitlines() == ["https://example.org/ada", "https://www.ada.dev"]
        assert db.scalar(select(ContactEmail)).email == "ada@example.org"
    assert people(c) == []
    # it is an ordinary reminder: on the Pipeline's Reminders column
    pipe = c.get("/m/api/pipeline").json()
    assert pipe["reminders"]["contacts"] == [r.json()["id"]]


def test_add_twice_is_refused_and_unknown_entry_is_404(site):
    c, link = turn_on(site)
    send(site, link)
    eid = people(c)[0]["id"]
    assert act(site, c, eid, "add").status_code == 200
    assert act(site, c, eid, "add").status_code == 409
    assert act(site, c, 99999, "add").status_code == 404


def test_add_undo_removes_exactly_that_contact_and_the_entry_waits_again(site):
    c, link = turn_on(site)
    send(site, link)
    eid = people(c)[0]["id"]
    undo = act(site, c, eid, "add").json()["undo"]
    assert site.post(c, undo).status_code == 200
    with site.factory() as db:
        assert db.scalars(select(Contact)).all() == [] and db.scalars(select(ContactEmail)).all() == []
    assert len(people(c)) == 1
    assert site.post(c, undo).status_code == 404


def test_add_never_dead_ends_on_an_address_that_belongs_to_a_hidden_contact(site):
    c, link = turn_on(site)
    hid = make_contact(site)
    with site.factory() as db:
        scope_of(site, db).set_contact_hidden(hid, True)
    send(site, link)
    eid = people(c)[0]["id"]
    assert act(site, c, eid, "add").status_code == 200
    with site.factory() as db:
        new = db.scalar(select(Contact).where(Contact.id != hid))
        assert new.email == "" and "ada@example.org" in new.notes and new.name == "Ada Lovelace"
        assert [e.email for e in db.scalars(select(ContactEmail))] == ["ada@example.org"]      # still the hidden one's
    assert people(c) == []


def test_add_refused_for_a_visible_owner_created_after_arrival_and_merge_is_then_offered(site):
    c, link = turn_on(site)
    send(site, link)
    kid = make_contact(site)                                  # appears after the entry arrived
    eid = people(c)[0]["id"]
    assert people(c)[0]["dup"] is None
    r = act(site, c, eid, "add")
    assert r.status_code == 409 and "Merge" in r.json()["detail"]
    assert people(c)[0]["dup"]["id"] == kid and len(people(c)) == 1
    assert act(site, c, eid, "merge").status_code == 200


def test_after_not_the_same_person_add_still_works_without_the_address(site):
    c, link = turn_on(site)
    kid = make_contact(site)
    send(site, link)
    eid = people(c)[0]["id"]
    act(site, c, eid, "not-same")
    assert act(site, c, eid, "add").status_code == 200
    with site.factory() as db:
        assert len(db.scalars(select(Contact)).all()) == 2 and db.get(Contact, kid).notes == ""


def test_a_failed_add_or_merge_leaves_the_entry_untouched(site, monkeypatch):
    c, link = turn_on(site)
    kid = make_contact(site)
    send(site, link)
    send(site, link, name="Grace Hopper", email="g@example.org", phone="")
    ids = [p["id"] for p in people(c)]
    def boom(self, *a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(TenantScope, "update_contact", boom)
    try:
        act(site, c, ids[0], "merge")
    except RuntimeError:
        pass
    monkeypatch.setattr(TenantScope, "create_contact", boom)
    try:
        act(site, c, ids[1], "add")
    except RuntimeError:
        pass
    with site.factory() as db:
        assert all(e.collected_at is None and e.contact_id is None for e in db.scalars(select(IntakeEntry)))
        assert db.get(Contact, kid).notes == ""


def test_dismiss_clears_an_entry_and_can_be_undone_for_30_seconds(site):
    c, link = turn_on(site)
    send(site, link)
    eid = people(c)[0]["id"]
    r = act(site, c, eid, "dismiss")
    assert people(c) == [] and r.json()["seconds"] == 30
    with site.factory() as db:
        assert db.scalars(select(Contact)).all() == []
    assert act(site, c, eid, "undo-add").status_code == 404 and act(site, c, eid, "undo-merge").status_code == 404
    assert site.post(c, r.json()["undo"]).status_code == 200 and len(people(c)) == 1
    r = act(site, c, eid, "dismiss")
    with site.factory() as db:
        e = db.scalar(select(IntakeEntry))
        e.collected_at = e.collected_at - timedelta(seconds=31)
        db.commit()
    assert site.post(c, r.json()["undo"]).status_code == 409 and people(c) == []
    assert act(site, c, 9999, "dismiss").status_code == 404


def test_auto_add_has_a_daily_ceiling_beyond_which_entries_wait(site, monkeypatch):
    monkeypatch.setattr(intake, "FLOOD_MAX", 1000)
    c, link = turn_on(site)
    site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "Guy", "intro": "", "auto_add": "yes"})
    with site.factory() as db:
        scope = scope_of(site, db)
        for i in range(intake.AUTO_ADD_DAILY + 3):
            e = dict(name=f"Person{i} Test", email=f"p{i}@example.org", phone="", company="", role="", note="", catch_up_on="")
            scope.add_intake_entry(e)
        assert db.scalar(select(func.count()).select_from(Contact)) == intake.AUTO_ADD_DAILY
        assert len(scope.new_people()) == 3
        first = scope.new_people()[0]["id"]
        scope.add_person(first)                              # a press still works beyond the ceiling
        assert db.scalar(select(func.count()).select_from(Contact)) == intake.AUTO_ADD_DAILY + 1


def test_merge_refuses_when_guest_text_would_be_cut_and_leaves_the_entry_waiting(site):
    c, link = turn_on(site)
    kid = make_contact(site, notes="n" * 9990)
    send(site, link, note="a short note")
    r = act(site, c, people(c)[0]["id"], "merge")
    assert r.status_code == 409 and "do not fit" in r.json()["detail"]
    assert len(people(c)) == 1
    with site.factory() as db:
        assert db.get(Contact, kid).notes == "n" * 9990
        assert db.scalar(select(IntakeEntry.collected_at)) is None
    # links beyond ten are refused too
    kid2 = make_contact(site, name="Grace Hopper", addr="g@example.org", links="\n".join(f"https://e.org/{i}" for i in range(10)))
    send(site, link, name="Grace Hopper", email="gg@example.org", phone="", note="https://new.example/x")
    p = [p for p in people(c) if p["name"] == "Grace Hopper"][0]
    assert act(site, c, p["id"], "merge").status_code == 409


def test_add_keeps_links_that_do_not_fit_in_the_note(site):
    c, link = turn_on(site)
    urls = [f"https://e.org/{i}" for i in range(12)]
    send(site, link, note=" ".join(urls))
    act(site, c, people(c)[0]["id"], "add")
    with site.factory() as db:
        k = db.scalar(select(Contact))
        assert len(k.links.splitlines()) == 10 and urls[11] in k.notes and urls[10] in k.notes


def test_adding_many_is_not_stopped_by_the_hand_made_daily_cap(site):
    c, link = turn_on(site)
    with site.factory() as db:
        scope = scope_of(site, db)
        for i in range(52):
            e = dict(name=f"Person{i} Test", email=f"p{i}@example.org", phone="", company="", role="", note="", catch_up_on="")
            assert scope.add_intake_entry(e, datetime.now(timezone.utc) - timedelta(minutes=11 * (60 - i))) == "ok"
        for e in scope.new_people():
            scope.add_person(e["id"])
        assert db.scalar(select(func.count()).select_from(Contact)) == 52


# --- Merge / Not the same person ------------------------------------------------------------------------------
def test_merge_into_them_fills_gaps_adds_address_and_undo_restores(site):
    c, link = turn_on(site)
    kid = make_contact(site, name="Ada Lovelace", addr="old@example.org", org_name="Kept Inc", notes="my note")
    send(site, link, name="Ada Lovelace", email="new@example.org", phone="06 12345678", note="See https://example.org/x",
         when="", when_date="2027-03-01")
    p = people(c)[0]
    assert p["dup"]["id"] == kid
    r = act(site, c, p["id"], "merge")
    assert r.status_code == 200 and r.json()["seconds"] == 30
    with site.factory() as db:
        k = db.get(Contact, kid)
        assert k.org_name == "Kept Inc" and k.phone == "+31612345678" and k.follow_up == "2027-03-01"
        assert k.notes.startswith("my note") and "Let's stay in contact" in k.notes and "http" not in k.notes
        assert k.links == "https://example.org/x"
        assert sorted(e.email for e in db.scalars(select(ContactEmail))) == ["new@example.org", "old@example.org"]
        assert len(db.scalars(select(Contact)).all()) == 1
    assert people(c) == []
    assert site.post(c, r.json()["undo"]).status_code == 200
    with site.factory() as db:
        k = db.get(Contact, kid)
        assert (k.notes, k.phone, k.follow_up, k.links, k.email) == ("my note", "", "", "", "old@example.org")
        assert [e.email for e in db.scalars(select(ContactEmail))] == ["old@example.org"]
    assert len(people(c)) == 1 and people(c)[0]["dup"]["id"] == kid


def test_merge_undo_is_refused_after_30_seconds(site):
    c, link = turn_on(site)
    make_contact(site)
    send(site, link)
    r = act(site, c, people(c)[0]["id"], "merge")
    with site.factory() as db:
        e = db.scalar(select(IntakeEntry))
        e.collected_at = e.collected_at - timedelta(seconds=31)
        db.commit()
    assert site.post(c, r.json()["undo"]).status_code == 409
    assert people(c) == []


def test_merge_needs_a_duplicate(site):
    c, link = turn_on(site)
    send(site, link)
    assert act(site, c, people(c)[0]["id"], "merge").status_code == 409


def test_not_the_same_person_and_its_undo(site):
    c, link = turn_on(site)
    kid = make_contact(site)
    send(site, link)
    eid = people(c)[0]["id"]
    r = act(site, c, eid, "not-same")
    assert people(c)[0]["dup"] is None and act(site, c, eid, "merge").status_code == 409
    assert site.post(c, r.json()["undo"]).status_code == 200
    assert people(c)[0]["dup"]["id"] == kid
    assert act(site, c, eid, "undo-not-same").status_code == 404
    # Add still creates a separate person after "not the same" (the address is taken: refused, so no email clash here)
    r = act(site, c, eid, "not-same")
    assert r.status_code == 200


# --- auto add ------------------------------------------------------------------------------------------------
def test_auto_add_is_off_by_default_and_adds_only_when_switched_on(site):
    c, link = turn_on(site)
    page = c.get("/settings?page=form").text
    assert 'name="auto_add" value="yes" checked' not in page and 'name="auto_add" value="yes"' in page
    send(site, link)
    with site.factory() as db:
        assert db.scalars(select(Contact)).all() == []
    site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "Guy", "intro": "", "auto_add": "yes"})
    assert 'name="auto_add" value="yes" checked' in c.get("/settings?page=form").text
    send(site, link, name="Grace Hopper", email="grace@example.org", phone="")
    with site.factory() as db:
        assert [k.name for k in db.scalars(select(Contact))] == ["Grace Hopper"]
    assert [p["name"] for p in people(c)] == ["Ada Lovelace"]            # the earlier one still waits


def test_auto_add_still_waits_for_a_press_when_it_might_be_a_duplicate(site):
    c, link = turn_on(site)
    site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "Guy", "intro": "", "auto_add": "yes"})
    make_contact(site)
    send(site, link)
    assert len(people(c)) == 1 and people(c)[0]["dup"]


# --- tenant isolation, demo, csrf -------------------------------------------------------------------------------
def test_someone_elses_entry_is_a_404_for_every_action(site):
    ca, la = turn_on(site, "a@example.com", "Alice")
    cb, lb = turn_on(site, "b@example.com", "Bob")
    send(site, la)
    eid = entries(site)[0].id
    for what in ("add", "merge", "not-same", "dismiss", "undo-add", "undo-merge", "undo-not-same", "undo-dismiss"):
        assert act(site, cb, eid, what).status_code == 404, what
    assert people(cb) == [] and len(people(ca)) == 1
    assert "new" not in cb.get("/m/crm").text.split('class="tabs"')[1].split("</nav>")[0].replace("new people", "")


def test_a_duplicate_pointing_at_someone_elses_contact_is_never_shown(site):
    ca, la = turn_on(site, "a@example.com", "Alice")
    cb = site.login("b@example.com")
    foreign = make_contact(site, "b@example.com")
    send(site, la)
    with site.factory() as db:
        e = db.scalar(select(IntakeEntry))
        e.dup_contact_id = foreign
        db.commit()
    assert people(ca)[0]["dup"] is None
    assert act(site, ca, e.id, "merge").status_code == 409


def test_demo_has_one_made_up_new_person_to_add(site):
    from .test_demo import start_demo
    c = start_demo(site)
    waiting = people(c)
    assert len(waiting) == 1 and waiting[0]["email"].endswith(".example")
    r = site.post(c, f"/m/api/people/{waiting[0]['id']}/add")
    assert r.status_code == 200 and people(c) == []
    assert site.post(c, r.json()["undo"]).status_code == 200 and len(people(c)) == 1


def test_actions_need_csrf(site):
    c, link = turn_on(site)
    send(site, link)
    for what in ("dismiss", "undo-dismiss", "merge", "not-same"):
        assert c.post(f"/m/api/people/{entries(site)[0].id}/{what}").status_code in (400, 403)
    assert c.post(f"/m/api/people/{entries(site)[0].id}/add").status_code in (400, 403)
    assert len(people(c)) == 1


# --- retention (worker) ------------------------------------------------------------------------------------------
def test_uncollected_entries_are_deleted_after_90_days_collected_ones_stay(site):
    c, link = turn_on(site)
    send(site, link)
    send(site, link, name="Grace Hopper", email="g@example.org", phone="")
    send(site, link, name="Alan Turing", email="a@example.org", phone="")
    ids = [e.id for e in entries(site)]
    act(site, c, ids[1], "add")
    now = datetime.now(timezone.utc)
    with site.factory() as db:
        for e, days in zip(db.scalars(select(IntakeEntry).order_by(IntakeEntry.id)), (91, 91, 89)):
            e.created_at = now - timedelta(days=days)
        db.commit()
    with site.factory() as db:
        assert intake.purge_uncollected(db, now) == 1
        db.commit()
    assert sorted(e.id for e in entries(site)) == [ids[1], ids[2]]


def test_the_worker_sweep_runs_the_purge(site):
    c, link = turn_on(site)
    send(site, link)
    with site.factory() as db:
        db.scalar(select(IntakeEntry)).created_at = datetime.now(timezone.utc) - timedelta(days=100)
        db.commit()
    worker.sweep(site.factory, site.settings, site.box, lambda *a, **k: None, force=True)
    assert entries(site) == []


# --- export, delete-everything, logs ------------------------------------------------------------------------------
def test_export_and_delete_everything_still_cover_collected_entries(site):
    c, link = turn_on(site)
    send(site, link)
    act(site, c, people(c)[0]["id"], "add")
    with site.factory() as db:
        rows = scope_of(site, db).intake_entries_json()
        assert rows[0]["collected"]
        scope_of(site, db).delete_everything()
        assert db.scalar(select(IntakeEntry)) is None and db.scalar(select(Contact)) is None


def test_no_entry_text_in_logs_when_people_are_handled(site, caplog):
    c, link = turn_on(site)
    make_contact(site)
    with caplog.at_level(logging.DEBUG):
        send(site, link, name="Ada Lovelace", note="secret-note-xyz")
        eid = people(c)[0]["id"]
        act(site, c, eid, "not-same")
        act(site, c, eid, "add")
    assert "secret-note-xyz" not in caplog.text and "ada@example.org" not in caplog.text


def test_split_links_and_keys():
    assert intake.split_links("see https://a.b/c, and www.d.e. ok") == ("see and ok", ["https://a.b/c", "https://www.d.e"])
    assert intake.split_links("") == ("", [])
    assert intake.split_links("http://a.b/c and awww.x.y and http://www.q.r") == (
        "http://a.b/c and awww.x.y and http://www.q.r", [])               # only https; www needs a word boundary
    assert intake.phone_key("+31 6 12345678") == intake.phone_key("0612345678") == "612345678"
    assert intake.phone_key("12") == ""
    assert intake.name_key("Ada") == "" and intake.name_key(" ADA  Lovelace") == "ada lovelace"


def test_migration_adds_the_columns_and_goes_back(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect
    from .test_hosting import alembic_cfg
    url = f"sqlite:///{tmp_path}/m.db"
    command.upgrade(alembic_cfg(url), "head")
    cols = {c["name"] for c in inspect(create_engine(url)).get_columns("intake_entries")}
    assert {"dup_contact_id", "not_same_of", "contact_id", "undo_json"} <= cols
    command.downgrade(alembic_cfg(url), "0018")
    assert "dup_contact_id" not in {c["name"] for c in inspect(create_engine(url)).get_columns("intake_entries")}


def test_auto_add_never_adds_when_the_address_belongs_to_a_hidden_contact(site):
    c, link = turn_on(site)
    site.post(c, "/settings/intake", {"intake_enabled": "yes", "display_name": "Guy", "intro": "", "auto_add": "yes"})
    hid = make_contact(site)
    with site.factory() as db:
        scope_of(site, db).set_contact_hidden(hid, True)
    send(site, link)
    with site.factory() as db:
        assert len(db.scalars(select(Contact)).all()) == 1
    assert len(people(c)) == 1


def test_merge_refuses_when_links_would_pass_2000_characters(site):
    c, link = turn_on(site)
    long = [f"https://example.org/{i}/" + "x" * 270 for i in range(6)]
    kid = make_contact(site, links="\n".join(long))
    send(site, link, note="https://new.example.org/" + "y" * 255)
    r = act(site, c, people(c)[0]["id"], "merge")
    assert r.status_code == 409 and "Dismiss" in r.json()["detail"]
    with site.factory() as db:
        assert db.get(Contact, kid).links == "\n".join(long) and db.scalar(select(IntakeEntry.collected_at)) is None


def test_dismissed_entries_are_purged_after_30_days(site):
    c, link = turn_on(site)
    send(site, link)
    send(site, link, name="Grace Hopper", email="g@example.org", phone="")
    ids = [p["id"] for p in people(c)]
    act(site, c, ids[0], "dismiss")
    now = datetime.now(timezone.utc)
    with site.factory() as db:
        assert intake.purge_uncollected(db, now + timedelta(days=29)) == 0
        assert intake.purge_uncollected(db, now + timedelta(days=31)) == 1
        db.commit()
    assert [e.id for e in entries(site)] == [ids[1]]


# --- part 2: the reason a person looks like a duplicate, the welcome mark, per-person toasts ----------------------
def test_duplicate_reason_and_welcome_mark_in_the_people_list(site):
    c, link = turn_on(site)
    first = make_contact(site, name="Someone Else", addr="main@example.org")
    with site.factory() as db:
        db.add(ContactEmail(user_id=db.scalar(select(User.id)), contact_id=first, email="ada@example.org"))
        db.commit()
    send(site, link)                                                        # alternate address
    make_contact(site, name="Grace Hopper", addr="grace@example.org", phone="+31 (0)6 12 34 56 78")
    send(site, link, name="G H", email="x@example.org", phone="06 12345678")
    make_contact(site, name="  alan   TURING ", addr="alan@example.org")
    send(site, link, name="Alan Turing", email="other@example.org", phone="")
    send(site, link, name="Alan", email="other2@example.org", phone="")
    ps = people(c)
    assert [p["dup"]["why"] if p["dup"] else None for p in ps] == ["same email", "same phone", "same name", None]
    assert all("welcome" in p for p in ps)
    js = c.get("/static/m/crm.js").text
    assert " added themselves" in js and "Possibly " in js and "Worked out when the form entry came in" in js


# --- parity 13 Dec: the matching is the Mac's (+tag, Gmail dots), the Status tags mean what the Mac means ----
def test_form_entry_matches_a_plus_tagged_or_gmail_dotted_address(site):
    c, link = turn_on(site)
    gid = make_contact(site, name="Gina Gee", addr="gina.gee@gmail.com")
    send(site, link, name="G", email="ginagee+form@gmail.com", phone="")
    ps = people(c)
    assert ps[0]["dup"]["id"] == gid and ps[0]["dup"]["why"] == "same email" and "phone" in ps[0]["dup"]
    other = make_contact(site, name="Ann Jansen", addr="a.jansen@firm.nl")
    send(site, link, name="A", email="ajansen@firm.nl", phone="")           # dots only fold at Gmail
    assert people(c)[1]["dup"] is None


def test_status_tags_new_edited_and_duplicate_mean_what_the_mac_means(site):
    c, link = turn_on(site)
    existing = make_contact(site, name="Ada Lovelace", addr="ada.old@example.org")
    send(site, link, name="Ada Lovelace", email="ada@example.org", phone="")       # same full name: a possible duplicate
    pid = people(c)[0]["id"]
    assert people(c)[0]["dup"]["id"] == existing
    assert act(site, c, pid, "add").status_code == 200                              # Add anyway
    rows = {r["name"] + r["email"]: r for r in c.get("/m/api/contacts").json()["contacts"]}
    new = rows["Ada Lovelaceada@example.org"]
    tags = [s["t"] for s in new["status"]]
    assert "new" in tags and "duplicate?" in tags and "edited" in tags             # a form entry waiting on a look
    old = rows["Ada Lovelaceada.old@example.org"]                                   # hand-made too, nothing wrong with it
    assert "duplicate?" not in [s["t"] for s in old["status"]]


def test_mail_made_contacts_are_never_new_or_edited_and_same_name_alone_is_not_a_duplicate(site):
    from .test_contacts import seed, msg
    c = site.login("owner@example.com")
    u, mb = seed(site)
    msg(site, u, mb, "inbox", "pat2@x.org", "Pat Doe", 5, "Hi")
    msg(site, u, mb, "sent", "pat2@x.org", "Pat Doe", 4, "Re: Hi")
    d = c.get("/m/api/contacts").json()["contacts"]
    assert len(d) == 2 and all(r["status"] == [] for r in d)
    tok = site.csrf(c)
    c.post(f"/m/api/contacts/{d[0]['id']}/edit", data={"csrf_token": tok, "notes": "touched by hand"})
    after = {r["id"]: [s["t"] for s in r["status"]] for r in c.get("/m/api/contacts").json()["contacts"]}
    assert after[d[0]["id"]] == ["edited"] and after[d[1]["id"]] == []


def test_crm_js_asks_already_in_your_crm_announces_late_arrivals_and_creates_the_badge():
    js = open("mailroom_web/static/m/crm.js").read()
    for needle in ('"Already in your CRM?"', '"Merge into them"', '"Not the same person"', '"Open both"', '"Later"',
                   "announcedIds", 'document.createElement("b")'):
        assert needle in js
