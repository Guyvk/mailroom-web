"""Slice 29: the generated sales site says what is true now and never uploads the holding page."""
import json
import pathlib
import re
import subprocess
import sys
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


PILLARS = ["multiple-inboxes-one-view/index.html", "simple-crm-for-freelancers/index.html", "project-pipeline-for-freelancers/index.html",
           "lets-stay-in-contact/index.html", "security/index.html"]
GUIDES = ["who-have-i-not-replied-to/index.html", "email-follow-up-reminders/index.html", "email-for-freelancers/index.html"]


def pages():
    return [p for p in SITE.rglob("*.html") if "backup-coming-soon" not in p.parts]


def test_the_site_is_built_from_build_py_and_is_up_to_date(tmp_path):
    before = {p: p.read_bytes() for p in SITE.rglob("*") if p.is_file()}
    subprocess.run([sys.executable, str(ROOT / "docs/site/build.py")], check=True, capture_output=True)
    after = {p: p.read_bytes() for p in SITE.rglob("*") if p.is_file()}
    assert before == after, "run python3 docs/site/build.py and commit the result"


def test_demo_links_go_to_the_live_demo_and_the_opens_at_launch_note_is_gone():
    home = (SITE / "index.html").read_text()
    assert "https://app.mailroom.studio/demo" in home
    for p in pages():
        text = p.read_text()
        assert "Demo opens at launch" not in text, p
        assert "demo opens at launch" not in text.lower(), p


def test_payment_and_hosting_wording():
    text = "\n".join(p.read_text() for p in pages())
    assert "Stripe" in text and "merchant of record" in text
    assert "lemon" not in text.lower() and "paddle" not in text.lower()
    assert "hosted in switzerland (infomaniak), a country with an eu adequacy decision" in text.lower()
    assert "servers in the EU" not in text and "EU hosting" not in text
    assert "Microsoft sign-in" in text and "being set up" not in text  # Microsoft sign-in is live


def test_app_legal_pages_use_the_same_hosting_wording(site=None):
    for name in ("privacy_text", "subprocessors"):       # privacy_text.html: the one source of both privacy pages
        t = (ROOT / "mailroom_web/templates/legal" / f"{name}.html").read_text()
        assert "Switzerland (Infomaniak)" in t and "EU adequacy decision" in t
        assert "servers in the EU" not in t and "(EU)" not in t


def test_the_upload_list_leaves_out_the_holding_page():
    listed = (ROOT / "docs/site/upload-list.txt").read_text().split()
    assert "index.html" in listed and "join.php" in listed
    assert not any(f.startswith("backup-coming-soon") for f in listed)


def test_home_has_the_new_headline_sections_and_claims_only_what_is_built():
    home = (SITE / "index.html").read_text()
    assert "<h1" in home and "Open one page each morning. Know who needs you." in home
    for section in ('id="mail"', 'id="contacts"', 'id="projects"', 'id="form"', 'id="ai"', 'id="privacy"', 'id="price"', 'id="join"', 'id="faq"'):
        assert section in home
    assert "Log in" in home and "/login" in home                        # the Log in link stays
    assert "https://app.mailroom.studio/demo" in home
    low = home.lower()
    assert "your own AI" in home and "Anthropic or OpenAI" in home and "no monthly limit" in home   # slice 61 is built
    for not_built in ("staff cannot", "testimonial", "trusted by",
                      "team sharing is", "invoicing is included", "sync with google", "who you are waiting on"):
        assert not_built not in low
    assert "microsoft sign-in" in low and "being set up" not in low   # Microsoft sign-in is live
    assert "Mailroom is hosted in Switzerland (Infomaniak), a country with an EU adequacy decision." in home
    assert "merchant of record" in home and "Stripe" in home
    assert 'id="joinForm"' not in home and 'action="/join.php"' not in home      # sales are open: no free form


def test_the_simple_crm_guide_exists_is_in_nav_sitemap_upload_list_and_editor():
    page = SITE / "simple-crm-for-freelancers" / "index.html"
    assert page.exists() and "A simple CRM for freelancers" in page.read_text()
    assert "/simple-crm-for-freelancers/" in (SITE / "sitemap.xml").read_text()
    assert "simple-crm-for-freelancers/index.html" in (ROOT / "docs/site/upload-list.txt").read_text().split()
    assert "simple-crm-for-freelancers" in (SITE / "edit/lib.php").read_text()
    home = (SITE / "index.html").read_text()
    assert "/simple-crm-for-freelancers/" in home and "Log in" in page.read_text()


def test_pages_no_longer_say_it_is_not_a_crm_or_tracks_no_contacts():
    text = "\n".join(p.read_text() for p in pages()).lower()
    assert "does not track deals or contacts" not in text
    assert "or manage contacts" not in text


