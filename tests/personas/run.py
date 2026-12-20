"""Play the ten personas in a real browser and record what happened.

    venv/bin/python -m tests.personas.run [--persona jobseeker,trades] [--size desktop,phone] [--out DIR]

Per persona and screen size a fresh app is started on a local port with that persona's made-up mail. The persona signs
in with the mailed link, then plays its task list. Per task the lab records: done or not, clicks, keystrokes, seconds,
wrong turns, axe violations (WCAG A/AA), jargon met, an error count, and a screenshot. Output: DIR/results.json and
DIR/screens/<persona>/<size>/<task>.png (DIR defaults to tests/personas/out, which is git-ignored).
Everything is made up and local; nothing touches the network.
"""
import argparse
import json
import os
import pathlib
import re
import tempfile
import time

from .data import PERSONAS
from .harness import Lab

ROOT = pathlib.Path(__file__).resolve().parent
SIZES = {"desktop": dict(viewport={"width": 1440, "height": 900}, device_scale_factor=1),
         "phone": dict(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)}
LOWVISION = dict(viewport={"width": 720, "height": 450}, device_scale_factor=1)      # 1440 x 900 at 200 percent zoom
AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]
JARGON = ["pile", "bucket", "digest", "discipline", "CRM", "pipeline", "opportunity", "catch-all", "looks like",
          "kind of rule", "preview contains", "correction", "stage key", "needs you", "outcome", "final stage"]


class Failed(Exception):
    pass


def _axe_source():
    import axe_playwright_python
    return (pathlib.Path(axe_playwright_python.__file__).parent / "axe.min.js").read_text()


class Rec:
    """One person at one screen size. Counts what they do."""

    def __init__(self, page, persona, size, lab, shots, keyboard=False):
        self.page, self.persona, self.size, self.lab, self.shots, self.keyboard = page, persona, size, lab, shots, keyboard
        self.axe_src = _axe_source()
        self.errors = 0
        page.on("response", lambda r: self._resp(r))
        page.on("pageerror", lambda e: self._err())
        self.reset()

    def _resp(self, r):
        if r.status >= 400 and "/static/" not in r.url:
            self.errors += 1

    def _err(self):
        self.errors += 1

    def reset(self):
        self.clicks = self.keys = self.wrong = 0
        self.errors = 0
        self.notes = []
        self.t0 = time.time()

    # --- actions the person does ---
    def reach(self, loc):
        """Keyboard-only: Tab until the element has focus (at most 150 presses). A real finding when it never does."""
        loc = loc.first
        for _ in range(150):
            if loc.evaluate("e => e === document.activeElement"):
                return
            self.page.keyboard.press("Tab")
            self.keys += 1
        self.wrong += 1
        raise Failed("could not reach it with the keyboard: " + str(loc)[:80])

    def click(self, loc, what=""):
        loc = loc.first
        if not loc.count():
            self.wrong += 1
            raise Failed(f"nothing to press: {what or loc}")
        if self.keyboard:
            kind = loc.evaluate("e => (e.tagName === 'INPUT' && (e.type === 'checkbox' || e.type === 'radio')) ? 'space' : 'enter'")
            self.reach(loc)
            self.page.keyboard.press("Space" if kind == "space" else "Enter")
            self.keys += 1
        else:
            loc.click()
            self.clicks += 1
        self.page.wait_for_timeout(120)

    def type(self, loc, text):
        loc = loc.first
        if not loc.count():
            self.wrong += 1
            raise Failed(f"no box to type in: {loc}")
        if self.keyboard:
            self.reach(loc)
        else:
            loc.click()
            self.clicks += 1
        loc.fill("")
        self.page.keyboard.type(text)
        self.keys += len(text)

    def press(self, key, n=1):
        for _ in range(n):
            self.page.keyboard.press(key)
            self.keys += 1

    def tab(self, href):
        """Open a main tab (Today, Contacts, Projects, Settings) by its address, however the user named it."""
        if self.page.locator("#spop").count():                   # the settings popup covers the tabs: close it first
            self.click(self.page.locator("#spDone"), "Done")
            self.page.wait_for_load_state("load")
        link = self.page.locator(f'nav.tabs a[href="{href}"]')
        if not link.count():                      # a page without the tab bar: the person has to find the way back
            self.wrong += 1
            self.notes.append("no tab bar on " + self.page.url.split("/", 3)[-1])
            self.page.goto(self.lab.url + href)
            self.clicks += 1
        else:
            self.click(link, f"tab {href}")
        self.page.wait_for_load_state("load")
        self.page.wait_for_timeout(700)

    PAGE_OF = {"categories": "digest", "boards": "pipeline", "rhythm": "words", "morning": "morning"}

    def section(self, sid):
        """Open a page of the settings popup (the old accordion sections moved there): the gear, then its list item."""
        page = self.PAGE_OF.get(sid, sid)
        gear = self.page.locator("#gearBtn")
        if not gear.count():
            self.wrong += 1
            self.notes.append("no gear on " + self.page.url.split("/", 3)[-1])
            self.page.goto(self.lab.url + "/settings?page=" + page)
        else:
            if not self.page.locator("#spop").count():          # already open from the last task: use it
                self.click(gear, "the gear")
            self.page.locator("#spop").wait_for()
            item = self.page.locator(f'#spop a.sp-ni[data-page="{page}"]')
            if not item.is_visible():                            # Advanced is folded
                self.click(self.page.locator("#spAdv summary"), "Advanced")
            self.click(item, f"settings page {page}")
        self.page.wait_for_timeout(500)

    def look(self):
        return self.page.locator("body").inner_text()

    def need(self, ok, why):
        if not ok:
            self.wrong += 1
            raise Failed(why)

    # --- what we measure after a task ---
    def axe(self):
        pg = self.page
        pg.evaluate(self.axe_src)
        res = pg.evaluate("o => axe.run(document, o)", {"runOnly": {"type": "tag", "values": AXE_TAGS}})
        return sorted({v["id"] for v in res["violations"]})

    def jargon(self):
        text = self.look().lower()
        return sorted(j for j in JARGON if j in text)


