"""Sign in with Google for Gmail in a real browser, at 375 px and 1440 px. Run with `-m browser`; SHOT=prefix saves
screenshots. Google is made up: its page is answered here and sends the browser back to Mailroom."""
import os
import urllib.parse

import pytest

from .fakegoogle import FakeGoogle
from .test_browser_journeys import ME, Live, _axe_source, chromium  # noqa: F401  (fixtures)
from .test_browser_simple_start import _sign_in

pytestmark = pytest.mark.browser

SIZES = [dict(viewport={"width": 375, "height": 667}, is_mobile=True, has_touch=True, device_scale_factor=2),
         dict(viewport={"width": 1440, "height": 900})]
IDS = ["375px", "1440px"]
NO_SIDEWAYS = "document.scrollingElement.scrollWidth - document.documentElement.clientWidth"


class BrowserGoogle(FakeGoogle):
    """Sends the browser straight back to Mailroom (a browser test cannot answer for Google after a redirect)."""
    base, answer = "", {"code": "c"}

    def authorize_url(self, state, challenge, hint):
        super().authorize_url(state, challenge, hint)
        return self.base + "/login/google/callback?" + urllib.parse.urlencode(dict(self.answer, state=state))


@pytest.fixture
def google_live(tmp_path):
    google = BrowserGoogle("nora.test@gmail.com")
    site = Live(tmp_path, gmail=google, google_client_id="cid", google_client_secret="secret")
    site.google, google.base = google, site.url
    yield site
    site.stop()


def _open(chromium, live, size, answer):  # noqa: F811
    live.google.answer = answer
    ctx = chromium.new_context(**size)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    _sign_in(page, live, ME)
    return ctx, page


def _check(page, name):
    assert page.evaluate(NO_SIDEWAYS) <= 0
    page.evaluate(_axe_source())
    bad = page.evaluate("async () => (await axe.run(document, {runOnly: {type: 'tag', values: ['wcag2a','wcag2aa']}}))"
                        ".violations.map(v => v.id)")
    assert bad == [], (name, bad)
    if os.environ.get("SHOT"):
        page.screenshot(path=f'{os.environ["SHOT"]}-{page.viewport_size["width"]}-{name}.png', full_page=True)


def _to_screen(page, live):
    page.goto(live.url + "/mailboxes/new?other=1")
    page.get_by_label("Your email address").fill("nora.test@gmail.com")
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("heading", name="Connect your Gmail").wait_for()


@pytest.mark.parametrize("size", SIZES, ids=IDS)
def test_button_connects_and_code_link_leads_to_the_code(chromium, google_live, size):  # noqa: F811
    ctx, page = _open(chromium, google_live, size, {"code": "c"})
    try:
        _to_screen(page, google_live)
        _check(page, "gmail-google")
        page.get_by_role("button", name="Use a code instead").click()
        page.get_by_role("button", name="Continue with Google").wait_for()
        _to_screen(page, google_live)
        page.get_by_role("button", name="Sign in with Google").click()
        page.wait_for_url("**/?connected=1")
        page.goto(google_live.url + "/settings?page=mailboxes")
        page.get_by_text("Signed in with Google.").first.wait_for()
        _check(page, "settings-google")
        page.goto(google_live.url + "/admin")
        page.get_by_role("heading", name="Google button").wait_for()
        _check(page, "admin")
    finally:
        ctx.close()


@pytest.mark.parametrize("size", SIZES, ids=IDS)
def test_another_account_and_stopping_at_google(chromium, google_live, size):  # noqa: F811
    google_live.google.email = "nora.work@gmail.com"
    ctx, page = _open(chromium, google_live, size, {"code": "c"})
    try:
        _to_screen(page, google_live)
        page.get_by_role("button", name="Sign in with Google").click()
        page.get_by_text("You chose nora.work@gmail.com at Google, not nora.test@gmail.com.").wait_for()
        _check(page, "other-account")
        page.get_by_role("button", name="Connect nora.work@gmail.com").click()
        page.wait_for_url("**/?connected=1")
    finally:
        ctx.close()
    ctx, page = _open(chromium, google_live, size, {"error": "access_denied"})
    try:
        _to_screen(page, google_live)
        page.get_by_role("button", name="Sign in with Google").click()
        page.get_by_text("You stopped at Google. Nothing was connected.").wait_for()
        _check(page, "stopped")
    finally:
        ctx.close()
