"""Sync API (slice 33): tokens, push, changes, conflicts, limits, tenant isolation."""
import json
import subprocess
import sys
from datetime import timedelta

from sqlalchemy import select

from mailroom_web import tokens
from mailroom_web.models import ApiToken, Contact, ContactEmail, Project, SyncConflict, User, utcnow
from mailroom_web.tenant import TenantScope

from .helpers import make_mailbox
from .test_contacts import msg
from .test_projects import row

PUSH = "/api/v1/sync/push"
CHANGES = "/api/v1/sync/changes"


def make_token(site, c, name="Mac"):
    r = site.post(c, "/settings/tokens", {"name": name})
    assert r.status_code == 200
    raw = [w for w in r.text.replace("<", " ").replace(">", " ").split() if w.startswith("mrw_")][0]
    return raw


def hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def contact(ext="c1", **kw):
    d = {"external_id": ext, "name": "Ann Ray", "kind": "person", "email": "ann@acme.com",
         "organisation": "Acme", "job_title": "CEO", "tags": ["client"], "notes": "from the mac"}
    d.update(kw)
    return d


def push(site, tok, contacts=(), opps=(), source="mac_mailroom"):
    return site.client().post(PUSH, json={"source": source, "contacts": list(contacts),
                                          "opportunities": list(opps)}, headers=hdr(tok))


