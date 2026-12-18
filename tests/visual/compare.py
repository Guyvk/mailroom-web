"""Side-by-side pictures of the Mac page and the web /m/ views, with the same made-up fixtures.

    venv/bin/python -m tests.visual.compare [view ...]       # views: digest crm pipeline settings contact opp

Mac side: docs/mac-mailroom/reference/render_mac.py renders the real Mac page from its source; it is opened
from a file with every non-GET and every non-local request aborted and a fixed clock, then the page's own
`show()` / `openContact()` / `openOpp()` switch to the view. Web side: the app runs here on 127.0.0.1 with the
same fixtures loaded for one tenant. Writes docs/screens/carbon/<view>/{mac,web,diff,side}.png and prints the
share of differing pixels per view. A view whose web page does not exist yet is skipped with a note.
Everything is made up; nothing touches a network."""
import os
import pathlib
import re
import socket
import sys
import tempfile
import threading
import time

import playwright.sync_api as pw
import uvicorn
from PIL import Image, ImageChops

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "docs/mac-mailroom/reference"))
sys.path.insert(0, str(ROOT))

from mailroom_web.app import create_app          # noqa: E402
from mailroom_web.mailer import MemoryMailer     # noqa: E402
from mailroom_web.security import SecretBox      # noqa: E402
from tests.conftest import SECRET, make_settings  # noqa: E402
from tests.visual.loader import FIXTURES, load_fixtures, load_into  # noqa: E402
import render_mac                                 # noqa: E402

CLOCK = "2026-11-19T10:00:00Z"
SIZE = {"width": 1440, "height": 900}
THRESHOLD = 16        # a channel must differ by more than this to count
EMAIL = "visual@example.com"
# view -> (Mac JS that switches to it, web path or None while that slice is not built)
VIEWS = {
    "digest": ("show('digest')", "/m/today"),
    "crm": ("show('crm'); SORT={key:'name',dir:1}; renderCrm()", "/m/crm?sort=name"),
    "pipeline": ("show('pipeline')", "/m/pipeline"),
    "settings": ("show('settings')", "/settings"),
    "contact": ("show('crm'); SORT={key:'name',dir:1}; renderCrm(); openContact('c001')", "/m/crm?sort=name&open=1"),
    "opp": ("show('pipeline'); openOpp('o001')", "/m/pipeline?opp=1"),
}


def local_only(route):
    req = route.request
    url = req.url
    local = url.startswith(("file:", "data:", "blob:", "about:")) or re.match(r"https?://(127\.0\.0\.1|localhost)[:/]", url)
    (route.continue_ if req.method == "GET" and local else route.abort)()


class Web:
    def __init__(self, tmp):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        self.settings = make_settings(database_url=f"sqlite:///{tmp / 'visual.db'}", base_url=self.url,
                                      carbon_views=("today", "crm", "pipeline"))
        self.mailer = MemoryMailer()
        self.app = create_app(self.settings, mailer=self.mailer)
        load_into(self.app.state.session_factory, self.settings, SecretBox(SECRET), EMAIL)
        self.server = uvicorn.Server(uvicorn.Config(self.app, log_level="warning"))
        threading.Thread(target=self.server.run, kwargs={"sockets": [sock]}, daemon=True).start()
        while not self.server.started:
            time.sleep(0.05)

    def sign_in(self, page):
        page.goto(self.url + "/login")
        page.get_by_label("Your email address").fill(EMAIL)
        page.get_by_role("button", name="Email me a sign-in link").click()
        page.wait_for_load_state("load")
        if not self.mailer.outbox:
            raise SystemExit("sign-in mail not sent; page says: " + page.inner_text("body")[:300])
        token = re.search(r"token=([\w-]+)", self.mailer.outbox[-1]["body"]).group(1)
        page.goto(f"{self.url}/auth/verify?token={token}")
        page.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
        page.wait_for_load_state("load")


def shot(page, path):
    page.wait_for_timeout(300)
    page.evaluate("() => Promise.all(document.getAnimations().map(a => a.finished))")
    page.screenshot(path=str(path), full_page=False)


def diff(mac, web, out):
    a, b = Image.open(mac).convert("RGB"), Image.open(web).convert("RGB")
    w, h = max(a.width, b.width), max(a.height, b.height)
    pad = lambda im: (lambda c: (c.paste(im), c)[1])(Image.new("RGB", (w, h), (255, 0, 255)))
    a, b = pad(a), pad(b)
    d = ImageChops.difference(a, b).convert("L").point(lambda v: 255 if v > THRESHOLD else 0)
    pct = 100.0 * d.histogram()[255] / (w * h)
    side = Image.new("RGB", (w * 3 + 20, h), (40, 40, 40))
    side.paste(a, (0, 0)), side.paste(b, (w + 10, 0)), side.paste(d.convert("RGB"), (2 * w + 20, 0))
    side.save(out / "side.png")
    d.save(out / "diff.png")
    return pct


