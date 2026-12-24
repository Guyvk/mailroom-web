"""The two-step Add a mailbox screen in a real browser, at 375 px (phone) and 1440 px (desktop). Run with `-m browser`.
Local and made up: a fake mail server, example addresses, no network."""
import os
import re

import pytest

from .test_browser_journeys import Live, chromium, live  # noqa: F401  (fixtures)
from .test_browser_simple_start import _sign_in

pytestmark = pytest.mark.browser

PHONE = dict(viewport={"width": 375, "height": 667}, is_mobile=True, has_touch=True, device_scale_factor=2)
DESKTOP = dict(viewport={"width": 1440, "height": 900})
CODE = "abcd efgh ijkl mnop"
NO_SIDEWAYS = "document.scrollingElement.scrollWidth - document.documentElement.clientWidth"


def _page(chromium, live, email, size=PHONE):  # noqa: F811
    ctx = chromium.new_context(**size)
    ctx.route(re.compile(r"https://(accounts\.google\.com|myaccount\.google\.com|account\.apple\.com)/.*"),
              lambda route: route.fulfill(status=200, content_type="text/html", body="<p>provider page</p>"))
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    _sign_in(page, live, email)
    page.goto(live.url + "/mailboxes/new")
    return ctx, page


def _shot(page, name):
    if os.environ.get("SHOT"):
        page.screenshot(path=f'{os.environ["SHOT"]}-{name}.png', full_page=True)


def _paste(page, text):
    page.evaluate("""(t) => { const b = document.getElementById('password'); b.focus(); b.value = t;
                              b.dispatchEvent(new Event('paste', {bubbles: true})); }""", text)


@pytest.mark.parametrize("size", [PHONE, DESKTOP], ids=["375px", "1440px"])
def test_gmail_two_screens_fit_and_the_google_button_switches_to_the_code(chromium, live, size):  # noqa: F811
    ctx, page = _page(chromium, live, "nora.test@gmail.com", size)
    try:
        page.get_by_role("heading", name="Get your code").wait_for()
        assert page.locator("#step-get .addr").get_by_text("nora.test@gmail.com").is_visible() and page.get_by_role("link", name="Change", exact=True).is_visible()
        assert page.get_by_label("The 16 letters from Google").is_hidden()
        assert page.locator("#username").count() == 0                       # the address is text, not a box
        assert page.evaluate(NO_SIDEWAYS) <= 0
        _shot(page, "gmail-1")
        with ctx.expect_page() as popup:
            page.get_by_role("link", name=re.compile("^Open Google's code page")).first.click()
        assert "myaccount.google.com/apppasswords" in popup.value.url
        box = page.get_by_label("The 16 letters from Google")
        box.wait_for()
        assert page.get_by_role("heading", name="Get your code").is_hidden()
        assert page.locator("#code-addr").is_visible() and "nora.test@gmail.com" in page.locator("#code-addr").inner_text()
        assert page.evaluate(NO_SIDEWAYS) <= 0
        page.get_by_text("Google says the page is not available?").last.click()
        assert page.get_by_role("link", name="Turn on 2-Step Verification").last.is_visible()
        _shot(page, "gmail-2")
        popup.value.close()
        page.bring_to_front()
        page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        assert page.evaluate("document.activeElement.id") == "password"
        page.get_by_role("link", name="Back", exact=True).click()                      # back to screen 1
        assert page.get_by_role("heading", name="Get your code").is_visible()
        page.get_by_role("link", name="I have the code").click()
        assert page.get_by_label("The 16 letters from Google").is_visible()
    finally:
        ctx.close()


def test_pasting_sixteen_letters_connects_by_itself(chromium, live):  # noqa: F811
    ctx, page = _page(chromium, live, "nora.test@gmail.com")
    try:
        page.get_by_role("link", name="I have the code").click()
        _paste(page, CODE)
        page.wait_for_url("**/?connected=1")
    finally:
        ctx.close()


def test_an_address_typed_on_the_first_screen_is_named_on_the_paste_screen(chromium, live):  # noqa: F811
    ctx, page = _page(chromium, live, "nora.test@gmail.com")
    try:
        page.goto(live.url + "/mailboxes/new/gmail")                        # opened without an address: a box on screen 1
        page.locator("#username").fill("second.box@gmail.com")
        page.get_by_role("link", name="I have the code").click()
        assert page.locator("#code-addr").inner_text().strip() == "For second.box@gmail.com"
        assert page.evaluate(NO_SIDEWAYS) <= 0
    finally:
        ctx.close()


