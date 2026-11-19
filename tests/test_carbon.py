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
