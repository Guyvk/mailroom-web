"""Browser check of reminders (parity sub-area B): the Remind me sheet with its month calendar, the toasts, the
reminder cards and Settings > Reminders, at 390 px. Run with `-m browser`. Local and made up."""
import re

import pytest

from .helpers import make_mailbox
from .test_browser_journeys import ME, SIZES, chromium, live  # noqa: F401  (fixtures)
from .test_contacts import msg

pytestmark = pytest.mark.browser


def _sign_in(page, live):
    page.goto(live.url + "/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a sign-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    page.wait_for_url(lambda u: "/login" not in u and "token=" not in u)


def _overflow(page):
    return page.evaluate("() => document.scrollingElement.scrollWidth - document.documentElement.clientWidth")


def test_reminders_on_a_phone(chromium, live):  # noqa: F811
    u, mb = make_mailbox(live, email=ME, username=ME)
    msg(live, u, mb, "sent", "ana@studio-norte.example", "Ana Lopes", 200, "Earlier")     # Needs you = people you wrote to
    msg(live, u, mb, "inbox", "ana@studio-norte.example", "Ana Lopes", 2, "Quote for the catalogue")
    msg(live, u, mb, "sent", "tom@becker-bau.example", "Tom Becker", 3, "Re: Parking")
    ctx = chromium.new_context(**SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text[:90] + str(m.location)) if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/today")
        row = page.locator(".msg", has_text="Quote for the catalogue").first
        row.wait_for()
        row.get_by_role("button", name="Remind me").click()

        # the sheet: Mac words, four quick mornings (or three on a Friday), a month calendar, a summary line
        modal = page.locator("#modal")
        modal.get_by_text("Remind me about this").wait_for()
        assert 3 <= modal.locator(".rmq").count() <= 4
        assert modal.locator(".rmcal .rmday").count() >= 28
        assert modal.locator(".rmcal .rmday:disabled").count() >= 1           # today and the days gone by
        assert modal.locator(".rmdow span").first.inner_text().lower() == "mon"
        assert modal.locator(".rmsum").inner_text() == "Pick a day. It comes back that morning, at 07:00."
        assert _overflow(page) <= 0
        page.screenshot(path="/tmp/rm-sheet.png")

        # pressing Remind me with nothing picked says so and puts nothing off
        modal.get_by_role("button", name="Remind me").click()
        page.locator(".toast.bad", has_text="No day picked").wait_for()
        page.locator(".toast.bad .tclose").click()
        assert row.is_visible()

        # pick a day in the calendar (next month, the 15th), the chip row and summary follow
        row.get_by_role("button", name="Remind me").click()
        modal.get_by_role("button", name="The month after").click()
        modal.locator(".rmcal .rmday", has_text=re.compile(r"^15$")).click()
        assert modal.locator(".rmday.on").inner_text() == "15"
        assert modal.locator(".rmsum").inner_text().startswith("Back on ") and " 15 " in modal.locator(".rmsum").inner_text()
        modal.get_by_role("button", name="Remind me").click()
        toast = page.locator(".toast.ok", has_text="Put off until 15 ")
        toast.wait_for()
        assert "Quote for the catalogue" in toast.inner_text() and "in the same place." in toast.inner_text()
        page.wait_for_function("() => !document.querySelector('.msg .subj') || ![...document.querySelectorAll('.msg .subj')].some(e => e.textContent.includes('Quote for the catalogue'))")

        # Settings lists it, Mac words and buttons
        page.goto(live.url + "/settings#reminders")
        sec = page.locator("#sc-reminders")
        sec.locator(".sechead").click() if "expanded" not in (sec.get_attribute("class") or "") else None
        assert sec.get_by_text("Quote for the catalogue").is_visible()
        assert [t.lower() for t in sec.locator(".remgroup").all_inner_texts()] == ["people", "mail"]
        assert sec.get_by_role("button", name="Bring it back").count() == 1
        assert _overflow(page) <= 0
        page.screenshot(path="/tmp/rm-settings.png")
        sec.get_by_role("button", name="Bring it back").click()
        page.locator(".toast.ok", has_text="Reminder cleared").wait_for()
        assert "Back in the digest now." in page.locator(".toast.ok").inner_text()

        # back in the digest; Undo of a clear puts the reminder back as it was
        page.locator(".toast.ok .tbtn", has_text="Undo").click()
        page.wait_for_load_state("load")
        page.wait_for_timeout(600)
        page.goto(live.url + "/settings#reminders")
        sec = page.locator("#sc-reminders")
        assert sec.get_by_text("Quote for the catalogue").count() == 1

        # a search still finds what is put off, and its button reads Until 15 <month>
        page.goto(live.url + "/m/today")
        page.locator("#q, input[type=search]").first.fill("Quote for")
        hit = page.locator(".msg", has_text="Quote for the catalogue").first
        hit.wait_for()
        assert hit.locator(".tag.later").inner_text().lower().startswith("until 15 ")
        assert hit.locator(".act.later").inner_text().lower().startswith("until 15 ")
        hit.locator(".act.later").click()
        assert modal.get_by_text("Currently due back").is_visible()
        assert modal.locator(".rmday.on").inner_text() == "15"
        modal.get_by_role("button", name="Bring it back now").click()
        page.locator(".toast.ok", has_text="Reminder cleared").wait_for()
        assert not errors, errors
    finally:
        ctx.close()


def test_contact_and_opportunity_cards_follow_the_mac(chromium, live):  # noqa: F811
    u, mb = make_mailbox(live, email=ME, username=ME)
    msg(live, u, mb, "inbox", "tom@becker-bau.example", "Tom Becker", 4, "Parking")
    msg(live, u, mb, "sent", "tom@becker-bau.example", "Tom Becker", 3, "Re: Parking")
    msg(live, u, mb, "inbox", "ana@studio-norte.example", "Ana Lopes", 5, "Quote")
    ctx = chromium.new_context(**SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)
        page.goto(live.url + "/m/today")
        page.wait_for_load_state("load")
        csrf = page.evaluate("document.body.getAttribute('data-csrf')")
        for name, mail in (("Tom Becker", "tom@becker-bau.example"), ("Ana Lopes", "ana@studio-norte.example")):
            r = page.evaluate("""async ([csrf, name, mail]) => { const b = new URLSearchParams({name, email: mail, follow_up: '2020-01-02', csrf_token: csrf});
                const r = await fetch('/m/api/contacts/new', {method: 'POST', body: b}); return r.status; }""", [csrf, name, mail])
            assert r == 200
        page.goto(live.url + "/m/today")
        tom = page.locator(".toast.rem", has_text="Tom Becker")
        tom.wait_for()
        assert tom.locator(".tt").inner_text().startswith("Reminder") and "overdue" in tom.locator(".rwhen").inner_text()
        assert tom.get_by_role("link", name="Open mail").get_attribute("title").startswith("Open the last mail you sent them")
        assert tom.get_by_role("link", name="New date").get_attribute("href").startswith("/m/crm?open=")
        assert tom.get_by_role("button", name="Done").get_attribute("title").startswith("Clear the date. Only the reminder goes")
        ana = page.locator(".toast.rem", has_text="Ana Lopes")
        assert ana.get_by_role("button", name="Open mail").is_disabled()
        assert ana.get_by_role("button", name="Open mail").get_attribute("title") == "Nothing in the archive was ever sent to this address"
        assert _overflow(page) <= 0
        tom.get_by_role("button", name="Done").click()
        done = page.locator(".toast.ok", has_text="Reminder cleared")
        done.wait_for()
        assert "Tom Becker had 2020-01-02." in done.inner_text()
        assert page.locator(".toast.rem", has_text="Tom Becker").count() == 0
        done.get_by_role("button", name="Undo").click()
        page.locator(".toast.rem", has_text="Tom Becker").wait_for()
        assert not errors, errors
    finally:
        ctx.close()