# ---------- the whole site ----------

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.h1 = 0
        self.title = ""
        self.in_title = False
        self.meta = {}
        self.canonical = None
        self.hrefs, self.srcs, self.imgs, self.scripts, self.ids = [], [], [], [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "h1":
            self.h1 += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "meta" and a.get("name"):
            self.meta[a["name"]] = a.get("content", "")
        elif tag == "link" and a.get("rel") == "canonical":
            self.canonical = a.get("href")
        if tag in ("a", "link") and a.get("href"):
            self.hrefs.append(a["href"])
        if tag in ("img", "script", "source", "link") and (a.get("src") or a.get("srcset") or (tag == "link" and a.get("rel") == "stylesheet")):
            self.srcs.append(a.get("src") or a.get("srcset") or a.get("href"))
        if tag == "img":
            self.imgs.append(a)
        if tag == "script":
            self.scripts.append(a)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def parsed():
    out = {}
    for p in pages():
        pg = Page()
        pg.feed(p.read_text())
        out[p.relative_to(SITE).as_posix()] = pg
    return out


def target_exists(path):
    path = path.split("#")[0].split("?")[0]
    if not path.startswith("/"):
        return True
    f = SITE / path.lstrip("/")
    return f.is_file() or (f.is_dir() and (f / "index.html").is_file())


def test_every_internal_link_and_file_points_at_something_that_exists():
    for rel, pg in parsed().items():
        for h in pg.hrefs + pg.srcs:
            for part in h.split(","):
                part = part.strip().split(" ")[0]
                if part.startswith("/") and not part.startswith("//"):
                    assert target_exists(part), (rel, part)


def test_every_page_has_one_h1_a_unique_title_and_description_and_a_canonical():
    titles, descs = {}, {}
    for rel, pg in parsed().items():
        assert pg.h1 == 1, rel
        assert pg.title.strip() and pg.meta.get("description"), rel
        titles.setdefault(pg.title, []).append(rel)
        descs.setdefault(pg.meta["description"], []).append(rel)
        if rel != "404.html":
            assert pg.canonical and pg.canonical.startswith("https://mailroom.studio/"), rel
        if rel not in ("404.html", "privacy/index.html"):     # the privacy page belongs to another team
            assert len(pg.title) <= 60, (rel, len(pg.title))
            assert 140 <= len(pg.meta["description"]) <= 160, (rel, len(pg.meta["description"]))
    assert all(len(v) == 1 for v in titles.values()), titles
    assert all(len(v) == 1 for v in descs.values()), descs


def test_ids_are_unique_on_every_page_and_there_is_one_waitlist_form_at_most():
    for rel, pg in parsed().items():
        assert len(pg.ids) == len(set(pg.ids)), rel
        assert (SITE / rel).read_text().count('id="joinForm"') <= 1, rel


def test_sitemap_lists_every_indexable_page():
    sm = (SITE / "sitemap.xml").read_text()
    listed = set(re.findall(r"<loc>https://mailroom.studio(/[^<]*)</loc>", sm))
    for rel, pg in parsed().items():
        if rel == "404.html" or "noindex" in pg.meta.get("robots", ""):
            continue
        path = "/" + rel.removesuffix("index.html")
        assert path in listed, path
    assert all(target_exists(u) for u in listed)
    assert "<lastmod>2026-11-20</lastmod>" in sm


CF_BEACON = "https://static.cloudflareinsights.com/beacon.min.js"     # Cloudflare Web Analytics, cookieless (13 Dec 2026)


def is_beacon(sc):
    return sc.get("src") == CF_BEACON and sc.get("type") == "module" and '"token"' in (sc.get("data-cf-beacon") or "")


def test_nothing_is_loaded_from_another_domain_but_the_cloudflare_beacon_and_only_join_js_runs():
    for rel, pg in parsed().items():
        for s in pg.srcs:
            assert s == CF_BEACON or not re.match(r"(https?:)?//", s), (rel, s)
        assert sum(1 for sc in pg.scripts if is_beacon(sc)) == 1, rel         # every page counts visits, once
        for sc in pg.scripts:
            assert sc.get("type") == "application/ld+json" or sc.get("src", "").startswith("/assets/join.js") or is_beacon(sc), (rel, sc)
        for h in pg.hrefs:
            if re.match(r"https?://", h):
                # the one outside link: Portugal's official complaints book (legal duty, a link only, nothing loaded);
                # the privacy page also names the data protection authority and Anthropic's processing terms
                extra = ("https://www.cnpd.pt", "https://www.anthropic.com/legal/", "https://www.cloudflare.com/privacypolicy/") if rel == "privacy/index.html" else ()
                assert h.startswith(("https://app.mailroom.studio", "https://mailroom.studio", "https://www.livroreclamacoes.pt/Inicio/") + extra), (rel, h)
        if 'id="joinForm"' not in (SITE / rel).read_text():
            assert not any(sc.get("src") for sc in pg.scripts if not is_beacon(sc)), rel
    text = "\n".join(p.read_text() for p in pages())
    assert "<style" not in text and "onclick=" not in text


def test_every_image_has_alt_width_height_and_a_made_up_data_caption():
    n = 0
    for rel, pg in parsed().items():
        for a in pg.imgs:
            n += 1
            assert a.get("alt") and a.get("width") and a.get("height"), (rel, a)
            assert (SITE / a["src"].lstrip("/")).is_file(), (rel, a["src"])
        text = (SITE / rel).read_text()
        assert text.count("<img") <= text.count("Screenshot of Mailroom with made-up data."), rel
    assert n >= 4


def test_the_hero_picture_is_not_lazy_and_the_others_are():
    home = (SITE / "index.html").read_text()
    imgs = re.findall(r"<img [^>]*>", home)
    assert 'loading="lazy"' not in imgs[0] and "<picture>" in home
    assert all('loading="lazy"' in i for i in imgs[1:])


def test_json_ld_is_present_where_the_plan_wants_it():
    def blocks(rel):
        t = (SITE / rel).read_text()
        return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t)]
    for rel in ("index.html", "pricing/index.html", "faq/index.html", "simple-crm-for-freelancers/index.html"):
        types = {b["@type"] for b in blocks(rel)}
        assert "Organization" in types, rel
    org = [b for b in blocks("index.html") if b["@type"] == "Organization"][0]
    assert org["name"] == "Mailroom by GvK" and org["address"]["addressCountry"] == "PT"
    for rel in ("index.html", "pricing/index.html"):
        app = [b for b in blocks(rel) if b["@type"] == "SoftwareApplication"][0]
        assert app["offers"]["price"] == "50" and app["offers"]["priceSpecification"]["valueAddedTaxIncluded"] is False
    assert "BreadcrumbList" not in {b["@type"] for b in blocks("index.html")}
    assert "BreadcrumbList" in {b["@type"] for b in blocks("faq/index.html")}
    # FAQPage text is exactly the visible text
    for rel in ("index.html", "pricing/index.html", "faq/index.html"):
        text = (SITE / rel).read_text()
        import html as h
        visible = [h.unescape(m) for m in re.findall(r"<summary[^>]*>(.*?)</summary><p[^>]*>(.*?)</p>", text) for m in m]
        faq = [b for b in blocks(rel) if b["@type"] == "FAQPage"][0]
        for q in faq["mainEntity"]:
            assert q["name"] in visible and q["acceptedAnswer"]["text"] in visible, (rel, q["name"])
        assert len(faq["mainEntity"]) * 2 == len(visible), rel
    assert len(blocks("faq/index.html")[1]["mainEntity"]) in range(25, 31)