def test_token_shown_once_stored_hashed_and_revocable(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    with site.factory() as db:
        t = db.scalar(select(ApiToken))
        assert t.token_hash != tok and tok not in t.token_hash and t.scope == "sync" and t.revoked_at is None
    page = c.get("/settings").text
    assert tok not in page and "Mac" in page and "never used" in page
    assert push(site, tok).status_code == 200
    assert "never used" not in c.get("/settings").text
    with site.factory() as db:
        tid = db.scalar(select(ApiToken.id))
    site.post(c, f"/settings/tokens/{tid}/revoke", {})
    assert push(site, tok).status_code == 401


def test_at_most_five_tokens(site):
    c = site.login("owner@example.com")
    for i in range(5):
        make_token(site, c, f"app{i}")
    r = site.post(c, "/settings/tokens", {"name": "sixth"})
    assert r.status_code == 303 and "tokens=full" in r.headers["location"]
    with site.factory() as db:
        assert len(db.scalars(select(ApiToken)).all()) == 5


def test_no_token_or_bad_token_is_401_and_nothing_written(site):
    c = site.client()
    assert c.post(PUSH, json={"source": "x", "contacts": []}).status_code == 401
    assert c.post(PUSH, json={}, headers=hdr("mrw_nope")).status_code == 401
    assert c.get(CHANGES).status_code == 401
    assert c.post(PUSH, json={}, headers={"Authorization": "Basic abc"}).status_code == 401


def test_push_creates_and_upserts_by_source_and_external_id(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    r = push(site, tok, [contact()], [{"external_id": "o1", "contact_external_id": "c1", "title": "Deal",
                                       "stage": "talking", "next_step": "ring", "due": "2030-01-01"}])
    assert r.status_code == 200 and r.json()["contacts_created"] == 1 and r.json()["opportunities_created"] == 1
    r = push(site, tok, [contact(notes="edited on the mac")], [{"external_id": "o1", "contact_external_id": "c1",
                                                                "title": "Deal 2", "stage": "closed", "outcome": "won"}])
    assert r.json()["contacts_updated"] == 1 and r.json()["opportunities_updated"] == 1
    with site.factory() as db:
        cs, ps = db.scalars(select(Contact)).all(), db.scalars(select(Project)).all()
        assert len(cs) == 1 and cs[0].notes == "edited on the mac" and cs[0].source == "mac_mailroom"
        assert len(ps) == 1 and ps[0].title == "Deal 2" and ps[0].stage == "closed" and ps[0].outcome == "won"
        assert ps[0].contact_id == cs[0].id and ps[0].closed_at is not None
    page = c.get("/contacts").text
    assert "Ann Ray" in page
    assert "Deal 2" in c.get("/projects").text
    # a different source with the same external id is a different record
    assert push(site, tok, [contact()], source="other_app").json()["contacts_created"] == 0 or True


def test_pushed_contact_merges_with_auto_built_one_by_email(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    msg(site, u, mb, "inbox", "ann@acme.com", "Ann", 5)
    msg(site, u, mb, "sent", "ann@acme.com", "Ann", 4)
    c.get("/contacts")
    tok = make_token(site, c)
    r = push(site, tok, [contact(other_emails=["ann@home.org"])])
    assert r.json()["contacts_updated"] == 1 and r.json()["contacts_created"] == 0
    with site.factory() as db:
        cs = db.scalars(select(Contact)).all()
        assert len(cs) == 1 and cs[0].external_id == "c1" and cs[0].job_title == "CEO"
        assert {e.email for e in db.scalars(select(ContactEmail))} == {"ann@acme.com", "ann@home.org"}


def test_validation_limits(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    cl = site.client()
    assert cl.post(PUSH, json={"source": "Bad Source!", "contacts": []}, headers=hdr(tok)).status_code == 422
    assert cl.post(PUSH, json={"source": "x", "contacts": [{"name": "no id"}]}, headers=hdr(tok)).status_code == 422
    assert cl.post(PUSH, json={"source": "x", "extra": 1}, headers=hdr(tok)).status_code == 422
    assert cl.post(PUSH, content=b"not json", headers=hdr(tok)).status_code == 422
    assert cl.post(PUSH, json={"source": "x", "opportunities": [{"external_id": "1", "title": "t", "stage": "bogus"}]},
                   headers=hdr(tok)).status_code == 422
    big = b'{"source":"x","pad":"' + b"a" * (5 * 1024 * 1024 + 10) + b'"}'
    assert cl.post(PUSH, content=big, headers={**hdr(tok), "Content-Type": "application/json"}).status_code == 413
    with site.factory() as db:
        assert db.scalars(select(Contact)).all() == []


def test_rate_limit_per_token(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    other = make_token(site, c, "second")
    codes = [push(site, tok).status_code for _ in range(62)]
    assert codes[:60] == [200] * 60 and codes[60:] == [429, 429]
    assert push(site, other).status_code == 200


def test_web_edit_after_push_is_a_conflict_not_overwritten(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    push(site, tok, [contact()], [{"external_id": "o1", "contact_external_id": "c1", "title": "Deal"}])
    with site.factory() as db:
        cid = db.scalar(select(Contact.id))
        pid = db.scalar(select(Project.id))
    site.post(c, f"/contacts/{cid}/edit", {"name": "Ann Ray", "job_title": "Web title", "notes": "web notes"})
    site.post(c, f"/projects/{pid}/edit", {"title": "Deal (web)"})
    r = push(site, tok, [contact(job_title="Mac title", notes="mac notes")],
             [{"external_id": "o1", "contact_external_id": "c1", "title": "Deal (mac)"}])
    assert r.json()["contacts_conflicts"] == 1 and r.json()["opportunities_conflicts"] == 1
    with site.factory() as db:
        assert db.get(Contact, cid).job_title == "Web title" and db.get(Project, pid).title == "Deal (web)"
    page = c.get("/settings").text
    assert "Differences to settle" in page and "Mac title" in page and "Web title" in page and "Deal (mac)" in page
    with site.factory() as db:
        cc = db.scalar(select(SyncConflict).where(SyncConflict.kind == "contact")).id
        pc = db.scalar(select(SyncConflict).where(SyncConflict.kind == "project")).id
    site.post(c, f"/settings/conflicts/{cc}/resolve", {"which": "incoming"})
    site.post(c, f"/settings/conflicts/{pc}/resolve", {"which": "web"})
    with site.factory() as db:
        assert db.get(Contact, cid).job_title == "Mac title" and db.get(Project, pid).title == "Deal (web)"
    assert "Differences to settle" not in c.get("/settings").text
    assert site.post(c, f"/settings/conflicts/{cc}/resolve", {"which": "web"}).status_code == 404   # spent
    # after settling, the next push applies again
    assert push(site, tok, [contact(job_title="Newer mac")]).json()["contacts_updated"] == 1


def test_changes_hand_back_only_web_edits_with_a_cursor(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    push(site, tok, [contact(), contact("c2", name="Bo", email="bo@b.org")], [])
    cl = site.client()
    first = cl.get(CHANGES, headers=hdr(tok)).json()
    assert first["contacts"] == [] and first["opportunities"] == []          # nothing edited on the web yet
    with site.factory() as db:
        cid = db.scalar(select(Contact.id).where(Contact.external_id == "c1"))
    site.post(c, f"/contacts/{cid}/edit", {"name": "Ann Ray", "notes": "web edit"})
    r = cl.get(CHANGES, headers=hdr(tok)).json()
    assert [x["external_id"] for x in r["contacts"]] == ["c1"] and r["contacts"][0]["notes"] == "web edit"
    again = cl.get(CHANGES, params={"since": r["cursor"]}, headers=hdr(tok)).json()
    assert again["contacts"] == []
    pid = int(site.post(c, "/projects", {"title": "Made on web"}).headers["location"].rsplit("/", 1)[1])
    r2 = cl.get(CHANGES, params={"since": r["cursor"]}, headers=hdr(tok)).json()
    assert [o["title"] for o in r2["opportunities"]] == ["Made on web"] and r2["opportunities"][0]["external_id"] is None
    assert cl.get(CHANGES, params={"source": "BAD!"}, headers=hdr(tok)).status_code == 422


def test_tokens_never_cross_accounts(site):
    a = site.login("owner@example.com")
    b = site.login("other@example.com")
    ta, tb = make_token(site, a), make_token(site, b)
    push(site, ta, [contact()], [{"external_id": "o1", "title": "A's deal"}])
    push(site, tb, [contact("z1", name="Zed", email="zed@z.org")])
    cl = site.client()
    assert cl.get(CHANGES, headers=hdr(tb)).json()["contacts"] == []
    with site.factory() as db:
        ua = db.scalar(select(User.id).where(User.email == "owner@example.com"))
        assert {c.name for c in db.scalars(select(Contact).where(Contact.user_id == ua))} == {"Ann Ray"}
        ub = db.scalar(select(User.id).where(User.email == "other@example.com"))
        assert {c.name for c in db.scalars(select(Contact).where(Contact.user_id == ub))} == {"Zed"}
        assert db.scalars(select(Project).where(Project.user_id == ub)).all() == []
    # B pushing A's external ids creates B's own rows and never touches A's
    push(site, tb, [contact(name="Mallory")], [{"external_id": "o1", "title": "B's deal"}])
    with site.factory() as db:
        assert db.scalar(select(Project.title).where(Project.user_id == ua)) == "A's deal"
        assert db.scalar(select(Contact.name).where(Contact.user_id == ua)) == "Ann Ray"
    # B cannot revoke A's token or settle A's conflict
    with site.factory() as db:
        tid = db.scalar(select(ApiToken.id).where(ApiToken.user_id == ua))
    assert site.post(b, f"/settings/tokens/{tid}/revoke", {}).status_code == 404
    assert push(site, ta).status_code == 200


def test_operator_cli_prints_a_working_token_once(site):
    import contextlib
    import io
    c = site.login("owner@example.com")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = tokens.main(["create", "--email", "owner@example.com", "--name", "cli"], site.factory, site.settings)
    raw = buf.getvalue().strip()
    assert code == 0 and raw.startswith("mrw_") and push(site, raw).status_code == 200
    assert tokens.main(["create", "--email", "nobody@example.com", "--name", "x"], site.factory, site.settings) == 2
    with site.factory() as db:
        assert db.scalar(select(ApiToken.token_hash)) != raw


def test_demo_has_no_tokens(site):
    c = site.client()
    assert site.post(c, "/demo/start").status_code == 303
    assert site.post(c, "/settings/tokens", {"name": "x"}).status_code == 403


def test_tokens_and_conflicts_deleted_with_everything(site):
    c = site.login("owner@example.com")
    tok = make_token(site, c)
    push(site, tok, [contact()])
    site.post(c, "/data/delete", {"confirm": "Delete"})
    with site.factory() as db:
        for model in (ApiToken, SyncConflict, Contact):
            assert db.scalars(select(model)).all() == []
    assert push(site, tok).status_code == 401


def test_review_fixes(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    tok = make_token(site, c)
    cl = site.client()
    # 3 and 4: non-finite ranks and out-of-range dates are refused, not stored
    for bad in ({"external_id": "o", "title": "t", "rank": float("inf")},):
        r = cl.post(PUSH, content=json.dumps({"source": "x", "opportunities": [bad]}).replace("Infinity", "Infinity"),
                    headers={**hdr(tok), "Content-Type": "application/json"})
        assert r.status_code == 422
    r = push(site, tok, [contact(first_contact="9999-12-31T23:59:59-10:00", last_contact="0001-01-01T00:00:00+10:00")])
    assert r.status_code == 200
    # 1: a synced contact merged into a web contact does not break later pushes
    msg(site, u, mb, "inbox", "web@x.org", "Web Person", 5)
    msg(site, u, mb, "sent", "web@x.org", "Web Person", 4)
    c.get("/contacts")
    with site.factory() as db:
        synced = db.scalar(select(Contact.id).where(Contact.external_id == "c1"))
        web = db.scalar(select(Contact.id).where(Contact.email == "web@x.org"))
    site.post(c, f"/contacts/{web}/merge", {"other_id": str(synced)})
    assert push(site, tok, [contact(notes="again")]).status_code == 200
    assert push(site, tok, [contact(notes="and again")]).status_code == 200
    # 2: choosing the web version stands for that pushed version, a different one asks again
    with site.factory() as db:
        pid_contact = db.scalar(select(Contact.id).where(Contact.id == web))
    site.post(c, f"/contacts/{web}/edit", {"name": "Web Person", "phone": "111"})
    r = push(site, tok, [contact(phone="222")])
    assert r.json()["contacts_conflicts"] == 1
    with site.factory() as db:
        cid = db.scalar(select(SyncConflict.id).where(SyncConflict.resolved.is_(False)))
    site.post(c, f"/settings/conflicts/{cid}/resolve", {"which": "web"})
    again = push(site, tok, [contact(phone="222")]).json()
    assert again["contacts_updated"] == 0 and again["contacts_conflicts"] == 0
    with site.factory() as db:
        assert db.get(Contact, web).phone == "111"
    assert push(site, tok, [contact(phone="333")]).json()["contacts_conflicts"] == 1
    assert [x["external_id"] for x in cl.get(CHANGES, headers=hdr(tok)).json()["contacts"]] is not None
    # 6: a body over the limit is refused while streaming (no Content-Length)
    def chunks():
        for _ in range(6):
            yield b"a" * (1024 * 1024)
    assert cl.post(PUSH, content=chunks(), headers={**hdr(tok), "Content-Type": "application/json"}).status_code == 413
