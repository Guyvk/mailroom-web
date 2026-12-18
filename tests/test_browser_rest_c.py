"""Browser checks for the Digest page's remaining Mac behaviour (parity area C): search words, jumping to a
hidden bucket, the dialog's Escape, Fetch new mail, the warning notice, appearance and the tab counts.

Run with `-m browser`. Local and made up, like tests/test_browser_journeys.py.
"""
import re

import pytest

from .helpers import make_mailbox
from .test_browser_journeys import ME, SIZES, chromium, live  # noqa: F401  (fixtures)
from .test_contacts import msg

pytestmark = pytest.mark.browser


def _sign_in(page, live):
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    page.wait_for_url(lambda u: "/login" not in u and "token=" not in u)


def _seed(live):
    u, mb = make_mailbox(live, email=ME, username=ME)
    msg(live, u, mb, "sent", "tom@becker-bau.example", "Tom Becker", 200, "Earlier mail of yours")   # Needs you = people you wrote to
    msg(live, u, mb, "inbox", "tom@becker-bau.example", "Tom Becker", 2, "Photos for Thursday")
    msg(live, u, mb, "inbox", "news@letters.example", "News", 0, "This week in paper", bulk=True)
    return u, mb


def test_search_empty_words_jump_modal_and_tab_counts(chromium, live):  # noqa: F811
    _seed(live)
    ctx = chromium.new_context(**SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/today")
        page.wait_for_selector(".bucket")
        # the sender's address is searched too (the Mac searches from, subject, snippet, address, account)
        page.fill("#mq", "becker-bau")
        assert "1 message matches" in page.inner_text("#lede")
        page.fill("#mq", "zzzz")
        assert page.inner_text("#list").strip() == "Nothing matches that search."
        page.fill("#mq", "")
        # Pipeline shows no count until it holds something; the CRM always shows one
        pipe = page.locator("#tabs .tab", has_text="Pipeline").inner_text()
        assert pipe.strip() == "Pipeline"
        assert re.search(r"CRM\s*\d", page.locator("#tabs .tab", has_text="CRM").inner_text())
        # hiding a bucket, then pressing its pill name, shows it again and lands on it
        page.locator(".pill .dot").nth(1).click()
        assert page.locator("#b-needsyou").count() == 1 and page.locator(".bucket").count() == 1
        page.locator(".pill.off .lbl").click()
        assert page.locator(".bucket").count() == 2
        # Escape in a dialog takes the safe choice and closes it; a click beside it does nothing
        page.click("text=Photos for Thursday")
        page.locator(".msg.expanded .act.later").click()
        page.wait_for_selector("#modal.on")
        page.mouse.click(5, 5)
        assert page.evaluate("document.getElementById('modal').classList.contains('on')")
        page.keyboard.press("Escape")
        assert not page.evaluate("document.getElementById('modal').classList.contains('on')")
        assert errors == []
    finally:
        ctx.close()


def test_fetch_new_mail_updates_the_page_without_a_reload(chromium, live):  # noqa: F811
    live.fill_mailbox()
    ctx = chromium.new_context(**SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    try:
        _sign_in(page, live)
        page.goto(live.url + "/mailboxes/new?other=1")
        page.get_by_label("Your email address").fill(ME)
        page.get_by_role("button", name="Continue").click()
        page.get_by_label(re.compile("^Incoming server")).wait_for()
        page.get_by_label(re.compile("^Name")).fill("Work")
        page.get_by_label(re.compile("^Incoming server")).fill("imap.example.com")
        page.get_by_label(re.compile("^Username")).fill(ME)
        page.get_by_label("Password").fill("app-pass-for-tests")
        page.get_by_label(re.compile("^Outgoing server")).fill("smtp.example.com")
        page.get_by_role("button", name="Connect", exact=True).click()
        live.work()
        page.goto(live.url + "/m/today")
        page.wait_for_selector(".bucket")
        before = page.locator(".msg").count()
        with page.expect_response("**/m/api/fetch"):
            page.click("#fetchBtn")
        assert page.inner_text("#fetchBtn") == "Fetching…"
        live.work()                                      # the worker reads the flagged mailbox
        page.get_by_text("New mail is in and the page was updated.").wait_for()
        assert page.inner_text("#fetchBtn") == "Fetch new mail"
        assert page.locator(".msg").count() == before
    finally:
        ctx.close()


def test_warning_notice_stays_until_put_away_and_comes_back_with_undo(chromium, live):  # noqa: F811
    from sqlalchemy import update

    from mailroom_web.models import Mailbox
    _, mb = _seed(live)
    with live.factory() as db:
        db.execute(update(Mailbox).where(Mailbox.id == mb).values(last_error="Login failed"))
        db.commit()
    ctx = chromium.new_context(**SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/today")
        warn = page.locator(".toast.warn.hw")
        warn.wait_for()
        assert "1 of 1 account did not fetch" in warn.inner_text()
        assert "Login failed" not in warn.inner_text() and "could not read this mailbox" in warn.inner_text()   # b3: plain words
        page.wait_for_timeout(1500)
        assert warn.count() == 1                         # no timer on it
        warn.get_by_role("button", name="Put this away").click()
        assert page.locator(".toast.warn.hw").count() == 0
        page.get_by_text("put away on this device").wait_for()
        page.get_by_role("button", name="Undo").click()
        assert page.locator(".toast.warn.hw").count() == 1
        page.locator(".toast.warn.hw").get_by_role("button", name="Put this away").click()
        page.reload()
        page.wait_for_selector(".bucket")
        page.wait_for_timeout(500)
        assert page.locator(".toast.warn.hw").count() == 0, "put away is remembered on this device"
    finally:
        ctx.close()


def test_appearance_is_light_unless_chosen_and_system_is_followed(chromium, live):  # noqa: F811
    _seed(live)
    ctx = chromium.new_context(color_scheme="dark", **SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/today")
        page.wait_for_selector(".bucket")
        assert page.evaluate("document.documentElement.getAttribute('data-appearance')") == "light"
        page.evaluate("localStorage.setItem('mr-theme', 'system')")
        page.reload()
        assert page.evaluate("document.documentElement.getAttribute('data-appearance')") == "dark"
        page.emulate_media(color_scheme="light")         # followed while the page is open
        page.wait_for_function("() => document.documentElement.getAttribute('data-appearance') === 'light'")
        page.goto(live.url + "/settings")
        page.locator("[data-flip=display]").click()
        assert page.locator("#appearance input[value=system]").is_checked()
        page.locator("#appearance input[value=dark]").check()
        assert page.evaluate("document.documentElement.getAttribute('data-appearance')") == "dark"
    finally:
        ctx.close()