def test_copy_rules_no_hype_no_em_dash_no_exclamation_no_invented_proof():
    for rel in ("index.html", "pricing/index.html", "faq/index.html", *PILLARS, *GUIDES):
        body = (SITE / rel).read_text().split("<main", 1)[1].split("</main>")[0]
        text = re.sub(r"<[^>]+>", " ", body).lower()
        assert "\u2014" not in text and "!" not in text, rel
        for bad in ("revolutionary", "seamless", "supercharge", "effortless", "game-changing", "unlock", "cutting-edge",
                    "trusted by", "testimonial", "staff cannot", "limited time", "seats left",
                    "who you are waiting on", "digital business card is"):
            assert bad not in text, (rel, bad)


def test_the_legal_footer_line_is_on_every_page():
    """Slice 66: "Mailroom by GvK · NIF/VAT PT304692778 · Terms · Privacy · Livro de Reclamações" on every page."""
    for p in pages():
        t = re.sub(r' data-e="[^"]+"', "", p.read_text()).split("<footer", 1)[1]
        assert '<div><b>Mailroom by GvK</b> · NIF/VAT PT304692778<br>\n<a href="mailto:support@mailroom.studio">support@mailroom.studio</a></div>' in t, p
        assert ('<li><a href="https://app.mailroom.studio/terms">Terms</a></li><li><a href="/privacy/">Privacy</a></li>'
                '<li><a href="https://www.livroreclamacoes.pt/Inicio/" target="_blank" rel="noopener">Livro de Reclamações</a></li>') in t, p
        assert "Guy van Koolwijk" not in t, p
    assert "Buy Mailroom" in (SITE / "pricing/index.html").read_text()
    # links to pages that later chunks build are not drawn yet
    home = (SITE / "index.html").read_text()
    if not (SITE / "security/index.html").exists():
        assert 'href="/security/"' not in home
    if not (SITE / "compare/index.html").exists():
        assert 'href="/compare/' not in home


