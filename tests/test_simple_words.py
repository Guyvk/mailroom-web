"""Simple start c4/c5: one word for each thing. Renders the main pages, the help pages and the mails and fails when an
old word comes back in fixed text. Also: the own-words setting (invariant 31) still rewrites the new default texts,
and a user's own content (a mailbox called "Today contacts") is never rewritten (invariant 32)."""
import re
from html.parser import HTMLParser
from pathlib import Path

from mailroom_web import beta, morning
from mailroom_web.words import Rewriter

from .helpers import make_mailbox
from .test_prefs import FORM

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "mailroom_web" / "static"

# (pattern, what it was). Each one is a word the owner replaced (c4) or a technical word replaced (c5).
OLD = [
    (r"\bBack to Today\b|\bToday screen\b|\bon Today\b|\bfrom Today\b|\bfirst Today\b", "Today for the screen"),
    (r"\bSign in\b(?! with (?:Microsoft|Google))|\bsign-in\b|\bsigned in as\b|\bSigning you in\b", "Sign in for Mailroom"),
    (r"\bcategor(?:y|ies)\b", "category"),
    (r"\bpiles?\b", "pile"),
    (r"\bContacts >|\bBack to Contacts\b|\bColumn in Contacts\b|\bMore in Contacts\b|\bin Contacts\b", "Contacts for the place"),
    (r"\bTrack as project\b|\bAdd a project\b|\bArchived projects? \(|\bDelete this project\b", "project for an opportunity"),
    (r"\bDownload everything\b(?! Mailroom holds)", "old button name"),
    (r"\bWrong pile\b|\bteach the classifier\b|\.ics\b|\bfollow-up desk\b|\bmerchant of record\b", "technical word"),
    (r"\bthe Mac calls\b|\bthe Mac.s five\b|\bMailroom on your Mac\b|\bwrong bucket\b.*classifier", "the Mac in text for customers"),
    (r"Press Reply, Later or Done|\bNo more of these\b|\bEverything the page knows\b", "old sentence"),
]
# /help/ai is one source with the public site's AI page (docs/site/ai_text.html must stay identical, and the site is
# not part of this change), so its three "category" words wait for the site's next build. Only that word, only there.
SHARED_WITH_SITE = {"/help/ai": "category"}
PAGES = ["/m/today", "/m/crm", "/m/pipeline", "/m/add", "/settings", "/help", "/help/why-waiting", "/help/export",
         "/help/limits", "/help/contact", "/help/delete", "/help/connect-errors", "/help/connect/gmail", "/help/ai", "/data", "/data/changes",
         "/settings/technical", "/start", "/getting-started", "/mailboxes", "/mailboxes/new", "/feedback", "/contacts/import",
         "/settings?open=sent"]
SIGNED_OUT = ["/login", "/demo", "/join", "/help", "/help/why-waiting"]


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        for k, v in attrs:
            if k in ("aria-label", "title", "placeholder", "alt") and v:
                self.out.append(v)

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.out.append(data.strip())


def visible(html: str) -> list:
    p = Visible()
    p.feed(html)
    return p.out


def old_words(texts) -> list:
    hits = []
    for t in texts:
        for rx, what in OLD:
            if re.search(rx, t):
                hits.append((what, t[:90]))
    return hits


