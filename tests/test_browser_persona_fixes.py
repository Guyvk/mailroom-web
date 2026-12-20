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


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_crm_search_ignores_accents_and_apostrophes_both_ways_and_the_phone_list_has_two_lines(chromium, live, size):  # noqa: F811
    ctx, page, errors = _open(chromium, live, size)
    try:
        page.goto(live.url + "/m/pipeline")
        page.locator("#board .pcol").first.wait_for()
        for name, mail in (("Hanna Müller", "hanna@mueller-studio.example"), ("Sean O'Neill", "sean@oneill-design.example"),
                           ("Mevrouw De Vries-Hendriks", "hendriks.familie.van.der.berg@voorbeeld-bouwbedrijf.example")):
            page.locator("#newOpp").click()
            page.fill("#opp_title", "Job " + name.split()[-1])
            page.locator("[data-ncon]").click()
            page.fill("#opp_ncname", name)
            page.fill("#opp_ncemail", mail)
            page.locator("#mFoot .primary").dispatch_event("click")
            page.get_by_text(f"{name} was added to the CRM.").wait_for()
            page.locator("#toasts .tclose").first.click()
        page.goto(live.url + "/m/crm")
        page.locator(".crow").first.wait_for()
        for typed, found in (("muller", "Hanna Müller"), ("MÜLLER", "Hanna Müller"), ("oneill", "Sean O'Neill"),
                             ("o'neill", "Sean O'Neill"), ("O’Neill", "Sean O'Neill")):
            page.fill("#q", typed)
            page.wait_for_timeout(100)
            names = page.locator(".crow .nm").all_inner_texts()
            assert names == [found], (typed, names)
        page.fill("#q", "")
        page.wait_for_timeout(100)
        if size == "phone":                                   # name above address; nothing cut off with "..."
            for row in page.locator(".crow").all():
                nm, ad = row.locator(".nm"), row.locator(".ad")
                assert nm.evaluate("e => e.scrollWidth <= e.clientWidth + 1 && getComputedStyle(e).textOverflow !== 'ellipsis'")
                assert ad.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
                assert nm.bounding_box()["y"] < ad.bounding_box()["y"]
        assert page.evaluate("() => document.scrollingElement.scrollWidth <= document.documentElement.clientWidth")
        assert not errors
    finally:
        ctx.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_two_possible_duplicates_open_one_box_and_no_toast_per_person(chromium, live, size):  # noqa: F811
    import httpx
    from sqlalchemy import select
    from mailroom_web.models import User
    from mailroom_web.tenant import TenantScope
    ctx, page, errors = _open(chromium, live, size)
    try:
        page.goto(live.url + "/m/crm")
        csrf = page.get_attribute("body", "data-csrf")
        r = ctx.request.post(live.url + "/settings/intake", form={"intake_enabled": "yes", "display_name": "Guy", "intro": "Hi",
                                                                   "csrf_token": csrf}, max_redirects=0)
        assert r.status in (200, 303)
        with live.factory() as db:
            user = db.scalar(select(User).where(User.email == ME))
            scope = TenantScope(db, user, live.settings, live.box)
            link = scope.intake_state()["link"]
            scope.create_contact({"name": "Ada Lovelace"}, "ada@example.org")
            scope.create_contact({"name": "Grace Hopper"}, "grace@example.org")
        for nm, em in (("Ada Lovelace", "ada2@example.org"), ("Grace Hopper", "grace2@example.org")):
            g = httpx.post(link, data={"name": nm, "email": em, "phone": "", "country": "NL"}, follow_redirects=False)
            assert g.status_code < 400
        page.goto(live.url + "/m/crm")
        page.locator("#modal.on").wait_for()
        body = page.inner_text("#modal")
        assert "2 people who filled in the form might already be in your CRM" in body
        assert page.locator("#modal [data-dup=merge]").count() == 2
        assert page.locator("#toasts .toast").count() == 0                 # no toast per person over the box
        assert page.evaluate("() => document.scrollingElement.scrollWidth <= document.documentElement.clientWidth")
        page.locator("#modal [data-dup=not-same]").first.click()
        page.locator("#modal.on").wait_for(state="detached")
        page.locator("#toasts .toast").first.wait_for()
        assert page.locator("#toasts .toast").count() == 1                 # the one answer, with Undo
        assert not errors
    finally:
        ctx.close()


