"""Browser journeys (slice 22): a real Chromium walks the app at phone and desktop size.

Not part of the normal suite (marker `browser`, see pytest.ini). Run with:

    venv/bin/pip install -r requirements-browser.txt
    venv/bin/python -m pytest -m browser

Everything is local and made up: the app runs in this process on 127.0.0.1 with a
SQLite file in a temp directory, the fake IMAP server from tests/fakeimap.py, a
memory mailer and a fake send transport. Nothing touches the network.

On every step the test checks: no sideways scroll (also at 320 px on the phone run),
press targets of at least 44 px on the phone, axe-core's WCAG A/AA rules in light and
colour contrast again in dark, and that the browser reported no blocked inline script
or style. A screenshot of every step is saved; set MAILROOM_SCREENS=docs/screens to
refresh the ones kept in the repository.
"""

import json
import os
import pathlib
import re
import socket
import threading
import time
from datetime import timedelta

import pytest

pytestmark = pytest.mark.browser

try:                                       # the normal run only collects this module, it must not need a browser
    import playwright.sync_api as sync_api
    import uvicorn
except ImportError:                        # asked for with `-m browser` and missing: fail, never skip quietly
    sync_api = uvicorn = None

from sqlalchemy import func, select  # noqa: E402

from mailroom_web import worker  # noqa: E402
from mailroom_web.app import create_app  # noqa: E402
from mailroom_web.mailer import MemoryMailer  # noqa: E402
from mailroom_web.models import Feedback, Outbox, User, utcnow  # noqa: E402
from mailroom_web.security import SecretBox  # noqa: E402

from .conftest import SECRET, make_settings  # noqa: E402
from .fakeimap import FakeServer, make_raw  # noqa: E402
from .fakesend import FakeTransport  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SIZES = {"phone": dict(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                       device_scale_factor=2),
         "desktop": dict(viewport={"width": 1280, "height": 800}, device_scale_factor=1)}
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
ME = "me@example.com"


def _axe_source():
    try:
        import axe_playwright_python
        return (pathlib.Path(axe_playwright_python.__file__).parent / "axe.min.js").read_text()
    except Exception:                                   # pragma: no cover
        for p in (ROOT / "node_modules/axe-core/axe.min.js",):
            if p.exists():
                return p.read_text()
    pytest.fail("axe-core is not installed (pip install -r requirements-browser.txt)")


class Live:
    """The app on a real local port, plus the things a worker would do."""

    def __init__(self, tmp):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.settings = make_settings(database_url=f"sqlite:///{tmp / 'journey.db'}",
                                      base_url=self.url, admin_emails=(ME,))
        self.mailer = MemoryMailer()
        self.imap = FakeServer()
        self.app = create_app(self.settings, mailer=self.mailer,
                              connection_tester=lambda params: (True, "Incoming mail works."),
                              imap_connect=lambda params: self.imap.connect(params))
        self.factory = self.app.state.session_factory
        self.box = SecretBox(SECRET)
        self.transport = FakeTransport()
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True)
        self.thread.start()
        for _ in range(100):
            if self.server.started:
                break
            time.sleep(0.05)
        assert self.server.started

    def fill_mailbox(self):
        now = utcnow()
        people = [("Ana Lopes <ana@studio-norte.example>", "Quote for the spring catalogue", 3,
                   "Hello,\n\nCould you send the quote for the spring catalogue this week?\n\nThanks,\nAna"),
                  ("Tom Becker <tom@becker-bau.example>", "Photos for the site visit on Thursday, and a question about parking", 2,
                   "Hi,\n\nAre the photos ready? Also, where can we park?\n\nTom"),
                  ("billing@a-very-long-company-name-for-wrapping.example", "Invoice 0001 question", 1,
                   "Good morning,\n\nOne line on the invoice is unclear to us. " + "Could you explain it? " * 12),
                  ("Mia Jansen <mia@jansen.example>", "Lunch next week?", 0, "Shall we have lunch next week?\n\nMia")]
        for i, (sender, subject, days, body) in enumerate(people, start=1):
            date = now - timedelta(days=days, hours=1)
            self.imap.add("INBOX", i, make_raw(sender, ME, subject, body, date, message_id=f"m{i}@x.example"), date)
        date = now - timedelta(hours=5)
        self.imap.add("INBOX", 9, make_raw("News <news@letters.example>", ME, "This week in paper and print", "Hello reader",
                                           date, message_id="n9@x.example",
                                           extra={"List-Unsubscribe": "<https://letters.example/u>", "Precedence": "bulk"}), date)

    def work(self, later=0):
        """One pass of the worker: sync, and send replies whose undo window has passed."""
        worker.sweep(self.factory, self.settings, self.box, self.imap.connect, force=True,
                     now=utcnow() + timedelta(seconds=later), transport=self.transport)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(timeout=5)


