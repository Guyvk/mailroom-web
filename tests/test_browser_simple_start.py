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
