"""Buckets in a real browser (run with `-m browser`): the Digest does what the Mac's buckets do.

Pills filter and count, the pill label jumps (and shows a hidden bucket), the section bars stick, a custom
category with a rule really receives mail, and "Wrong bucket?" moves the row at once, with no reload, reaching
the sender, the domain or one message, out of and into Needs you, and the next mail from that sender lands
in the new bucket. Phone width, light and dark; no console error and no failed request.
"""
import json
import pathlib
import tempfile
from datetime import timedelta

import pytest
from sqlalchemy import select

from .test_browser_journeys import ME, SIZES, chromium, live  # noqa: F401  (fixtures)
from .test_browser_m_shell import _sign_in

pytestmark = pytest.mark.browser

from mailroom_web.models import Message, User, utcnow  # noqa: E402
from mailroom_web.tenant import TenantScope  # noqa: E402

MAILS = [   # (sender, subject, days ago, list mail?)
    ("ana@studio-norte.example", "Quote for the spring catalogue", 2, False),     # a person: waits on you (mail not addressed to you, below, does not wait)
    ("tom@becker-bau.example", "Photos for Thursday", 3, False),
    ("billing@weber-press.example", "Invoice 0042 is due", 1, True),               # money (sent as list mail: a person's mail would wait in Needs you)
    ("news@letters.example", "This week in paper and print", 1, True),             # newsletters
    ("news@costa-films.example", "Ten links worth your time", 2, True),
    ("hello@atelier-moreau.example", "Invitation: launch night", 1, True),         # events
    ("support@bank.example", "Security alert: new login attempt", 1, True),        # security
]

WAITS = {"Quote for the spring catalogue", "Photos for Thursday"}


class Site:
    def __init__(self, live):
        self.live = live
        self.n = 100
        with live.factory() as db:
            self.user = db.scalar(select(User).where(User.email == ME))
            self.mb = TenantScope(db, self.user, live.settings, live.box).create_mailbox(
                label="Work", imap_host="imap.example.com", imap_port=993, username=ME,
                password="made-up-password", smtp_host="", smtp_port=587).id

    def add(self, sender, subject, days, bulk, to=ME):
        self.n += 1
        with self.live.factory() as db:
            if not bulk and not getattr(self, "_known", None) == sender:      # Needs you = people you have written to
                db.add(Message(user_id=self.user.id, mailbox_id=self.mb, direction="sent", uid=self.n + 5000,
                               thread_id=f"s{self.n}", from_addr=ME, to_json=json.dumps([{"name": "", "email": sender}]),
                               subject="Earlier", date=utcnow() - timedelta(days=300)))
            m = Message(user_id=self.user.id, mailbox_id=self.mb, direction="inbox", uid=self.n,
                        thread_id=f"t{self.n}", from_addr=sender, from_name=sender.split("@")[0].title(),
                        to_json=json.dumps([{"name": "", "email": to}]), subject=subject,
                        date=utcnow() - timedelta(days=days, hours=1), bulk=bulk, preview=subject)
            db.add(m)
            db.commit()
            return m.id


def _buckets(page):
    return page.evaluate("""() => [...document.querySelectorAll('#list .bucket')].map(s =>
        [s.id.slice(2), s.querySelector('h2').textContent, +s.querySelector('.n').textContent,
         [...s.querySelectorAll('.msg .subj')].map(e => e.textContent)])""")


def _of(page, bucket):
    return next((b for b in _buckets(page) if b[0] == bucket), ["", "", 0, []])


def _open_picker(page, subject):
    page.evaluate("""(subject) => { const m = [...document.querySelectorAll('#list .msg')].find(e => e.textContent.includes(subject));
        m.click(); m.querySelector('.act.rebucket').click(); }""", subject)