def test_pricing_page_states_the_numbers_and_the_promises():
    t = (SITE / "pricing/index.html").read_text()
    for must in ("EUR 50 once. No subscription.", "6 mailboxes", "12 months", "100 AI drafts", "14 days", "90 days", "merchant of record",
                 "Mailroom by GvK", "Portugal", "Most tools in this space charge every month, per person"):
        assert must in t, must
    assert not re.search(r"(\$|€|EUR )\s?\d+\s*(/|a|per) ?(month|mo|user|seat)", t)


# ---------- chunk 2: the pillars, /security/ and the guides ----------

def _blocks(rel):
    t = (SITE / rel).read_text()
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', t)]


def _body_words(rel):
    """Words of the main text, without the questions, the call to action and the links line at the end."""
    import html as h
    main = (SITE / rel).read_text().split("<main", 1)[1].split("</main>")[0]
    main = re.sub(r'<div class="faq">.*?</div>', " ", main, flags=re.S)
    main = re.sub(r'<div class="cta-box">.*?</div>', " ", main, flags=re.S)
    main = re.sub(r'<p class="related">.*?</p>', " ", main, flags=re.S)
    main = re.sub(r"<figure.*?</figure>", " ", main, flags=re.S)
    return len(h.unescape(re.sub(r"<[^>]+>", " ", main)).split())


def test_the_pillar_pages_and_security_exist_and_are_listed():
    sm = (SITE / "sitemap.xml").read_text()
    listed = (ROOT / "docs/site/upload-list.txt").read_text().split()
    for rel in PILLARS:
        assert (SITE / rel).is_file(), rel
        assert "/" + rel.removesuffix("index.html") in sm, rel
        assert rel in listed, rel
    home = (SITE / "index.html").read_text()
    for path in ("/project-pipeline-for-freelancers/", "/lets-stay-in-contact/", "/security/"):
        assert f'href="{path}"' in home, path           # the "read more" links appear through LIVE
    assert 'href="/#pipeline"' not in home and 'href="/#form"' not in home


def test_each_pillar_has_breadcrumb_figure_caption_faq_data_and_enough_words():
    import html as h
    for rel in PILLARS:
        t = (SITE / rel).read_text()
        assert 'class="crumbs"' in t and "BreadcrumbList" in t, rel
        assert re.search(r"<figure[^>]*>.*?<figcaption[^>]*>[^<]+</figcaption></figure>", t, re.S), rel
        visible = [h.unescape(x) for m in re.findall(r"<summary[^>]*>(.*?)</summary><p[^>]*>(.*?)</p>", t) for x in m]
        faq = [b for b in _blocks(rel) if b["@type"] == "FAQPage"][0]["mainEntity"]
        assert 4 <= len(faq) <= 6, rel
        for q in faq:
            assert q["name"] in visible and q["acceptedAnswer"]["text"] in visible, (rel, q["name"])
        assert len(faq) * 2 == len(visible), rel
        words = _body_words(rel)
        assert 500 <= words <= (1400 if rel == "security/index.html" else 1000), (rel, words)
        for must in ("/pricing/", "/security/") if rel != "security/index.html" else ("/pricing/", "/privacy/"):
            assert f'href="{must}"' in t, (rel, must)


def test_guides_link_up_to_their_pillar_and_stay_short():
    up = {"who-have-i-not-replied-to/index.html": ["/multiple-inboxes-one-view/"],
          "email-follow-up-reminders/index.html": ["/multiple-inboxes-one-view/"],
          "email-for-freelancers/index.html": ["/multiple-inboxes-one-view/", "/simple-crm-for-freelancers/",
                                               "/project-pipeline-for-freelancers/", "/lets-stay-in-contact/"]}
    for rel in GUIDES:
        t = (SITE / rel).read_text()
        for path in up[rel]:
            assert f'href="{path}"' in t, (rel, path)
        assert 250 <= _body_words(rel) <= 600, (rel, _body_words(rel))


def test_security_page_is_honest_about_what_is_not_finished_and_makes_no_big_claims():
    t = (SITE / "security/index.html").read_text()
    low = re.sub(r"<[^>]+>", " ", t).lower()
    assert "The honest limit" in t and 'id="honest-limit"' in t and "What is not finished" not in t
    assert "technically see" not in t and "is being built" not in t and "There is no date yet" not in t
    for bad in ("bank-grade", "military", "100% secure", "cannot read your", "certified", "iso 27001", "soc 2"):
        assert bad not in low, bad
    assert "Mailroom is hosted in Switzerland (Infomaniak), a country with an EU adequacy decision." in t
    assert "support@mailroom.studio" in t and "20 November 2026" in t
    assert 'href="/privacy/"' in t and 'href="https://app.mailroom.studio/privacy"' in t
    assert "Anthropic or OpenAI" in t and "no monthly limit" in t


