"""Browser checks of the settings popup (docs/settings-popup): open, close, Esc, click outside, focus, unsaved text,
Advanced folding, the phone sheet, old anchors, switches that save by themselves, the lists that moved out with their
undo, and Wrong bucket on a closed mail at 1280 and 375 px. Run with `-m browser`. Invented data only."""
import re

import pytest

from mailroom_web.models import User

from .helpers import make_mailbox
from .test_browser_journeys import AXE_TAGS, ME, _axe_source, chromium, live  # noqa: F401  (fixtures)

pytestmark = pytest.mark.browser

DESK = {"viewport": {"width": 1280, "height": 800}}
PHONE = {"viewport": {"width": 375, "height": 740}}
PAGES = ("account", "mailboxes", "digest", "morning", "look", "ai", "form", "data", "contacts", "pipeline", "words", "apps")


def _page(chromium, live, size=DESK, scheme="light", seed=False):  # noqa: F811
    ctx = chromium.new_context(color_scheme=scheme, **size)
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    bad = []
    page.on("console", lambda m: bad.append(m.text) if (m.type == "error" and "Failed to load resource" not in m.text) or "Refused to" in m.text else None)
    page.on("response", lambda r: bad.append(f"{r.status} {r.url}") if r.status >= 400 and r.status != 303 else None)
    page.on("pageerror", lambda e: bad.append(str(e)))
    if seed:
        live.fill_mailbox()
        make_mailbox(live, email=ME, username=ME)
        live.work()
    page.goto(live.url + "/login")          # the way test_browser_signin signs in: the code from the mail
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    code = re.search(r"\n\n(\d{6})\n\n", live.mailer.outbox[-1]["body"]).group(1)
    page.get_by_label("Or type the code from the mail").fill(code)
    page.get_by_role("button", name="Log in with the code").click()
    page.wait_for_url(lambda u: "/auth/code" not in u and "/login" not in u)
    page.evaluate(f"localStorage.setItem('mr-theme','{scheme}')")
    return ctx, page, bad


def _no_side_scroll(page):
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), page.url


def _open(page, path="/m/crm"):
    page.goto(page.url.split("/", 3)[0] + "//" + page.url.split("/")[2] + path)
    page.locator("#gearBtn").click()
    page.locator("#spop").wait_for()


def test_gear_opens_over_the_page_and_closes_by_esc_done_and_a_click_outside(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live)
    page.goto(live.url + "/m/crm")
    url = page.url
    page.locator("#gearBtn").click()
    page.locator("#spop").wait_for()
    assert page.url == url                                                     # over the page you are on
    assert page.locator("#spop").get_attribute("role") == "dialog" and page.locator("#spop").get_attribute("aria-modal") == "true"
    assert page.evaluate("document.querySelector('#spop').contains(document.activeElement)")
    page.keyboard.press("Escape")
    page.locator("#spop").wait_for(state="detached")
    assert page.evaluate("document.activeElement.id") == "gearBtn"            # focus returns to the gear
    page.locator("#gearBtn").click(); page.locator("#spop").wait_for()
    page.locator("#spDone").click(); page.locator("#spop").wait_for(state="detached")
    page.locator("#gearBtn").click(); page.locator("#spop").wait_for()
    page.mouse.click(4, 400)                                                   # on the dark ground beside the popup
    page.locator("#spop").wait_for(state="detached")
    assert page.url == url and not bad, bad
    ctx.close()


def test_focus_stays_inside_the_popup(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live)
    page.goto(live.url + "/m/today")
    page.locator("#gearBtn").click(); page.locator("#spop").wait_for()
    for _ in range(40):
        page.keyboard.press("Tab")
        assert page.evaluate("document.querySelector('#spop').contains(document.activeElement)")
    for _ in range(40):
        page.keyboard.press("Shift+Tab")
        assert page.evaluate("document.querySelector('#spop').contains(document.activeElement)")
    ctx.close()


