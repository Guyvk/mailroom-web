"""Browser checks of the simple-start sign-in pages at 375 px (a6-a12): the link page signs in by itself, a code
typed in the same browser signs in, the dead pages say so, Settings > Logging in has one box with Show.
Run with `-m browser`. Invented data only."""
import re

import pytest

from .test_browser_journeys import ME, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

PHONE = {"viewport": {"width": 375, "height": 740}}


def _no_side_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), page.url


def _page(chromium):  # noqa: F811
    ctx = chromium.new_context(**PHONE)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    bad = []
    page.on("console", lambda m: bad.append(m.text) if "Content Security Policy" in m.text or "Refused to" in m.text else None)
    page.on("pageerror", lambda e: bad.append(str(e)))
    return ctx, page, bad


def test_login_page_and_code_flow_at_375(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium)
    page.goto(live.url + "/login")
    _no_side_scroll(page)
    assert page.get_by_role("button", name="Email me a sign-in link").is_visible()
    assert page.locator("input[type=password]").count() == 0
    page.get_by_role("link", name="Use my password").click()
    page.locator("input[type=password]").wait_for()
    _no_side_scroll(page)
    page.get_by_role("link", name="Email me a sign-in link instead").click()
    page.get_by_role("button", name="Email me a sign-in link").wait_for()
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    _no_side_scroll(page)
    assert ME in page.inner_text("body")
    code = re.search(r"\n\n(\d{6})\n\n", live.mailer.outbox[-1]["body"]).group(1)
    page.get_by_label("Or type the code from the mail").fill(code)
    page.get_by_role("button", name="Sign in with the code").click()
    page.wait_for_url(lambda u: "/auth/code" not in u and "/login" not in u)
    assert not bad, bad
    ctx.close()


def test_link_page_signs_in_by_itself_and_dead_link_says_so(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium)
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    link = re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0)
    other = chromium.new_context(**PHONE)                    # another device opens the link
    p2 = other.new_page()
    p2.goto(link)
    p2.wait_for_url(lambda u: "/auth/verify" not in u)       # no tap
    p2.goto(link)                                            # used: says so at once
    p2.get_by_text("expired or was already used").wait_for()
    assert p2.get_by_role("button", name="Email me a new one").is_visible()
    _no_side_scroll(p2)
    code = re.search(r"\n\n(\d{6})\n\n", live.mailer.outbox[-1]["body"]).group(1)
    page.get_by_label("Or type the code from the mail").fill(code)   # the browser that asked still gets in
    page.get_by_role("button", name="Sign in with the code").click()
    page.wait_for_url(lambda u: "/auth/code" not in u and "/login" not in u)
    assert not bad, bad
    other.close()
    ctx.close()


def test_settings_logging_in_one_box_with_show(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium)
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)
    page.goto(live.url + "/settings")
    page.locator("#sc-login .sechead").click()
    box = page.locator("#pw-new")
    box.fill("a long invented phrase")
    assert box.get_attribute("type") == "password"
    page.get_by_role("button", name="Show").click()
    assert box.get_attribute("type") == "text"
    _no_side_scroll(page)
    page.get_by_role("button", name="Set password").click()
    page.get_by_text("Password set. You can use it the next time you log in.").wait_for()
    assert page.locator("#sc-login.expanded").count() == 1
    _no_side_scroll(page)
    assert not bad, bad
    ctx.close()