def test_every_page_links_to_pricing():
    for rel, pg in parsed().items():
        if rel in ("404.html", "privacy/index.html", "pricing/index.html"):
            continue
        assert "/pricing/" in pg.hrefs, rel


def test_the_editable_page_ids_are_kept_and_new_pages_are_not_editable():
    for rel in ("multiple-inboxes-one-view/index.html", "simple-crm-for-freelancers/index.html", *GUIDES):
        assert 'data-e="' in (SITE / rel).read_text(), rel          # still editable in the browser editor
    for rel in PILLARS[2:]:
        assert 'data-e="' not in (SITE / rel).read_text(), rel      # new pages are not editable


# ---------- chunk 3: use-case pages and the compare pages ----------

USECASES = ["for/creatives/index.html", "for/consultants/index.html", "for/pr/index.html", "for/founders/index.html"]
COMPARE_HUB = "compare/index.html"
COMPARES = ["compare/streak/index.html", "compare/folk/index.html", "compare/honeybook-dubsado/index.html",
            "compare/superhuman-fyxer/index.html", "compare/spreadsheet-notion/index.html"]
NEW_PAGES = USECASES + [COMPARE_HUB] + COMPARES

CHECKED_LINE = "As of 20 November 2026, from what the makers say about their own tools in public. Tools change: look at their site for today's features and prices."
WRONG_LINE = "Something here wrong or out of date? Write to support@mailroom.studio and it gets fixed."


def _main_text(rel):
    import html as h
    main = (SITE / rel).read_text().split("<main", 1)[1].split("</main>")[0]
    return h.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", main)))


def _words_without_boilerplate(rel):
    import html as h
    main = (SITE / rel).read_text().split("<main", 1)[1].split("</main>")[0]
    for pat in (r'<div class="faq">.*?</div>', r'<div class="cta-box">.*?</div>', r'<p class="related">.*?</p>', r"<figure.*?</figure>",
                r'<div class="datebox">.*?</div>', r'<p class="wrong">.*?</p>', r'<p class="small">.*?</p>'):
        main = re.sub(pat, " ", main, flags=re.S)
    return len(h.unescape(re.sub(r"<[^>]+>", " ", main)).split())


def test_the_new_pages_exist_are_listed_and_have_breadcrumbs_and_faq_data():
    import html as h
    sm = (SITE / "sitemap.xml").read_text()
    listed = (ROOT / "docs/site/upload-list.txt").read_text().split()
    P = parsed()
    for rel in NEW_PAGES:
        assert (SITE / rel).is_file(), rel
        assert "/" + rel.removesuffix("index.html") in sm and rel in listed, rel
        assert P[rel].h1 == 1, rel
        t = (SITE / rel).read_text()
        assert 'class="crumbs"' in t, rel
        types = {b["@type"] for b in _blocks(rel)}
        assert {"BreadcrumbList", "Organization"} <= types, rel
        crumb = [b for b in _blocks(rel) if b["@type"] == "BreadcrumbList"][0]["itemListElement"]
        assert crumb[0]["name"] == "Mailroom" and crumb[-1]["item"] == "https://mailroom.studio/" + rel.removesuffix("index.html"), rel
        assert 'data-e="' not in t, rel                                   # new pages are not editable
        if rel == COMPARE_HUB:
            continue
        visible = [h.unescape(x) for m in re.findall(r"<summary[^>]*>(.*?)</summary><p[^>]*>(.*?)</p>", t) for x in m]
        faq = [b for b in _blocks(rel) if b["@type"] == "FAQPage"][0]["mainEntity"]
        assert (3 <= len(faq) <= 4), rel
        for q in faq:
            assert q["name"] in visible and q["acceptedAnswer"]["text"] in visible, (rel, q["name"])
        assert len(faq) * 2 == len(visible), rel
    for rel in USECASES:
        assert "Mailroom / <a" not in (SITE / rel).read_text()
        assert "For you" in (SITE / rel).read_text()


def test_use_case_pages_have_their_sections_a_picture_and_a_sensible_length():
    for rel in USECASES:
        t = (SITE / rel).read_text()
        for h2 in ("Your week, without Mailroom", "What changes", "The starter pack for your trade", "What it does not do for you"):
            assert f"<h2>{h2}</h2>" in t, (rel, h2)
        assert len(re.findall(r"<figure", t)) == 1 and "Screenshot of Mailroom with made-up data." in t, rel
        assert 'href="/pricing/"' in t and 'href="/security/"' in t, rel
        assert "you can undo a pack" in t, rel
        words = _words_without_boilerplate(rel)
        assert 400 <= words <= 650, (rel, words)
        low = _main_text(rel).lower()
        for bad in ("customers say", "users love", "our customers", "testimonial", "five stars", "rated", "“"):
            assert bad not in low, (rel, bad)
        for no in ("ai sorting", "staff cannot", "invoices are included", "team sharing is"):
            assert no not in low, (rel, no)
        pillars = [p for p in ("/multiple-inboxes-one-view/", "/simple-crm-for-freelancers/", "/project-pipeline-for-freelancers/", "/lets-stay-in-contact/") if f'href="{p}"' in t]
        assert len(pillars) >= 3, (rel, pillars)
    # each page has its own opening, not a template with words swapped
    sections = {rel: re.search(r"<h2>Your week, without Mailroom</h2>(.*?)<h2>", (SITE / rel).read_text(), re.S).group(1) for rel in USECASES}
    assert len(set(sections.values())) == 4


