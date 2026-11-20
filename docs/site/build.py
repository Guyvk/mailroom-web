#!/usr/bin/env python3
"""Generates the static pages in ../../site from the content below.
Run: python3 docs/site/build.py   (no dependencies)

Every product claim here must be allowed by the truth table in GROWTH-PLAN.md section 2.
Pictures in site/img/ are made by shots.py (by hand, never from here)."""
import json, os, html, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import siteedit
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "site")
BASE = "https://mailroom.studio"
APP = "https://app.mailroom.studio"
DATE = "2026-11-20"
E = html.escape

# OWNER SWITCH. False: every main button says "Join the waitlist" and goes to the form on the home page.
# True: sales are open. Every main button says "Buy Mailroom · EUR 50 once" and goes to the app's log-in page
# (log in, then pay), the waitlist section becomes "Get started" and the "not open yet" wording drops.
# Change it, run `python3 docs/site/build.py`, upload the files in docs/site/upload-list.txt.
SALES_OPEN = False

# Pages that later chunks of the sweep build. A link to a page that is False here is not drawn at all (or falls
# back to an anchor on the home page). Chunk 2 and 3 switch their pages on by setting them to True.
LIVE = {
    "/project-pipeline-for-freelancers/": False,
    "/lets-stay-in-contact/": False,
    "/security/": False,
    "/for/creatives/": False,
    "/for/consultants/": False,
    "/for/pr/": False,
    "/for/founders/": False,
    "/compare/": False,
    "/compare/streak/": False,
    "/compare/folk/": False,
    "/compare/honeybook-dubsado/": False,
    "/compare/superhuman-fyxer/": False,
    "/compare/spreadsheet-notion/": False,
}


def live(path):
    return LIVE.get(path, True)


def href(path, fallback=None):
    """The path when that page exists, else the fallback (an anchor on the home page), else None."""
    return path if live(path) else fallback


LOGO = ('<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="1" y="1" width="24" height="24" rx="4" fill="none" stroke="currentColor" stroke-width="1.5"/>'
        '<path d="M5 9l8 5.5L21 9" fill="none" stroke="#2563eb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 17h6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>')

NAV = [("/who-have-i-not-replied-to/", "Who haven't I replied to?"),
       ("/email-follow-up-reminders/", "Follow-up reminders"),
       ("/multiple-inboxes-one-view/", "Several inboxes, one view"),
       ("/email-for-freelancers/", "For freelancers"),
       ("/simple-crm-for-freelancers/", "A simple CRM for freelancers")]

OG_ALT = "Mailroom: open one page each morning and know who needs you"


# ---------------- the one button ----------------
def cta_label():
    return "Buy Mailroom · EUR 50 once" if SALES_OPEN else "Join the waitlist"


def cta_href():
    return f"{APP}/login" if SALES_OPEN else "/#join"


def cta_primary(extra=""):
    return f'<a class="btn{extra}" href="{cta_href()}">{cta_label()}</a>'


def cta_row(note=True):
    row = f'<div class="cta-row">{cta_primary()}\n<a class="btn ghost" href="{APP}/demo">Try the demo</a></div>'
    if note:
        row += '\n<p class="note">Demo with made-up mail, nothing to sign up for. EUR 50 plus VAT, once. 14-day refund.</p>'
    return row


def cta_box():
    lead = ("<b>Mailroom is open.</b> EUR 50 plus VAT, once, with a 14-day refund." if SALES_OPEN
            else "<b>Mailroom is not open yet.</b> Join the waitlist and I will write once, when your place is ready.")
    return f'<div class="cta-box"><p>{lead}</p>\n{cta_primary()} <a class="btn ghost" href="{APP}/demo">Try the demo</a>\n<p class="note" style="margin:10px 0 0">The demo is open now, with made-up mail.</p></div>'


# ---------------- every question and answer, once ----------------
# Plain text only (no links): the same string is shown on the page and put in the FAQPage data, so they never differ.
# `questions()` is keyed by a short name; HOME_KEYS, PRICING_KEYS and GROUPS pick from it.
HOSTING = "Mailroom is hosted in Switzerland (Infomaniak), a country with an EU adequacy decision."