def test_pages_and_help_use_the_chosen_words(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    bad = {}
    for path in PAGES:
        r = c.get(path, follow_redirects=True)
        if r.status_code == 200:
            found = [h for h in old_words(visible(r.text)) if h[0] != SHARED_WITH_SITE.get(path)]
            if found:
                bad[path] = found[:4]
    for path in SIGNED_OUT:
        r = site.client().get(path)
        if r.status_code == 200:
            found = old_words(visible(r.text))
            if found:
                bad["(signed out) " + path] = found[:4]
    assert not bad
    # the names themselves are there
    tabs = [t.strip() for t in visible(c.get("/m/today").text)]
    assert "Digest" in tabs and "CRM" in tabs and "Pipeline" in tabs and "Today" not in tabs and "Contacts" not in tabs
    ok = [r.status_code for r in (c.get(p, follow_redirects=True) for p in PAGES)]
    assert ok.count(200) >= len(PAGES) - 1, ok          # the list really renders pages, it is not a list of 404s
    why = " ".join(visible(c.get("/help/why-waiting").text))
    for name in ("Handled", "Remind me", "Wrong bucket?", "Needs you"):
        assert name in why
    assert "Download my data" in " ".join(visible(c.get("/help/export").text))
    demo = " ".join(visible(site.client().get("/demo").text))
    assert "Handled, Remind me or Wrong bucket?" in demo and "Digest" in demo and "opportunities" in demo


def test_mails_use_the_chosen_words(site):
    site.login("owner@example.com")
    sent = list(site.mailer.outbox)
    _, invite = beta.invite_mail(site.settings, "KEY123", "https://example.test/auth/welcome?t=x")
    _, wait = beta.waitlist_mail(site.settings, "KEY123", "https://example.test/auth/welcome?t=x", "a spreadsheet")
    _, wait2 = beta.waitlist_mail(site.settings, "KEY123", "https://example.test/auth/welcome?t=x", "nothing")
    bodies = [m["subject"] + "\n" + m["body"] for m in sent] + [invite, wait, wait2]
    bad = old_words(line for b in bodies for line in b.splitlines())
    assert not bad
    assert "log-in link" in sent[-1]["subject"] and "Log in" in sent[-1]["body"] or "log in" in sent[-1]["body"]
    assert "In the CRM, + New contact > Import" in wait
    assert "Welcome aboard" in invite
    assert "Stop these check-in mails" in Path(beta.__file__).read_text(encoding="utf-8")
    assert "You get this mail on the days you picked" in Path(morning.__file__).read_text(encoding="utf-8")


def test_page_scripts_hold_no_old_words():
    bad = []
    for js in sorted((STATIC / "m").glob("*.js")) + [STATIC / "verify.js"]:
        text = js.read_text(encoding="utf-8")
        lits = [x for x in re.findall(r'"((?:[^"\\\n]|\\.)*)"', text) if " " in x or x[:1].isupper()]   # wording, not paths or keys
        for what in old_words(lits):
            bad.append((js.name,) + what)
    assert not bad


def test_own_words_still_rewrite_the_new_default_texts(site):
    c = site.login("owner@example.com")
    make_mailbox(site, label="Today contacts")
    plain = c.get("/static/m/pipeline.js").text
    assert ">More in the CRM<" in plain
    site.post(c, "/settings/prefs", {**FORM, "w_contacts": "People", "w_contact": "Person", "w_projects": "Gigs", "w_project": "Gig"})
    mine = c.get("/static/m/pipeline.js").text
    assert ">More in People<" in mine and ">More in the CRM<" not in mine
    assert "Column in People" in c.get("/static/m/tags.js").text
    page = c.get("/settings").text
    assert "Import contacts or opportunities" not in page and "Import people or gigs" in page
    assert "Gigs" in c.get("/m/pipeline").text
    # the fixed names the owner chose are not user words: they stay, and a user's own label is never rewritten
    assert "Digest" in c.get("/m/today").text
    assert "Today contacts" in c.get("/mailboxes", follow_redirects=True).text


def test_rewriter_handles_the_new_texts_with_and_without_own_words():
    for text, mine in (("Column in the CRM", "Column in People"), ("They filter the CRM and the Pipeline.", "They filter People and the Gigs."), ("Import contacts or opportunities", "Import people or gigs"),
                       ("An opportunity needs a title.", "A gig needs a title."), ("Needs you", "Needs you"),
                       ("Wrong bucket?", "Wrong bucket?"), ("Back to the Digest", "Back to the Digest")):
        assert Rewriter({}).text(text) == text
        words = {"contact": "Person", "contacts": "People", "project": "Gig", "projects": "Gigs"}
        assert Rewriter(words).text(text) == mine, text
    # only the user's own contact word takes the article away
    assert Rewriter({"project": "Gig", "projects": "Gigs"}).text("Back to the CRM") == "Back to the CRM"
