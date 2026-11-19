"""Carbon copy of the Mac page (slices 38-41): the /m/ shell and its JSON."""
import re

from .test_today import add
from .helpers import make_mailbox


def test_m_today_needs_sign_in(site):
    r = site.client().get("/m/today", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert site.client().get("/m/api/digest", follow_redirects=False).status_code == 303


def test_m_shell_has_mac_frame_and_no_inline_script(site):
    c = site.login("owner@example.com")
    html = c.get("/m/today").text
    for needle in ('id="tabs"', 'id="hslot"', 'id="toasts"', 'id="panel"', 'id="lede"', 'id="pills"',
                   "/static/m/mac.css", "/static/m/digest.js"):
        assert needle in html
    assert not re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert "onclick=" not in html


def test_digest_json_is_tenant_scoped(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    d = c.get("/m/api/digest").json()
    assert d["mailboxes"] == 1 and [r["subject"] for r in d["waiting"]] == ["ALPHA"]
    other = site.login("other@example.com")
    d2 = other.get("/m/api/digest").json()
    assert d2["waiting"] == [] and d2["mailboxes"] == 0


def test_carbon_views_setting_parses():
    from mailroom_web.config import load_settings
    assert load_settings({"MAILROOM_SECRET_KEY": "k" * 32, "CARBON_VIEWS": "Today, contacts"}).carbon_views == ("today", "contacts")


def test_digest_json_has_buckets_with_threads_and_pile_rows(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    add(site, u, mb, "a@x.org", 3, "ALPHA")
    d = c.get("/m/api/digest").json()
    assert [b["id"] for b in d["buckets"]][:2] == ["needsyou", "people"]
    row = d["buckets"][0]["items"][0]
    assert row["subject"] == "ALPHA" and row["thread"] and row["initials"]
    assert c.get("/m/api/digest").json()["buckets"][0]["items"][0]["id"] == row["id"]


def test_m_actions_are_csrf_tenant_scoped_and_undoable(site):
    c = site.login("owner@example.com")
    u, mb = make_mailbox(site)
    mid = add(site, u, mb, "a@x.org", 3, "ALPHA")
    assert c.post(f"/m/api/messages/{mid}/done", data={}).status_code == 403   # no csrf token
    tok = site.csrf(c)
    r = c.post(f"/m/api/messages/{mid}/done", data={"csrf_token": tok})
    assert r.status_code == 200 and "/undo" in r.json()["undo"]
    assert c.get("/m/api/digest").json()["waiting"] == []
    assert c.post(r.json()["undo"], data={"csrf_token": tok}).status_code == 200
    assert len(c.get("/m/api/digest").json()["waiting"]) == 1
    other = site.login("other@example.com")
    t2 = site.csrf(other)
    assert other.post(f"/m/api/messages/{mid}/done", data={"csrf_token": t2}).status_code == 404
    assert other.post(f"/m/api/messages/{mid}/later", data={"csrf_token": t2, "choice": "tomorrow"}).status_code == 404
    assert other.get(f"/m/api/messages/{mid}").status_code == 404
