import pathlib
import re
from datetime import datetime, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATES = ROOT / "mailroom_web/templates"
PAGES = {"/privacy": "Privacy", "/terms": "Terms", "/subprocessors": "Sub-processors",
         "/dpa": "Data processing agreement", "/security": "Security"}
SELLER = ("Guy Quirinus Martinus van Koolwijk", "Mailroom by GvK", "NIF 304692778", "PT304692778",
          "Estrada do Penedo, Casa Shanti, Penedo do Lexim, 2640-362 Igreja Nova (Mafra), Portugal")
LIVRO = "https://www.livroreclamacoes.pt/Inicio/"


@pytest.mark.parametrize("path,title", PAGES.items())
def test_each_legal_page_is_public_final_and_has_no_owner_notes(site, path, title):
    r = site.client().get(path)                       # no sign-in needed
    assert r.status_code == 200 and title in r.text
    assert "Draft" not in r.text and "[Owner" not in r.text and "not yet reviewed" not in r.text
    assert "<script" not in r.text.replace('<script src="/static/', "")      # no inline scripts
    assert re.search(r"Last changed \d{1,2} (November|December) 2026", r.text)   # privacy: 13 Dec (site analytics)


def test_no_owner_notes_or_draft_banner_left_in_any_legal_template():
    for f in (TEMPLATES / "legal").glob("*.html"):
        t = f.read_text()
        assert "[Owner" not in t and "Draft" not in t, f.name


def test_seller_block_is_in_the_terms_privacy_and_dpa_and_the_full_name_nowhere_else(site):
    c = site.client()
    for path in ("/terms", "/privacy", "/dpa"):
        t = c.get(path).text
        for part in SELLER:
            assert part in t, (path, part)
    # the full legal name appears only in those three places
    for f in TEMPLATES.rglob("*.html"):
        if f.name in ("terms.html", "privacy_text.html", "dpa.html"):
            continue
        assert "Quirinus" not in f.read_text(), f
    for f in (ROOT / "site").rglob("*.html"):
        if f.relative_to(ROOT / "site").as_posix() != "privacy/index.html":
            assert "Quirinus" not in f.read_text(), f


def test_terms_hold_the_promised_points(site):
    t = site.client().get("/terms").text
    for phrase in ("EUR 50 plus VAT, once", "including your country's VAT", "merchant of record", "Stripe Managed Payments",
                   "14 days", "no questions asked", "for as long as Mailroom runs", "press Send",
                   "6 mailboxes", "12 months", "100 AI drafts",
                   "at least 90 days", "full, final export", "less than 12 months before that notice gets a full refund",
                   "limited to the price you paid", "If you are a consumer, you keep all the rights",
                   "Portuguese law", "courts of Lisbon", "courts where you live",
                   "Livro de Reclamações", LIVRO, "CNIACC", "https://www.cniacc.pt", "support@mailroom.studio"):
        assert phrase in t, phrase
    low = t.lower()
    assert "ec.europa.eu/consumers/odr" not in low and "odr platform" not in low       # closed July 2025
    assert "by buying you agree" not in low


def test_privacy_follows_the_german_structure_and_the_whole_app(site):
    t = site.client().get("/privacy").text
    heads = re.findall(r"<h2[^>]*>(.*?)</h2>", t)
    assert heads == ["At a glance", "How Mailroom works for you", "What we keep, why, on what legal basis and for how long",
                     "Who is responsible", "Your rights", "Data outside Switzerland and the EU", "Cookies", "Security", "Changes"]
    for phrase in (
            # at a glance: what, where, who, how long, rights, how we comply
            "What we keep:", "Where it is stored:", "Switzerland (Infomaniak)", "EU adequacy decision", "Who can see it:",
            "could technically read your data by changing the software", "How long:", "Your rights:", "How we comply:",
            # the whole app
            "200 characters", "never the full text", "changes nothing in it", "own categories", "simple CRM",
            "CSV or Excel", "vCard", "CardDAV", "app password is kept encrypted and used only to read", "New people",
            "boards", "Let's stay in contact", "you are the controller", "welcome mail", "AI is off until you switch it on",
            "AI sorting", "your own account at Anthropic or OpenAI", "your processor under your own contract",
            "download everything", "delete your account",
            # legal bases and retention
            "(b) contract", "(c) legal duty", "(f) legitimate interest", "(a) consent",
            "12 months", "30 days", "10th year", "At most one month",
            # rights, authority, transfers, cookies
            "Article 15", "Article 16", "Article 17", "Article 18", "Article 20", "Article 21", "Article 22",
            "https://www.cnpd.pt", "Standard Contractual Clauses (Modules 2 and 3)",
            "https://www.anthropic.com/legal/data-processing-addendum", "does not use API data for training",
            "mr_session", "mr_csrf", "mr_tz", "no trackers", 'href="/security"', "privacy@mailroom.studio"):
        assert phrase in t, phrase
    # slice 67: content is encrypted, but staff access is not claimed to be impossible (the honest limit)
    assert "encrypted in the database with a key of your own" in t and "backups from before it are deleted after 30 days" in t
    low = t.lower()
    assert "staff cannot" not in low and "cannot read your" not in low


