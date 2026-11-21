"""Slice 64: your own words everywhere. A user's words replace the default words in all fixed interface text
(templates, page scripts, plain error lines) and never in what the user's own data says."""
import re
from html.parser import HTMLParser

import pytest

from mailroom_web.words import Rewriter

from .helpers import make_mailbox
from .test_prefs import FORM

DEFAULT = re.compile(r"(?<![\w\-/.#@=])(contacts?|opportunit(?:y|ies)|projects?|pipeline|crm)(?![\w\-]|\.\w)", re.I)
WORDS = {"w_contacts": "People", "w_contact": "Person", "w_projects": "Gigs", "w_project": "Gig"}
PAGES = ["/settings", "/m/today", "/m/crm", "/m/pipeline", "/help", "/help/contact", "/help/export", "/data",
         "/mailboxes", "/outbox", "/feedback", "/start", "/import", "/changes", "/reminders", "/technical"]


class Seen(HTMLParser):
    def __init__(self):
        super().__init__()
        self.found, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        for k, v in attrs:
            if k in ("aria-label", "title", "placeholder", "alt") and v:
                self.found.append((k, v))

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.found.append(("text", data.strip()))


def leaks(html):
    html = re.sub(r'<form[^>]*action="/settings/prefs".*?</form>', "", html, flags=re.S)   # the words form itself
    p = Seen()
    p.feed(html)
    # "Let's stay in contact" is the name of a feature, not the word for a contact
    return [(k, t) for k, t in p.found if DEFAULT.search(t.replace("stay in contact", ""))]


def test_rewriter_cases_articles_and_code_values():
    r = Rewriter({"contact": "Person", "contacts": "People", "project": "Gig"})
    assert r.text("Open the contact card") == "Open the person card"
    assert r.text("Contacts") == "People"
    assert r.text("a contact, an opportunity") == "a person, a gig"
    assert r.text("Pipeline: 3 opportunities") == "Gigs: 3 gigs"          # plural = word + s until the user sets one
    assert r.text('<a data-contact="1" href="/m/crm" class="contact">Contact</a>') == \
        '<a data-contact="1" href="/m/crm" class="contact">Person</a>'
    assert r.text("contact_id contacts.readonly") == "contact_id contacts.readonly"
    assert Rewriter({}).text("Contacts") == "Contacts" and Rewriter(None).active is False


def test_rewriter_js_touches_only_text_literals():
    r = Rewriter({"contact": "Person", "contacts": "People"})
    src = 'var k = "contact"; var t = "Open this contact"; // a contact\nvar re = /contact/g; u = "/m/api/contacts/" + id;'
    out = r.js(src)
    assert '"contact"' in out and "Open this person" in out and "// a contact" in out
    assert "/contact/g" in out and '"/m/api/contacts/"' in out


def test_every_page_uses_the_users_words(site):
    c = site.login("owner@example.com")
    make_mailbox(site)
    site.post(c, "/settings/prefs", {**FORM, **WORDS})
    bad = {}
    for page in PAGES:
        r = c.get(page)
        if r.status_code == 200:
            found = leaks(r.text)
            if found:
                bad[page] = found[:5]
    assert not bad
    assert "Gigs" in c.get("/m/pipeline").text


def test_page_scripts_follow_the_users_words_and_default_for_everyone_else(site):
    c = site.login("owner@example.com")
    default = c.get("/static/m/pipeline.js").text
    site.post(c, "/settings/prefs", {**FORM, **WORDS})
    mine = c.get("/static/m/pipeline.js")
    assert mine.status_code == 200 and "no-store" in mine.headers["cache-control"]
    assert "New gig" in mine.text and "New opportunity" not in mine.text
    assert "/m/api/projects/" in mine.text and "data-contact" in mine.text      # code and paths stay
    anon = site.client().get("/static/m/pipeline.js") if hasattr(site, "client") else None
    if anon is not None:
        assert anon.text == default
    assert c.get("/static/m/../app.py").status_code == 404


def test_words_with_a_backslash_are_refused(site):
    c = site.login("owner@example.com")
    r = site.post(c, "/settings/prefs", {**FORM, "w_contacts": "Peo\\ple"})
    assert r.status_code == 400


def test_marked_lone_words_in_scripts_are_wording():
    r = Rewriter({"contact": "Person", "contacts": "People", "project": "Gig"})
    out = r.js('plural(n, "contact"/*w*/, "contacts"/*w*/) + (k === 1 ? "opportunity"/*w*/ : "opportunities"/*w*/); kind = "contact";')
    assert '"person"/*w*/' in out and '"people"/*w*/' in out and '"gig"/*w*/' in out and '"gigs"/*w*/' in out
    assert 'kind = "contact"' in out


def test_plain_error_lines_use_the_users_words(site):
    c = site.login("owner@example.com")
    r = c.get("/m/api/projects/99999")
    assert r.status_code == 404
    site.post(c, "/settings/prefs", {**FORM, **WORDS})
    for path in ("/m/api/projects/99999", "/m/api/contacts/99999"):
        r = c.get(path)
        assert r.status_code == 404 and not DEFAULT.search(r.text), r.text


def test_review_fixes_feature_name_class_names_and_quoted_names():
    r = Rewriter({"contact": "Person", "contacts": "People"})
    assert r.text("Let's stay in contact") == "Let's stay in contact"
    assert r.text("write to contact@example.com") == "write to contact@example.com"
    out = r.js(open("mailroom_web/static/m/digest.js").read())
    assert '"act " + "crm"' in out and "act people" not in out

