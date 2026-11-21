"""Slice 65: "How Mailroom uses AI", one text in the app's help (/help/ai) and on the website
(site/how-mailroom-uses-ai/), true to the code and linked from where AI is switched on and used."""
import html
import importlib.util
import pathlib
import re

from .conftest import Site
from .test_ai import setup

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
PAGE = SITE / "how-mailroom-uses-ai" / "index.html"
SOURCE = ROOT / "mailroom_web/templates/help/ai_text.html"


def _build():
    spec = importlib.util.spec_from_file_location("site_build_ai", ROOT / "docs/site/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    return build


def _between(page):
    part = page.split("<!-- ai:start -->", 1)[1].split("<!-- ai:end -->", 1)[0]
    part = part.replace('href="https://app.mailroom.studio/', 'href="/')
    return re.sub(r"\s+", " ", part).strip()


def _text(fragment):
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", fragment)))


def test_help_ai_renders_for_anyone_with_the_numbers_from_the_settings():
    site = Site(ai_monthly_limit=7, ai_sort_monthly_limit=9)
    for c in (site.client(), site.login("a@example.com")):
        r = c.get("/help/ai")
        assert r.status_code == 200
        t = _text(r.text)
        assert "<h1>How Mailroom uses AI</h1>" in r.text
        assert "7 drafts a month and 9 sorted messages a month" in t
        assert "at most 100 messages a day" in t and "at most 20 drafts a minute" in t
        assert "first 200 characters" in t and "at most 6000 characters" in t
        assert 'href="/subprocessors"' in r.text and 'href="/settings#ai"' in r.text


def test_the_page_says_what_the_slice_asks_for_and_no_more():
    t = _text(Site().client().get("/help/ai").text)
    for phrase in ("only when you press the button", "Nothing is sent until you press Review and then Send",
                   "nothing marks it as picked by an AI", "It never sends mail.", "It never reads your mailboxes on its own.",
                   "It never changes your mailbox", "Mailroom's AI does not learn from your mail", "For sorting, it never sees mail your rules already sorted.",
                   "the subject and the text of the one message you are answering", "card numbers",
                   "the sender's address, the subject and the first 200 characters", "the names of your categories",
                   "Anthropic (USA)", "does not use this data for training", "your own agreement with them",
                   "100 drafts a month and 200 sorted messages a month", "no monthly limit",
                   "Set AI drafts to Off", "Remove my key", "Mailroom never uses its own AI instead",
                   "Names, email addresses and the rest of the text are still sent"):
        assert phrase in t, phrase
    low = t.lower()
    for promise in ("never leaves", "anonymous", "100% private", "guarantee", "no limits", "completely safe"):
        assert promise not in low, promise


def test_numbers_quoted_on_the_website_equal_the_app_defaults_and_the_code():
    from mailroom_web import ai, aisort
    from mailroom_web.app import ai_text_limits
    from mailroom_web.config import Settings
    s = Settings(secret_key="x" * 32)
    assert _build().AI_LIMITS == ai_text_limits(s)
    assert ai_text_limits(s)["ai_sort_daily"] == aisort.DAILY_CAP and ai_text_limits(s)["preview_chars"] == aisort.PREVIEW_MAX
    assert ai_text_limits(s)["draft_chars"] == ai.MAX_CHARS
    assert "ai_mod.OWN_DRAFTS_PER_MINUTE, 60" in (ROOT / "mailroom_web/tenant.py").read_text()


def test_the_website_page_has_the_same_text_as_the_app():
    assert (ROOT / "docs/site/ai_text.html").read_text(encoding="utf-8") == SOURCE.read_text(encoding="utf-8"), \
        "run python3 docs/site/build.py to refresh docs/site/ai_text.html"
    app = _between(Site().client().get("/help/ai").text)
    web = _between(PAGE.read_text())
    assert app == web


def test_the_website_page_is_built_listed_and_linked():
    t = PAGE.read_text()
    assert "<title>How Mailroom uses AI | Mailroom</title>" in t and t.count("<h1") == 1
    assert '<link rel="canonical" href="https://mailroom.studio/how-mailroom-uses-ai/">' in t
    assert '<meta name="description" content="' in t and 'class="crumbs"' in t
    assert "<loc>https://mailroom.studio/how-mailroom-uses-ai/</loc>" in (SITE / "sitemap.xml").read_text()
    assert "how-mailroom-uses-ai/index.html" in (ROOT / "docs/site/upload-list.txt").read_text().split()
    assert 'data-e="' not in t                                           # not an editor page
    for p in SITE.rglob("*.html"):
        if "backup-coming-soon" in p.parts or "edit" in p.relative_to(SITE).parts:
            continue
        footer = p.read_text().split("<footer", 1)[1]
        assert re.search(r'<a( data-e="[^"]+")? href="/how-mailroom-uses-ai/">How Mailroom uses AI</a>', footer), p
    privacy = (SITE / "privacy/index.html").read_text().split("<main", 1)[1].split("<footer", 1)[0]
    assert 'href="https://mailroom.studio/how-mailroom-uses-ai/"' in privacy
    assert 'href="https://mailroom.studio/how-mailroom-uses-ai/"' in Site().client().get("/privacy").text


def test_copy_rules_and_no_phone_number_on_either_page():
    for page in (PAGE.read_text().split("<main", 1)[1].split("</main>")[0], Site().client().get("/help/ai").text):
        t = _text(page)
        assert "—" not in t and "!" not in t
        assert not re.search(r"\+\d[\d ()-]{6,}|\b\d{3}[ -]?\d{3}[ -]?\d{3}\b", t), "no phone number"
        assert "tel:" not in page


def test_linked_from_the_help_index_settings_and_the_draft_button():
    site = Site()
    c = site.login("a@example.com")
    idx = c.get("/help").text
    assert "<h2>AI</h2>" in idx and 'href="/help/ai"' in idx
    assert 'href="/help/ai"' in c.get("/settings").text.split('id="scb-ai"', 1)[1].split('id="sc-apps"', 1)[0]
    site, c, mid, _ai = setup()
    reply = c.get(f"/messages/{mid}/reply").text
    hint = reply.split("Write a first draft with AI", 1)[1]
    assert 'href="/help/ai"' in hint.split("</form>", 1)[0]
    js = (ROOT / "mailroom_web/static/m/digest.js").read_text()
    assert 'aihelp.href = "/help/ai"' in js and "Anthropic API" not in js