def test_privacy_quotes_the_real_retention_and_log_settings():
    """Every period on the privacy page comes from code or the server setup, not from hope."""
    from mailroom_web import importscope, importer, intake, payments
    assert intake.KEEP_DAYS == 90 and intake.DISMISSED_KEEP_DAYS == 30
    assert importer.UNDO_DAYS == 30 and importscope.DRAFT_HOURS == 1
    assert payments.KEEP_YEARS == 10
    setup = (ROOT / "deploy/setup.sh").read_text()
    assert "MaxRetentionSec=1month" in setup                    # "at most one month" for logs
    text = (TEMPLATES / "legal/privacy_text.html").read_text()
    assert "Entries nobody took care of are deleted after 90 days; dismissed ones 30 days after" in text
    assert "undone for 30 days; its preview waits at most 1 hour" in text


def test_dpa_is_a_complete_article_28_agreement(site):
    t = site.client().get("/dpa").text
    for phrase in ("Article 28", "Controller:", "Processor:", "Subject matter and duration", "Nature and purpose",
                   "Types of data and people concerned", "people in your CRM", "fill in your form",
                   "documented instructions", "Confidentiality", "Article 32", "at least 30 days before we add or replace",
                   "you can object", "data protection impact assessments", "within 48 hours", "End of the processing",
                   "Audits are done with documents first", "on site after at least 30 days' notice",
                   "when you accept the terms", "Portuguese law", "Annex: technical and organisational measures"):
        assert phrase in t, phrase


def test_subprocessors_lists_the_four_and_anthropic_terms(site):
    t = site.client().get("/subprocessors").text
    for phrase in ("Infomaniak", "Server host in Switzerland (Infomaniak)", "encrypted backups", "Nederland Live",
                   "sign-in links, the morning mail and the export link", "Stripe", "merchant of record", "own controller",
                   "Anthropic", "Standard Contractual Clauses", "does not train", "30 days", "not limited to the EU",
                   "only when AI runs on Mailroom's AI"):
        assert phrase in t, phrase


def test_security_page_is_the_toms_in_the_german_order_with_the_honest_limit(site):
    t = site.client().get("/security").text
    heads = re.findall(r"<h2[^>]*>(.*?)</h2>", t)
    order = ["Zutrittskontrolle", "Zugangskontrolle", "Zugriffskontrolle", "Weitergabekontrolle", "Eingabekontrolle",
             "Auftragskontrolle", "Verfügbarkeitskontrolle", "Trennungskontrolle", "Verschlüsselung", "Überprüfung"]
    found = [next(i for i, h in enumerate(heads) if word in h) for word in order]
    assert found == sorted(found)
    assert "The honest limit" in heads[-1]
    assert "whoever runs the server could in theory change the software" in t
    assert "Mailroom staff access: none" in t and "counts, plan status and health only" in t
    low = t.lower()
    assert "staff cannot" not in low and "cannot read your" not in low
    for page in ("/privacy", "/dpa", "/help"):         # linked from privacy, the DPA (as its annex) and help
        c = site.login("h@example.com") if page == "/help" else site.client()
        assert 'href="/security"' in c.get(page).text or "/security" in c.get(page).text, page


def test_legal_line_with_livro_link_is_in_both_app_footers(site):
    c = site.login("a@example.com")
    for page in (site.client().get("/login").text, c.get("/terms").text, c.get("/").text, c.get("/settings").text):
        foot = page.split("<footer", 1)[1]
        assert "Mailroom by GvK &middot; NIF/VAT PT304692778" in foot
        assert f'href="{LIVRO}"' in foot and 'href="/terms"' in foot and 'href="/privacy"' in foot


def test_footer_links_are_on_every_page_and_signed_in_users_see_the_pages(site):
    c = site.login("a@example.com")
    assert "/privacy" in c.get("/").text and c.get("/terms").status_code == 200
    assert "/dpa" in site.client().get("/login").text


def test_legal_pages_are_get_only(site):
    assert site.client().post("/privacy", data={}).status_code in (403, 405)


def test_numbers_in_the_legal_text_follow_the_settings():
    from .conftest import Site
    site = Site(ai_monthly_limit=7, mailbox_limit=3, backup_days=45, retention_days=730, session_days=9)
    c = site.client()
    assert "3 mailboxes" in c.get("/terms").text and "7 AI drafts" in c.get("/terms").text
    assert "24 months" in c.get("/terms").text and "45 days" in c.get("/privacy").text
    assert "45 days" in c.get("/dpa").text and "9 days" in c.get("/privacy").text


# --- /unlock: the refund line and the admin preview ------------------------------------------------
def _paywalled():
    from .conftest import SECRET, Site
    return Site(payment_required=True, stripe_webhook_secret=SECRET, checkout_url="https://pay.example.test/buy",
                admin_emails=("boss@example.com",))


def test_refund_line_sits_next_to_the_buy_button_with_a_plain_checkout_statement():
    site = _paywalled()
    page = site.login("a@example.com").get("/unlock").text
    row = page.split('class="buyrow"', 1)[1].split("</p>", 1)[0]
    assert "Buy Mailroom" in row and "14 days to change your mind: full refund, no questions asked." in row
    assert "including your country's VAT before you pay" in page and "EUR 50 plus VAT, once" in page
    assert "by buying you agree" not in page.lower() and "Preview" not in page