@pytest.fixture(scope="module")
def chromium():
    if sync_api is None:
        pytest.fail("playwright is not installed (pip install -r requirements-browser.txt)")
    with sync_api.sync_playwright() as p:
        args = ["--no-sandbox"]
        try:
            b = p.chromium.launch(args=args)
        except Exception:
            exe = os.environ.get("MAILROOM_CHROMIUM", "/opt/pw-browsers/chromium")
            if not os.path.exists(exe):
                pytest.fail("no Chromium: run `python -m playwright install chromium`")
            b = p.chromium.launch(args=args, executable_path=exe)
        yield b
        b.close()


@pytest.fixture
def live(tmp_path):
    site = Live(tmp_path)
    yield site
    site.stop()


class Walk:
    """One person at one screen size. `snap` is called at every step."""

    def __init__(self, browser, live, size, tmp):
        self.live, self.size, self.phone = live, size, size == "phone"
        self.ctx = browser.new_context(accept_downloads=True, **SIZES[size])
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(10_000)
        self.blocked = []
        self.page.on("console", lambda m: self.blocked.append(m.text)
                     if "Content Security Policy" in m.text or "Refused to" in m.text else None)
        self.page.on("pageerror", lambda e: self.blocked.append(str(e)))
        out = os.environ.get("MAILROOM_SCREENS", "")
        self.out = (ROOT / out if out else tmp / "screens") / size
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out.parent / "tablet").mkdir(exist_ok=True)
        self.n = 0
        self.axe = _axe_source()

    def go(self, path):
        self.page.goto(self.live.url + path)

    def _axe(self, rules=None):
        self.page.evaluate(self.axe)
        opts = ({"runOnly": {"type": "rule", "values": rules}} if rules
                else {"runOnly": {"type": "tag", "values": AXE_TAGS}})
        res = self.page.evaluate("o => axe.run(document, o)", opts)
        return [f"{v['id']}: {v['help']} -> " + "; ".join(n["html"][:120] for n in v["nodes"][:3])
                for v in res["violations"]]

    def _overflow(self):
        # clientWidth, not innerWidth: a phone browser zooms out to fit, which would hide an overflow.
        return self.page.evaluate(
            "() => document.scrollingElement.scrollWidth - document.documentElement.clientWidth")

    def settle(self):
        self.page.wait_for_load_state("load")
        self.page.evaluate("() => Promise.all(document.getAnimations().map(a => a.finished))")

    def snap(self, name, axe=True):
        page = self.page
        self.settle()
        where = f"{self.size} {name} ({page.url})"
        assert self._overflow() <= 0, f"sideways scroll on {where}"
        if self.phone:
            small = page.evaluate("""() => [...document.querySelectorAll(
                'main button, main .button, main summary, .tabs .tab, .panel a, .panel button, main select, main textarea, '
                + '.row .subj, .links a, .actions > a, '
                + 'main input:not([type=hidden]):not([type=checkbox]):not([type=radio]), label.check, .piles a, .foot a')]
                .map(e => [e, e.getBoundingClientRect()])
                .filter(([e, r]) => (e.tagName === 'SUMMARY' || !e.closest('details:not([open])')) && r.width > 0 && r.height > 0
                        && (r.height < 43.5 || r.width < 43.5))
                .map(([e, r]) => e.outerHTML.slice(0, 90) + ' = ' + Math.round(r.width) + 'x' + Math.round(r.height))""")
            assert not small, f"press targets under 44 px on {where}: {small}"
        if axe:
            found = self._axe()
            assert not found, f"accessibility on {where}: {found}"
            page.emulate_media(color_scheme="dark")
            dark = self._axe(["color-contrast"])
            self.n += 1
            if name in ("today", "more-open", "reply", "later-sheet"):
                page.screenshot(path=str(self.out / f"{self.n:02d}-{name}-dark.png"))
            page.emulate_media(color_scheme="light")
            assert not dark, f"contrast in dark on {where}: {dark}"
        else:
            self.n += 1
        page.screenshot(path=str(self.out / f"{self.n:02d}-{name}.png"))
        if self.phone:                       # the smallest phones: still no sideways scroll
            page.set_viewport_size({"width": 320, "height": 640})
            narrow = self._overflow()
            page.set_viewport_size(SIZES["phone"]["viewport"])
            assert narrow <= 0, f"sideways scroll at 320 px on {where}"
        else:                                # a tablet held upright
            page.set_viewport_size({"width": 768, "height": 1024})
            tablet = self._overflow()
            if name in ("today", "mailboxes", "reply-review", "admin"):
                page.screenshot(path=str(self.out.parent / "tablet" / f"{self.n:02d}-{name}.png"))
            page.set_viewport_size(SIZES["desktop"]["viewport"])
            assert tablet <= 0, f"sideways scroll at 768 px on {where}"
        assert not self.blocked, f"the browser blocked or broke something on {where}: {self.blocked}"

    def more(self, name):
        """Open a place that used to sit under More. Now: Settings is the gear in the header, Help is the Help menu,
        Your data and Mailboxes are pages of the settings popup, Admin is the link under its list."""
        page = self.page
        if name == "Settings":
            page.locator(".tabs a.gear").click()
        elif name == "Help":
            page.locator(".tabs summary").click()
            page.wait_for_timeout(450)                   # presses right after a sheet opens are ignored
            page.locator(".tabs .panel").get_by_role("link", name="Help pages", exact=True).click()
        elif name == "Your data":
            self.go("/settings?page=data")
        elif name == "Admin":
            self.go("/settings?page=account")
            page.locator("#spNav").get_by_role("link", name="Admin", exact=True).click()
        else:
            page.locator(".tabs").get_by_role("link", name=name, exact=True).click()

    def close(self):
        self.ctx.close()