def test_closing_with_typed_text_asks_first_and_keeps_it(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live)
    page.goto(live.url + "/m/today")
    page.locator("#gearBtn").click(); page.locator("#spop").wait_for()
    page.locator("#spAdv > summary").click()
    page.locator('a.sp-ni[data-page="words"]').click()
    page.locator("#w-contacts").fill("Clients")
    page.keyboard.press("Escape")
    assert page.locator("#spKeep").is_visible() and page.locator("#spop").count() == 1
    page.locator("#spStay").click()
    assert page.locator("#w-contacts").input_value() == "Clients" and not page.locator("#spKeep").is_visible()
    page.locator("#spDone").click()
    page.locator("#spLeave").click()
    page.locator("#spop").wait_for(state="detached")
    assert not bad, bad
    ctx.close()


def test_advanced_is_folded_and_opens_by_itself_for_its_pages(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live)
    page.goto(live.url + "/settings")
    assert page.locator("#spAdv").get_attribute("open") is None
    assert not page.locator('a.sp-ni[data-page="contacts"]').is_visible()
    page.locator("#spAdv > summary").click()
    assert page.locator('a.sp-ni[data-page="contacts"]').is_visible()
    page.goto(live.url + "/settings?page=pipeline")
    assert page.locator("#spAdv").get_attribute("open") is not None and page.locator("#spp-pipeline").is_visible()
    page.locator('a.sp-ni[data-page="account"]').click()                       # switching is instant, no reload
    assert page.locator("#spp-account").is_visible() and not page.locator("#spp-pipeline").is_visible()
    assert not bad, bad
    ctx.close()


def test_old_anchors_land_on_their_page_or_their_list(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live)
    for anchor, shown in (("#sec-ai", "ai"), ("#ai", "ai"), ("#sec-login", "account"), ("#sec-boards", "pipeline"),
                          ("#sec-tags", "contacts"), ("#sec-intake", "form"), ("#sec-rhythm", "words")):
        page.goto(live.url + "/settings" + anchor)
        page.locator(f"#spp-{shown}").wait_for(state="visible")
    page.goto(live.url + "/settings#sec-reminders")
    page.wait_for_url(re.compile(r"/m/today\?list=reminders"))
    assert page.locator("#list-reminders").get_attribute("open") is not None
    assert not bad, bad
    ctx.close()


def test_a_switch_saves_by_itself_and_goes_back_when_saving_fails(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live)
    page.goto(live.url + "/settings?page=morning")
    assert page.locator(".saveb").first.is_hidden()                            # no Save button for a pure switch while scripts run
    page.locator("#morning_enabled").check()
    page.locator("#spp-morning .spstate").first.filter(has_text="Saved").wait_for()
    with live.factory() as db:
        assert db.query(User).filter_by(email=ME).one().morning_enabled is True
    # the server refuses (here: a stand-in answer in the form the real refusal has): the switch goes back with the reason
    page.route("**/settings", lambda r: r.fulfill(status=400, content_type="text/html",
               body='<p class="error" role="alert" id="settingsRefused">Pick a time like 08:00 and a timezone from the list.</p>')
               if r.request.method == "POST" else r.continue_())
    # click, not uncheck(): the switch is put back as soon as the refusal arrives, sometimes before uncheck() has looked
    page.locator("#morning_enabled").click()
    page.locator("#spp-morning .spstate").first.filter(has_text="Pick a time").wait_for()
    assert page.locator("#morning_enabled").is_checked()                       # put back, with the reason
    with live.factory() as db:
        assert db.query(User).filter_by(email=ME).one().morning_enabled is True
    ctx.close()


