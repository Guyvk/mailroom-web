"""The easier code flow in a real browser at 375 px and 1440 px. Run with `-m browser`; SHOT=prefix saves screenshots."""
import urllib.parse

import pytest

from .fakegoogle import FakeGoogle
from .test_browser_google_mail import IDS, SIZES, _check
from .test_browser_journeys import Live, chromium  # noqa: F401  (fixtures)
from .test_browser_simple_start import _sign_in

pytestmark = pytest.mark.browser


class BrowserGoogle(FakeGoogle):
    base = ""

    def hint_url(self, state, challenge, hint):
        return self.base + "/login/google/callback?" + urllib.parse.urlencode({"state": state, "code": "c"})


@pytest.fixture
def easy_live(tmp_path):
    google = BrowserGoogle("nora.test@gmail.com")
    site = Live(tmp_path, gmail=google, google_client_id="cid", google_client_secret="secret")
    site.google, google.base = google, site.url
    yield site
    site.stop()


def _page(chromium, live, size, email="someone@example.org"):  # noqa: F811
    ctx = chromium.new_context(**size)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    _sign_in(page, live, email)
    return ctx, page


def _type(page, live, address):
    page.goto(live.url + "/mailboxes/new?other=1")
    page.get_by_label("Your email address").fill(address)
    page.get_by_role("button", name="Continue", exact=True).click()


@pytest.mark.parametrize("size", SIZES, ids=IDS)
def test_three_gmail_screens(chromium, easy_live, size):  # noqa: F811
    ctx, page = _page(chromium, easy_live, size)
    try:
        _type(page, easy_live, "nora.test@gmail.com")
        page.get_by_role("button", name="Continue with Google").wait_for()
        _check(page, "code-1-which")
        page.get_by_role("button", name="Continue with Google").click()
        page.get_by_role("heading", name="Get your code").wait_for()
        assert page.get_by_text("Google confirmed nora.test@gmail.com.").is_visible()
        _check(page, "code-2-get")
        page.get_by_text("Google says the page is not available?").first.click()
        assert page.get_by_text("Work account? Your organisation may have switched codes off.").first.is_visible()
        _check(page, "code-2-help")
        page.get_by_role("link", name="I have the code").click()
        page.get_by_role("heading", name="Paste the code").wait_for()
        assert "For nora.test@gmail.com" in page.locator("#code-addr").inner_text()
        _check(page, "code-3-paste")
    finally:
        ctx.close()


@pytest.mark.parametrize("size", SIZES, ids=IDS)
def test_refused_code_proton_and_own_domain(chromium, easy_live, size):  # noqa: F811
    ctx, page = _page(chromium, easy_live, size)
    try:
        easy_live.test_result = (False, "Incoming mail: the server rejected the login")
        _type(page, easy_live, "nora.test@gmail.com")
        page.get_by_role("button", name="Get the code without this step").click()
        page.get_by_role("link", name="I have the code").click()
        page.get_by_label("The 16 letters from Google").fill("abcd efgh ijkl mnop")
        page.get_by_role("button", name="Connect", exact=True).click()
        page.get_by_text("Google did not accept this code for nora.test@gmail.com.").wait_for()
        _check(page, "code-refused")
        _type(page, easy_live, "nora@proton.me")
        page.get_by_text("Proton Mail does not let other apps read your mail.").wait_for()
        _check(page, "proton")
        _type(page, easy_live, "nora@studio-vale.example")
        page.get_by_label("Password").wait_for()
        assert page.locator("#imap_host").count() == 0
        _check(page, "own-domain")
        easy_live.test_result = (False, "Incoming mail: could not connect to x:993 (y)")
        page.get_by_label("Password").fill("made-up-password")
        page.get_by_role("button", name="Connect", exact=True).click()
        page.get_by_text("We could not find your mail server.").wait_for()
        _check(page, "own-domain-servers")
    finally:
        ctx.close()