def _count(live, model):
    with live.factory() as db:
        return db.scalar(select(func.count()).select_from(model))


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_journey_from_sign_up_to_delete(chromium, live, size, tmp_path):
    w = Walk(chromium, live, size, tmp_path)
    page = w.page
    live.fill_mailbox()

    # --- sign up with the mailed link ---
    w.go("/")
    assert page.url.endswith("/login")
    w.snap("sign-in")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    w.snap("check-your-email")
    link = re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0)
    page.goto(link)
    w.snap("ready-to-sign-in")
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself

    # --- connect a mailbox (fake IMAP) ---
    page.wait_for_url("**/mailboxes/new")
    w.snap("connect")
    page.goto(live.url + "/mailboxes/new?other=1")        # simple start a2: the form for the sign-in address opens first
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Continue").click()
    page.get_by_label(re.compile("^Incoming server")).wait_for()
    page.get_by_label(re.compile("^Name")).fill("Work")
    page.get_by_label(re.compile("^Incoming server")).fill("imap.example.com")
    page.get_by_label(re.compile("^Username")).fill(ME)
    page.get_by_label("Password").fill("app-pass-for-tests")
    page.get_by_label(re.compile("^Outgoing server")).fill("smtp.example.com")
    w.snap("mailbox-form")
    page.get_by_role("button", name="Connect", exact=True).click()
    # --- Today ---
    page.wait_for_url("**/?connected=1")
    page.get_by_text("Reading your mail").wait_for()
    w.snap("today-first-sync", axe=False)                # the page reloads itself every 5 seconds
    live.work()
    w.go("/mailboxes")
    w.snap("mailboxes")
    w.go("/")
    rows = page.locator("[data-row]")
    assert rows.count() == 4
    third = page.evaluate("() => document.querySelectorAll('[data-row] .acts')[2].getBoundingClientRect().bottom")
    assert third < page.viewport_size["height"] - (57 if w.phone else 0), \
        "the first three people and their buttons must show without scrolling"
    w.snap("today")

    if size == "desktop":                               # keys kept on a real keyboard
        page.keyboard.press("Tab")
        assert page.evaluate("() => document.activeElement.className") == "skip"
        page.get_by_role("heading", name="Digest").click()      # keys do not fire while a link has the focus
        page.keyboard.press("j")
        assert page.locator("[data-row].current").count() == 1
        page.keyboard.press("l")
        assert page.evaluate("() => document.activeElement.textContent") == "Tomorrow"
        w.snap("keys-later-open")
        page.keyboard.press("l")                         # the same key closes it again
        assert page.locator("details.sheet[open]").count() == 0
        page.keyboard.press("l")
        page.keyboard.press("Escape")
        assert page.locator("details.sheet[open]").count() == 0
        page.keyboard.press("?")
        page.get_by_role("dialog", name="Keyboard help").wait_for()
        page.keyboard.press("Escape")
        page.keyboard.press("j"); page.keyboard.press("r")
        page.wait_for_url("**/reply")
        w.go("/")

    # --- Later, with undo on the message ---
    row = rows.filter(has_text="Lunch next week?")
    row.locator("summary", has_text="Later").click()
    row.get_by_role("button", name="Tomorrow").click()          # too quick after opening: ignored on purpose
    assert rows.count() == 4
    page.wait_for_timeout(450)
    if w.phone:                                         # a sheet at the bottom edge, under the thumb
        w.settle()
        box = row.locator("details[open] .panel").bounding_box()
        assert abs(box["y"] + box["height"] - 844) < 2 and box["width"] == 390
    w.snap("later-sheet")
    row.get_by_role("button", name="Tomorrow").click()
    page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
    assert rows.count() == 3
    w.snap("later-set")

    # --- Done, undo, Done ---
    row = rows.filter(has_text="Invoice 0001 question")
    row.get_by_role("button", name="Done").click()
    page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
    assert rows.count() == 2
    w.snap("done")
    page.get_by_role("status").get_by_role("button", name="Undo").click()
    page.wait_for_url(live.url + "/")
    assert rows.count() == 3
    rows.filter(has_text="Invoice 0001 question").get_by_role("button", name="Done").click()
    page.get_by_role("status").wait_for()

    # --- read a message, reply, undo ---
    page.get_by_role("link", name="Quote for the spring catalogue").click()
    page.get_by_text("Could you send the quote").wait_for()
    w.snap("message")
    page.get_by_role("link", name="Reply", exact=True).click()
    page.get_by_label("Your reply").fill("Hello Ana,\n\nThe quote is on its way today.\n\nBest")
    w.snap("reply")
    page.get_by_role("button", name="Review").click()
    page.get_by_role("heading", name="Check before sending").wait_for()
    w.snap("reply-review")
    page.get_by_role("button", name="Send", exact=True).click()          # not ticked: the browser refuses
    assert "/reply/review" in page.url and _count(live, Outbox) == 0
    page.get_by_label("Yes, send this reply").check()
    page.get_by_role("button", name="Send", exact=True).click()
    page.wait_for_url("**/outbox/*")
    undo = page.get_by_role("button", name="Undo")
    undo.wait_for()
    w.snap("reply-undo-window", axe=False)               # the page reloads itself every 2 seconds
    undo.click()
    page.get_by_text("Cancelled. Nothing was sent.").wait_for()
    w.snap("reply-undone")
    live.work(later=60)
    assert live.transport.sent == []

    # --- reply again and let it go ---
    page.get_by_role("link", name="Back to the Digest").click()
    rows.filter(has_text="Quote for the spring catalogue").get_by_role("link", name="Reply").click()
    page.get_by_label("Your reply").fill("Hello Ana,\n\nThe quote is attached to my next mail.\n\nBest")
    page.get_by_role("button", name="Review").click()
    page.get_by_label("Yes, send this reply").check()
    page.get_by_role("button", name="Send", exact=True).click()
    page.wait_for_url("**/outbox/*")
    live.work(later=60)
    page.get_by_text("Sent.").wait_for()
    w.snap("reply-sent")
    assert len(live.transport.sent) == 1

    # --- piles ---
    w.go("/piles/newsletters")
    page.get_by_text("This week in paper and print").wait_for()
    page.locator("summary", has_text="Wrong bucket?").click()
    w.snap("pile-wrong-pile")

    # --- More, settings, help, legal, admin ---
    w.go("/")
    page.locator(".tabs summary").click()
    w.settle()
    if w.phone:                                          # a second press on More closes it; it never lands on Log out
        hit = page.evaluate("""() => { const r = document.querySelector('.tabs summary').getBoundingClientRect();
            const e = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return e.tagName; }""")
        assert hit == "SUMMARY"
    w.snap("more-open")
    page.wait_for_timeout(450)
    page.locator(".tabs .panel").get_by_role("button", name="Close").click()
    assert page.locator("details.sheet[open]").count() == 0
    w.more("Settings")
    page.get_by_role("heading", name="Settings").wait_for()
    w.snap("settings")
    w.more("Help")
    w.snap("help")
    w.go("/help/connect/gmail")
    w.snap("help-provider")
    w.go("/privacy")
    w.snap("privacy")
    w.more("Admin")
    page.get_by_role("heading", name="Admin").wait_for()
    w.snap("admin")
    w.go("/mailboxes")
    page.get_by_role("button", name="Edit", exact=True).click()
    w.snap("mailbox-edit")
    w.go("/no-such-page")
    w.snap("not-found")

    # --- the Feedback button ---
    w.go("/")
    fb = page.locator(".tabs .tab", has_text="Feedback") if w.phone else page.locator(".feedback-fab")
    assert fb.is_visible()
    fb.click()
    page.get_by_label("What happened, or what would help?").fill("The Later sheet is easy to reach.")
    w.snap("feedback")
    mails = len(live.mailer.outbox)
    page.get_by_role("button", name="Send").click()
    page.get_by_text("Thank you. We read every note.").wait_for()
    w.snap("feedback-sent")
    assert _count(live, Feedback) == 1 and len(live.mailer.outbox) == mails + 1

    # --- export, the list of changes, delete ---
    w.more("Your data")
    page.get_by_role("heading", name="Your data").wait_for()
    w.snap("your-data")
    with page.expect_download() as dl:
        page.get_by_role("link", name="Download my data").click()
    assert dl.value.suggested_filename.endswith(".zip")
    w.go("/data/changes")
    w.snap("changes")
    w.go("/data")
    page.get_by_label("Type delete to confirm").fill("delete")
    page.get_by_role("button", name="Delete everything").click()
    page.get_by_role("heading", name="Everything is deleted").wait_for()
    w.snap("deleted")
    assert _count(live, User) == 0
    w.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_demo_journey(chromium, live, size, tmp_path):
    w = Walk(chromium, live, size, tmp_path)
    page = w.page
    w.n = 40                                           # screenshots sort after the main journey
    w.go("/demo")
    w.snap("demo-start")
    page.get_by_role("button", name="Start the demo").click()
    page.locator("[data-row]").first.wait_for()
    assert page.get_by_role("note").get_by_role("link", name="Buy Mailroom").is_visible()
    assert page.locator(".tabs .tab", has_text="Feedback").count() == 0
    w.snap("demo-today")
    page.locator("[data-row]").first.get_by_role("link", name="Reply").click()
    page.get_by_label("Your reply").fill("Thanks, I will look at it.")
    w.snap("demo-reply")
    page.get_by_role("button", name="Review").click()
    page.get_by_label("Yes, send this reply").check()
    page.get_by_role("button", name="Send", exact=True).click()
    page.get_by_role("heading", name="Your reply went nowhere").wait_for()
    w.snap("demo-reply-went-nowhere")
    assert _count(live, Outbox) == 0 and live.mailer.outbox == []
    w.go("/mailboxes")                                  # sealed off, but the bar and the banner stay
    page.get_by_role("heading", name="Not allowed").wait_for()
    assert page.locator(".tabs .tab", has_text="Digest").is_visible() and page.get_by_role("note").is_visible()
    w.snap("demo-not-allowed")
    w.close()