def S(rec, text):
    return rec.page.get_by_text(text, exact=False)


# ----------------------------------------------------------------------------- the tasks
def task_owed(rec, p, lab):
    """Find the three people I owe a reply."""
    rec.tab("/m/today")
    text = rec.look()
    for email in lab.mail["owed"]:
        name = next(n for n, e, _ in p["people"] if e == email)
        rec.need(name in text, f"{name} is not on the first screen")
    rec.need(re.search(r"\b3 (people are waiting|threads need you)", text), "the heading does not say how many I owe")


def task_start(rec, p, lab):
    """Pick the starter that fits my work, look at what it adds, add it."""
    rec.page.goto(lab.url + "/getting-started")                      # Start again is a step of Getting started now
    rec.click(rec.page.get_by_role("link", name="Choose a starter"), "Start again link")
    rec.page.wait_for_load_state("load")
    rec.click(rec.page.locator(f'input[name="pack"][value="{p["pack"]}"]'), "the starter")
    rec.click(rec.page.get_by_role("button", name="Show me what it adds"))
    rec.page.wait_for_load_state("load")
    rec.click(rec.page.get_by_role("button", name="Add these"))
    rec.page.wait_for_load_state("load")
    rec.need("Added" in rec.look() or "added" in rec.look() or "Undo" in rec.look(), "no sign that the starter was added")


