"""Persona walkthrough fixes of 20 Dec 2026, clicked in a real browser at phone and desktop size. Run with `-m browser`."""
import json
from datetime import timedelta

import pytest

from mailroom_web.models import Message, utcnow

from .helpers import make_mailbox
from .test_browser_journeys import SIZES, chromium, live  # noqa: F401  (fixtures)
from .test_browser_m_shell import _sign_in

pytestmark = pytest.mark.browser
ME = "me@example.com"


def _msg(live, u, mb, direction, addr, name, days, subject, uid):
    with live.factory() as db:
        m = Message(user_id=u, mailbox_id=mb, direction=direction, uid=uid, thread_id=f"t{uid}",
                    from_addr=addr if direction == "inbox" else ME, from_name=name if direction == "inbox" else "",
                    to_json=json.dumps([{"name": "", "email": ME if direction == "inbox" else addr}]),
                    subject=subject, date=utcnow() - timedelta(days=days), preview="Please call me", unread=True)
        db.add(m)
        db.commit()
        return m.id


def _open(chromium, live, size):  # noqa: F811
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _sign_in(page, live)
    return ctx, page, errors


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_pipeline_panel_closes_on_outside_click_and_escape_and_one_opportunity_can_be_deleted(chromium, live, size):  # noqa: F811
    ctx, page, errors = _open(chromium, live, size)
    try:
        page.goto(live.url + "/m/pipeline")
        page.locator("#board .pcol").first.wait_for()
        page.locator("#newOpp").click()
        page.fill("#opp_title", "Spring catalogue")
        page.locator("[data-ncon]").click()
        page.fill("#opp_ncname", "Nina Park")
        page.fill("#opp_ncemail", "nina@park.example")
        page.locator("#mFoot .primary").dispatch_event("click")
        page.locator(".pcard").first.wait_for()
        page.locator("#toasts .tclose").first.click()
        page.locator(".pcard").first.click()
        page.locator("#panel.on").wait_for()
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.getElementById('panel').classList.contains('on')")
        page.locator(".pcard").first.click()
        page.locator("#panel.on").wait_for()
        spot = page.evaluate("""() => {
          const w = innerWidth, h = innerHeight;
          for (let y = h - 8; y > 80; y -= 24) for (let x = 6; x < w - 6; x += 24) {
            const e = document.elementFromPoint(x, y);
            if (e && !e.closest("#panel, header, .pcard, #modal, #mscrim, #toasts, footer, .mdemo")) return [x, y];
          }
          return null; }""")
        assert spot, "no empty place on the page to click"
        page.mouse.click(*spot)                                           # empty board area
        page.wait_for_function("() => !document.getElementById('panel').classList.contains('on')")
        page.locator(".pcard").first.click()                              # delete from the card, with Undo
        page.locator("#panel.on").wait_for()
        page.get_by_role("button", name="Delete").click()
        page.locator("#modal.on").wait_for()
        page.locator("#mFoot .danger").click()
        page.wait_for_function("() => document.querySelectorAll('.pcard').length === 0")
        assert "Undo" in page.inner_text("#toasts")
        page.locator("#toasts").get_by_role("button", name="Undo").click()
        page.locator(".pcard").first.wait_for()
        assert not errors
    finally:
        ctx.close()