def test_admin_can_preview_the_buy_page_with_the_button_switched_off():
    site = _paywalled()
    boss = site.login("boss@example.com")                 # admins are never locked
    assert boss.get("/unlock").status_code == 303
    r = boss.get("/unlock?preview=1")
    assert r.status_code == 200 and "Preview." in r.text
    assert re.search(r"<button[^>]*disabled[^>]*>Buy Mailroom</button>", r.text)
    assert "pay.example.test" not in r.text                # no live checkout link in a preview
    assert "14 days to change your mind" in r.text
    # anyone else: preview means nothing
    other = site.login("a@example.com")
    site.post(other, "/unlock", {"code": "nope"})
    assert "Preview." not in other.get("/unlock?preview=1").text


# --- no phone number anywhere --------------------------------------------------------------------
PHONE = re.compile(r"(?:\+|\b00)(351|31)[\s\-().]*\d")
MAIL_MODULES = ("mailer.py", "morning.py", "auth.py", "alerts.py", "beta.py", "exports_mail.py", "notify.py",
                "welcome.py", "ending.py", "app.py", "config.py")


def test_no_portuguese_or_dutch_phone_number_in_templates_site_or_mails():
    files = list(TEMPLATES.rglob("*.html")) + [p for p in (ROOT / "site").rglob("*") if p.is_file()
                                               and p.suffix in (".html", ".php", ".js", ".json", ".txt", ".xml", ".svg", ".css")]
    files += [ROOT / "mailroom_web" / m for m in MAIL_MODULES] + [ROOT / "docs/site/build.py", ROOT / "deploy/env.example"]
    for f in files:
        assert not PHONE.search(f.read_text(errors="ignore")), f
    assert PHONE.search("call +351 912") and PHONE.search("+31612345678") and not PHONE.search("+3")


# --- payment records: 10 years after the year of the sale, for deleted accounts ---------------------
def test_orders_of_deleted_accounts_go_after_ten_years_and_live_accounts_keep_theirs():
    from mailroom_web import payments
    from mailroom_web.models import Payment, User
    from .conftest import Site
    site = Site()
    t = lambda y: datetime(y, 6, 1, tzinfo=timezone.utc)
    with site.factory() as db:
        db.add_all([Payment(order_id="old-gone", email="", status="paid", created_at=t(2015)),
                    Payment(order_id="recent-gone", email="", status="paid", created_at=t(2016)),
                    Payment(order_id="old-live", email="x@example.com", status="paid", created_at=t(2010)),
                    Payment(order_id="old-ref-live", email="", user_ref=1, status="paid", created_at=t(2010))])
        db.add(User(id=1, email="live@example.com"))
        db.commit()
        assert payments.purge_old(db, datetime(2026, 11, 20, tzinfo=timezone.utc)) == 1
        db.commit()
        left = {p.order_id for p in db.query(Payment)}
    assert left == {"recent-gone", "old-live", "old-ref-live"}


def test_a_card_number_in_the_subject_stops_the_ai_too():
    import pytest as _p
    from mailroom_web.ai import AiError, build_request
    with _p.raises(AiError):
        build_request("Re: card 4111 1111 1111 1111", "hello there")


# --- the website's privacy page is the app's privacy page (one source) ------------------------------
def _between(html):
    part = html.split("<!-- privacy:start -->", 1)[1].split("<!-- privacy:end -->", 1)[0]
    part = re.sub(r' data-e="[^"]+"', "", part).replace('href="https://app.mailroom.studio/', 'href="/')
    return re.sub(r"\s+", " ", part).strip()


def test_the_website_privacy_page_has_the_same_text_as_the_app_and_the_same_numbers():
    import importlib.util
    from mailroom_web.app import legal_limits
    from mailroom_web.config import Settings
    spec = importlib.util.spec_from_file_location("site_build", ROOT / "docs/site/build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build.SITE_LIMITS == legal_limits(Settings(secret_key="x" * 32))
    from .conftest import Site
    app_text = _between(Site().client().get("/privacy").text)
    site_text = _between((ROOT / "site/privacy/index.html").read_text())
    assert app_text == site_text
    heads = lambda t: re.findall(r"<h[12][^>]*>(.*?)</h[12]>", t)
    assert heads(app_text) == heads(site_text) and len(heads(site_text)) == 10


# --- simple start b9: a visitor who cannot sign in finds the support address on Help ----------------------
def test_help_shows_the_support_address_to_visitors_only_and_nothing_when_unset():
    from .conftest import Site
    s = Site(support_email="help@example.org")
    page = s.client().get("/help").text
    assert 'mailto:help@example.org' in page and "Cannot log in?" in page
    assert "Cannot log in?" not in s.login("someone@example.com").get("/help").text    # signed in: the form is there
    none = Site(support_email="")                    # config falls back to its default only through the env; blank means none
    assert "Cannot log in?" not in none.client().get("/help").text