def questions(sales_open):
    if sales_open:
        when = ("Yes. Log in with a link sent to your email, pay EUR 50 plus VAT once, then connect your mailboxes. "
                "Mailroom is still new, so say hello at support@mailroom.studio if something is unclear.")
        get_in = ("Press Buy, log in with a link sent to your email, pay once, connect a mailbox and open your Digest. "
                  "Try the demo first if you want to see it with made-up mail.")
    else:
        when = ("Not yet. Mailroom is in an invite-only beta. Join the waitlist, and you get one email with an invite code when your place is ready. "
                "Sales open after the beta. There is no date to promise.")
        get_in = ("In four steps: join the waitlist, get an invite code by email, try Mailroom with your own mailboxes, then buy it once. "
                  "The demo is open to anyone now.")
    Q = {
     "replace": ("Does Mailroom replace my mail app?",
        "No. Keep reading and writing mail where you do now. Mailroom is the page you open each morning to see who needs you. "
        "You can reply from it, but you do not have to."),
     "needs": ("How does Mailroom know who needs me?",
        "The first category, Needs you, holds mail from a person (not list mail) from an address you have written to before, "
        "and any conversation you named by hand. A line at the top counts them, for example 7 threads need you. "
        "You can change this with your own rules. If a message is in the wrong place, press Wrong bucket? and Mailroom learns from it."),
     "mailboxes": ("Which mailboxes can I connect?",
        "Up to 5. Gmail, iCloud, Yahoo and Fastmail connect with an app password, a separate password you can revoke at any time. "
        "Any other provider or your own domain connects by IMAP and SMTP. Sign-in for Outlook and Microsoft 365 is being set up and is not ready yet."),
     "changes": ("Does it change anything in my mailbox?",
        "No. It reads your mail without marking anything as read, and it never moves, labels, deletes or archives. "
        "It writes only three things: a reply you wrote and confirmed, the copy of that reply in your Sent folder, "
        "and the welcome mail, if you switch that on."),
     "sends": ("Will it send mail by itself?",
        "No reply goes out until you press Review, read the whole message and every recipient, tick the box and press Send. "
        "You then have 10 seconds to undo. There is no bulk sending and no scheduled sending. "
        "The one exception is the welcome mail of Let's stay in contact. It is off until you switch it on, it goes to the one address a person typed on your form, "
        "once per address, with your own words."),
     "crm_from": ("Where do my contacts come from?",
        "Three places. From your mail: a person becomes a contact after a real two-way exchange, where they wrote and you answered, or the reverse. "
        "Newsletters, no-reply and automatic senders never do. By hand, with + New contact. And by import, or from your contact form."),
     "import": ("Can I import my contacts?",
        "Yes. Import a CSV or Excel file (.xlsx, up to 5 MB and 5,000 rows), a vCard (.vcf) from iPhone, Mac, Google or Outlook, a pasted list, "
        "or a contacts account over CardDAV (iCloud, Fastmail, Nextcloud or your own server, read-only). "
        "Mailroom recognises the export files of Google Contacts, Outlook, LinkedIn connections, HubSpot and Pipedrive. "
        "It does not connect to those services itself: you bring their export file."),
     "import_safe": ("What does an import do to the contacts I already have?",
        "You see a preview first and nothing is saved until you press Import. People are matched by email address only. "
        "A match on name alone goes to a list called might be the same person, and the default is to keep both. "
        "Nothing you already wrote is overwritten unless you tick it. A contact you hid is not brought back. "
        "You can undo the whole import for 30 days."),
     "crm_is": ("Is Mailroom a CRM?",
        "A simple one, for one person. A contact holds a name, job title, company, location, kind, phone, links, tags, up to 10 fields of your own, notes and a reminder date. "
        "You can merge two cards, hide someone with Not a contact, search, and export your contacts as CSV or vCard. "
        "It has no team sharing, no email campaigns, no data from outside sources, no deal values or forecasts, and no invoices, quotes or contracts."),
     "pipeline": ("What is the pipeline for?",
        "To follow work from the first mail to the end. A card has a title, a person, an organisation, a discipline, a next step, a date and notes. "
        "You can have up to 10 boards, each with 2 to 12 stages that you name. The first board starts as Open, Talking, Waiting on them, Active and Closed, "
        "with Won, Lost or Not now on the last stage. Press + Opp on a mail to start a card."),
     "pipeline_phone": ("Can I use the pipeline on my phone?",
        "Yes. On a computer you drag cards between stages. On a phone you get a list, and each card has a Move to button. Every change can be undone."),
     "pipeline_money": ("Does the pipeline track money?",
        "No. There are no deal values, forecasts, invoices, automations, time tracking or client portal. It is a board for what happens next, not for what it is worth."),
     "form": ("What is Let's stay in contact?",
        "A form for the people you meet. You get a private link and a QR code. The other person types their name, email, phone, company, role, a note "
        "and when you should catch up, on their own phone. It is off until you switch it on, and you choose the name people see. "
        "The QR code is made on Mailroom's own server, not by a QR service."),
     "form_then": ("What happens to the details a person types?",
        "They arrive in your CRM as New people. If the person might already be there, Mailroom says so and offers Add, Merge into them, Not the same person or Dismiss. "
        "Nothing is added without your press, unless you switch on Add new people straight away. The catch-up day becomes a reminder."),
     "welcome": ("Does the form send a welcome mail?",
        "Only if you switch that on. You write the subject and the message, with {first_name} filled in from what the person typed. It goes from your own mailbox, "
        "once per address ever, and at most 30 a day. It is the only mail Mailroom sends without you pressing Send."),
     "ai": ("Does Mailroom use AI?",
        "Only for reply drafts. They are off until you switch them on in Settings, and they run only when you press the button. "
        "A draft only fills the reply box. You edit it, review it and send it yourself. The limit is 100 drafts a month."),
     "ai_sent": ("What is sent to the AI?",
        "Only the newest message, with quoted history left out. Numbers, codes and other private details are removed first. "
        "A message that mentions passwords, codes or keys, or holds a card number, is not sent at all. "
        "The text goes to Anthropic's API, which does not train on it. Mailroom does not store the message or the draft."),
     "stores": ("What does Mailroom store?",
        "Headers (who, when, subject) and a preview of at most 200 characters per message, never the full text. "
        "The full text is fetched from your mailbox when you open a message and is not stored. Mail details are deleted after 12 months. "
        "Your mailbox passwords are encrypted and never shown again. Backups are encrypted."),
     "hosting": ("Where is it hosted, and does the site track me?",
        HOSTING + " This website has no trackers, sets no cookies and shows no cookie banner."),
     "operator": ("Can the person who runs Mailroom read my mail?",
        "Not the full text, because it is not stored. But headers and previews sit in the database, and technically the operator can see them. "
        "The policy is not to read customer mail. Encryption per person, which would end that, is being built. There is no date yet."),
     "export": ("Can I take my data out, or delete it?",
        "Yes, both, from inside the app. One download holds everything: contacts as vCard, CSV and JSON, projects as CSV and JSON, "
        "and your categories, tags, boards and form entries. Delete everything and your backups are gone after 30 days."),
     "when": ("When can I use it?", when),
     "get_in": ("How do I get in?", get_in),
     "try": ("Can I try it first?",
        "Yes. The demo is open to anyone, with three made-up mailboxes and no sign-up. It shows the Digest only: you can press Handled, Remind me and Wrong bucket?, "
        "add a category, and open and reply to a message (the reply goes nowhere). The CRM, the pipeline and Settings are switched off in the demo."),
     "phone": ("Can I use it on my phone?",
        "Yes. Mailroom is a web app made for the phone first. There is nothing to install."),
     "what": ("What is Mailroom?",
        "A page you open each morning. It reads up to five of your mailboxes, sorts them into your own categories and puts the people waiting on you first. "
        "Next to it are a simple CRM, a pipeline for your projects and a contact form for the people you meet. You keep your mail app."),
     "cost": ("What does it cost?",
        "EUR 50 plus VAT, once. There is no monthly fee. Fair use means up to 5 mailboxes, 12 months of mail details kept and 100 AI drafts a month."),
     "lifetime": ("What does lifetime mean?",
        "As long as Mailroom runs. If it ever closes, you get at least 90 days of notice and a full export of your data first."),
     "refund": ("Can I get a refund?",
        "Yes. Ask within 14 days of paying and you get your money back, no questions asked. Write to support@mailroom.studio."),
     "vat": ("Who do I buy from, and what about VAT?",
        "You buy from Mailroom by GvK, in Portugal. Stripe sells Mailroom to you as merchant of record and adds the VAT at checkout."),
     "fair": ("What is fair use?",
        "Three limits, in numbers: 5 mailboxes, 12 months of mail details kept, and 100 AI drafts a month. They keep one person's use within what a single payment can carry."),
    }
    return Q


HOME_KEYS = ["replace", "needs", "mailboxes", "changes", "sends", "import", "crm_is", "stores", "cost", "when"]
PRICING_KEYS = ["cost", "fair", "lifetime", "refund", "try"]
GROUPS = [
    ("Getting started", ["what", "get_in", "try", "phone"]),
    ("Mail", ["mailboxes", "needs", "replace", "changes", "sends"]),
    ("CRM and import", ["crm_from", "import", "import_safe", "crm_is"]),
    ("Pipeline", ["pipeline", "pipeline_phone", "pipeline_money"]),
    ("Contact form", ["form", "form_then", "welcome"]),
    ("AI", ["ai", "ai_sent"]),
    ("Privacy", ["stores", "hosting", "operator", "export"]),
    ("Price", ["cost", "fair", "lifetime", "refund", "vat"]),
]


def pick(sales_open, keys):
    Q = questions(sales_open)
    return [Q[k] for k in keys]


# ---------------- navigation ----------------
def feature_links():
    return [("/multiple-inboxes-one-view/", "Morning view"),
            ("/simple-crm-for-freelancers/", "CRM"),
            (href("/project-pipeline-for-freelancers/", "/#pipeline"), "Pipeline"),
            (href("/lets-stay-in-contact/", "/#form"), "Contact form"),
            ("/pricing/", "Pricing"),
            (href("/security/", "/#privacy"), "Privacy &amp; security")]


def crumbs_html(items):
    """items: [(name, path or None)] below home; the last has no link."""
    out = '<a href="/">Mailroom</a>'
    for name, path in items:
        out += " / " + (f'<a href="{path}">{E(name)}</a>' if path else E(name))
    return f'<p class="crumbs">{out}</p>'


def crumb_ld(items):
    its = [("Mailroom", "/")] + [(n, p) for n, p in items]
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": n, "item": BASE + (p or "")} for i, (n, p) in enumerate(its, 1)]}


ORG = {"@context": "https://schema.org", "@type": "Organization", "name": "Mailroom by GvK", "url": BASE + "/",
       "logo": BASE + "/favicon.svg", "email": "support@mailroom.studio",
       "address": {"@type": "PostalAddress", "addressCountry": "PT"}}


