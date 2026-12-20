"""Browser check of the Mac-style /m/ shell for a brand-new user with no mailbox (PR #106).

Run with `-m browser`. Local and made up, like tests/test_browser_journeys.py.
"""
import re

import pytest

from .test_browser_journeys import ME, SIZES, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser


def _sign_in(page, live):
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    link = re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0)
    page.goto(link)
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    page.wait_for_url(lambda u: "/login" not in u and "token=" not in u)


@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_empty_user_can_add_a_mailbox_and_log_out(chromium, live, size):  # noqa: F811
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/today")
        add = page.get_by_role("link", name="Add a mailbox")
        add.wait_for()
        assert add.get_attribute("href") == "/mailboxes/new"
        assert page.get_by_role("button", name="New bucket").count() == 0
        assert page.get_by_text("+ New bucket").count() == 0
        overflow = page.evaluate("() => document.scrollingElement.scrollWidth - document.documentElement.clientWidth")
        assert overflow <= 0, f"sideways scroll at {size}"

        page.locator("#gearBtn").click()                  # the gear opens Settings over the page (the More menu is gone)
        panel = page.locator("#spop")
        panel.wait_for(state="visible")
        assert panel.locator("a.sp-ni[data-page=mailboxes]").get_attribute("href") == "/settings?page=mailboxes"
        panel.locator("a.sp-ni[data-page=account]").click()     # on a phone the popup opens at its list
        logout = panel.get_by_role("button", name="Log out")
        logout.wait_for()
        logout.click()
        page.wait_for_url("**/login")
        page.goto(live.url + "/m/today")
        assert "/login" in page.url, "still signed in after Log out"
    finally:
        ctx.close()