def test_a_short_code_shows_the_message_and_does_not_submit(chromium, live):  # noqa: F811
    ctx, page = _page(chromium, live, "nora.test@gmail.com")
    try:
        page.get_by_role("link", name="I have the code").click()
        _paste(page, "abcd efgh")                                          # a short paste does not send anything
        page.get_by_label("The 16 letters from Google").fill("abcd efgh")
        page.get_by_role("button", name="Connect", exact=True).click()
        page.get_by_text("That is not the whole code. It has 16 letters.").wait_for()
        assert "/mailboxes" in page.url and "connected" not in page.url
        assert page.get_by_label("The 16 letters from Google").input_value() == "abcd efgh"
        _shot(page, "gmail-short")
    finally:
        ctx.close()


def test_a_refused_code_stays_on_the_code_screen(chromium, live):  # noqa: F811
    live.test_result = (False, "Incoming mail: the server rejected the login")
    ctx, page = _page(chromium, live, "nora.test@gmail.com")
    try:
        page.get_by_role("link", name="I have the code").click()
        _paste(page, CODE)
        page.get_by_text("Google did not accept this code for nora.test@gmail.com.").wait_for()
        page.get_by_role("heading", name="Get your code").wait_for(state="hidden")   # straight on screen 2
        assert page.get_by_label("The 16 letters from Google").is_visible()
        assert page.evaluate(NO_SIDEWAYS) <= 0
        _shot(page, "gmail-refused")
        live.test_result = (True, "Incoming mail works.")
        page.get_by_label("The 16 letters from Google").fill(CODE)
        page.get_by_role("button", name="Connect", exact=True).click()
        page.wait_for_url("**/?connected=1")
    finally:
        ctx.close()


def test_icloud_keeps_its_hyphens_and_connects_on_a_paste(chromium, live):  # noqa: F811
    ctx, page = _page(chromium, live, "nora.test@icloud.com")
    try:
        page.get_by_role("heading", name="Connect your iCloud Mail").wait_for()
        page.get_by_role("link", name="I have the code").click()
        field = page.get_by_label("The password from Apple")
        assert field.get_attribute("placeholder") == "abcd-efgh-ijkl-mnop"
        _shot(page, "icloud-2")
        _paste(page, "abcd-efgh-ijkl-mnop")
        page.wait_for_url("**/?connected=1")
    finally:
        ctx.close()


def test_without_scripts_both_steps_show_and_the_form_still_works(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**PHONE)
    try:
        # sign in with scripts, then turn them off
        page = ctx.new_page()
        _sign_in(page, live, "nora.test@gmail.com")
        cookies = ctx.cookies()
        ctx.close()
        ctx = chromium.new_context(java_script_enabled=False, **PHONE)
        ctx.add_cookies(cookies)
        page = ctx.new_page()
        page.goto(live.url + "/mailboxes/new")
        assert page.get_by_role("heading", name="Get your code").is_visible()
        field = page.get_by_label("The 16 letters from Google")
        assert field.is_visible()
        field.fill(CODE)
        page.get_by_role("button", name="Connect", exact=True).click()
        page.wait_for_url("**/?connected=1")
    finally:
        ctx.close()


def test_outlook_shows_sign_in_with_microsoft_and_without_the_key_says_not_yet(chromium, tmp_path):  # noqa: F811
    class FakeMs:
        pass
    with_ms = Live(tmp_path, ms=FakeMs())
    try:
        ctx, page = _page(chromium, with_ms, "nora.test@outlook.com")
        try:
            page.get_by_role("heading", name="Connect your Outlook").wait_for()
            assert page.get_by_text("You log in at Microsoft. Mailroom never sees your password.").is_visible()
            assert page.get_by_role("button", name="Sign in with Microsoft").is_visible()
            assert page.get_by_role("link", name="Change", exact=True).is_visible()
            assert page.evaluate(NO_SIDEWAYS) <= 0
            _shot(page, "outlook")
        finally:
            ctx.close()
    finally:
        with_ms.stop()


def test_other_provider_is_one_plain_screen(chromium, live):  # noqa: F811
    ctx, page = _page(chromium, live, "nora.test@studio-vale.example")
    try:
        assert page.get_by_text("nora.test@studio-vale.example").is_visible()
        assert page.get_by_label(re.compile("^Incoming server")).count() == 0       # address and password only
        live.test_result = (False, "Incoming mail: could not connect to x:993 (y)")
        page.get_by_label("Password").fill("a-made-up-password")
        page.get_by_role("button", name="Connect", exact=True).click()
        page.get_by_label(re.compile("^Incoming server")).wait_for()                 # only when nothing was found
        live.test_result = (True, "Incoming mail works.")
        page.get_by_label("Password").fill("a-made-up-password")
        page.get_by_label(re.compile("^Incoming server")).fill("imap.example.com")
        assert page.get_by_role("button", name="Test connection").count() == 0
        assert page.evaluate(NO_SIDEWAYS) <= 0
        _shot(page, "other")
        page.get_by_role("button", name="Connect", exact=True).click()
        page.wait_for_url("**/?connected=1")
    finally:
        ctx.close()
