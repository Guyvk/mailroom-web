"""Simple start, checked in a real browser at 375 px (phone). Run with `-m browser`. Local and made up."""
import re

import pytest

from .test_browser_journeys import SIZES, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

PHONE = dict(SIZES["phone"], viewport={"width": 375, "height": 667})


def _sign_in(page, live, email):
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(email)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    link = re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0)
    page.goto(link)                                          # signs in by itself (a7): no button to press
    page.wait_for_url(lambda u: "/auth/verify" not in u and "/login" not in u)


def test_gmail_form_shows_both_boxes_and_the_button_without_scrolling(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**PHONE)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    try:
        _sign_in(page, live, "nora.test@gmail.com")
        page.goto(live.url + "/mailboxes/new")
        assert page.get_by_label("Email address").input_value() == "nora.test@gmail.com"
        height = page.evaluate("window.innerHeight")
        for label, locator in (("address box", page.get_by_label("Email address")),
                               ("password box", page.get_by_label("App password")),
                               ("Connect", page.get_by_role("button", name="Connect", exact=True)),
                               ("Open Google's page", page.get_by_role("link", name=re.compile("Open Google's app password page")))):
            box = locator.bounding_box()
            assert box and box["y"] >= 0 and box["y"] + box["height"] <= height, f"{label} is below the first screen: {box}"
        assert page.evaluate("document.scrollingElement.scrollWidth - document.documentElement.clientWidth") <= 0
    finally:
        ctx.close()


def test_getting_started_card_on_the_first_digest_at_375px(chromium, live):  # noqa: F811
    import os
    ctx = chromium.new_context(**PHONE)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    try:
        _sign_in(page, live, "nora.test@gmail.com")
        page.goto(live.url + "/m/today")
        card = page.locator(".start-card")
        card.wait_for()
        assert "Getting started" in card.inner_text() and "Skip" in card.inner_text()
        assert page.evaluate("document.scrollingElement.scrollWidth - document.documentElement.clientWidth") <= 0
        if os.environ.get("SHOT"):
            page.screenshot(path=os.environ["SHOT"] + ".png")
        card.get_by_role("button", name="Close this list").click()
        page.wait_for_load_state()
        assert page.locator(".start-card").count() == 0
        page.goto(live.url + "/getting-started")
        assert page.get_by_role("heading", name="Getting started").is_visible()
    finally:
        ctx.close()


# --- the "app" builder (b6-b9, b11) at 375 px ---------------------------------------------------------
def test_app_pages_fit_375px_and_the_phone_form_starts_without_a_wrong_country(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**PHONE, locale="en-US", timezone_id="Europe/Lisbon")
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    bad = []
    page.on("pageerror", lambda e: bad.append(str(e)))
    try:
        _sign_in(page, live, "nora.test@gmail.com")
        for path in ("/help", "/settings?apps=1", "/m/pipeline"):
            page.goto(live.url + path)
            assert page.evaluate("document.scrollingElement.scrollWidth - document.documentElement.clientWidth") <= 0, path
        page.goto(live.url + "/m/add")
        assert page.get_by_role("link", name="Back to Mailroom").is_visible()
        assert page.get_by_text("only to note where you met this person").is_visible()
        assert page.locator("#cc").input_value() == "PT"                       # where the device is, not its English (US) language
        assert page.locator("#phone").get_attribute("placeholder") == "912 345 678"
        assert page.evaluate("document.scrollingElement.scrollWidth - document.documentElement.clientWidth") <= 0
        page.locator("#cc").select_option("")
        page.fill("#name", "Ada Test")
        page.fill("#phone", "0612345678")
        page.get_by_role("button", name="Add", exact=True).click()
        assert "Choose the country" in page.locator("#err").inner_text()
        page.get_by_role("link", name="Back to Mailroom").click()
        page.wait_for_url(lambda u: "/m/today" in u)
        assert not bad, bad
    finally:
        ctx.close()
    for locale, zone, want in (("en-US", "UTC", ""), ("en", "Asia/Dubai", ""), ("nl-NL", "UTC", "NL")):      # unknown: no country chosen
        ctx = chromium.new_context(**PHONE, locale=locale, timezone_id=zone)
        p2 = ctx.new_page()
        try:
            _sign_in(p2, live, "nora.test@gmail.com")
            p2.goto(live.url + "/m/add")
            assert p2.locator("#cc").input_value() == want, (locale, zone)
        finally:
            ctx.close()
