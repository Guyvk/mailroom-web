#!/usr/bin/env python3
"""Takes the pictures used on the sales site (site/img/*.webp). Run by hand; build.py never calls it.

    venv/bin/pip install -r requirements-browser.txt      # once (Playwright + Pillow; no `playwright install`)
    venv/bin/python docs/site/shots.py                    # writes site/img/*.webp and prints each file's size
    python3 docs/site/build.py                            # the pages refer to these files

What it does: starts its own copy of the app in this process (sqlite in a temp directory, console-free
MemoryMailer, nothing leaves 127.0.0.1) and takes real screens of it with Chromium:

  digest-*        /m/today of the fixtures tenant: the whole app with its tabs (Digest, CRM, Pipeline)
  crm-list-*      /m/crm?sort=name         \\
  crm-contact-*   /m/crm?sort=name&open=1   > the made-up fixtures tenant of tests/visual/ (example.* addresses)
  pipeline-*      /m/pipeline              /
  add-phone       /m/add: the Add contact page that the phone home-screen icon opens
  form-phone      /hi/<token>: the "Let's stay in contact" guest form, switched on for that tenant with a made-up name
  people-*        /m/crm after two made-up guests filled in that form: "New people", one of them flagged as
                  possibly already in the CRM (an example.* address of a fixtures contact)

Give names to take only those pictures (the others are left byte for byte as they are):
    venv/bin/python docs/site/shots.py people

`-desktop` is 1280 px wide (taken at 1280x800, scale 2, shrunk to 1280), `-phone` is 780 px wide (390x844, scale 2).
Light colour scheme. The server and browser clocks are frozen at 19 Nov 2026 like tests/visual/compare.py so ages read the same.
Only made-up data is ever on screen: after you run it, LOOK at every picture before you commit it.
Chromium: the one under /opt/pw-browsers/ (override with MAILROOM_CHROMIUM=/path/to/chrome)."""
import glob
import io
import os
import pathlib
import socket
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import playwright.sync_api as pw      # noqa: E402
import uvicorn                        # noqa: E402
from PIL import Image                 # noqa: E402
from sqlalchemy import select         # noqa: E402

from mailroom_web.app import create_app           # noqa: E402
from mailroom_web.mailer import MemoryMailer      # noqa: E402
from mailroom_web.models import User              # noqa: E402
from mailroom_web.security import SecretBox       # noqa: E402
from mailroom_web.tenant import TenantScope       # noqa: E402
from tests.conftest import SECRET, make_settings  # noqa: E402
from tests.visual.loader import load_into         # noqa: E402
import tests.visual.compare as compare            # noqa: E402

OUT = ROOT / "site" / "img"
EMAIL = "visual@example.com"
DESKTOP = {"width": 1280, "height": 800}
PHONE = {"width": 390, "height": 844}
QUALITY = 72


def chromium_path():
    env = os.environ.get("MAILROOM_CHROMIUM")
    if env:
        return env
    found = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux64/chrome"))
    return found[-1] if found else None


def save(png_bytes, name, width):
    """PNG at scale 2 -> WebP `width` px wide, as small as it goes while staying readable."""
    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    h = round(im.height * width / im.width)
    im = im.resize((width, h), Image.LANCZOS)
    path = OUT / f"{name}.webp"
    q = QUALITY
    while True:
        im.save(path, "WEBP", quality=q, method=6)
        if path.stat().st_size <= 60_000 or q <= 40:
            break
        q -= 6
    print(f"{path.name}: {width}x{h}, {path.stat().st_size / 1024:.0f} KB (quality {q})")


def settle(page):
    page.wait_for_load_state("load")
    page.evaluate("() => { const t=document.getElementById('toasts'); if(t) t.innerHTML=''; }")
    page.evaluate("() => document.querySelectorAll('.feedback-fab').forEach(e => e.style.display = 'none')")   # the floating Feedback button covers the picture
    page.wait_for_timeout(400)
    page.evaluate("() => Promise.all(document.getAnimations().map(a => a.finished))")


def grab(page, name, width):
    settle(page)
    save(page.screenshot(full_page=False), name, width)