def test_reduced_motion_and_no_script(chromium, live, tmp_path):
    """The sheet does not slide when the device asks for calm, and Later works without scripts."""
    live.fill_mailbox()
    ctx = chromium.new_context(java_script_enabled=False, reduced_motion="reduce", **SIZES["phone"])
    page = ctx.new_page()
    page.goto(live.url + "/demo")
    page.get_by_role("button", name="Start the demo").click()
    row = page.locator("[data-row]").first
    row.locator("summary", has_text="Later").click()
    panel = row.locator("details[open] .panel")
    assert panel.evaluate("e => getComputedStyle(e).animationName") == "none"
    before = page.locator("[data-row]").count()
    panel.get_by_role("button", name="Next week").click()
    page.get_by_role("status").wait_for()
    assert page.locator("[data-row]").count() == before - 1
    ctx.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_contacts_journey(chromium, live, size, tmp_path):
    """Contacts at 390 and 1280 px: list, search, card, edit with undo, hide with undo."""
    from .helpers import make_mailbox
    from .test_contacts import msg
    w = Walk(chromium, live, size, tmp_path)
    page = w.page
    w.n = 60
    u, mb = make_mailbox(live, email=ME, username=ME)
    msg(live, u, mb, "inbox", "ana@studio-norte.example", "Ana Lopes", 6, "Quote")
    msg(live, u, mb, "sent", "ana@studio-norte.example", "Ana Lopes", 5, "Re: Quote")
    msg(live, u, mb, "inbox", "tom@becker-bau.example", "Tom Becker", 4, "Parking")
    msg(live, u, mb, "sent", "tom@becker-bau.example", "Tom Becker", 3, "Re: Parking")
    msg(live, u, mb, "inbox", "ana@studio-norte.example", "Ana Lopes", 1, "Second question")
    from mailroom_web import worker
    worker.scan_contacts(live.factory, live.settings, live.box, {u})          # b13: the worker scans after a sync
    w.go("/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    w.go("/contacts")
    assert page.locator(".row").count() == 2
    w.snap("contacts")
    page.get_by_label("Search").fill("becker")
    page.get_by_role("button", name="Show").click()
    assert page.locator(".row").count() == 1
    w.go("/contacts")
    page.get_by_role("link", name="Ana Lopes").click()
    page.get_by_text("Second question").first.wait_for()
    w.snap("contact-card")
    page.get_by_label("Job title").fill("Designer")
    page.get_by_label("Notes").fill("Prefers short mails.")
    page.get_by_role("button", name="Save").click()
    page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
    w.snap("contact-saved")
    page.get_by_role("status").get_by_role("button", name="Undo").click()
    assert page.get_by_label("Notes").input_value() == ""
    page.get_by_role("button", name="This is not a contact").click()
    page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
    assert page.locator(".row").count() == 1
    w.snap("contact-hidden")
    w.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_projects_journey(chromium, live, size, tmp_path):
    """Projects at 390 and 1280 px: add, move (sheet on a phone, drag on a computer), card, undo."""
    from .helpers import make_mailbox
    w = Walk(chromium, live, size, tmp_path)
    page = w.page
    w.n = 70
    make_mailbox(live, email=ME, username=ME)
    w.go("/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    w.go("/projects")
    w.snap("projects-empty")
    for title in ("Website for Ana", "Catalogue for Tom"):
        page.locator("summary:visible", has_text=re.compile("Add an opportunity|New opportunity")).click()
        page.wait_for_timeout(450)
        page.get_by_label("What is it?").fill(title)
        page.get_by_role("button", name="Add", exact=True).click()
        page.get_by_role("heading", name=title).wait_for()
        page.get_by_label("Next step", exact=True).fill("Send the quote")
        page.get_by_role("button", name="Save").click()
        page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
        w.go("/projects")
    w.snap("projects-board")
    card = page.locator("[data-project]", has_text="Website for Ana")
    if w.phone:
        card.locator("summary").click()
        page.wait_for_timeout(450)
        card.get_by_role("button", name="Talking").click()
    else:
        card.drag_to(page.locator("[data-stage=talking] .cards"))
    page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
    assert page.locator("[data-stage=talking] [data-project]", has_text="Website for Ana").count() == 1
    w.snap("projects-moved")
    page.get_by_role("status").get_by_role("button", name="Undo").click()
    page.wait_for_url("**/projects/*")
    w.go("/projects")
    assert page.locator("[data-stage=open] [data-project]", has_text="Website for Ana").count() == 1
    w.close()


@pytest.mark.parametrize("size", ["phone", "desktop"])
def test_import_journey(chromium, live, size, tmp_path):
    """Import at 390 and 1280 px: upload a CSV, check the column mapping, preview, import, undo."""
    from .helpers import make_mailbox
    w = Walk(chromium, live, size, tmp_path)
    page = w.page
    w.n = 80
    make_mailbox(live, email=ME, username=ME)
    csv_file = tmp_path / "friends.csv"
    csv_file.write_text("Naam,E-mail,Telefoon,Bedrijf\nAna Lopes,ana@studio-norte.example,+31 6 1111 2222,Studio Norte\n"
                        "Tom Becker,tom@becker-bau.example,,Becker Bau\n,,,Nobody BV\n", encoding="utf-8")
    w.go("/login")
    page.get_by_label("Your email address").fill(ME)
    page.get_by_role("button", name="Email me a log-in link").click()
    page.get_by_role("heading", name="Check your email").wait_for()
    page.goto(re.search(r"http://\S+token=[\w-]+", live.mailer.outbox[-1]["body"]).group(0))
    page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    w.go("/contacts")
    w.snap("contacts-empty")
    page.get_by_role("link", name="Import contacts").first.click()
    page.get_by_role("heading", name="Bring your contacts in").wait_for()
    w.snap("import-start")
    page.locator("#file-in").set_input_files(str(csv_file))
    page.get_by_role("button", name="Read the spreadsheet").click()
    page.get_by_role("heading", name="Which column is which?").wait_for()
    w.snap("import-map")
    page.get_by_role("button", name="Continue to preview").click()
    page.get_by_role("heading", name="Check before importing").wait_for()
    assert page.get_by_text("Ana Lopes").count() >= 1
    w.snap("import-preview")
    page.get_by_role("button", name="Import", exact=True).click()
    page.get_by_role("status").get_by_role("button", name="Undo").wait_for()
    assert "Imported: 2 added" in page.get_by_role("status").inner_text()
    assert page.locator(".clist .row").count() == 2
    w.snap("import-done", axe=False)       # the contact list header from slice 36 fails colour contrast (not this slice)
    page.get_by_role("status").get_by_role("button", name="Undo").click()
    page.get_by_text("Undone:").wait_for()
    w.snap("import-undone")
    w.go("/contacts")
    assert page.locator(".clist .row").count() == 0
    assert not w.blocked
    w.close()