def app_ld(offer_url):
    return {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Mailroom",
            "url": BASE + "/", "applicationCategory": "BusinessApplication", "operatingSystem": "Web browser",
            "description": "A web app for freelancers and independents: all your mailboxes sorted into your own categories on one page, a simple CRM, a pipeline for projects and a contact form for the people you meet.",
            "offers": {"@type": "Offer", "price": "50", "priceCurrency": "EUR",
                       "priceSpecification": {"@type": "UnitPriceSpecification", "price": "50", "priceCurrency": "EUR", "valueAddedTaxIncluded": False},
                       "url": offer_url, "description": "One payment, excluding VAT. Fair use: 5 mailboxes, 12 months of mail details kept, 100 AI drafts a month."}}


def faqld(items):
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in items]}


def faq_html(items):
    return "".join(f"<details><summary>{E(q)}</summary><p>{E(a)}</p></details>" for q, a in items)


# ---------------- page frame ----------------
def head(title, desc, path, robots="index,follow", jsonld=None, legacy=False):
    """legacy=True gives the header, footer and tags exactly as before the sweep: only the privacy page (owned by
    another team, kept byte for byte) uses it."""
    url = BASE + path
    ld = "".join('<script type="application/ld+json">%s</script>\n' % json.dumps(j, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") for j in ([ORG] + (jsonld or []) if not legacy else (jsonld or [])))
    if legacy:
        return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{url}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<meta name="theme-color" content="#2563eb">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Mailroom">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{BASE}/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Mailroom: get through your mail, manage your contacts and track new projects">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{E(title)}">
<meta name="twitter:description" content="{E(desc)}">
<meta name="twitter:image" content="{BASE}/og.png">
<link rel="stylesheet" href="/assets/style.css?v=2">
{ld}</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap">
<a class="brand" href="/">{LOGO}Mailroom</a>
<div class="top-actions"><a class="login" href="{APP}/login">Log in</a>
<a class="btn" href="/#join">Join the waitlist</a></div>
</div></header>
<main id="main">
'''
    links = [(h, t) for h, t in feature_links() if h]
    desk = "".join(f'<a href="{h}">{t}</a>' for h, t in links)
    mob = "".join(f'<a href="{h}">{t}</a>' for h, t in links)
    return f'''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<meta name="robots" content="{robots}">
<link rel="canonical" href="{url}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<meta name="theme-color" content="#2563eb">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Mailroom">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{BASE}/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="{OG_ALT}">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{E(title)}">
<meta name="twitter:description" content="{E(desc)}">
<meta name="twitter:image" content="{BASE}/og.png">
<link rel="stylesheet" href="/assets/style.css?v=3">
{ld}</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top new"><div class="wrap">
<a class="brand" href="/">{LOGO}Mailroom</a>
<nav class="links" aria-label="Main">{desk}</nav>
<div class="top-actions"><a class="login" href="{APP}/login">Log in</a>
{cta_primary()}</div>
<details class="menu"><summary>Menu</summary>
<nav class="panel" aria-label="Menu">{mob}<a href="{APP}/demo">Try the demo</a>
{cta_primary()}</nav></details>
</div></header>
<main id="main">
'''


def foot(script=False, legacy=False):
    s = '<script src="/assets/join.js?v=1" defer></script>\n' if script else ""
    if legacy:
        links = "".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in NAV)
        return f'''</main>
<footer><div class="wrap">
<div><b>Mailroom</b> · made by Guy van Koolwijk<br>
<a href="mailto:support@mailroom.studio">support@mailroom.studio</a></div>
<ul>{links}<li><a href="/privacy/">Privacy</a></li><li><a href="{APP}/terms">Terms</a></li></ul>
</div></footer>
{s}</body>
</html>
'''
    cols = [
        ("Product", [("/multiple-inboxes-one-view/", "The morning view"), ("/simple-crm-for-freelancers/", "CRM"),
                     (href("/project-pipeline-for-freelancers/", "/#pipeline"), "Pipeline"),
                     (href("/lets-stay-in-contact/", "/#form"), "Contact form"), ("/pricing/", "Pricing"),
                     (href("/security/", "/#privacy"), "Privacy and security"), ("/faq/", "Questions"), (f"{APP}/demo", "Try the demo")]),
        ("Guides", [("/who-have-i-not-replied-to/", "Who haven't I replied to?"), ("/email-follow-up-reminders/", "Follow-up reminders"),
                    ("/multiple-inboxes-one-view/", "Several inboxes, one view")]),
        ("For you", [("/email-for-freelancers/", "Freelancers"), (href("/for/creatives/"), "Musicians and creatives"),
                     (href("/for/consultants/"), "Consultants and coaches"), (href("/for/pr/"), "PR and small agencies"),
                     (href("/for/founders/"), "Solo founders")]),
        ("Compare", [(href("/compare/"), "Mailroom and the alternatives"), (href("/compare/streak/"), "Streak"), (href("/compare/folk/"), "folk"),
                     (href("/compare/honeybook-dubsado/"), "HoneyBook and Dubsado"), (href("/compare/superhuman-fyxer/"), "Superhuman and Fyxer"),
                     (href("/compare/spreadsheet-notion/"), "A spreadsheet or Notion")]),
    ]
    out = ""
    for name, items in cols:
        items = [(h, t) for h, t in items if h]
        if items:
            out += f'<div><span class="fh">{name}</span><ul>' + "".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in items) + "</ul></div>\n"
    return f'''</main>
<footer class="new"><div class="wrap">
<div class="fcols">
{out}</div>
<div class="legal">
<div><b>Mailroom</b> · made by Guy van Koolwijk<br>
<a href="mailto:support@mailroom.studio">support@mailroom.studio</a></div>
<ul>
<li><a href="/privacy/">Privacy</a></li><li><a href="{APP}/terms">Terms</a></li>
</ul>
</div>
</div></footer>
{s}</body>
</html>
'''


# Pages the browser editor (site/edit/) can change: file -> page id. Keep in step with PAGE_DEFS in site/edit/lib.php.
# Only the seven pages the editor knows are listed here; support_pages() adds the five guides. New pages are not editable.
EDITABLE = {"index.html": "index", "privacy/index.html": "privacy"}
LIVE_EDITS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live-edits")


def write(path, content):
    rel = path.lstrip("/")
    page = EDITABLE.get(rel)
    if page:
        content = siteedit.apply_live_edits(siteedit.mark(content, page), page, LIVE_EDITS,
                                            warn=lambda m: print("WARNING:", m, file=sys.stderr))
    full = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    open(full, "w", encoding="utf-8").write(content)


# ---------------- pictures ----------------
CAPTION = "Screenshot of Mailroom with made-up data."
ALT = {
    "digest": "The Digest in Mailroom: a page headed 7 threads need you, with a button for each category and the first messages, each with the buttons + CRM, Mail, Remind me and Handled.",
    "crm-list": "The CRM list in Mailroom: 25 made-up contacts sorted by name, with company and email address.",
    "crm-contact": "A contact open beside the CRM list in Mailroom: company, email address, a reminder date, notes, a pipeline card and the conversations with that person.",
    "pipeline": "The Pipeline board in Mailroom: a Reminders column, then columns named Open and Talking, with cards that show a person, a company and a next step.",
    "form": "The Let's stay in contact form on a phone: fields for name, email address, country, phone number, company, role and a note.",
}


def shot(name, hero=False):
    """A real screenshot: desktop picture, with the phone picture for narrow screens (made by shots.py)."""
    load = ' fetchpriority="high"' if hero else ' loading="lazy"'
    return (f'<figure class="shot"><picture><source media="(max-width: 640px)" srcset="/img/{name}-phone.webp" width="780" height="1688">'
            f'<img src="/img/{name}-desktop.webp" width="1280" height="800" alt="{E(ALT[name])}"{load}></picture>'
            f'<figcaption>{CAPTION}</figcaption></figure>')


def shot_phone(name):
    return (f'<figure class="shot ph"><img src="/img/{name}-phone.webp" width="780" height="1688" alt="{E(ALT[name])}" loading="lazy">'
            f'<figcaption>{CAPTION}</figcaption></figure>')


# ---------------- the waitlist ----------------
def waitlist_form():
    return '''<form class="join" id="joinForm" action="/join.php" method="post">
<div class="field"><label for="email">Email address</label>
<input id="email" name="email" type="email" autocomplete="email" required maxlength="200" placeholder="you@example.com"></div>
<div class="field"><label for="name">Name <span class="opt">(optional)</span></label>
<input id="name" name="name" type="text" autocomplete="name" maxlength="100"></div>
<div class="field"><label for="boxes">How many mailboxes do you juggle? <span class="opt">(optional)</span></label>
<select id="boxes" name="boxes"><option value="">Choose</option><option>1</option><option>2</option><option>3–4</option><option>5 or more</option></select></div>
<div class="field"><label for="now">How do you keep track today? <span class="opt">(optional)</span></label>
<input id="now" name="now" type="text" maxlength="200" placeholder="A spreadsheet, a CRM, my memory…"></div>
<div class="hp" aria-hidden="true"><label for="website">Leave empty</label><input id="website" name="website" type="text" tabindex="-1" autocomplete="off"></div>
<label class="check"><input type="checkbox" name="consent" value="yes" required><span>Email me about Mailroom's launch. I can ask to be removed at any time. <a href="/privacy/">Privacy note</a></span></label>
<div><button class="btn" type="submit" id="joinBtn">Join the waitlist</button></div>
<noscript><p class="note">After you press Join you return to this page. If the address was valid and the box ticked, you are on the list.</p></noscript>
<p id="msg" role="status" aria-live="polite"></p>
</form>'''


def steps():
    if SALES_OPEN:
        items = [("Log in.", "A link comes to your email. No password to invent."),
                 ("Pay once.", "EUR 50 plus VAT, through Stripe. 14-day refund."),
                 ("Connect your mailboxes.", "Up to five, with an app password for each."),
                 ("Open your Digest.", "Start with a starter pack if you like.")]
    else:
        items = [("Join the waitlist.", "Leave your address below."),
                 ("Get an invite code.", "It comes by email when your place is ready."),
                 ("Try it.", "Connect your own mailboxes and look around."),
                 ("Buy it once.", "EUR 50 plus VAT, with a 14-day refund.")]
    return '<ol class="steps">' + "".join(f"<li><b>{a}</b> {b}</li>" for a, b in items) + "</ol>"


def join_section():
    if SALES_OPEN:
        return f'''<section id="join"><div class="wrap two">
<div>
<span class="label">Get started</span>
<h2>Get started in a few minutes</h2>
<p class="sub">Mailroom is open. This is how it goes.</p>
{steps()}
</div>
<div>
<div class="price-box"><div class="amount">€50<small>once, plus VAT. 14-day refund.</small></div>
<p style="margin:18px 0 0">{cta_primary()} <a class="btn ghost" href="{APP}/demo">Try the demo</a></p></div>
</div>
</div></section>'''
    return f'''<section id="join"><div class="wrap two">
<div>
<span class="label">Waitlist</span>
<h2>Join the waitlist</h2>
<p class="sub">Mailroom is in an invite-only beta. Leave your address and I will write once, when your place is ready. This is how it goes:</p>
{steps()}
</div>
<div>
{waitlist_form()}
</div>
</div></section>'''


# ---------------- home ----------------
PACKS = ["Academic", "Consultant or coach", "Music &amp; creative", "Home &amp; family", "Founder fundraising", "Job search",
         "Non-profit or community", "PR or agency", "Trade or small shop"]


def pillar(sid, label, h2, intro, bullets, link, figure, extra_id=""):
    ids = f'<span id="{extra_id}"></span>' if extra_id else ""
    lk = f'\n<p><a href="{link[0]}">{link[1]}</a></p>' if link and link[0] else ""
    return f'''<section id="{sid}">{ids}<div class="wrap">
<div class="two">
<div>
<span class="label">{label}</span>
<h2>{h2}</h2>
<p class="sub">{intro}</p>{lk}
</div>
<ul class="ticks">{"".join(f"<li>{b}</li>" for b in bullets)}</ul>
</div>
{figure}
</div></section>'''


def home():
    title = "Mailroom: mail, people and projects on one page"
    desc = "Open one page each morning and know who needs you. Mailroom reads up to five mailboxes and adds a simple CRM and a pipeline. EUR 50 once, no subscription."
    items = pick(SALES_OPEN, HOME_KEYS)
    usecases = [(h, t) for h, t in (("/email-for-freelancers/", "Freelancers"), (href("/for/creatives/"), "Musicians and creatives"),
                                    (href("/for/consultants/"), "Consultants and coaches"), (href("/for/pr/"), "PR and small agencies"),
                                    (href("/for/founders/"), "Solo founders")) if h]
    privacy_link = href("/security/")
    price_note = ("EUR 50 plus VAT, once. Mailroom is open." if SALES_OPEN else "EUR 50 plus VAT, once.")
    body = head(title, desc, "/", jsonld=[app_ld(BASE + "/#join"), faqld(items)]) + f'''<div class="hero stack"><div class="wrap">
<div>
<span class="label">For freelancers and independents with several mailboxes</span>
<h1>Open one page each morning. Know who needs you.</h1>
<p class="lead">Mailroom reads up to five mailboxes and sorts them into your own categories, with the people waiting on you first. Next to it: a simple CRM, a pipeline for your projects and a contact form for the people you meet. You keep your mail app. EUR 50 once.</p>
{cta_row()}
</div>
{shot("digest", hero=True)}
</div></div>

<section class="tight"><div class="wrap">
<ul class="strip">
<li>Reads your mailbox, never changes it</li>
<li>No reply goes out until you confirm</li>
<li>Hosted in Switzerland</li>
<li>Pay once, 14-day refund</li>
</ul>
</div></section>

<section id="problem"><div class="wrap"><div class="narrow-text">
<span class="label">The problem</span>
<h2>Three mailboxes. One of them is hiding a client.</h2>
<ul class="lines">
<li>A client writes to your studio address while you are in your personal one.</li>
<li>The request sits between two receipts and a newsletter.</li>
<li>By Friday it is five days old.</li>
</ul>
<p class="sub">Mail that needs you is mixed with mail that does not, in whichever mailbox you did not open today. Mailroom puts the mail from people first, from all your mailboxes, on one page.</p>
</div></div></section>

{pillar("mail", "The morning view", "Every mailbox, sorted your way, on one page",
 "The Digest lists the mail of all your mailboxes on one page. The first category, Needs you, holds the people waiting on you, and a line at the top counts them, such as 7 threads need you.",
 ["Your own categories, up to 30, with rules by sender, domain, words, mailbox, list mail or contact tag. Wrong bucket? teaches Mailroom where a message belongs.",
  "On each row: + CRM, Mail, Remind me (tomorrow or next week), + Opp and Handled.",
  "Reply from the page. A reply box offers quick openings, the review page shows the whole message and every recipient, and you get 10 seconds to undo.",
  "An optional short mail on the days you pick, with up to 5 people waiting longest. You can switch it off."],
 ("/multiple-inboxes-one-view/", "How the morning view works"), "")}

{pillar("contacts", "CRM", "A CRM that fills itself from your mail",
 "A person becomes a contact after a real two-way exchange: they wrote and you answered, or the reverse. Newsletters and no-reply senders never do. You can add someone by hand too.",
 ["Name, job title, company, location, phone, links, notes and a reminder date, plus tags (up to 100, in colours) and up to 10 fields of your own.",
  "Import a CSV, Excel file, vCard, pasted list or a CardDAV account. You see a preview first, nothing is overwritten unless you tick it, and you can undo the whole import for 30 days.",
  "Merge two cards (undo for 30 seconds). Hide anyone with Not a contact, and bring them back later.",
  "Search, and export your contacts as CSV or vCard."],
 ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), shot("crm-contact"))}

{pillar("projects", "Pipeline", "From first mail to won, with the next step in view",
 "Press + Opp on a mail and it becomes a card on a board, with the person, a next step and a date.",
 ["Up to 10 boards, each with 2 to 12 stages you name. The first board starts as Open, Talking, Waiting on them, Active and Closed, with Won, Lost or Not now on the last one.",
  "A Reminders column collects your contact reminders and the mail you put off.",
  "A colour on each card for the kind of work, so you see it at a glance.",
  "Drag cards on a computer. On a phone you get a list with Move to. Every change can be undone."],
 (href("/project-pipeline-for-freelancers/"), "How the pipeline works"), shot("pipeline"), extra_id="pipeline")}

<section id="form"><div class="wrap two">
<div>
<span class="label">Contact form</span>
<h2>Met someone? Hand them your phone.</h2>
<p class="sub">Switch on Let's stay in contact and you get a private link and a QR code. The other person types their own details, and they arrive in your CRM as New people.</p>
<ul class="ticks">
<li>They type name, email, phone, company, role, a note and when you should catch up. The catch-up day becomes a reminder.</li>
<li>A possible duplicate is flagged as Might already be in your CRM. Nothing is added without your press, unless you switch on Add new people straight away.</li>
<li>An optional welcome mail from your own mailbox, in your own words, once per address. It is off until you switch it on.</li>
<li>The QR code is made on Mailroom's server. No QR service is used.</li>
</ul>
{f'<p><a href="{href("/lets-stay-in-contact/")}">How the contact form works</a></p>' if href("/lets-stay-in-contact/") else ""}
</div>
<div>{shot_phone("form")}</div>
</div></section>

<section id="packs"><div class="wrap">
<span class="label">Made for your kind of work</span>
<h2>Starts in your own words</h2>
<p class="sub">Pick a starter pack and Mailroom adds categories, tags, a board and the words that fit your work. You can undo a pack. You can also rename Contacts and Projects, reorder or hide tabs, and choose the tab you start on.</p>
<ul class="chips">{"".join(f"<li>{p}</li>" for p in PACKS)}</ul>
<p class="related">Guides and use cases: {" · ".join(f'<a href="{h}">{t}</a>' for h, t in usecases)}</p>
</div></section>

<section id="ai"><div class="wrap two">
<div>
<span class="label">AI, optional</span>
<h2>AI only when you ask for it</h2>
<p class="sub">Drafts are off until you switch them on in Settings. Press the button on a message and a draft appears in the reply box. You edit it, review it and send it yourself.</p>
</div>
<ul class="ticks">
<li>Only the newest message is used. Numbers, codes and other private details are removed first.</li>
<li>A message that looks private is not sent at all.</li>
<li>The text goes to Anthropic's API, which does not train on it. Mailroom stores nothing of it.</li>
<li>Up to 100 drafts a month.</li>
</ul>
</div></section>

<section id="privacy"><div class="wrap two">
<div>
<span class="label">Privacy</span>
<h2>Your mail stays in your mailbox</h2>
<p class="sub">Mailroom keeps headers and a preview of at most 200 characters, never the full text. The full text is fetched from your mailbox when you open a message. Mail details are deleted after 12 months.</p>
<p class="sub" style="margin-top:12px">{HOSTING} Your mailbox passwords are encrypted and never shown again, and backups are encrypted. This website has no trackers.</p>
<p class="sub" style="margin-top:12px"><b>What is not finished.</b> Today the person who runs Mailroom could technically see headers and previews in the database. The policy is not to read customer mail. Encryption per person, which would end that, is being built. There is no date yet.</p>
<p style="margin-top:12px">{f'<a href="{privacy_link}">Privacy and security in detail</a> · ' if privacy_link else ""}<a href="{APP}/privacy">Privacy policy of the app</a></p>
</div>
<ul class="ticks">
<li>Export everything in one download, any time: contacts, projects, categories, tags, boards and form entries.</li>
<li>Delete everything from inside the app. Backups are gone after 30 days.</li>
<li>Mailroom never marks mail as read, moves, labels, deletes or archives it.</li>
<li>You connect with an app password that you can revoke at any time.</li>
</ul>
</div></section>

<section id="not"><div class="wrap">
<span class="label">Honest list</span>
<h2>What Mailroom does not do</h2>
<ul class="ticks nope">
<li>It is not a mail app. You keep yours.</li>
<li>No invoices, quotes or contracts, and no deal values or forecasts.</li>
<li>No team sharing. It is for one person.</li>
<li>No email campaigns and no bulk sending.</li>
<li>No Outlook or Microsoft 365 mailboxes yet. Sign-in for them is being set up.</li>
<li>No Google sign-in for mail. You connect with an app password.</li>
</ul>
</div></section>

<section id="price"><div class="wrap two">
<div>
<span class="label">Price</span>
<h2>EUR 50 once. No subscription.</h2>
<div class="price-box">
<div class="amount">€50<small>one payment, plus VAT</small></div>
<ul class="ticks">
<li>Up to 5 mailboxes</li>
<li>Mail details kept for 12 months</li>
<li>100 AI drafts a month, if you switch them on</li>
<li>14-day refund, no questions asked</li>
</ul>
</div>
</div>
<div>
<p class="sub">Fair use means those three limits. They keep one person's use within what a single payment can carry. Lifetime means as long as Mailroom runs.</p>
<p class="sub" style="margin-top:12px">Stripe sells Mailroom to you as merchant of record and adds the VAT at checkout. You buy from Mailroom by GvK, in Portugal.</p>
<p style="margin-top:12px"><a href="/pricing/">Everything about the price</a></p>
</div>
</div></section>

{join_section()}

<section id="faq"><div class="wrap">
<span class="label">Questions</span>
<h2>Before you ask</h2>
<div class="faq">{faq_html(items)}</div>
<p class="related"><a href="/faq/">All questions and answers</a></p>
</div></section>
''' + foot(script=not SALES_OPEN)
    write("index.html", body)


# ---------------- /pricing/ ----------------
def pricing():
    title = "Pricing: Mailroom costs EUR 50 once, no subscription"
    desc = "Mailroom costs EUR 50 plus VAT, once. No monthly fee, a 14-day refund and fair-use limits stated in numbers. Here is exactly what you get for the price."
    items = pick(SALES_OPEN, PRICING_KEYS)
    crumbs = [("Pricing", None)]
    access = ('<p>Mailroom is open. Press <b>Buy Mailroom</b>, log in with a link sent to your email, pay once and connect your mailboxes. You can try the demo first.</p>' if SALES_OPEN
              else '<p>Mailroom is in an invite-only beta. Today it goes like this:</p>' + steps() +
              '<p>The demo is open to anyone, with made-up mail and no sign-up.</p>')
    form = ("" if SALES_OPEN else f'''<h2 id="join">Join the waitlist</h2>
<p>Leave your address and I will write once, when your place is ready.</p>
{waitlist_form()}''')
    body = head(title, desc, "/pricing/", jsonld=[app_ld(BASE + "/pricing/"), faqld(items), crumb_ld(crumbs)]) + f'''<div class="wrap narrow prose">
{crumbs_html(crumbs)}
<h1>EUR 50 once. No subscription.</h1>
<p class="lead">One payment, for one person. No monthly fee, no seats and no discount games. The price is the price.</p>
<div class="price-box"><div class="amount">€50<small>one payment, plus VAT</small></div>
<ul class="ticks">
<li>Up to 5 mailboxes</li>
<li>Mail details kept for 12 months</li>
<li>100 AI drafts a month, if you switch them on</li>
<li>14-day refund, no questions asked</li>
</ul>
<p style="margin:18px 0 0">{cta_primary()} <a class="btn ghost" href="{APP}/demo">Try the demo</a></p></div>
<h2>What you get</h2>
<ul>
<li>The Digest: all your mailboxes on one page, in up to 30 categories of your own, with rules and the people waiting on you first.</li>
<li>Replies with a review page, a 10-second undo and a copy in your Sent folder.</li>
<li>A simple CRM that fills itself from your mail, with import and export, tags, fields of your own, notes and reminders.</li>
<li>A pipeline with up to 10 boards and stages you name.</li>
<li>Let's stay in contact: a private form with a QR code, and an optional welcome mail.</li>
<li>Nine starter packs, and your own words for the tabs.</li>
<li>Optional AI reply drafts.</li>
<li>Export everything in one download, and delete everything, whenever you like.</li>
</ul>
<h2>Fair use, in numbers</h2>
<div class="grid3">
<div class="card"><span class="k">Mailboxes</span><h3>5</h3><p>Connect up to five mailboxes to one account.</p></div>
<div class="card"><span class="k">Mail kept</span><h3>12 months</h3><p>Headers and previews older than that are deleted.</p></div>
<div class="card"><span class="k">AI drafts</span><h3>100 a month</h3><p>Only if you switch AI drafts on, and only when you press the button.</p></div>
</div>
<p>Mailroom reads and stores mail on a server for as long as you use it, and every AI draft costs money to produce. Limits per account keep a one-time price fair to everyone and let one person run it for a long time.</p>
<h2>What lifetime means</h2>
<p>As long as Mailroom runs. If it ever closes, you get at least 90 days of notice and a full export of your data first. Mailroom is run by one person, so the plan is to keep it small and keep it going.</p>
<h2>Refund</h2>
<p>Ask within 14 days of paying and you get your money back, no questions asked. Write to <a href="mailto:support@mailroom.studio">support@mailroom.studio</a>.</p>
<h2>VAT and who you buy from</h2>
<p>The price is EUR 50 plus VAT. Stripe sells Mailroom to you as merchant of record and adds the VAT at checkout, depending on where you live. You buy from Mailroom by GvK, in Portugal. Mailroom is made by Guy van Koolwijk.</p>
<h2>How to get in today</h2>
{access}
<h2>Why a single payment</h2>
<p>Most tools in this space charge every month, per person. Mailroom charges once, for one person. Pay for a subscription for two or three years and compare the total. With Mailroom the total is the number at the top of this page.</p>
<h2>Questions about the price</h2>
<div class="faq">{faq_html(items)}</div>
<p class="related">More questions: <a href="/faq/">all questions and answers</a>.</p>
{form}
</div>
''' + foot(script=not SALES_OPEN)
    write("pricing/index.html", body)


# ---------------- /faq/ ----------------
def faq_page():
    title = "Mailroom questions and answers"
    desc = "Answers about Mailroom: which mailboxes work, what it stores, how import, the pipeline, the contact form and AI drafts work, and what it costs."
    Q = questions(SALES_OPEN)
    allitems, nav, groups = [], [], ""
    for i, (name, keys) in enumerate(GROUPS):
        its = [Q[k] for k in keys]
        allitems += its
        gid = "q-" + name.lower().replace(" ", "-")
        nav.append(f'<a href="#{gid}">{name}</a>')
        groups += f'<h2 id="{gid}">{name}</h2>\n<div class="faq">{faq_html(its)}</div>\n'
    crumbs = [("Questions", None)]
    body = head(title, desc, "/faq/", jsonld=[faqld(allitems), crumb_ld(crumbs)]) + f'''<div class="wrap narrow prose">
{crumbs_html(crumbs)}
<h1>Questions and answers</h1>
<p class="lead">Short answers about what Mailroom does today. If yours is missing, write to <a href="mailto:support@mailroom.studio">support@mailroom.studio</a>.</p>
<p class="jump">{" · ".join(nav)}</p>
{groups}{cta_box()}
<p class="related">See also <a href="/pricing/">pricing</a>.</p>
</div>
''' + foot()
    write("faq/index.html", body)


# ---------------- the five guides (kept; chunk 2 rewrites them) ----------------
PAGES = [
 dict(path="/who-have-i-not-replied-to/",
  title="Who haven't I replied to? Emails waiting on you",
  desc="How to find the emails you have not answered yet, across Gmail, iCloud and other mailboxes, and how to keep that list short each morning with Mailroom.",
  h1="Who haven't I replied to?",
  lead="The honest answer is usually hiding in several inboxes. Here is how to see it in one list, and how Mailroom does it.",
  faq=[("What counts as waiting on me?", "A conversation whose last message is from a person, from an address you have written to before, where you have not answered. Newsletters and other list mail do not count."),
       ("Does it clear by itself?", "Yes. When you reply, from any app, the conversation drops off the list once Mailroom sees your answer. You can also press Handled on one that needs no reply.")],
  body='''<h2>Why replies slip</h2>
<p>Mail that needs an answer sits between mail that does not: receipts, newsletters, notifications. Read-but-not-answered looks the same as read-and-done. Add a second or third mailbox and the gap grows, because nobody checks them all with the same care.</p>
<h2>The manual way</h2>
<ul>
<li>Search each mailbox for conversations where the last message is not yours. Most mail apps cannot do this as one search.</li>
<li>Star or flag mail you mean to answer, then remember to look at the flags.</li>
<li>Keep a list somewhere else and copy items into it by hand.</li>
</ul>
<p>These work with one mailbox and a small volume. They fall apart with several.</p>
<h2>What Mailroom does</h2>
<p>Mailroom connects to up to five mailboxes and builds one page called the Digest. It groups messages into conversations and puts the mail from people you have written to before in a category called Needs you, with a count such as "7 threads need you". Newsletters and other list mail go to categories of their own. When you answer in any mail app, the item leaves the list. You can press Remind me to bring a conversation back tomorrow or next week, or press Handled when no reply is needed.</p>
<p>It reads your mail without marking anything as read. It does not send anything unless you write the reply and confirm it.</p>
<h2>What it does not do yet</h2>
<p>It lists the replies you owe. It does not yet chase people who owe <em>you</em> an answer.</p>'''),
 dict(path="/email-follow-up-reminders/",
  title="Email follow-up reminders: Remind me, on the right day",
  desc="The two kinds of email follow-up reminder, replies you owe and answers you wait for, and how Mailroom's Remind me button brings a message back.",
  h1="Email follow-up reminders",
  lead="A reminder is only useful if it comes back when you can act on it. Two different needs share the name.",
  faq=[("What is the difference between the two kinds of follow-up?", "One is chasing: you sent something and nobody answered. The other is owing: someone wrote to you and you have not answered. Mailroom covers the second."),
       ("Does Mailroom send follow-ups for me?", "No. A reply goes out only when you write it and confirm it. The one exception is the optional welcome mail of the contact form, which you switch on yourself.")],
  body='''<h2>Two kinds of follow-up</h2>
<ol>
<li><b>Chasing.</b> You sent a message and want a nudge if there is no answer in a few days. Several mail add-ons are built for this.</li>
<li><b>Owing.</b> Someone wrote to you, you could not answer right away, and now you need it to come back before you forget. This is the follow-up most freelancers lose.</li>
</ol>
<h2>How Mailroom handles it</h2>
<p>Mailroom is built around the second kind. On any message you can press <b>Remind me</b> and choose tomorrow or next week. On that day it comes back to your Digest. You can also set a reminder date on a contact, and it shows in the Reminders column of your pipeline. Optionally you can get a short morning email with up to five people who have waited longest, on the days you pick. It is not sent when nobody is waiting.</p>
<h3>What it will not do</h3>
<p>It does not send follow-ups to other people, schedule messages or send in bulk. It does not yet remind you about people who have not answered you.</p>'''),
 dict(path="/multiple-inboxes-one-view/",
  title="Several email accounts in one view | Mailroom",
  desc="Unified inbox or morning page? How to keep an eye on two to five mailboxes at once, and where Mailroom fits next to the mail app you already use.",
  h1="Several email accounts, one view",
  lead="If you run more than one mailbox, there are two ways to look at them together. They solve different problems.",
  faq=[("Do I have to give up my mail app?", "No. Mailroom sits beside it. You keep reading and writing mail where you do now."),
       ("How many mailboxes can I connect?", "Up to five per account.")],
  body='''<h2>Option 1: a unified inbox</h2>
<p>A unified inbox is a combined view of all your accounts. It is good when you want to read everything in one place. The mail itself is unchanged: you still sort, archive and answer it, so the work of remembering what needs a reply stays with you. Several full mail apps offer this, and so do some built-in apps.</p>
<h2>Option 2: a morning page</h2>
<p>A morning page leaves the reading to your mail app and answers one question: who needs me? Mailroom builds it from all your mailboxes. The mail from people you deal with comes first, in a category called Needs you, and the rest is sorted into categories you can change. Items leave the list when you reply.</p>
<h2>Which should you use?</h2>
<ul>
<li>If you want one place to read all mail, use a unified inbox.</li>
<li>If you are happy with your mail app but replies get lost between accounts, a morning page is the lighter fix.</li>
<li>You can use both. Mailroom does not mind which app you answer from.</li>
</ul>
<h2>Connecting</h2>
<p>Mailroom connects to Gmail, iCloud, Yahoo and Fastmail with an app password, which you can revoke at any time. Any other provider or your own domain connects by IMAP and SMTP. It reads your mail without marking it as read. Sign-in for Outlook and Microsoft 365 is being set up.</p>'''),
 dict(path="/email-for-freelancers/",
  title="Email follow-up for freelancers | Mailroom",
  desc="Freelancers and independents with 2 to 5 mailboxes: keep track of who needs you without a heavy CRM. Mailroom costs EUR 50 once, plus VAT, no subscription.",
  h1="Email follow-up for freelancers",
  lead="Clients write to your business address, your personal address and the one you set up for that side project. A late reply costs work.",
  faq=[("Is Mailroom a CRM?", "A simple one. It keeps your contacts with notes and your projects on a board with a next step. It has no invoices, quotes, team sharing or deal values."),
       ("What does it cost?", "EUR 50 plus VAT, once. Fair use: 5 mailboxes, 12 months of mail details kept, 100 AI drafts a month.")],
  body='''<h2>The freelancer problem</h2>
<p>A quote request lands in one mailbox while you are busy in another. By Friday it is five days old. Heavy CRMs are built for sales teams, so many freelancers keep a spreadsheet, or their memory.</p>
<h2>What a lighter tool does</h2>
<ul>
<li><b>One page across up to 5 mailboxes</b>, with the people waiting on you first.</li>
<li><b>Remind me</b>: come back to a quote tomorrow or next week.</li>
<li><b>Contacts</b> built from your mail, with notes, so you remember who is who.</li>
<li><b>A pipeline</b> for new opportunities, with a next step and a date on each card.</li>
<li><b>A morning email</b> (optional) with up to five people waiting longest.</li>
<li><b>Replies you stay in charge of.</b> An AI draft is optional and off until you switch it on; no reply goes out until you confirm.</li>
</ul>
<h2>What it is not</h2>
<p>It has no invoices or quotes and no team sharing. See <a href="/simple-crm-for-freelancers/">a simple CRM for freelancers</a> for what it does keep.</p>
<h2>Price</h2>
<p>EUR 50 plus VAT, once, no subscription. Fair use means up to 5 mailboxes, 12 months of mail details kept and 100 AI drafts a month. <a href="/pricing/">All about the price</a>.</p>'''),
 dict(path="/simple-crm-for-freelancers/",
  title="A simple CRM for freelancers | Mailroom",
  desc="A simple CRM for freelancers and independents: contacts built from your mail, a pipeline with a next step, on your phone. EUR 50 once, plus VAT.",
  h1="A simple CRM for freelancers",
  lead="Most CRMs are built for sales teams. A freelancer needs less: who is this person, what did we agree, and what is my next step.",
  faq=[("Can I import my contacts from another app?", "Yes. Import a CSV or Excel file, a vCard, a pasted list or a CardDAV contacts account. You see a preview first, and you can undo the whole import for 30 days. You can also export everything: contacts as vCard, CSV and JSON, and projects as CSV and JSON."),
       ("Does it work on a phone?", "Yes. Mailroom is a web app made for the phone first. The pipeline is a list with a Move to button there, and a board with columns on a computer."),
       ("What does it cost?", "EUR 50 plus VAT, once. Fair use: 5 mailboxes, 12 months of mail details kept, 100 AI drafts a month.")],
  body='''<h2>What a freelancer needs from a CRM</h2>
<ul>
<li>Contacts that fill themselves, so you do not type in everyone you write to.</li>
<li>A place for notes: what you agreed, what they prefer, when to follow up.</li>
<li>A short list of new opportunities, each with the one next step and the day it is due.</li>
<li>Nothing that takes a day a month to keep tidy.</li>
</ul>
<h2>How Mailroom does it</h2>
<p><b>Contacts.</b> Mailroom reads your mailboxes (without marking anything as read) and adds a person to your CRM after you and they have written to each other. Newsletters, no-reply and automatic mail never become contacts. A card holds their addresses, organisation, job title, phone, links, tags, fields of your own and your notes, and a reminder date. You can merge two cards, and hide anyone who is not a contact.</p>
<p><b>Pipeline.</b> Press + Opp on a message and it becomes a card on a board, with the title filled in and the person attached when they are already a contact. The first board starts as Open, Talking, Waiting on them, Active and Closed, with Won, Lost or Not now when it closes, and you can name your own stages. Each card has a next step and a date.</p>
<p><b>Mail.</b> The Digest also lists who is waiting on you for a reply, across up to five mailboxes.</p>
<h2>What it does not do</h2>
<p>It has no invoices, quotes or contracts, no deal values, no email campaigns and no team sharing. Replies go out only when you write them and confirm them. If you need a full sales CRM, this is not one.</p>
<h2>Your data</h2>
<p>Contacts and projects live in your Mailroom account and go out in one export whenever you like. You can delete everything from inside the app; backups of deleted data are gone within 30 days. Mail text is not stored: only headers and a short preview.</p>'''),
]


def support_pages():
    for p in PAGES:
        EDITABLE[p["path"].strip("/") + "/index.html"] = p["path"].strip("/")
        others = " · ".join(f'<a href="{h}">{E(t)}</a>' for h, t in NAV if h != p["path"])
        crumbs = [(p["h1"], None)]
        c = head(p["title"], p["desc"], p["path"], jsonld=[faqld(p["faq"]), crumb_ld([(p["h1"], p["path"])])]) + f'''<div class="wrap narrow prose">
{crumbs_html(crumbs)}
<h1>{E(p["h1"])}</h1>
<p class="lead">{E(p["lead"])}</p>
{p["body"]}
<div class="faq">{faq_html(p["faq"])}</div>
{cta_box()}
<p class="related">More: {others} · <a href="/pricing/">Pricing</a> · <a href="/faq/">Questions</a></p>
</div>
''' + foot()
        write(p["path"] + "index.html", c)


def privacy():
    body = head("Privacy note for the Mailroom waitlist", "What happens to the email address you leave on the Mailroom waitlist: what is kept, why, for how long, and your rights.", "/privacy/", legacy=True) + '''<div class="wrap narrow prose">
<p class="crumbs"><a href="/">Mailroom</a> / Privacy</p>
<span class="label">Privacy note · waitlist · 17 November 2026</span>
<h1>What happens to the address you leave</h1>
<p>This note covers the waitlist only. The full privacy policy for the Mailroom app will be published before anyone connects a mailbox.</p>
<h2>What is kept</h2>
<p>Your email address, and if you filled them in: your name, how many mailboxes you use and what you use today. Also the time you signed up. Your IP address is not stored; a one-way hash of it is kept to stop abuse and removed at the first signup after an hour.</p>
<h2>Why</h2>
<p>To email you about Mailroom's launch and an early place, which you agreed to by ticking the box. The answers help decide what to build first. Nothing else.</p>
<h2>Where, and who sees it</h2>
<p>In a file on the web server that hosts mailroom.studio, outside the public web folder. A copy of each signup is also emailed to the hello@mailroom.studio mailbox. Only Guy van Koolwijk reads it. It is not sold, shared or used for advertising, and this site sets no cookies and has no trackers.</p>
<h2>How long</h2>
<p>Until launch plus six months, or until you ask for it to be removed, whichever comes first.</p>
<h2>Your rights</h2>
<p>You can ask to see, correct or delete what is kept, or withdraw your consent, at any time: email <a href="mailto:privacy@mailroom.studio">privacy@mailroom.studio</a>. You can also complain to the Dutch data protection authority, the Autoriteit Persoonsgegevens.</p>
<h2>Who is responsible</h2>
<p>Guy van Koolwijk, the Netherlands.</p>
</div>
''' + foot(legacy=True)
    write("privacy/index.html", body)


def notfound():
    pages = [("/multiple-inboxes-one-view/", "The morning view"), ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"),
             (href("/project-pipeline-for-freelancers/"), "The pipeline"), (href("/lets-stay-in-contact/"), "The contact form"),
             ("/pricing/", "Pricing"), ("/faq/", "Questions and answers")]
    lis = "".join(f'<li><a href="{h}">{t}</a></li>' for h, t in pages if h)
    body = head("Page not found | Mailroom", "This page does not exist. Go to the Mailroom home page, or pick one of the pages below to find what you were looking for.", "/404.html", robots="noindex,follow").replace('<link rel="canonical" href="https://mailroom.studio/404.html">\n', "") + f'''<div class="wrap narrow prose">
<h1>Page not found</h1>
<p class="lead">That address does not exist, or it moved.</p>
<p><a class="btn" href="/">Go to the home page</a></p>
<p>Or try one of these:</p>
<ul>{lis}</ul>
</div>
''' + foot()
    write("404.html", body)


def indexable():
    return (["/", "/pricing/", "/faq/"] + [p["path"] for p in PAGES] + [p for p, on in LIVE.items() if on] + ["/privacy/"])


def sitemap_robots():
    x = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u in indexable():
        x += f"<url><loc>{BASE}{u}</loc><lastmod>{DATE}</lastmod></url>\n"
    write("sitemap.xml", x + "</urlset>\n")
    write("robots.txt", f"User-agent: *\nAllow: /\nDisallow: /join.php\nDisallow: /edit/\n\nSitemap: {BASE}/sitemap.xml\n")


OG = '''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
<rect width="1200" height="630" fill="#f8f9ff"/>
<g transform="translate(80 90) scale(2.2)"><rect x="1" y="1" width="24" height="24" rx="4" fill="none" stroke="#0f172a" stroke-width="1.5"/><path d="M5 9l8 5.5L21 9" fill="none" stroke="#2563eb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 17h6" stroke="#0f172a" stroke-width="1.5" stroke-linecap="round"/></g>
<text x="160" y="140" font-family="Helvetica,Arial,sans-serif" font-size="44" font-weight="700" fill="#0f172a">Mailroom</text>
<text x="80" y="300" font-family="Helvetica,Arial,sans-serif" font-size="68" font-weight="700" fill="#0f172a">Open one page each morning.</text>
<text x="80" y="385" font-family="Helvetica,Arial,sans-serif" font-size="68" font-weight="700" fill="#0f172a">Know who needs you.</text>
<text x="80" y="470" font-family="Helvetica,Arial,sans-serif" font-size="34" fill="#334155">Mail, people and projects on one page.</text>
<rect x="80" y="520" width="500" height="56" rx="6" fill="#2563eb"/>
<text x="110" y="558" font-family="Helvetica,Arial,sans-serif" font-size="26" font-weight="700" fill="#fff">EUR 50 once · mailroom.studio</text>
</svg>
'''
FAV = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 26 26"><rect x="1" y="1" width="24" height="24" rx="4" fill="#f8f9ff" stroke="#0f172a" stroke-width="1.5"/><path d="M5 9l8 5.5L21 9" fill="none" stroke="#2563eb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 17h6" stroke="#0f172a" stroke-width="1.5" stroke-linecap="round"/></svg>\n'

# Files to upload to the host. `backup-coming-soon/` is a private holding page: never uploaded.
UPLOAD_EXCLUDE = ("backup-coming-soon/", "edit/data/", "edit/setup-code.php", "private/")


def upload_list():
    out = []
    for dirpath, _dirs, files in os.walk(ROOT):
        for f in files:
            rel = os.path.relpath(os.path.join(dirpath, f), ROOT).replace(os.sep, "/")
            if not rel.startswith(UPLOAD_EXCLUDE) and f not in (".DS_Store", "Thumbs.db") and not f.endswith(("~", ".swp")):
                out.append(rel)
    open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "upload-list.txt"), "w").write("\n".join(sorted(out)) + "\n")


def build_pages():
    home(); pricing(); faq_page(); support_pages(); privacy(); notfound(); sitemap_robots()


if __name__ == "__main__":
    build_pages()
    write("og.svg", OG); write("favicon.svg", FAV)
    upload_list()
    print("built")