def _freeze_server_clock():
    """The server computes ages with utcnow(): freeze it at CLOCK like the browser."""
    import datetime as dt
    from mailroom_web import app as app_mod, models
    frozen = dt.datetime.fromisoformat(CLOCK.replace("Z", "+00:00"))
    old = (models.utcnow, app_mod.utcnow)
    models.utcnow = app_mod.utcnow = lambda: frozen
    return old


def main(names, out_root=None):
    if not FIXTURES.exists():
        raise SystemExit("run python -m tests.visual.gen_fixtures first")
    fx = load_fixtures()
    old_clock = _freeze_server_clock()
    try:
        return _main(names, fx, pathlib.Path(out_root) if out_root else ROOT / "docs/screens/carbon")
    finally:
        from mailroom_web import app as app_mod, models
        models.utcnow, app_mod.utcnow = old_clock


def extra_digest_shots(browser, web, out):
    """Web only: the first message opened with its reply box at 1440, and the Digest at 390 px (phone)."""
    ctx = browser.new_context(viewport=SIZE)
    page = ctx.new_page()
    web.sign_in(page)
    ctx.clock.install(time=CLOCK)
    page.goto(web.url + "/m/today")
    page.wait_for_selector(".msg")
    page.evaluate("() => { const t=document.getElementById('toasts'); if(t) t.innerHTML=''; }")
    page.click(".msg .row")
    page.wait_for_selector(".reply", timeout=8000)
    page.locator(".reply").scroll_into_view_if_needed()
    shot(page, out / "web-reply.png")
    ctx.close()
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True)
    page = ctx.new_page()
    web.sign_in(page)
    page.goto(web.url + "/m/today")
    page.wait_for_selector(".msg")
    page.wait_for_timeout(300)
    wide = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
    shot(page, out / "web-390.png")
    print("digest at 390 px: page scrolls sideways" if wide else "digest at 390 px: no sideways scroll")
    ctx.close()


def extra_pipeline_shots(browser, web, out):
    """Web only: the Pipeline at 390 px (phone): grouped list with Move to... on each card."""
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True)
    page = ctx.new_page()
    web.sign_in(page)
    page.goto(web.url + "/m/pipeline")
    page.wait_for_selector(".pcard")
    page.evaluate("() => { const t=document.getElementById('toasts'); if(t) t.innerHTML=''; }")
    page.wait_for_timeout(300)
    wide = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
    shot(page, out / "web-390.png")
    print("pipeline at 390 px: page scrolls sideways" if wide else "pipeline at 390 px: no sideways scroll")
    ctx.close()


def _main(names, fx, shots):
    tmp_obj = tempfile.TemporaryDirectory()
    tmp = pathlib.Path(tmp_obj.name)
    mac_html = tmp / "mac.html"
    mac_html.write_text(render_mac.render(fx))
    web = Web(tmp)
    results = {}
    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch(args=["--no-sandbox"])
        except Exception:
            browser = p.chromium.launch(args=["--no-sandbox"],
                                        executable_path=os.environ.get("MAILROOM_CHROMIUM", "/opt/pw-browsers/chromium"))
        mctx = browser.new_context(viewport=SIZE)
        mctx.route("**/*", local_only)
        mctx.clock.install(time=CLOCK)
        mac = mctx.new_page()
        mac.goto(mac_html.as_uri())
        mac.wait_for_timeout(500)
        wctx = browser.new_context(viewport=SIZE)
        wpage = wctx.new_page()
        web.sign_in(wpage)                      # the only POSTs: our own local sign-in, before blocking starts
        wctx.route("**/*", local_only)
        wctx.clock.install(time=CLOCK)
        for name in names:
            js, path = VIEWS[name]
            out = shots / name
            out.mkdir(parents=True, exist_ok=True)
            mac.goto(mac_html.as_uri())         # a fresh Mac page per view: no panel or sort left over from the last one
            mac.wait_for_timeout(500)
            mac.evaluate(js)
            # "Not saved": the Mac page's own warning that its local server is not answering (we block it)
            mac.evaluate("() => { const t=document.getElementById('toasts'); if(t) t.innerHTML=''; }")
            shot(mac, out / "mac.png")
            if path is None:
                results[name] = None
                print(f"{name}: Mac picture written; web view not built yet (skipped)")
                continue
            wpage.goto(web.url + path)
            wpage.wait_for_load_state("load")
            wpage.wait_for_timeout(400)
            # the web page opens with its reminder toasts (Back today ...); the Mac picture is taken without
            wpage.evaluate("() => { const t=document.getElementById('toasts'); if(t) t.innerHTML=''; }")
            shot(wpage, out / "web.png")
            results[name] = diff(out / "mac.png", out / "web.png", out)
            print(f"{name}: {results[name]:.2f}% of pixels differ -> {out}/side.png")
        if "digest" in names:
            extra_digest_shots(browser, web, shots / "digest")
        if "pipeline" in names:
            extra_pipeline_shots(browser, web, shots / "pipeline")
        browser.close()
    web.server.should_exit = True
    tmp_obj.cleanup()
    return results


if __name__ == "__main__":
    main(sys.argv[1:] or list(VIEWS))
