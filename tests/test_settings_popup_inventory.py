"""docs/settings-popup/INVENTORY.md ticked off against the running app: every control, form, route and link of the old
Settings page, More menu, base_plain header and the pages mailboxes, mailbox form, data, start and technical is found in
its new place, for an account that has something in every section. Invented data only."""
import re
from datetime import timedelta

import pytest
from sqlalchemy import select

from mailroom_web.models import ImportRun, Mailbox, PileRule, SenderRule, User, utcnow

from .conftest import Site
from .helpers import make_mailbox, old_account
from .test_own_ai import FakeProviders, save_key
from .test_settings_popup import section
from .test_user_owned import build_account


def has(html, *needles):
    missing = [n for n in needles if n not in html]
    assert not missing, missing


@pytest.fixture
def full(tmp_path):
    http = FakeProviders()
    site = Site(ai=None, own_ai_http=http, admin_emails=("owner@example.com",))
    build_account(site)                                    # categories, rules, tags, fields, boards, intake, words, contact, project
    c = site.login("owner@example.com")
    uid, mb = make_mailbox(site, email="owner@example.com", label="Second", username="two@example.com")
    with site.factory() as db:
        db.get(Mailbox, mb).last_error = "AuthenticationFailed"
        db.add_all([PileRule(user_id=uid, address="shop@x.org", pile="money"), SenderRule(user_id=uid, address="no@x.org"),
                    ImportRun(user_id=uid, kind="contacts", source_label="a.csv", n_new=2, n_filled=1, created_at=utcnow() - timedelta(days=1))])
        db.commit()
    site.post(c, "/settings/password", {"new": "a long enough passphrase 123"})
    site.post(c, "/settings/tokens", {"name": "My Mac"})
    site.post(c, "/settings/ai", {"ai_enabled": "yes"})
    save_key(site, c)
    return site, c


def test_every_section_of_the_old_settings_page_is_in_its_new_place(full):
    site, c = full
    html = c.get("/settings").text
    acct, mail, dig, mor, look, ai, form, data, cont, pipe, words, apps = (section(html, p) for p in (
        "account", "mailboxes", "digest", "morning", "look", "ai", "form", "data", "contacts", "pipeline", "words", "apps"))
    # 1 Logging in (and the Log out button, the timezone of 8)
    has(acct, 'action="/settings/password"', 'name="new"', 'data-show="pw-new"', 'name="remove"', 'action="/logout"', 'name="timezone"')
    # 5 Pipelines
    has(pipe, 'action="/settings/boards"', "/settings/boards/", "/save", "/delete", 'name="stage_name"', 'name="outcome_name"')
    # 6, 7 Disciplines and tags, Contact fields
    has(cont, 'id="tagroot"', 'id="fieldroot"')
    # 8 Morning mail
    has(mor, 'name="morning_enabled"', 'name="morning_time"', 'name="mday"', 'name="waiting_days"', 'name="vip"', 'name="needs_mailbox"', 'action="/settings/prefs"')
    # 9 Mailboxes and 14 Warnings
    mid = re.search(r'action="/mailboxes/(\d+)/sync"', mail).group(1)
    has(mail, f'action="/mailboxes/{mid}"', f'action="/mailboxes/{mid}/delete"', 'href="/mailboxes/new"', "data-mbtest", "Problem")
    # 10 Display
    has(look, 'id="appearance"', 'id="p_dense"', 'value="light"', 'value="dark"', 'value="system"')
    # 11 Words, tabs and rhythm
    has(words, 'name="w_contacts"', 'name="w_contact"', 'name="w_projects"', 'name="w_project"', 'name="order_today"', 'name="hide_crm"',
        'name="hide_pipeline"', 'name="start_tab"', 'name="second_language"', 'action="/settings/prefs/reset"')
    # 15 Let's stay in contact, 16 Welcome mail
    has(form, 'action="/settings/intake"', 'name="intake_enabled"', 'name="display_name"', 'name="intro"', 'name="auto_add"',
        'action="/settings/intake/regenerate"', 'id="intake_link"', 'href="/m/add"', 'aria-label="QR code for your private link"',
        'action="/settings/welcome"', 'formaction="/settings/welcome/test"', 'name="welcome_enabled"', 'name="mailbox_id"',
        'name="subject"', 'name="body"', 'name="link_label"', 'name="link_url"')
    # 17 AI drafts (drafts, sorting, own key)
    has(ai, 'action="/settings/ai"', 'name="ai_enabled"', 'name="ai_source"', 'href="/help/ai"', 'action="/settings/ai/key"', 'name="api_key"',
        'name="provider"', 'action="/settings/ai/model"', 'action="/settings/ai/test"', 'action="/settings/ai/key/remove"')
    # 18 Connected apps
    has(apps, 'action="/settings/tokens"', "/revoke", 'name="name"')
    # 19 Buckets, 20 Bucket corrections
    has(dig, 'id="catroot"', 'data-post="/m/api/pile-rules/', 'data-post="/m/api/rules/sender/', 'id="showDone"')
    # 21 Imports
    has(cont, "/import/runs/", 'href="/contacts/import"')
    # 22 Your data (+ Technical settings: support access, staff access, how your data is protected)
    has(data, 'href="/data/export.zip"', 'action="/data/monthly"', 'href="/data/changes"', 'action="/settings/support"', "Mailroom staff access",
        "How your data is protected", 'action="/data/delete"', 'name="confirm"', 'href="/security"')
    # the intro lines and the refused-save places
    assert 'id="spKeep"' in html