def task_category(rec, p, lab):
    """Make a category of my own and teach it one sender."""
    name = p["categories_wanted"][0] + " (mine)"
    sender = next(e for n, e, r in p["people"])
    rec.section("categories")
    rec.type(rec.page.locator("#cat-new-name"), name)
    rec.click(rec.page.get_by_role("button", name="Add bucket"))
    rec.page.wait_for_timeout(700)
    cid = rec.page.evaluate("n => { const e = [...document.querySelectorAll('input[id^=cat-name-]')].find(x => x.value === n); return e ? e.id.replace('cat-name-', '') : '' }", name)
    rec.need(cid, "the new category did not appear")
    box = rec.page.locator(f"#cat-value-{cid}")
    rec.type(box, sender)
    rec.click(box.locator("xpath=following::button[normalize-space()='Add rule'][1]"), "Add rule")
    rec.page.wait_for_timeout(700)
    rec.need(sender in rec.page.locator("#spp-digest").inner_html(), "the rule did not appear")


def task_board(rec, p, lab):
    """Look at my board's steps and rename one to my own word."""
    rec.section("boards")
    stage = rec.page.locator('#spp-pipeline input[name="stage_name"]').nth(1)
    rec.need(stage.count() > 0, "no stage names to edit")
    new = "My step two"
    rec.type(stage, new)
    rec.click(rec.page.locator('#spp-pipeline button:has-text("Save board")').first)
    rec.page.wait_for_load_state("load")
    rec.need(new in rec.look() or new in rec.page.content(), "the new stage name was not saved")


def task_tag_contacts(rec, p, lab):
    """Tag the people I deal with by their kind."""
    tag = p["tag_names"][0]
    rec.tab("/m/crm")
    boxes = rec.page.locator('input.selbox[data-pick]')
    rec.need(boxes.count() > 0, "no contacts to tag yet")
    for i in range(min(3, boxes.count())):
        rec.click(boxes.nth(i) if rec.keyboard else rec.page.locator("label.pickcell").nth(i), "pick a contact")
    rec.click(rec.page.locator('[data-act="bulk-tag"]'), "Tag button")
    rec.type(rec.page.locator("#mTyped"), tag)
    rec.click(rec.page.locator('#mFoot button').first)
    rec.page.wait_for_timeout(800)
    rec.need("Tagged" in rec.look() or "Undo" in rec.look(), "no sign that the tag was added")


def task_project(rec, p, lab):
    """Start tracking a new piece of work."""
    rec.tab("/m/pipeline")
    rec.click(rec.page.locator("#newOpp"), "new work button")
    rec.type(rec.page.locator("#opp_title"), "Follow up the new lead")
    who = rec.page.locator("#oppContacts option").first.get_attribute("value") if rec.page.locator("#oppContacts option").count() else ""
    rec.need(who, "no contact to pick: the work has to be with someone from the contacts")
    rec.type(rec.page.locator("#opp_who"), who)
    rec.click(rec.page.locator('#mFoot button:has-text("Add")'), "Add")
    rec.page.wait_for_timeout(900)
    rec.need("Follow up the new lead" in rec.look(), "the new card is not on the board")


def task_morning(rec, p, lab):
    """Set my morning mail to 7:30."""
    rec.section("morning")
    box = rec.page.locator("#morning_time")
    rec.need(box.count() > 0, "no time box")
    if rec.keyboard:
        rec.reach(box)
    box.fill("07:30")
    rec.keys += 5
    rec.click(rec.page.locator('#spp-morning form[action="/settings"] button:has-text("Save")'))
    rec.page.wait_for_load_state("load")
    rec.page.wait_for_timeout(500)
    rec.section("morning")
    rec.need(rec.page.locator("#morning_time").input_value() == "07:30", "07:30 was not kept")


def task_hide(rec, p, lab):
    """Hide the tab I never use."""
    rec.section("rhythm")
    hide = rec.page.locator('#spp-words input[name="hide_pipeline"]')
    rec.need(hide.count() > 0, "no way to hide a tab")
    rec.click(hide, "Hide a tab")
    rec.click(rec.page.locator('#spp-words form[action="/settings/prefs"] button:has-text("Save")'))
    rec.page.wait_for_load_state("load")
    rec.page.wait_for_timeout(500)
    rec.need(rec.page.locator("nav.tabs a").count() <= 3, "the tab is still there")