def test_compare_pages_carry_the_date_the_correction_line_and_the_trademark_line():
    for rel in [COMPARE_HUB] + COMPARES:
        text = _main_text(rel)
        assert CHECKED_LINE in text, rel
        assert WRONG_LINE in text, rel
        assert text.index(CHECKED_LINE) < text.index("Side by side" if rel != COMPARE_HUB else "What Mailroom has"), rel
        assert text.rindex(WRONG_LINE) > text.index("Questions"), rel
        assert re.search(r"\w[\w ]* is a trademark of its owner\. Mailroom is not affiliated with it\.", text), rel
        words = _words_without_boilerplate(rel)
        assert 350 <= words <= 600, (rel, words)
    for rel, names in (("compare/streak/index.html", ["Streak"]), ("compare/folk/index.html", ["folk"]),
                       ("compare/honeybook-dubsado/index.html", ["HoneyBook", "Dubsado"]),
                       ("compare/superhuman-fyxer/index.html", ["Superhuman Mail", "Fyxer"]), ("compare/spreadsheet-notion/index.html", ["Notion"])):
        text = _main_text(rel)
        for n in names:
            assert f"{n} is a trademark of its owner. Mailroom is not affiliated with it." in text, (rel, n)


def test_no_competitor_price_and_no_loaded_words_on_the_compare_pages():
    for rel in [COMPARE_HUB] + COMPARES:
        text = (SITE / rel).read_text()
        body = _main_text(rel)
        money = re.findall(r"[$€£]\s?\d[\d.,]*|\b(?:USD|EUR|GBP)\s?\d[\d.,]*", text)
        assert all(re.sub(r"\s", "", m) in ("EUR50", "€50") for m in money), (rel, money)
        assert not re.search(r"\d\s*(/|a |per )\s?(month|mo|year|user|seat)\b", body.lower()), rel
        low = body.lower()
        for bad in ("best", "better than", "unlike", "worse", "expensive", "cheap", "overpriced", "bloated", "clunky", "inferior", "rip-off"):
            assert bad not in low, (rel, bad)
    # no competitor price or comparison with a number anywhere else either
    for rel, pg in parsed().items():
        if rel.startswith("compare/") or rel == "privacy/index.html":
            continue
        low = _main_text(rel).lower() if "<main" in (SITE / rel).read_text() else ""
        for name in ("streak", "folk", "honeybook", "dubsado", "superhuman", "fyxer"):
            for m in re.finditer(name, low):
                assert not re.search(r"[$€£]\s?\d|\b(usd|eur|gbp)\s?\d", low[m.start() - 80:m.end() + 80]), (rel, name)


def test_compare_pages_say_plainly_where_the_other_tool_wins():
    outlook = "Outlook or Microsoft 365"
    for rel in ("compare/streak/index.html", "compare/superhuman-fyxer/index.html"):
        t = _main_text(rel)
        assert outlook in t and "Microsoft sign-in" in t, rel
        assert "Microsoft 365 yet" not in t and "not ready yet" not in t, rel
    t = _main_text("compare/honeybook-dubsado/index.html")
    assert "check that it is offered in your country" in t
    for rel in COMPARES:
        t = (SITE / rel).read_text()
        assert "<h2>Pick Mailroom if</h2>" in t and "<h2>Can you use both?</h2>" in t and "<h2>Side by side</h2>" in t, rel
        assert "free beta" not in t and "invite-only" not in t, rel
        assert 'href="/compare/"' in t and 'href="/pricing/"' in t, rel
        assert 5 <= len(re.findall(r"<tr><th scope=\"row\">", t)) <= 7, rel
        assert "EUR 50 plus VAT, once" in t, rel
    hub = (SITE / COMPARE_HUB).read_text()
    for rel in COMPARES:
        assert 'href="/' + rel.removesuffix("index.html") + '"' in hub, rel
    assert "Spark is an email app with a combined inbox for several accounts" in hub and "HEY is an email service" in hub
    assert "What Mailroom has and does not have" in hub