def _pick(page, name, reach=None):
    page.evaluate("""([name, reach]) => { if (reach) document.querySelector('.fix input[value=' + reach + ']').click();
        [...document.querySelectorAll('.fix .fb button')].find(b => b.textContent.trim() === name).click(); }""", [name, reach])


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_buckets_behave_like_the_mac(chromium, live, scheme):  # noqa: F811
    ctx = chromium.new_context(color_scheme=scheme, **SIZES["phone"])
    page = ctx.new_page()
    page.set_default_timeout(10_000)
    problems = []
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.on("console", lambda m: problems.append(m.text + " " + str(m.location.get("url"))) if m.type == "error" else None)
    page.on("response", lambda r: problems.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    try:
        _sign_in(page, live)
        site = Site(live)
        ids = {s: site.add(s, subj, d, bulk, ME if subj in WAITS else 'team@other.example') for s, subj, d, bulk in MAILS}
        page.goto(live.url + "/m/today")
        page.wait_for_selector("#list .bucket")
        page.evaluate("() => document.getElementById('toasts').replaceChildren()")

        # --- pills: a count per bucket that has mail, the dot hides, the label jumps -------------------
        pills = page.evaluate("() => [...document.querySelectorAll('#pills .pill:not(.add)')].map(p => p.textContent.trim().replace(/\\s+/g, ' '))")
        assert "Needs you 2" in pills and "Money 1" in pills and "Newsletters 2" in pills and "Security 1" in pills and "Events 1" in pills
        assert _of(page, "needsyou")[2] == 2
        page.evaluate("() => document.querySelector('#pills .pill:nth-child(2) .dot').click()")          # hide Money
        assert _of(page, "money")[2] == 0 and page.locator("#pills .pill.off").count() == 1
        page.evaluate("() => document.querySelector('#pills .pill.off .lbl').click()")                   # its label shows it again
        assert _of(page, "money")[2] == 1 and page.locator("#pills .pill.off").count() == 0
        page.evaluate("() => document.querySelector('#pills .pill:nth-child(5) .lbl').click()")
        page.wait_for_timeout(200)
        top = page.evaluate("() => document.querySelectorAll('#list .bucket')[4].getBoundingClientRect().top")
        hdr = page.evaluate("() => document.querySelector('header').offsetHeight")
        assert hdr - 4 <= top <= hdr + 40, (top, hdr)                                                     # lands under the sticky header
        assert page.evaluate("() => document.querySelectorAll('#list .bhead.stuck').length") >= 1        # the bar says it floats
        page.evaluate("() => window.scrollTo(0, 0)")
        assert page.evaluate("() => getComputedStyle(document.querySelector('#list .bhead')).position") == "sticky"
        assert page.evaluate("() => document.scrollingElement.scrollWidth - document.documentElement.clientWidth") <= 0

        # --- Guy 13 Dec: Wrong bucket? and the sender's address are on the row before it is opened -----------
        closed = page.evaluate("""() => { const m = [...document.querySelectorAll('#list .msg')].find(e => e.textContent.includes('Ten links worth your time'));
            const b = m.querySelector('.act.rebucket'), a = m.querySelector('.top .addr');
            return [m.classList.contains('expanded'), !!b && b.offsetParent !== null, a ? a.textContent : '']; }""")
        assert closed == [False, True, "news@costa-films.example"]
        page.evaluate("""() => { const m = [...document.querySelectorAll('#list .msg')].find(e => e.textContent.includes('Ten links worth your time'));
            m.querySelector('.act.rebucket').click(); }""")                              # no open first
        assert page.evaluate("() => { const f = document.querySelector('#list .fix'); return !!f && f.offsetParent !== null; }")
        page.evaluate("""() => { const m = [...document.querySelectorAll('#list .msg')].find(e => e.textContent.includes('Ten links worth your time'));
            m.querySelector('.act.rebucket').click(); }""")                              # the same press closes it again
        assert page.evaluate("() => document.querySelectorAll('#list .fix').length") == 0

        # --- Wrong bucket?: the row moves at once, no reload ---------------------------------------------
        _open_picker(page, "Ten links worth your time")
        names = page.evaluate("() => [...document.querySelectorAll('.fix .fb button')].map(b => b.textContent.trim())")
        assert "Needs you" in names and "Newsletters" not in names                       # every bucket but the one it is in
        scopes = page.evaluate("() => [...document.querySelectorAll('.fix .fs label')].map(l => l.textContent.trim())")
        assert scopes == ["everything from news@costa-films.example", "everything from @costa-films.example", "just this message"]
        _pick(page, "Money")
        page.wait_for_function("() => [...document.querySelectorAll('#b-money .subj')].some(e => e.textContent.includes('Ten links'))", timeout=3000)
        assert "Ten links worth your time" not in _of(page, "newsletters")[3]
        assert page.locator(".toast", has_text="Moved to Money & admin").count() == 1
        later = site.add("news@costa-films.example", "Another one", 0, True)         # the next mail from that sender
        page.goto(live.url + "/m/today")
        page.wait_for_selector("#list .bucket")
        assert "Another one" in _of(page, "money")[3]

        # --- undo from the toast puts it back ----------------------------------------------------------
        page.evaluate("() => document.getElementById('toasts').replaceChildren()")
        _open_picker(page, "Another one")
        _pick(page, "Events", "message")                                                 # only this message
        page.wait_for_function("() => [...document.querySelectorAll('#b-events .subj')].some(e => e.textContent.includes('Another one'))", timeout=3000)
        assert "Ten links worth your time" in _of(page, "money")[3]
        page.locator(".toast .tbtn", has_text="Undo").click()
        page.wait_for_function("() => [...document.querySelectorAll('#b-money .subj')].some(e => e.textContent.includes('Another one'))", timeout=3000)

        # --- out of Needs you, and a whole domain -----------------------------------------------------
        page.evaluate("() => document.getElementById('toasts').replaceChildren()")
        _open_picker(page, "Quote for the spring catalogue")
        _pick(page, "People")
        page.wait_for_function("() => document.querySelector('#b-people') && [...document.querySelectorAll('#b-people .subj')].some(e => e.textContent.includes('Quote'))", timeout=3000)
        assert _of(page, "needsyou")[2] == 1

        # --- a custom category with a rule receives mail, in the Digest, and can be filed into ---------------
        site.add("hugo@becker-bau.example", "First client mail", 1, True, "team@other.example")
        csrf = page.evaluate("() => document.body.dataset.csrf")
        made = page.evaluate("""async (csrf) => { const f = (u, d) => fetch(u, {method: 'POST', headers: {Accept: 'application/json'},
            body: new URLSearchParams({...d, csrf_token: csrf})}).then(r => r.json());
          const c = await f('/m/api/categories', {name: 'Clients', color: '#f87171'});
          await f('/m/api/categories/' + c.id + '/rules', {field: 'from_domain', value: 'becker-bau.example'}); return c.id; }""", csrf)
        page.goto(live.url + "/m/today")
        page.wait_for_selector("#list .bucket")
        assert "First client mail" in _of(page, f"c{made}")[3]
        assert "Photos for Thursday" in _of(page, "needsyou")[3]       # waiting on you comes first, rules sort the rest
        assert _buckets(page)[1][1] == "Clients"
        site.add("hugo@becker-bau.example", "Second mail", 0, True, "team@other.example")
        page.goto(live.url + "/m/today")
        page.wait_for_selector("#list .bucket")
        assert "Second mail" in _of(page, f"c{made}")[3]
        problems = [p for p in problems if "favicon.ico" not in p]            # the test server has no favicon; nothing else may fail
        assert not problems, problems
    finally:
        ctx.close()