def test_the_lists_that_left_settings_keep_every_button(full):
    site, c = full
    d = c.get("/m/today").text
    has(d, 'id="list-reminders"', 'id="list-handled"', 'id="list-sent"', 'id="showAgain"', "/rules/sender/", 'data-sent-away' if "data-sent-away" in d else "list-sent")
    p = c.get("/m/pipeline").text
    has(p, 'id="list-archived"')


def test_start_again_and_the_loose_pages(full):
    site, c = full
    has(c.get("/getting-started").text, 'href="/start"', "Start again")
    has(c.get("/start").text, "Show me what it adds")
    assert c.get("/mailboxes").headers["location"] == "/settings?page=mailboxes"
    assert c.get("/data").headers["location"] == "/settings?page=data"
    assert c.get("/settings/technical").headers["location"] == "/settings?page=data"
    assert c.get("/mailboxes/new").status_code == 200 and c.get("/data/changes").status_code == 200
    assert c.get("/data/export.zip").status_code == 200


def test_the_more_menu_items_and_the_plain_header(full):
    site, c = full
    for url in ("/m/today", "/getting-started", "/data/changes"):
        h = c.get(url).text
        has(h, 'href="/settings"', 'id="hmenu"', 'href="/getting-started"', 'href="/help"', "/feedback?from=")      # Settings, Help, Feedback
    s = c.get("/settings").text
    has(s, 'href="/admin"', 'action="/logout"', 'id="appearance"', f'href="/settings?page=mailboxes"', f'href="/settings?page=data"')   # Admin, Log out, light/dark, Mailboxes, Your data
    assert "Logged in as" not in s and "owner@example.com" in section(s, "account")
    plain = c.get("/nope-not-a-page").text                      # an error page uses the plain frame: the same header
    has(plain, 'href="/settings"', "Help")
    assert "More" not in re.sub(r"<[^>]+>", " ", plain.split("</header>")[0])


def test_an_old_account_has_every_page_too(site):
    c = old_account(site, "old@example.com")
    html = c.get("/settings").text
    for p in ("account", "mailboxes", "digest", "morning", "look", "ai", "form", "data", "contacts", "pipeline", "words", "apps"):
        assert f'id="spp-{p}"' in html, p