def test_the_side_by_side_tables_turn_into_stacked_cards_on_a_phone():
    css = (SITE / "assets/style.css").read_text()
    phone = css.split("@media (max-width:640px){\n  .sbs,", 1)[1]
    assert ".sbs tr{" in phone and "display:block" in phone and "attr(data-label)" in phone
    for rel in COMPARES:
        t = (SITE / rel).read_text()
        assert t.count("<td data-label=") >= 10, rel


def test_copy_rules_cover_the_new_pages_and_the_new_pages_are_wired_in():
    for rel in NEW_PAGES:
        low = _main_text(rel).lower()
        assert "—" not in low and "!" not in low, rel
        for bad in ("revolutionary", "seamless", "supercharge", "effortless", "game-changing", "unlock", "cutting-edge", "trusted by",
                    "staff cannot", "limited time", "seats left", "who you are waiting on"):
            assert bad not in low, (rel, bad)
        assert "list of people who owe" not in low, rel
    home = (SITE / "index.html").read_text()
    footer = lambda rel: (SITE / rel).read_text().split("<footer", 1)[1]
    for path in ("/for/creatives/", "/for/consultants/", "/for/pr/", "/for/founders/", "/compare/", "/compare/streak/", "/compare/folk/",
                 "/compare/honeybook-dubsado/", "/compare/superhuman-fyxer/", "/compare/spreadsheet-notion/"):
        assert f'href="{path}"' in footer("index.html"), path
    for path in ("/for/creatives/", "/for/consultants/", "/for/pr/", "/for/founders/"):
        assert f'href="{path}"' in home.split('id="packs"', 1)[1].split("</section>")[0], path
        assert f'href="{path}"' in (SITE / "email-for-freelancers/index.html").read_text().split("<footer")[0], path
    assert 'href="/compare/"' in (SITE / "email-for-freelancers/index.html").read_text().split("<footer")[0]
    hook = {"multiple-inboxes-one-view/index.html": ["/for/creatives/", "/for/consultants/"],
            "simple-crm-for-freelancers/index.html": ["/for/pr/"],
            "project-pipeline-for-freelancers/index.html": ["/for/founders/", "/for/consultants/"],
            "lets-stay-in-contact/index.html": ["/for/creatives/"]}
    for rel, paths in hook.items():
        for path in paths:
            assert f'href="{path}"' in (SITE / rel).read_text().split("<footer")[0], (rel, path)
    nf = (SITE / "404.html").read_text()
    assert 'href="/compare/"' in nf
    # no new header items: the header links are the same six as before
    header = home.split("</header>")[0]
    assert header.count('<nav class="links"') == 1 and "/compare/" not in header and "/for/" not in header
    sm = (SITE / "sitemap.xml").read_text()
    assert sm.count("<loc>") == len(set(re.findall(r"<loc>[^<]+</loc>", sm)))


def test_privacy_copy_in_docs_site_equals_the_app_source():
    """The autopilot builds from docs/site only; its copy of the privacy text must match the app's (run build.py)."""
    app = (ROOT / "mailroom_web/templates/legal/privacy_text.html").read_text(encoding="utf-8")
    copy = (ROOT / "docs/site/privacy_text.html").read_text(encoding="utf-8")
    assert copy == app, "run python3 docs/site/build.py to refresh docs/site/privacy_text.html"


def test_site_builds_from_site_and_docs_site_only(tmp_path):
    """Same as the server autopilot: `git archive HEAD site docs/site`, then docs/site/build.py (20 Nov failure)."""
    archive = subprocess.run(["git", "-C", str(ROOT), "ls-files", "site", "docs/site"], capture_output=True, text=True, check=True)
    import shutil
    for rel in archive.stdout.split():
        src = ROOT / rel
        if src.is_file():
            dst = tmp_path / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(src, dst)
    run = subprocess.run([sys.executable, "-I", str(tmp_path / "docs/site/build.py")], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-2000:]
    assert (tmp_path / "site/privacy/index.html").read_text(encoding="utf-8") == (SITE / "privacy/index.html").read_text(encoding="utf-8")


# ---- simple start, site part (c1, c2, c3, a13, c5): every sentence true of the app on main -------------------
def _text(rel):
    return re.sub(r"<[^>]+>", " ", (SITE / rel).read_text())


def test_encryption_is_described_as_live_with_the_honest_limit_everywhere():
    for rel in ("index.html", "security/index.html", "faq/index.html"):
        t = _text(rel)
        assert "is being built" not in t and "technically see" not in t and "technically the operator" not in t, rel
        assert "encrypted in the database" in t or "encrypted with a key of your own" in t, rel
        assert "keys live on the server" in t, rel
        assert "only if you switch that on" in t, rel
    assert "Mailroom staff have no screen that shows them" in _text("security/index.html")
    # the FAQ data that search engines read says the same
    faq = (SITE / "faq/index.html").read_text()
    assert "is being built" not in faq and "keys live on the server" in faq