def _connect(ctx, page, live):
    from datetime import datetime, timezone
    from .fakeimap import make_raw
    page.goto(live.url + "/m/today")
    csrf = page.get_attribute("body", "data-csrf")
    r = ctx.request.post(live.url + "/mailboxes", form={"label": "Work", "imap_host": "imap.example.com", "imap_port": "993",
                                                         "username": ME, "password": "s3cret-pass", "smtp_host": "smtp.example.com",
                                                         "smtp_port": "587", "csrf_token": csrf}, max_redirects=0)
    assert r.status == 303, r.status
    live.fill_mailbox()
    when = utcnow() - timedelta(hours=2)
    live.imap.add("INBOX", 20, make_raw("Rob Jans <rob@jans.example>", ME, "Photos of the leak",
                                        "Hi,\n\nThe photos: https://photos.example/leak.jpg and javascript:alert(1) <b>x</b>\n\nRob",
                                        when, message_id="rob@x.example"), when)
    live.work()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_digest_card_order_links_clock_time_skip_link_focus_and_notices(chromium, live, size):  # noqa: F811
    ctx, page, errors = _open(chromium, live, size)
    try:
        _connect(ctx, page, live)
        page.goto(live.url + "/m/today")
        page.locator("#list .msg").first.wait_for()
        # 3: the Getting started card sits below the Needs you people, never above them
        page.locator(".start-card").wait_for()
        order = page.evaluate("""() => { const n = document.getElementById('b-needsyou'), c = document.querySelector('.start-card');
          return !!(n.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING); }""")
        assert order, "the card must come after the Needs you bucket"
        assert "the groups your mail is sorted into" in page.inner_text(".start-card")
        # 5: Tab goes first to the skip link; Enter lands on the first message
        page.keyboard.press("Tab")
        assert page.evaluate("() => document.activeElement.id") == "skipmsg"
        page.keyboard.press("Enter")
        assert page.evaluate("() => document.activeElement.classList.contains('msg')")
        # 2: links are real links, with the clock time beside the words
        row = page.locator("#list .msg", has_text="Photos of the leak").first
        row.locator(".row").click()
        row.locator(".mbody a").first.wait_for()
        link = row.locator(".mbody a").first
        assert link.get_attribute("href") == "https://photos.example/leak.jpg"
        assert link.get_attribute("target") == "_blank" and "noopener" in link.get_attribute("rel")
        assert row.locator(".mbody a").count() == 1                                   # javascript: stays text
        assert "<b>x</b>" in row.locator(".mbody pre").inner_text()
        assert page.locator(".mdate").first.inner_text().count(":") == 1 and "20" in page.locator(".mdate").first.inner_text()
        # 5: after Handled the focus goes to the next row, not the top of the page
        first_id = page.locator("#list .msg").first.get_attribute("id")
        page.locator("#list .msg").first.locator(".act.tick").click()
        page.locator("#toasts .toast.ok").first.wait_for()
        now_id = page.evaluate("() => document.activeElement.id")
        assert now_id.startswith("m") and now_id != first_id
        # 10: a Done notice closes when the Remind me box opens (never covers its buttons)
        page.locator("#list .msg").nth(1).locator(".act.later").click()
        page.locator("#modal.on").wait_for()
        page.wait_for_function("() => document.querySelectorAll('#toasts .toast.ok').length === 0")
        assert not errors
    finally:
        ctx.close()


def test_phone_feedback_bubble_is_not_floating_over_the_page_and_the_pile_title_is_solid(chromium, live):  # noqa: F811
    ctx, page, errors = _open(chromium, live, "phone")
    try:
        _connect(ctx, page, live)
        page.goto(live.url + "/m/today")
        page.locator("#list .msg").first.wait_for()
        assert page.evaluate("() => getComputedStyle(document.querySelector('.feedback-fab')).position") != "fixed"
        bg = page.evaluate("() => getComputedStyle(document.querySelector('#list .bhead')).backgroundColor")
        assert bg.startswith("rgb(") or bg.endswith(", 1)"), bg
        assert page.evaluate("() => getComputedStyle(document.querySelector('#list .bhead')).backdropFilter") in ("none", "")
    finally:
        ctx.close()
