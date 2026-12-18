"""Simple start c4/c5 at 375 px: the longer words (Digest, CRM, "Wrong bucket?", "Log in with the code", "Add an
opportunity") must not break a button or a tab, and the pages must not scroll sideways. Logs in the way
tests/test_browser_signin.py does. Run with `-m browser`. Invented data only."""
import re

import pytest
from sqlalchemy import select

from mailroom_web.models import User
from mailroom_web.tenant import TenantScope

from .test_browser_journeys import ME, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

PHONE = {"viewport": {"width": 375, "height": 740}}


def _no_side_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), page.url


def _nothing_clipped(page):
    """Every visible button, tab and link-button holds its own text (no word runs out of its box)."""
    bad = page.evaluate("""() => [...document.querySelectorAll('button, .btn, .tab, a.button, summary.button, .act')]
      .filter(e => e.offsetParent !== null && e.getClientRects().length && e.textContent.trim())
      .filter(e => { const s = getComputedStyle(e); return s.overflow === 'hidden' || s.textOverflow === 'ellipsis'; })
      .filter(e => e.scrollWidth > e.clientWidth + 1)
      .map(e => e.textContent.trim().slice(0, 40))""")
    assert not bad, (page.url, bad)


def _log_in(page, live):  # noqa: F811
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    assert page.get_by_role("button", name="Log in with the code").is_visible()
    _no_side_scroll(page)
    _nothing_clipped(page)
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u and "/login" not in u)


def test_chosen_words_fit_a_phone(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**PHONE)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    bad = []
    page.on("console", lambda m: bad.append(m.text) if "Content Security Policy" in m.text or "Refused to" in m.text else None)
    page.on("pageerror", lambda e: bad.append(str(e)))
    try:
        _log_in(page, live)
        with live.factory() as db:
            user = db.scalar(select(User).where(User.email == ME))
            TenantScope(db, user, live.settings, live.box).create_mailbox(
                label="Main", imap_host="imap.example.com", imap_port=993, username=ME, password="imap-pass-xyz",
                smtp_host="", smtp_port=587)
        live.fill_mailbox()
        live.work()
        page.goto(live.url + "/m/today")
        page.locator(".msg, .row").first.wait_for()
        names = [t.strip() for t in page.locator(".tabs .tab").all_inner_texts()]
        assert any(n.startswith("Digest") for n in names) and any(n.startswith("CRM") for n in names), names
        assert page.get_by_role("button", name="Wrong bucket?").first.is_visible()
        assert page.get_by_role("button", name="Handled").first.is_visible()
        assert page.get_by_role("button", name="Remind me").first.is_visible()
        _no_side_scroll(page)
        _nothing_clipped(page)
        for path in ("/m/crm", "/m/pipeline", "/settings", "/help/why-waiting", "/help", "/data"):
            page.goto(live.url + path)
            page.wait_for_load_state("networkidle")
            _no_side_scroll(page)
            _nothing_clipped(page)
        page.goto(live.url + "/m/pipeline")
        page.wait_for_load_state("networkidle")
        assert page.locator(".tabs .tab").first.is_visible()
        page.goto(live.url + "/settings")
        page.locator("#sc-categories .sechead").click()          # Settings > Buckets
        page.get_by_role("button", name="Add bucket").wait_for()
        _no_side_scroll(page)
        _nothing_clipped(page)
        assert not bad, bad
    finally:
        ctx.close()