def test_phone_sheet_list_then_page_then_all_and_nothing_wider_than_375(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live, PHONE)
    page.goto(live.url + "/m/today")
    page.locator("#gearBtn").click(); page.locator("#spop").wait_for()
    assert page.locator("#spNav").is_visible() and not page.locator("#spMain").is_visible()
    _no_side_scroll(page)
    page.locator('a.sp-ni[data-page="look"]').click()
    assert page.locator("#spp-look").is_visible() and not page.locator("#spNav").is_visible()
    page.locator("#spBack").click()
    assert page.locator("#spNav").is_visible()
    page.locator("#spAdv > summary").click()
    for p in PAGES:
        page.goto(live.url + f"/settings?page={p}")
        page.locator(f"#spp-{p}").wait_for(state="visible")
        _no_side_scroll(page)
        w = page.evaluate("Math.max(...[...document.querySelectorAll('#spop *')].map(e => e.getBoundingClientRect().right))")
        assert w <= 376, (p, w)
    assert not bad, bad
    ctx.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_open_popup_passes_the_accessibility_rules(chromium, live, scheme):  # noqa: F811
    ctx, page, bad = _page(chromium, live, DESK, scheme)
    page.goto(live.url + "/settings?page=account")
    page.evaluate(_axe_source())
    res = page.evaluate("o => axe.run(document.querySelector('#spop'), o)", {"runOnly": {"type": "tag", "values": AXE_TAGS}})
    found = [f"{v['id']}: " + "; ".join(n["html"][:100] for n in v["nodes"][:2]) for v in res["violations"]]
    assert not found, found
    ctx.close()


@pytest.mark.parametrize("size,name", [(DESK, "1280"), (PHONE, "375")])
def test_wrong_bucket_is_visible_on_a_closed_mail_and_works(chromium, live, size, name):  # noqa: F811
    ctx, page, bad = _page(chromium, live, size, seed=True)
    page.goto(live.url + "/m/today")
    page.locator(".msg").first.wait_for()
    rows = page.locator(".msg")
    assert rows.count() >= 4
    for i in range(rows.count()):
        row = rows.nth(i)
        assert "open" not in (row.get_attribute("class") or "")                 # a closed mail
        btn = row.locator(".act.rebucket")
        assert btn.is_visible() and btn.inner_text().strip() == "Wrong bucket?", i
        box = btn.bounding_box()
        assert box["x"] >= 0 and box["x"] + box["width"] <= size["viewport"]["width"] + 1, (i, box)
    first = rows.first.locator(".act.rebucket")
    first.scroll_into_view_if_needed()
    first.click()
    host = rows.first.locator(".fixhost")
    host.locator("button").first.wait_for()
    assert host.locator("button").count() >= 2                                  # the other buckets to move it to
    _no_side_scroll(page)
    assert not bad, bad
    ctx.close()


def test_wrong_bucket_stays_readable_on_a_handled_row_kept_in_the_digest(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live, seed=True)
    page.goto(live.url + "/m/today")
    page.evaluate("localStorage.setItem('mr-show-handled','1')")
    page.goto(live.url + "/m/today")
    page.locator(".msg").first.wait_for()
    first = page.locator(".msg").first
    first.locator(".act.tick").click()
    page.locator(".msg.done").first.wait_for()
    op = page.evaluate("getComputedStyle(document.querySelector('.msg.done .act.rebucket')).opacity")
    parent = page.evaluate("getComputedStyle(document.querySelector('.msg.done')).opacity")
    assert float(op) == 1 and float(parent) == 1
    assert page.locator(".msg.done .act.rebucket").is_visible()
    ctx.close()


def test_handled_list_on_the_digest_brings_a_conversation_back(chromium, live):  # noqa: F811
    ctx, page, bad = _page(chromium, live, seed=True)
    page.goto(live.url + "/m/today")
    page.locator(".msg").first.wait_for()
    n = page.locator(".msg").count()
    page.locator(".msg").first.locator(".act.tick").click()
    page.wait_for_function("n => document.querySelectorAll('.msg').length < n", arg=n)
    page.goto(live.url + "/m/today?list=handled")
    page.locator("#list-handled[open]").wait_for()
    assert page.locator("#list-handled .sdrop").count() >= 1
    page.locator("#list-handled .sdrop").first.click()
    page.wait_for_load_state("load")
    page.locator(".msg").first.wait_for()
    page.wait_for_function("n => document.querySelectorAll('.msg').length == n", arg=n)
    assert not bad, bad
    ctx.close()
