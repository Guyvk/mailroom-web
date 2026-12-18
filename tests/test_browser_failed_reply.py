"""Browser check of the failed-reply warning on the Digest at 375 px and on a desktop (b1): it stays, shows who,
that it was not sent and why, and Try again / Delete work. Run with `-m browser`. Invented data only."""
import re

import pytest
from sqlalchemy import select

from mailroom_web.models import Message, User
from mailroom_web.sender import SendRefused
from mailroom_web.tenant import TenantScope

from .test_browser_journeys import ME, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

WORDS = "Yes please, Tuesday at noon works for me."


def _failed(live):
    live.fill_mailbox()
    with live.factory() as db:
        user = User(email=ME)
        db.add(user); db.commit()
        scope = TenantScope(db, user, live.settings, live.box)
        scope.create_mailbox(label="Work", imap_host="imap.example.com", imap_port=993, username=ME,
                             password="app-pass-for-tests", smtp_host="smtp.example.com", smtp_port=587)
    live.work()
    with live.factory() as db:
        user = db.scalars(select(User)).one()
        scope = TenantScope(db, user, live.settings, live.box)
        mid = [m for m in db.scalars(select(Message)) if m.subject.startswith("Quote")][0].id
        scope.queue_reply(mid, WORDS, [])
    live.transport.send_error = SendRefused("auth")
    live.work(later=120)


@pytest.mark.parametrize("size", [(375, 740), (1280, 800)])
def test_warning_and_retry_at_phone_and_desktop(chromium, live, size):  # noqa: F811
    _failed(live)
    ctx = chromium.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page(); page.set_default_timeout(10_000)
    bad = []
    page.on("console", lambda m: bad.append(m.text) if "Content Security Policy" in m.text or "Refused to" in m.text else None)
    page.on("pageerror", lambda e: bad.append(str(e)))
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)
    page.goto(live.url + "/m/today")
    card = page.locator(".failedreply")
    card.wait_for()
    text = card.inner_text()
    assert "not sent" in text and "ana@studio-norte.example" in text and "mail server" in text
    assert "SendRefused" not in text and "auth" not in text.lower().replace("author", "")
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    for name in ("Try again", "Delete"):
        box = card.get_by_text(name, exact=True).bounding_box()
        assert box["height"] >= 40 and box["width"] >= 40, name
    page.screenshot(path=str(__import__("pathlib").Path(__import__("tempfile").gettempdir()) / f"failed-{size[0]}.png"))
    page.reload(); page.locator(".failedreply").wait_for()             # it is stored state, not a one-time message
    card.get_by_text("Try again", exact=True).click()
    page.locator("textarea[name=body]").wait_for()
    assert page.locator("textarea[name=body]").input_value() == WORDS
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")
    page.goto(live.url + "/m/today")
    page.locator(".failedreply").get_by_text("Delete", exact=True).click()
    page.locator(".failedreply").wait_for(state="detached")
    assert not bad, bad
    ctx.close()