def task_words(rec, p, lab):
    """Call 'projects' by my own word."""
    word = "Things to sort"
    rec.section("rhythm")
    rec.type(rec.page.locator("#w-projects"), word)
    rec.click(rec.page.locator('#spp-words form[action="/settings/prefs"] button:has-text("Save")'))
    rec.page.wait_for_load_state("load")
    rec.page.wait_for_timeout(500)
    tabs = rec.page.locator("nav.tabs").inner_text()
    hidden = "projects" not in tabs.lower() and "opportunit" not in tabs.lower() and "pipeline" not in tabs.lower()
    if hidden:      # the person hid that tab: the word is kept for when it comes back, so check it was saved
        rec.section("rhythm")
        rec.need(rec.page.locator("#w-projects").input_value() == word, "my word was not kept")
    else:
        rec.need(word in tabs, "the tab does not carry my word")


def task_reply(rec, p, lab):
    """Open the first person I owe and write a reply up to the review page."""
    rec.tab("/m/today")
    rec.click(rec.page.locator("a.act.mail"), "Mail on the first row")
    rec.page.wait_for_load_state("load")
    rec.click(rec.page.get_by_role("link", name=re.compile("^Reply")), "Reply")
    rec.page.wait_for_load_state("load")
    box = rec.page.locator("textarea").first
    rec.need(box.count() > 0, "no reply box")
    rec.type(box, "Thank you, I will answer properly tomorrow.")
    rec.click(rec.page.get_by_role("button", name=re.compile("Review", re.I)).first, "Review")
    rec.page.wait_for_load_state("load")
    rec.need("Send" in rec.look(), "no review page")


def task_later(rec, p, lab):
    """Put one person off until tomorrow, then mark another done."""
    rec.tab("/m/today")
    n0 = rec.page.locator("button.act.tick").count()
    rec.click(rec.page.locator("button.act.later"), "Remind me")
    rec.page.wait_for_timeout(400)
    rec.click(rec.page.get_by_role("button", name=re.compile("tomorrow", re.I)), "Tomorrow")
    rec.page.wait_for_timeout(700)
    rec.click(rec.page.locator("button.act.tick"), "Handled")
    rec.page.wait_for_timeout(700)
    rec.need(rec.page.locator("button.act.tick").count() <= n0 - 2, "the list did not shrink by two")


def task_search(rec, p, lab):
    """Find the mail from one particular person with the search box."""
    name = next(n for n, e, _ in p["people"] if e == lab.mail["owed"][0]).split()[-1]   # someone who has written
    rec.tab("/m/today")
    box = rec.page.locator('header input[type="search"], .hslot input').first
    rec.need(box.count() > 0, "no search box")
    rec.type(box, name)
    rec.press("Enter")
    rec.page.wait_for_timeout(800)
    rec.need(name in rec.look(), "the person's name does not show")


def task_digest_category(rec, p, lab):
    """Open one of my own piles on the Digest."""
    rec.tab("/m/today")
    pills = rec.page.locator("button.pill, .pills button, .pills a, [data-pill]")
    rec.need(pills.count() > 0, "no pile buttons")
    rec.click(pills.first, "a pile")
    rec.page.wait_for_timeout(600)


TASKS = {k[5:]: v for k, v in globals().items() if k.startswith("task_")}
COMMON = ["owed", "start", "digest_category", "category", "board", "tag_contacts", "project", "morning", "hide", "reply"]
EXTRA = {"creative": ["later", "search"], "consultant": ["later", "words"], "pr": ["words", "search"], "jobseeker": ["later"],
         "trades": ["later", "search"], "academic": ["later", "search"], "nonprofit": ["words"], "family": ["words", "later"],
         "founder": ["later", "search"], "lowvision": ["later", "search"]}


def plan(p):
    ids = list(COMMON) + EXTRA.get(p["id"], [])
    if p["id"] == "family":                      # the family persona hides Projects: do that before looking at other things
        ids = ["owed", "start", "hide", "words", "digest_category", "category", "morning", "reply", "later"]
    if p["id"] != "family":                      # hiding a tab last: the other tasks need all tabs
        ids = [i for i in ids if i != "hide"] + ["hide"]
    return ids


