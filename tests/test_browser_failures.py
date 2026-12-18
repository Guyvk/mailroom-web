"""Browser checks at 375 px for the simple-start failure points (b4, b5, b2): the reason the Send button is grey is
written above the reply box, "Sending..." shows on the button and a second press does nothing, a failed Settings
button shows the usual notice, a refused Settings save comes back with what was typed.
Run with `-m browser`. Invented data only."""
import re

import pytest
from sqlalchemy import func, select

from mailroom_web.models import Message, Outbox, User
from mailroom_web.tenant import TenantScope

from .test_browser_journeys import ME, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

PHONE = {"viewport": {"width": 375, "height": 740}}


def _setup(live, smtp="smtp.example.com"):
    live.fill_mailbox()
    with live.factory() as db:
        user = User(email=ME)
        db.add(user); db.commit()
        TenantScope(db, user, live.settings, live.box).create_mailbox(
            label="Work", imap_host="imap.example.com", imap_port=993, username=ME,
            password="app-pass-for-tests", smtp_host=smtp, smtp_port=587)
    live.work()
    with live.factory() as db:
        return [m for m in db.scalars(select(Message)) if m.subject.startswith("Quote")][0].id


def _signed_in(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**PHONE)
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
    return ctx, page, bad


def _fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")


def test_b4_reason_above_the_box_when_the_mailbox_cannot_send(chromium, live):  # noqa: F811
    mid = _setup(live, smtp="")
    ctx, page, bad = _signed_in(chromium, live)
    page.goto(f"{live.url}/m/today?open={mid}")
    note = page.get_by_text("This mailbox cannot send yet. Add the outgoing server.")
    note.wait_for()
    send = page.locator("button.act.send")
    assert send.is_disabled()
    assert note.bounding_box()["y"] < page.locator("textarea").first.bounding_box()["y"]       # above the box
    _fits(page)
    assert not bad, bad
    ctx.close()


def test_b4_sending_shows_on_the_button_and_a_double_press_sends_once(chromium, live):  # noqa: F811
    mid = _setup(live)
    ctx, page, bad = _signed_in(chromium, live)
    page.goto(f"{live.url}/m/today?open={mid}")
    assert page.get_by_text("This mailbox cannot send yet").count() == 0
    page.locator("textarea").first.fill("Yes, Tuesday works.")
    # Hold the answer back so the waiting state can be seen, then let it through.
    held = []
    page.route("**/reply/send", lambda route: held.append(route))
    page.locator("button.act.send").click()
    page.get_by_role("button", name="Send it").click()
    send = page.locator("button.act.send")
    page.wait_for_function("document.querySelector('button.act.send').textContent === 'Sending...'")
    assert send.is_disabled()
    send.click(force=True)                                    # a second press while waiting
    page.wait_for_timeout(300)
    assert len(held) == 1
    held[0].continue_()
    page.get_by_text("Undo send").first.wait_for()
    with live.factory() as db:
        assert db.scalar(select(func.count()).select_from(Outbox)) == 1
    _fits(page)
    assert not bad, bad
    ctx.close()


def test_b5_a_failed_settings_button_shows_the_usual_notice(chromium, live):  # noqa: F811
    _setup(live)
    with live.factory() as db:
        user = db.scalars(select(User)).one()
        scope = TenantScope(db, user, live.settings, live.box)
    ctx, page, bad = _signed_in(chromium, live)
    page.goto(live.url + "/settings")
    page.evaluate("""() => { const b = document.createElement('button'); b.id = 'probe'; b.type = 'button';
        b.setAttribute('data-post', '/m/api/does-not-exist/undo'); b.textContent = 'Probe';
        document.getElementById('view-settings').appendChild(b); }""")
    page.locator("#probe").click()
    page.get_by_text("That did not work").wait_for()
    assert page.get_by_text("Try again.").is_visible()
    assert page.locator("#probe").is_enabled()
    _fits(page)
    assert not bad, bad
    ctx.close()


def test_b2_refused_save_comes_back_with_the_typed_words(chromium, live):  # noqa: F811
    _setup(live)
    ctx, page, bad = _signed_in(chromium, live)
    page.goto(live.url + "/settings")
    page.locator("#sc-intake .sechead").click()
    page.locator("#intake_enabled").select_option("yes")
    page.locator("#intake_intro").fill("Hello from the studio")
    page.locator("#sc-intake form[action='/settings/intake'] button[type=submit]").click()
    alert = page.locator("#settingsRefused")
    alert.wait_for()
    page.wait_for_load_state("load")
    assert "{" not in alert.inner_text() and alert.inner_text().strip()
    assert page.locator("#intake_intro").input_value() == "Hello from the studio"
    assert page.locator("#intake_enabled").input_value() == "yes"
    assert page.locator("#sc-intake").evaluate("e => e.classList.contains('expanded')")
    _fits(page)
    assert not bad, bad
    ctx.close()


def test_b12_first_sync_waits_on_the_small_status_call_and_fills_in_when_mail_arrives(chromium, live):  # noqa: F811
    live.fill_mailbox()
    with live.factory() as db:
        user = User(email=ME)
        db.add(user); db.commit()
        TenantScope(db, user, live.settings, live.box).create_mailbox(
            label="Work", imap_host="imap.example.com", imap_port=993, username=ME,
            password="app-pass-for-tests", smtp_host="smtp.example.com", smtp_port=587)
    ctx, page, bad = _signed_in(chromium, live)
    seen = []
    page.on("request", lambda r: seen.append(r.url.split("?")[0].replace(live.url, "")))
    page.goto(live.url + "/m/today")
    page.get_by_text("Reading your mail").first.wait_for()
    _fits(page)
    page.wait_for_function("true", timeout=100)
    page.wait_for_timeout(5600)                                  # one waiting round
    assert seen.count("/m/api/digest/status") >= 1 and seen.count("/m/api/digest") == 1, seen
    live.work()                                                   # the worker reads the mail
    page.get_by_text("Quote for the spring catalogue").first.wait_for(timeout=9000)
    assert seen.count("/m/api/digest") == 2                       # the whole list was loaded again once, when it changed
    _fits(page)
    assert not bad, bad
    ctx.close()
