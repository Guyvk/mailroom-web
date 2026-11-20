"""The Mac-style /m/ pages must let a new user add a mailbox and log out."""
import re
from pathlib import Path

from .helpers import make_mailbox

STATIC = Path(__file__).resolve().parent.parent / "mailroom_web" / "static" / "m"


def _logout_form(html):
    m = re.search(r'<form method="post" action="/logout">(.*?)</form>', html, re.S)
    assert m, "no POST logout form"
    assert 'name="csrf_token"' in m.group(1)


def test_m_base_has_more_menu_with_logout_and_mailboxes(site):
    c = site.login("new@example.com")
    for path in ("/m/today", "/m/crm", "/m/pipeline", "/settings"):
        html = c.get(path).text
        assert 'id="mmore"' in html and "More" in html
        assert 'href="/mailboxes"' in html and 'href="/data"' in html and 'href="/help"' in html
        assert "Signed in as new@example.com" in html
        assert "Switch light or dark" in html
        assert "Log out" in html
        _logout_form(html)
        assert "/feedback?from=" in html
        assert 'href="/admin"' not in html          # not an admin
        assert 'id="tabs"' in html and 'id="hslot"' in html


def test_admin_link_only_for_admins(site):
    from .conftest import Site
    html = Site(admin_emails=("boss@example.com",)).login("boss@example.com").get("/m/today").text
    assert 'href="/admin"' in html


def test_empty_user_gets_add_mailbox_links(site):
    c = site.login("new@example.com")
    assert c.get("/m/api/digest").json()["mailboxes"] == 0
    for path in ("/m/crm", "/m/pipeline"):
        assert 'href="/mailboxes/new"' in c.get(path).text
    s = c.get("/settings").text
    assert 'href="/mailboxes/new"' in s
    _logout_form(s)


def test_users_with_a_mailbox_do_not_get_the_empty_links(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    for path in ("/m/crm", "/m/pipeline"):
        assert 'href="/mailboxes/new"' not in c.get(path).text


def test_digest_js_empty_state_links_to_new_mailbox_and_hides_plus():
    js = (STATIC / "digest.js").read_text()
    head = js[js.index("function header()"):]
    branch = head[head.index("if (!D.mailboxes)"):head.index("return;")]
    assert "/mailboxes/new" in branch and "Add a mailbox" in branch
    pills = js[js.index("function pills()"):]
    assert "if (!D.mailboxes) return;" in pills[:200]
