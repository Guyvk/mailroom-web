"""Deep parity (CRM + pipeline): the contact panel behaves like the Mac's. Run with `-m browser`."""
import pytest

from mailroom_web.security import csrf_token_for

from .test_browser_journeys import ME, SECRET, SIZES, chromium, live  # noqa: F401  (fixtures)
from .test_browser_m_shell import _sign_in

pytestmark = pytest.mark.browser


def _post(ctx, live, url, **data):
    ck = {c["name"]: c["value"] for c in ctx.cookies()}
    data["csrf_token"] = csrf_token_for(SECRET, ck["mr_csrf"])
    r = ctx.request.post(live.url + url, form=data)
    assert r.status == 200, r.text()
    return r.json()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_panel_phone_notes_links_escape_and_e_key(chromium, live, size):  # noqa: F811
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)
        _post(ctx, live, "/m/api/contacts/new", name="Sara Kim", email="sara@kim.example")
        page.goto(live.url + "/m/crm")
        page.locator("[data-row]").first.click()
        page.locator("#panel.on").wait_for()
        page.keyboard.press("e")                                  # the Mac's shortcut
        page.locator("#f_name").wait_for()
        page.fill("#f_phone", "0031 6 12345678, +351900000001")
        page.locator("#f_name").focus()                           # leaving the box reformats the list
        assert page.input_value("#f_phone") == "+31 6 12 34 56 78, +351 900 000 001"
        page.fill("#f_notes", "see www.example.com/x and hello")
        page.keyboard.press("Escape")                             # one step back to the view, saving
        page.locator("#f_name").wait_for(state="detached")
        assert page.locator("#panel.on").count() == 1
        text = page.inner_text("#panel")
        assert "+31 6 12 34 56 78" in text and "+351 900 000 001" in text
        assert "www.example.com/x" in text and "see and hello" in text   # the address moved out of the notes into Links
        assert page.locator('#panel a[href^="tel:"]').count() == 2
        page.keyboard.press("Escape")
        page.locator("#panel.on").wait_for(state="detached")
        assert not errors
    finally:
        ctx.close()


def test_reminder_card_redraws_after_a_date_is_set_in_the_panel(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**SIZES["desktop"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    try:
        _sign_in(page, live)
        cid = _post(ctx, live, "/m/api/contacts/new", name="Sara Kim", email="sara@kim.example")["id"]
        page.goto(live.url + "/m/crm")
        assert page.locator(".toast.rem").count() == 0
        _post(ctx, live, f"/m/api/contacts/{cid}/edit", follow_up="2020-01-01 call about the quote")
        page.locator("[data-row]").first.click()
        page.locator("#panel.on").wait_for()
        page.locator("#dEdit").click()
        page.locator("#f_name").fill("Sara K.")
        page.locator("#dSave").click()                     # any change on the page redraws the cards
        card = page.locator(".toast.rem")
        card.first.wait_for()
        assert "days overdue" in card.first.inner_text() and "NaN" not in card.first.inner_text()
        card.get_by_role("button", name="Done").click()
        page.get_by_text("Reminder cleared").wait_for()
        assert page.locator(".toast.rem").count() == 0
    finally:
        ctx.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_phone_filter_shows_recent_self_added_with_a_day_tag_and_whole_reminder_note(chromium, live, size):  # noqa: F811
    from datetime import date
    ctx = chromium.new_context(**SIZES[size])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)
        today = date.today().isoformat()
        a = _post(ctx, live, "/m/api/contacts/new", name="Ada Self", email="ada@self.example",
                  notes=f"Added themselves through Let's stay in contact on {today}.")["id"]
        _post(ctx, live, "/m/api/contacts/new", name="Old Hand", email="old@hand.example",
              notes="Added themselves through Let's stay in contact on 2020-01-01.")
        _post(ctx, live, "/m/api/contacts/new", name="Plain Person", email="plain@p.example")
        _post(ctx, live, f"/m/api/contacts/{a}/edit", follow_up="2099-01-01 ring about the quote")
        page.goto(live.url + "/m/crm")
        page.select_option("#filter", "phone")
        rows = page.locator("[data-row]")
        rows.first.wait_for()
        assert rows.count() == 1 and "Ada Self" in rows.first.inner_text()
        assert page.locator(".phone-tag").count() == 1
        page.select_option("#filter", "followup")
        assert "ring about the quote" in page.locator("[data-row]").first.inner_text()
        page.select_option("#filter", "merged")
        page.locator(".emptybox").wait_for()
        assert not errors
    finally:
        ctx.close()


def test_addresses_have_labels_primary_remove_and_add_rows(chromium, live):  # noqa: F811
    ctx = chromium.new_context(**SIZES["desktop"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    try:
        _sign_in(page, live)
        _post(ctx, live, "/m/api/contacts/new", name="Sara Kim", email="sara@kim.example")
        page.goto(live.url + "/m/crm")
        page.locator("[data-row]").first.click()
        page.locator("#panel.on").wait_for()
        page.locator("#dEdit").click()
        page.locator("#addrList .arow").first.wait_for()
        page.locator('[data-act="addr-add"]').click()
        rows = page.locator("#addrList .arow")
        assert rows.count() == 2
        rows.nth(1).locator(".aaddr").fill("sara@work.example")
        rows.nth(1).locator(".atag").fill("business")
        rows.nth(0).locator(".atag").fill("personal")
        rows.nth(1).locator('[data-act="addr-primary"]').click()
        assert page.locator("#addrList .aaddr").first.input_value() == "sara@work.example"
        assert page.locator("#addrList .atag").first.input_value() == "business"       # the label follows its address
        page.locator("#dSave").click()
        page.locator("#f_name").wait_for(state="detached")
        text = page.inner_text("#panel")
        assert "sara@work.example" in text and "business" in text and "personal" in text
        assert text.index("sara@work.example") < text.index("sara@kim.example")
        assert not errors
    finally:
        ctx.close()