def main(only=()):
    def want(*names):
        return not only or any(n in only for n in names)

    OUT.mkdir(parents=True, exist_ok=True)
    tmp_obj = tempfile.TemporaryDirectory()
    tmp = pathlib.Path(tmp_obj.name)
    old_clock = compare._freeze_server_clock()
    web = compare.Web(tmp)                       # app + fixtures tenant + local server
    # the guest form: switch it on for the fixtures tenant, with a made-up name (done in-process, like the loader)
    factory, box = web.app.state.session_factory, SecretBox(SECRET)
    with factory() as db:
        user = db.scalar(select(User).where(User.email == EMAIL))
        scope = TenantScope(db, user, web.settings, box)
        scope.set_intake(True, "Alex Example", "Nice to meet you. Leave your details and I will write to you.")
        form_url = scope.intake_link()
    exe = chromium_path()
    with pw.sync_playwright() as p:
        browser = p.chromium.launch(args=["--no-sandbox"], executable_path=exe) if exe else p.chromium.launch(args=["--no-sandbox"])
        for kind, view, width in (("desktop", DESKTOP, 1280), ("phone", PHONE, 780)):
            touch = kind == "phone"
            if want("digest"):
                # 1. the Digest of the fixtures tenant, so the tabs of the whole app (CRM, Pipeline) show
                ctx = browser.new_context(viewport=view, device_scale_factor=2, has_touch=touch, color_scheme="light")
                ctx.clock.install(time=compare.CLOCK)   # the browser's day = the server's frozen day
                page = ctx.new_page()
                web.sign_in(page)
                page.goto(web.url + "/m/today")
                page.wait_for_selector(".msg", timeout=15000)
                grab(page, f"digest-{kind}", width)
                ctx.close()
            if want("crm-list", "crm-contact", "pipeline"):
                # 2. the fixtures tenant: CRM list, one open contact, Pipeline
                ctx = browser.new_context(viewport=view, device_scale_factor=2, has_touch=touch, color_scheme="light")
                ctx.clock.install(time=compare.CLOCK)   # the browser's day = the server's frozen day
                page = ctx.new_page()
                web.sign_in(page)
                for name, path, wait in (("crm-list", "/m/crm?sort=name", None),
                                         ("crm-contact", "/m/crm?sort=name&open=1", None),
                                         ("pipeline", "/m/pipeline", ".pcard")):
                    if not want(name):
                        continue
                    page.goto(web.url + path)
                    if wait:
                        page.wait_for_selector(wait, timeout=15000)
                    grab(page, f"{name}-{kind}", width)
                ctx.close()
        if want("add"):
            # 3a. the Add contact page (the phone home-screen icon), phone size
            ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, has_touch=True, color_scheme="light")
            ctx.clock.install(time=compare.CLOCK)   # the browser's day = the server's frozen day
            page = ctx.new_page()
            web.sign_in(page)
            page.goto(web.url + "/m/add")
            grab(page, "add-phone", 780)
            ctx.close()
        if want("form-phone"):
            # 3. the guest form, phone size
            ctx = browser.new_context(viewport=PHONE, device_scale_factor=2, has_touch=True, color_scheme="light")
            ctx.clock.install(time=compare.CLOCK)   # the browser's day = the server's frozen day
            page = ctx.new_page()
            page.goto(form_url)
            grab(page, "form-phone", 780)
            ctx.close()
        if want("people"):
            # 4. two made-up guests fill in the form; the owner opens the CRM (the second one is a fixtures contact)
            for who in (dict(name="Sam Sample", email="sam.sample@example.org", company="Sample Sound", role="Sound engineer",
                             note="We met after the gig. Let's talk about the autumn tour.", when="when-week"),
                        dict(name="Ana Lopes", email="ana.lopes@studio-norte.example", company="Studio Norte", role="",
                             note="New phone number, call me.", when="when-none")):
                ctx = browser.new_context(viewport=PHONE, color_scheme="light")   # real clock: the form's bot check times the fill-in
                page = ctx.new_page()
                page.goto(form_url)
                for field in ("name", "email", "company", "role", "note"):
                    page.fill(f"#{field}", who[field])
                page.check("#" + who["when"], force=True)
                page.get_by_role("button", name="Send my details").click()
                page.wait_for_load_state("load")
                ctx.close()
            for kind, view, width in (("desktop", DESKTOP, 1280), ("phone", PHONE, 780)):
                ctx = browser.new_context(viewport=view, device_scale_factor=2, has_touch=kind == "phone", color_scheme="light")
                ctx.clock.install(time=compare.CLOCK)   # the browser's day = the server's frozen day
                page = ctx.new_page()
                web.sign_in(page)
                page.goto(web.url + "/m/crm?sort=name")
                page.wait_for_selector("#people .npcard", state="attached", timeout=15000)
                grab(page, f"people-{kind}", width)
                ctx.close()
        browser.close()
    web.server.should_exit = True
    time.sleep(0.3)
    from mailroom_web import app as app_mod, models
    models.utcnow, app_mod.utcnow = old_clock
    tmp_obj.cleanup()


if __name__ == "__main__":
    main(tuple(sys.argv[1:]))