def signin(rec, lab):
    pg = rec.page
    pg.goto(lab.url + "/login")
    pg.get_by_label("Your email address").fill(lab.email)
    pg.get_by_role("button", name="Email me a log-in link").click()
    pg.get_by_role("heading", name="Check your email").wait_for()
    pg.goto(lab.login_link())
    pg.wait_for_url(lambda u: "/auth/verify" not in u)   # the page signs in by itself
    pg.wait_for_load_state("load")
    pg.wait_for_timeout(500)


def chromium(pw):
    for exe in (os.environ.get("MAILROOM_CHROMIUM"), "/opt/pw-browsers/chromium"):
        if exe and os.path.exists(exe):
            return pw.chromium.launch(args=["--no-sandbox"], executable_path=exe)
    return pw.chromium.launch(args=["--no-sandbox"])


def play(pw, persona, size, out):
    """One persona at one size. Returns the list of task results."""
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        lab = Lab(pathlib.Path(tmp), persona)
        try:
            lab.seed()
            browser = chromium(pw)
            opts = dict(LOWVISION if persona["a11y"] else SIZES[size])
            ctx = browser.new_context(color_scheme="dark" if persona["a11y"] else "light", **opts)
            page = ctx.new_page()
            page.set_default_timeout(6000)
            shots = out / "screens" / persona["id"] / size
            shots.mkdir(parents=True, exist_ok=True)
            rec = Rec(page, persona, size, lab, shots, keyboard=persona["a11y"])
            signin(rec, lab)
            for tid in plan(persona):
                page.goto(lab.url + "/m/today")                  # a person starts the next job from the Digest
                page.keyboard.press("Escape")
                rec.reset()
                ok, why = True, ""
                try:
                    TASKS[tid](rec, persona, lab)
                except Failed as e:
                    ok, why = False, str(e)
                except Exception as e:                      # a timeout is the same as "could not find it"
                    ok, why = False, f"{type(e).__name__}: " + str(e).splitlines()[0][:160]
                    rec.wrong += 1
                secs = round(time.time() - rec.t0, 1)
                try:
                    axe = rec.axe()
                    jargon = rec.jargon()
                    shot = shots / f"{tid}.png"
                    page.screenshot(path=str(shot))
                except Exception as e:
                    axe, jargon, shot = ["axe-failed"], [], None
                results.append(dict(persona=persona["id"], size=size, task=tid, label=TASKS[tid].__doc__.strip(), done=ok,
                                    why=why, clicks=rec.clicks, keystrokes=rec.keys, seconds=secs, wrong_turns=rec.wrong,
                                    errors=rec.errors, axe=axe, jargon=jargon,
                                    screenshot=str(shot.relative_to(out)) if shot else ""))
            browser.close()
        finally:
            lab.stop()
    return results


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--persona", default="")
    ap.add_argument("--size", default="desktop,phone")
    ap.add_argument("--out", default=str(ROOT / "out"))
    a = ap.parse_args(argv)
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    want = set(filter(None, a.persona.split(",")))
    sizes = a.size.split(",")
    import playwright.sync_api as sa
    allr = []
    with sa.sync_playwright() as pw:
        for p in PERSONAS:
            if want and p["id"] not in want:
                continue
            for size in sizes:
                if p["id"] == "lowvision" and size == "phone":
                    continue                                 # this person uses a desktop at 200 percent
                if p.get("phone_only") and size != "phone":
                    continue
                res = play(pw, p, size, out)
                allr += res
                done = sum(r["done"] for r in res)
                print(f"{p['id']:10} {size:8} {done}/{len(res)} tasks done", flush=True)
    (out / "results.json").write_text(json.dumps(allr, indent=1, ensure_ascii=False))
    return allr


if __name__ == "__main__":
    main()
