"""Parity D: Settings sections and every signed-in page in the Mac shell with the Mac's behaviour.
API + JS-source tests in the style of tests/test_carbon*.py (the browser run is in tests/test_browser_parity_d.py)."""
import re
from datetime import timedelta
from pathlib import Path

from mailroom_web.models import Outbox, utcnow
from .test_data import seed

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "mailroom_web" / "static"


def test_every_signed_in_page_is_drawn_in_the_mac_shell(site):
    c = site.login("owner@example.com")
    for path in ("/settings", "/mailboxes", "/mailboxes/new", "/data", "/help", "/contacts/import", "/feedback",
                 "/settings/technical", "/start", "/contacts", "/projects"):
        html = c.get(path, follow_redirects=True).text
        assert 'id="hmenu"' in html and 'id="gearBtn"' in html and 'id="tabs"' in html, path    # the Mac header, tabs, Help menu and gear
        assert "/static/m/mac.css" in html, path


def test_footer_links_and_feedback_button_are_styled_for_the_shell(site):
    css = (STATIC / "m" / "web.css").read_text()
    assert "footer#foot a{color:var(--muted)" in css and "footer#foot a.feedback-fab{position:fixed" in css
    html = site.login("owner@example.com").get("/settings?page=mailboxes").text
    assert 'class="feedback-fab"' in html


def test_display_section_has_the_macs_three_night_modes_and_compact_rows(site):
    html = site.login("owner@example.com").get("/settings").text
    body = html.split('id="spp-look"')[1].split('id="spp-ai"')[0]
    for value in ("light", "dark", "system"):
        assert f'name="appearance" value="{value}"' in body
    for words in ("Night mode", "Match my device", "Compact rows", "Tighter spacing in the message list."):
        assert words in body
    js = (STATIC / "m" / "settings.js").read_text()
    assert "mr-compact" in js and "--row-pad" in js
    theme = (STATIC / "theme.js").read_text()
    assert "mr-compact" in theme and 'addEventListener("change"' in theme      # follows the device while open


def test_sent_lists_seven_days_without_pulled_back_sends_and_says_what_went_wrong(site):
    c = site.login("owner@example.com")
    u, mb = seed(site)
    now = utcnow()
    with site.factory() as db:
        db.add_all([
            Outbox(user_id=u, mailbox_id=mb, status="sent", send_after=now, sent_at=now, to_count=1, filed=True),
            Outbox(user_id=u, mailbox_id=mb, status="sent", send_after=now, sent_at=now, to_count=2, filed=False),
            Outbox(user_id=u, mailbox_id=mb, status="failed", send_after=now, error_class="SendRefused", to_count=3),
            Outbox(user_id=u, mailbox_id=mb, status="cancelled", send_after=now, cancelled_at=now, to_count=4),
            Outbox(user_id=u, mailbox_id=mb, status="sent", send_after=now, sent_at=now, to_count=5, filed=True,
                   created_at=now - timedelta(days=9)),
        ])
        db.commit()
    html = c.get("/m/today").text
    body = html.split('id="list-sent"')[1].split('</details>')[0]
    assert body.count('data-sent-id=') == 3                                      # cancelled and 9-day-old rows are not here
    assert "Reply to 1 person" in body and "Reply to 2 people" in body and "Reply to 3 people" in body
    assert "Reply to 4" not in body and "Reply to 5" not in body
    assert "Not sent" in body and "Not in Sent" in body
    assert "SendRefused" not in body                                              # class names are not wording
    assert "Put this line away" in body
    assert "Nothing has gone out in the last 7 days." in body and 'id="sentNone" hidden' in body


def test_sent_says_nothing_has_gone_out_when_empty(site):
    html = site.login("owner@example.com").get("/m/today").text
    body = html.split('id="list-sent"')[1].split('</details>')[0]
    assert "Nothing has gone out in the last 7 days." in body and 'id="sentNone" hidden' not in body


def test_warnings_section_lists_a_mailbox_that_cannot_be_read(site):
    c = site.login("owner@example.com")
    html = c.get("/settings?page=mailboxes").text
    assert "Problem</span>" not in html and "could not be read" not in html
    u, mb = seed(site)
    with site.factory() as db:
        from mailroom_web.models import Mailbox
        db.get(Mailbox, mb).last_error = "Login failed."
        db.commit()
    body = c.get("/settings?page=mailboxes").text.split('id="spp-mailboxes"')[1].split('id="spp-digest"')[0]
    assert "Problem</span>" in body and "Login failed." not in body and "check the details" in body


def test_handled_section_counts_and_can_show_everything_again(site):
    c = site.login("owner@example.com")
    seed(site)
    body = c.get("/m/today").text.split('id="list-handled"')[1].split('</details>')[0]
    assert "<dt>Handled</dt><dd>1 conversation</dd>" in body
    assert "<dt>Never need a reply</dt><dd>1 sender</dd>" in body
    assert 'id="showAgain"' in body and "Show them all again" in body
    js = (STATIC / "m" / "settings.js").read_text()
    assert "showAgain" in js and "/rules/conversation/" in js


def test_no_inline_script_or_style_on_settings(site):
    html = site.login("owner@example.com").get("/settings").text
    assert not re.search(r"\sstyle=|\son[a-z]+=\"", html)