def test_the_site_says_30_seconds_to_undo_and_the_real_send_steps():
    from mailroom_web.config import Settings
    assert Settings(secret_key="x"*32).undo_seconds == 30
    for p in SITE.rglob("*.html"):
        t = p.read_text()
        assert "10 seconds" not in t and "10-second" not in t, p
        assert "tick the box and press Send" not in t and "You tick a box and press Send" not in t, p
    home = _text("index.html")
    assert "press Send, check the whole message and every recipient in the box that opens, and press Send it" in home
    assert "30 seconds to undo" in home


def test_the_security_page_no_longer_says_there_is_no_mailroom_password():
    t = _text("security/index.html")
    assert "no Mailroom password" not in t
    assert "you can also set a password in Settings; the email link always keeps working" in t


def test_phone_form_is_described_with_the_buttons_the_app_has():
    tpl = (ROOT / "mailroom_web/templates/phoneform.html").read_text()
    for label in ("Add another person", "Your form for guests"):
        assert label in tpl
    form = _text("lets-stay-in-contact/index.html")
    for gone in ("Hand my phone over", "Next person", "I'll type it", "No rush"):
        assert gone not in form and gone not in _text("index.html")
    assert "Add another person" in form and "Your form for guests" in form


def test_the_morning_mail_follows_the_days_the_user_picks():
    for rel in ("index.html", "multiple-inboxes-one-view/index.html", "email-follow-up-reminders/index.html"):
        t = _text(rel)
        assert "On weekdays" not in t, rel
    assert "the days you pick (weekdays to start with)" in _text("multiple-inboxes-one-view/index.html")
    assert "the days you pick (weekdays to start with)" in _text("email-follow-up-reminders/index.html")


def test_the_beta_is_open_and_nobody_is_sent_away():
    for p in SITE.rglob("*.html"):
        if p.parent.name == "privacy":     # the legal text is the app's own and still names invite codes (check-in mails)
            continue
        t = _text(str(p.relative_to(SITE)))
        assert "not open yet" not in t and "Join the waitlist" not in t and "invite code" not in t.lower(), p
    home = (SITE / "index.html").read_text()
    assert "Start the free beta" not in home and 'action="/join.php"' not in home
    comp = _text("compare/index.html")
    assert "use an Outlook or Microsoft 365 mailbox, one of the other kinds" not in comp
    # form behaviour unchanged: same field names, same limit message; only words changed in join.php
    php = (SITE / "join.php").read_text()      # still uploaded, but no page links to it any more
    assert "so we may email you" in php and "so I may" not in php
    assert "so I may" not in (SITE / "assets/join.js").read_text()


def test_plain_words_replace_jargon_in_the_site_text():
    for p in SITE.rglob("*.html"):
        if p.parent.name == "privacy":     # the legal text keeps its exact terms
            continue
        t = re.sub(r"<script.*?</script>", "", _text(str(p.relative_to(SITE))), flags=re.S)
        assert "AES-GCM" not in t and "CardDAV" not in t and "regular expressions" not in t, p
        assert "Stripe sells Mailroom to you as merchant of record" not in t, p
    assert "Imported from Google Contacts, 3 December" in _text("simple-crm-for-freelancers/index.html")


def test_ai_is_described_as_two_optional_things():
    assert "reply drafts, and sorting the mail your own rules do not catch" in _text("faq/index.html")
    assert "200 messages a month" in _text("pricing/index.html")
    from mailroom_web.config import Settings
    assert Settings(secret_key="x"*32).ai_sort_monthly_limit == 200


BANNED_PUBLIC = ("free beta", "free for beta", "beta is open", "beta tester", "waitlist", "join the list", "start the free",
                 "free version", "invite link from your email", "early access")


def test_public_pages_sell_and_offer_no_free_version():
    """Sales are open: every main button goes to the app's /buy, and no public page offers a free beta or a join form."""
    for p in pages():
        if p.parent.name == "privacy":       # the legal text is the app's own (it names the controller for the waitlist and check-ins)
            continue
        t = p.read_text()
        low = re.sub(r"<[^>]+>", " ", t).lower()
        for phrase in BANNED_PUBLIC:
            assert phrase not in low, (p, phrase)
        assert 'id="joinForm"' not in t and 'action="/join.php"' not in t and "/assets/join.js" not in t, p
    home = (SITE / "index.html").read_text()
    assert 'href="https://app.mailroom.studio/buy"' in home and "Buy Mailroom · EUR 50 once" in home
    assert "Try the demo" in home
    pricing = (SITE / "pricing/index.html").read_text()
    assert 'href="https://app.mailroom.studio/buy"' in pricing and "sign-in link" in pricing
    for p in pages():
        for m in re.finditer(r'<a class="btn[^"]*" href="([^"]+)">Buy Mailroom', p.read_text()):
            assert m.group(1) == "https://app.mailroom.studio/buy", p
