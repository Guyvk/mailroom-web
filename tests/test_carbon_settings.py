"""Carbon copy 4 (slice 41): Settings in the Mac's folded-card style, /settings."""
import re
from pathlib import Path

from mailroom_web.models import PileRule, SenderRule, User
from .test_demo import start_demo

ROOT = Path(__file__).resolve().parents[1]
SECTIONS = ("reminders", "handled", "archived", "tags", "fields", "display", "morning", "mailboxes", "ai", "apps",
            "sent", "categories", "corrections", "imports", "data")


def test_needs_sign_in_and_has_every_section_folded_with_the_mac_classes(site):
    assert site.client().get("/settings", follow_redirects=False).status_code == 303
    from .helpers import old_account
    c = old_account(site, "owner@example.com")      # an account made before simple start has every section (b7)
    html = c.get("/settings").text
    for sid in SECTIONS:
        assert f'id="sc-{sid}"' in html and f'id="nav-{sid}"' in html, sid
    assert 'class="card sec"' in html and "card sec expanded" not in html.split('class="setwrap"')[1]     # nothing open the first time
    for needle in ('class="setnav"', 'class="setnavh"', 'class="sechead"', 'id="setAll"', 'id="setNone"', "/static/m/settings.js"):
        assert needle in html
    assert not re.search(r"\sstyle=|\son[a-z]+=\"", html)


def test_forms_keep_csrf_and_still_save(site):
    c = site.login("owner@example.com")
    html = c.get("/settings").text
    assert html.count('name="csrf_token"') >= 2
    r = site.post(c, "/settings", {"morning_enabled": "yes", "morning_time": "07:30", "timezone": "UTC"})
    assert r.status_code in (200, 303)
    assert "07:30" in c.get("/settings?saved=1").text


def test_lists_only_this_users_rows_and_undo_buttons_post_to_tenant_routes(site):
    a = site.login("a@example.com")
    b = site.login("b@example.com")
    with site.factory() as db:
        ua = db.query(User).filter_by(email="a@example.com").one().id
        ub = db.query(User).filter_by(email="b@example.com").one().id
        db.add_all([SenderRule(user_id=ua, address="mine@x.org"), SenderRule(user_id=ub, address="theirs@x.org"),
                    PileRule(user_id=ua, address="shop@x.org", pile="money"), PileRule(user_id=ub, address="other@x.org", pile="money")])
        db.commit()
    ha = a.get("/settings").text
    assert "mine@x.org" in ha and "shop@x.org" in ha
    assert "theirs@x.org" not in ha and "other@x.org" not in ha
    m = re.search(r'data-post="(/m/api/pile-rules/(\d+)/undo)"', ha)
    hb = b.get("/settings").text
    other = re.search(r'data-post="/m/api/pile-rules/(\d+)/undo"', hb).group(1)
    assert site.post(a, f"/m/api/pile-rules/{other}/undo").status_code == 404      # someone else's row
    assert site.post(a, m.group(1)).status_code == 200


def test_demo_gets_403(site):
    c = start_demo(site)
    assert c.get("/settings").status_code == 403


def test_settings_script_has_no_inline_style_and_remembers_folding_in_the_browser():
    js = (ROOT / "mailroom_web/static/m/settings.js").read_text()
    assert "style=" not in js and "innerHTML" not in js
    assert "localStorage" in js and "mr-settings-open" in js


def test_nothing_secret_on_the_page(site):
    c = site.login("owner@example.com")
    site.add_mailbox(c)
    html = c.get("/settings").text
    assert "hunter2" not in html and "password_enc" not in html


def test_script_detects_timezone_and_opens_old_sec_anchors():
    js = (ROOT / "mailroom_web/static/m/settings.js").read_text()
    assert "data-detect-zone" in js and "resolvedOptions" in js
    assert '(sec|sc)-' in js            # /settings#sec-imports (old links) opens the Imports card
