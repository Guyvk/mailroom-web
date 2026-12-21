"""21 Dec 2026 in a real browser: the private friends page, its answer, the invite-only page, the home page of the site and the
Digest with the chip-in note, at 1440 px and 375 px. Run with `pytest -m browser tests/test_browser_friends.py`.
Set MAILROOM_SCREENS to a folder to keep the screenshots."""
import os
import pathlib
import re

import pytest
from sqlalchemy import select, update

from mailroom_web import payments
from mailroom_web.models import User

from .test_browser_journeys import ROOT, Live, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

SIZES = {"desktop": dict(viewport={"width": 1440, "height": 900}),
         "phone": dict(viewport={"width": 375, "height": 800}, is_mobile=True, has_touch=True, device_scale_factor=2)}


def out_dir(tmp_path):
    p = os.environ.get("MAILROOM_SCREENS", "")
    d = pathlib.Path(p) if p else tmp_path / "screens"
    d.mkdir(parents=True, exist_ok=True)
    return d


def serve_site():
    """The built site over http (its pages use absolute paths for styles and pictures)."""
    import functools
    import http.server
    import threading
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "site"))
    handler.log_message = lambda *a, **k: None
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{httpd.server_address[1]}", httpd.shutdown


def no_sideways_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"), page.url


@pytest.mark.parametrize("size", ["desktop", "phone"])
def test_friends_page_answer_invite_only_home_and_chip_in(chromium, live, size, tmp_path):  # noqa: F811
    shots = out_dir(tmp_path)
    site_url, stop_site = serve_site()
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text or "Refused to" in m.text else None)

    # the private page and its answer
    page.goto(live.url + "/kelp-can-try")
    assert page.get_by_text("This is a private link from Guy for friends. Please do not share it.").is_visible()
    assert page.locator('meta[name="robots"]').get_attribute("content") == "noindex, nofollow"
    no_sideways_scroll(page)
    page.screenshot(path=str(shots / f"friends-{size}.png"), full_page=True)
    page.get_by_label("Your email address").fill("pal@example.com")
    page.locator('input[name="consent"]').check()
    page.get_by_role("button", name="Send my link").click()
    page.get_by_text("Check your email. If the address is new, your link is on its way.").wait_for()
    no_sideways_scroll(page)
    page.screenshot(path=str(shots / f"friends-answer-{size}.png"), full_page=True)
    assert len(live.mailer.outbox) == 1

    # the invite-only page (a new address with a valid link and no key)
    object.__setattr__(live.settings, "signup_mode", "invite")
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill("stranger@example.com")
    page.get_by_role("button", name="Email me a log-in link").click()
    link = re.search(r"token=([\w-]+)", live.mailer.outbox[-1]["body"]).group(1)
    page.goto(live.url + f"/auth/verify?token={link}")
    page.get_by_role("button").first.click() if page.get_by_role("button", name=re.compile("Continue|Sign|Log", re.I)).count() else None
    page.wait_for_load_state()
    if page.get_by_role("link", name="Buy Mailroom").count() == 0:
        page.wait_for_selector("text=Buy Mailroom", timeout=8000)
    assert page.get_by_role("link", name="Buy Mailroom").first.get_attribute("href") == "/buy"
    no_sideways_scroll(page)
    page.screenshot(path=str(shots / f"invite-only-{size}.png"), full_page=True)

    object.__setattr__(live.settings, "signup_mode", "open")

    # the site's home page
    page.goto(site_url + "/")
    assert page.get_by_role("link", name="Buy Mailroom · EUR 50 once").first.get_attribute("href") == "https://app.mailroom.studio/buy"
    no_sideways_scroll(page)
    page.screenshot(path=str(shots / f"site-home-{size}.png"))

    # a friend with ten days of use sees the chip-in note under Needs you; Not now removes it at once
    object.__setattr__(live.settings, "donate_url", "https://donate.example/chip-in")
    friend = "friend@example.com"
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(friend)
    page.get_by_role("button", name="Email me a log-in link").click()
    tok = re.search(r"token=([\w-]+)", live.mailer.outbox[-1]["body"]).group(1)
    page.goto(live.url + f"/auth/verify?token={tok}")
    page.get_by_role("button").first.click()
    page.wait_for_load_state()
    with live.factory() as db:
        u = db.scalar(select(User).where(User.email == friend))
        code = payments.new_invite_codes(db, 1)[0]
        payments.redeem(db, u, code)
        db.execute(update(User).where(User.id == u.id).values(active_days=12, active_last_day="2000-01-01", donate_hide_until=None))
        db.commit()
    page.goto(live.url + "/m/today")
    page.get_by_text("Enjoying Mailroom?").wait_for()
    assert page.get_by_role("link", name="Chip in").get_attribute("target") == "_blank"
    no_sideways_scroll(page)
    page.screenshot(path=str(shots / f"digest-chip-in-{size}.png"), full_page=True)
    page.get_by_role("button", name="Not now").click()
    page.wait_for_selector(".chipin-card", state="detached")
    page.wait_for_timeout(400)
    page.goto(live.url + "/m/today")
    assert page.locator(".chipin-card").count() == 0
    assert not errors, errors
    ctx.close()
    stop_site()
