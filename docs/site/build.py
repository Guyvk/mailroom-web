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
    "/project-pipeline-for-freelancers/": True,
    "/lets-stay-in-contact/": True,
    "/security/": True,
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
        "A draft only fills the reply box. You edit it, review it and send it yourself. In Settings you choose Mailroom's AI, which has a limit of 100 drafts a month, "
        "or your own AI, which has no monthly limit."),
     "ai_sent": ("What is sent to the AI?",
        "Only the newest message, with quoted history left out. Numbers, codes and other private details are removed first. "
        "A message that mentions passwords, codes or keys, or holds a card number, is not sent at all. "
        "With Mailroom's AI the text goes to Anthropic's API, which does not train on it. With your own AI (your own account at Anthropic or OpenAI, "
        "checked with them when you paste your key, kept encrypted and never shown again), it goes to your provider under your agreement with them. "
        "Mailroom does not store the message or the draft."),
     "stores": ("What does Mailroom store?",
        "Headers (who, when, subject) and a preview of at most 200 characters per message, never the full text. "
        "The full text is fetched from your mailbox when you open a message and is not stored. Mail details are deleted after 12 months. "
        "Your mailbox passwords are encrypted and never shown again. Backups are encrypted."),
     "hosting": ("Where is it hosted, and does the site track me?",
        HOSTING + " This website has no trackers, sets no cookies and shows no cookie banner."),
     "operator": ("Can the person who runs Mailroom read my mail?",
        "Not the full text, because it is not stored. But headers, previews, contacts and notes sit in the database, and technically the operator can see them. "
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
        "EUR 50 plus VAT, once. There is no monthly fee. Fair use means up to 5 mailboxes, 12 months of mail details kept and 100 AI drafts a month with Mailroom's AI."),
     "lifetime": ("What does lifetime mean?",
        "As long as Mailroom runs. If it ever closes, you get at least 90 days of notice and a full export of your data first."),
     "refund": ("Can I get a refund?",
        "Yes. Ask within 14 days of paying and you get your money back, no questions asked. Write to support@mailroom.studio."),
     "vat": ("Who do I buy from, and what about VAT?",
        "You buy from Mailroom by GvK, in Portugal. Stripe sells Mailroom to you as merchant of record and adds the VAT at checkout."),
     "fair": ("What is fair use?",
        "Three limits, in numbers: 5 mailboxes, 12 months of mail details kept, and 100 AI drafts a month with Mailroom's AI (there is no monthly limit if you use your own key). They keep one person's use within what a single payment can carry."),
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
<link rel="stylesheet" href="/assets/style.css?v=4">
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
    "people": "The CRM in Mailroom with a box headed 2 new people: two people who filled in the contact form, with Add and Dismiss buttons, and one flagged Might already be in your CRM.",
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
<li>With Mailroom's AI the text goes to Anthropic's API, which does not train on it. Mailroom stores nothing of it. Up to 100 drafts a month.</li>
<li>Or use your own AI: your own account at Anthropic or OpenAI. You paste your key, it is checked with them, kept encrypted and never shown again, and there is no monthly limit. What is sent then goes to your provider under your agreement with them.</li>
</ul>
</div></section>

<section id="privacy"><div class="wrap two">
<div>
<span class="label">Privacy</span>
<h2>Your mail stays in your mailbox</h2>
<p class="sub">Mailroom keeps headers and a preview of at most 200 characters, never the full text. The full text is fetched from your mailbox when you open a message. Mail details are deleted after 12 months.</p>
<p class="sub" style="margin-top:12px">{HOSTING} Your mailbox passwords are encrypted and never shown again, and backups are encrypted. This website has no trackers.</p>
<p class="sub" style="margin-top:12px"><b>What is not finished.</b> Today the person who runs Mailroom could technically see headers, previews, contacts and notes in the database. The policy is not to read customer mail. Encryption per person, which would end that, is being built. There is no date yet.</p>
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
<li>Optional AI reply drafts, with Mailroom's AI or your own key.</li>
<li>Export everything in one download, and delete everything, whenever you like.</li>
</ul>
<h2>Fair use, in numbers</h2>
<div class="grid3">
<div class="card"><span class="k">Mailboxes</span><h3>5</h3><p>Connect up to five mailboxes to one account.</p></div>
<div class="card"><span class="k">Mail kept</span><h3>12 months</h3><p>Headers and previews older than that are deleted.</p></div>
<div class="card"><span class="k">AI drafts</span><h3>100 a month</h3><p>With Mailroom's AI, if you switch AI drafts on and press the button. Use your own key and there is no monthly limit.</p></div>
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


# ---------------- the three guides (chunk 2 rewrote them; the Digest and CRM pillars are written below) ----------------
PAGES = [
 dict(path="/who-have-i-not-replied-to/",
  title="Who haven't I replied to? Emails waiting on you",
  desc="How to find the emails you have not answered yet, across Gmail, iCloud and other mailboxes, and how Mailroom's Needs you category keeps that list short.",
  h1="Who haven't I replied to?",
  lead="The honest answer is usually hiding in several inboxes. Here is how to see it in one list, by hand or with Mailroom.",
  faq=[("What counts as waiting on me?", "A conversation whose last message is from a person, from an address you have written to before, where you have not answered. Newsletters and other list mail do not count. You can also put a conversation there by hand."),
       ("Does it clear by itself?", "Yes. When you reply, from any app, the conversation leaves the list once Mailroom sees your answer. You can also press Handled on one that needs no reply, or Remind me to bring it back tomorrow or next week."),
       ("Can Mailroom list the people who owe me an answer?", "No. It lists mail you owe an answer to. To follow someone you are waiting for, use the stage Waiting on them on a pipeline card, or a reminder date on their contact card.")],
  body='''<h2>Why replies slip</h2>
<p>Mail that needs an answer sits between mail that does not: receipts, newsletters, notifications. Read-but-not-answered looks the same as read-and-done. With a second or third mailbox the gap grows, because nobody checks them all with the same care.</p>
<h2>The manual ways</h2>
<ul>
<li>Search each mailbox for conversations where the last message is not yours. Most mail apps cannot do this as one search across accounts.</li>
<li>Star or flag mail you mean to answer, then remember to look at the flags.</li>
<li>Keep a list somewhere else and copy items into it by hand.</li>
</ul>
<p>These work with one mailbox and a small volume. They fall apart with several, because each one depends on you doing a chore every day.</p>
<h2>How Needs you does it</h2>
<p>Mailroom connects to up to five mailboxes and builds one page, the Digest. Its first category, <b>Needs you</b>, holds the conversations whose last message is from a person, from an address you have written to before, and that you have not answered. A line at the top counts them, for example 7 threads need you. In Settings you choose how many days count as waiting.</p>
<p>When you answer in any mail app, the conversation leaves the list. If a message needs no reply, press <b>Handled</b>. If you cannot answer today, press <b>Remind me</b> and choose tomorrow or next week. Mailroom reads your mail without marking anything as read, and it sends nothing unless you write a reply and confirm it.</p>
<h2>What it does not do</h2>
<p>It lists the replies you owe. It does not list the people who owe <em>you</em> one. For those, put the person on a pipeline card in the stage Waiting on them, or set a reminder date on their contact card.</p>
<p>The whole morning view is explained in <a href="/multiple-inboxes-one-view/">multiple email accounts in one view</a>.</p>'''),
 dict(path="/email-follow-up-reminders/",
  title="Email follow-up reminders: Remind me, on the right day",
  desc="The two kinds of email follow-up, replies you owe and answers you wait for, and where Mailroom brings them back: Remind me, reminder dates and a morning mail.",
  h1="Email follow-up reminders",
  lead="A reminder is only useful if it comes back when you can act on it. Two different needs share the name.",
  faq=[("What is the difference between the two kinds of follow-up?", "One is owing: someone wrote to you and you have not answered. The other is chasing: you sent something and nobody answered. Mailroom helps you keep the first, and gives you dates to keep the second."),
       ("Does Mailroom send follow-ups for me?", "No. A reply goes out only when you write it and confirm it. The one exception is the optional welcome mail of the contact form, which you switch on yourself."),
       ("Where do my reminders show up?", "Remind me brings a mail back to your Digest on the day. Reminder dates on contacts and mail you put off gather in the Reminders column of your pipeline. An optional morning mail lists up to five people waiting longest.")],
  body='''<h2>Two kinds of follow-up</h2>
<ol>
<li><b>Owing.</b> Someone wrote to you, you could not answer right away, and now you need it to come back before you forget. This is the follow-up most freelancers lose.</li>
<li><b>Chasing.</b> You sent something and want a nudge if nobody answers in a few days.</li>
</ol>
<h2>What Mailroom gives you</h2>
<ul>
<li><b>Remind me on a mail.</b> On a row in Needs you, press Remind me and choose tomorrow or next week. The conversation leaves the Digest and comes back in the same place on that day.</li>
<li><b>A reminder date on a contact.</b> Set a day on a contact card, for example the day to follow up after a first meeting.</li>
<li><b>A next step and a date on a pipeline card.</b> Each card says what happens next and when.</li>
<li><b>The Reminders column.</b> The first column of your pipeline gathers your contact reminders and the mail you put off, in one place.</li>
<li><b>The morning mail.</b> On weekdays, at a time you choose, a short email lists up to five people who have waited on you longest. It is not sent when nobody is waiting, and you can switch it off.</li>
</ul>
<h2>Chasing someone else</h2>
<p>Mailroom does not notice when a person has not answered you. To keep track of that, put them on a pipeline card in the stage Waiting on them with a next-step date, or set a reminder date on their contact card. The date is your nudge. You write the message yourself.</p>
<h2>What it will not do</h2>
<p>It does not chase other people for you, and it sends nothing by itself. There is no scheduled sending and no bulk sending.</p>
<p>The Digest is described in <a href="/multiple-inboxes-one-view/">multiple email accounts in one view</a>, and the board in <a href="/project-pipeline-for-freelancers/">a project pipeline for freelancers</a>.</p>'''),
 dict(path="/email-for-freelancers/",
  title="Email management for freelancers | Mailroom",
  desc="Email management for freelancers and independents with two to five mailboxes: who needs you, who you know and what is next, in one place. EUR 50 once.",
  h1="Email management for freelancers",
  lead="Clients write to your business address, your personal address and the one you set up for that side project. A late reply costs work.",
  faq=[("Is Mailroom a CRM?", "A simple one. It keeps your contacts with notes and your projects on a board with a next step. It has no invoices, quotes, team sharing or deal values."),
       ("What does it cost?", "EUR 50 plus VAT, once. Fair use: 5 mailboxes, 12 months of mail details kept, 100 AI drafts a month with Mailroom's AI.")],
  body='''<h2>The freelancer problem</h2>
<p>A quote request lands in one mailbox while you are busy in another. By Friday it is five days old. Heavy CRMs are built for sales teams, so many freelancers keep a spreadsheet, or their memory.</p>
<h2>What a lighter tool does</h2>
<p>Mailroom is four small tools that share one account, beside the mail app you already use.</p>
<ul>
<li><b>One page for up to 5 mailboxes.</b> The Digest puts the people waiting on you first. <a href="/multiple-inboxes-one-view/">Multiple email accounts in one view</a> explains it.</li>
<li><b>Contacts that fill themselves.</b> A person becomes a contact after you have written to each other, and you add notes and reminders. See <a href="/simple-crm-for-freelancers/">a simple CRM for freelancers</a>.</li>
<li><b>A pipeline for your projects.</b> Press + Opp on a mail and it becomes a card with a next step and a date. See <a href="/project-pipeline-for-freelancers/">a project pipeline for freelancers</a>.</li>
<li><b>A form for the people you meet.</b> They type their details on their own phone and you approve them. See <a href="/lets-stay-in-contact/">the QR code contact form</a>.</li>
</ul>
<h2>You stay in charge of replies</h2>
<p>No reply goes out until you review it and confirm, and you have 10 seconds to undo. An AI draft is optional and off until you switch it on.</p>
<h2>What it is not</h2>
<p>It has no invoices or quotes, no team sharing, no email campaigns and no deal values. It is not a mail app either: you keep yours.</p>
<h2>Price</h2>
<p>EUR 50 plus VAT, once, no subscription. Fair use means up to 5 mailboxes, 12 months of mail details kept and 100 AI drafts a month with Mailroom's AI. <a href="/pricing/">All about the price</a>. For how your mail is treated, read <a href="/security/">privacy and security</a>.</p>'''),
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


# ---------------- the pillar pages and /security/ (chunk 2) ----------------
def pillar_page(path, title, desc, h1, crumb, label, lead, fig, sections, who, faq, more, editable=False):
    """One long page: breadcrumb, label, H1, two-sentence lead, a picture, H2 sections, who it is for, a FAQ with
    FAQPage data, links to neighbouring pages and the call to action. Section text is written below, per page."""
    if editable:
        EDITABLE[path.strip("/") + "/index.html"] = path.strip("/")
    crumbs = [(crumb, None)]
    secs = ""
    for sec in sections:
        h2, body = sec[0], sec[1]
        sid = f' id="{sec[2]}"' if len(sec) > 2 else ""
        secs += f"<h2{sid}>{h2}</h2>\n{body}\n"
    links = list(more) + [("/pricing/", "Pricing")]
    if path != "/security/":
        links.append(("/security/", "Privacy and security"))
    links.append(("/faq/", "All questions"))
    rel = " · ".join(f'<a href="{h}">{t}</a>' for h, t in links if h and h != path)
    body = head(title, desc, path, jsonld=[faqld(faq), crumb_ld([(crumb, path)])]) + f'''<div class="wrap narrow prose">
{crumbs_html(crumbs)}
<span class="label">{label}</span>
<h1>{E(h1)}</h1>
<p class="lead">{lead}</p>
{fig}
{secs}<h2>Who this is for</h2>
{who}
<h2>Questions</h2>
<div class="faq">{faq_html(faq)}</div>
{cta_box()}
<p class="related">Keep reading: {rel}</p>
</div>
''' + foot()
    write(path + "index.html", body)


# ---- A. the Digest ----
def digest_page():
    sections = [
     ("One page for up to five mailboxes", '''<p>You connect each mailbox once. After that the Digest lists the mail of all of them together. Every row shows which mailbox the message came in on, who it is from, the subject and a short preview. Click a row to read the message. Mailroom fetches the full text from your mailbox at that moment and does not keep it.</p>
<p>What Mailroom does keep is the header (who, when, subject) and a preview of at most 200 characters, for 12 months. It sits beside your mail app, not instead of it. You keep reading and writing mail where you do now, and the Digest is the page you open first to see who needs you.</p>'''),
     ("What Needs you means", '''<p>Needs you is the first category and the one that matters. A conversation is there when its last message is from a person (not list mail), from an address you have written to before, and you have not answered. You can also put a conversation there by hand. A line at the top counts them, for example <b>7 threads need you</b>. In Settings you choose how many days count as waiting.</p>
<p>Needs you is about mail you owe an answer to. Mailroom does not keep a list of the people who owe you one. To keep track of someone you are waiting for, put them on a card in the stage Waiting on them, or set a reminder date on their contact card. <a href="/project-pipeline-for-freelancers/">The pipeline</a> covers the first.</p>'''),
     ("Seven categories to start with, and up to 30 of your own", '''<p>The Digest starts with these:</p>
<ul>
<li><b>Needs you</b>: people waiting on an answer.</li>
<li><b>Money &amp; admin</b>: payments, invoices, tax and benefits.</li>
<li><b>Security &amp; account alerts</b>: logins, two-factor changes and warnings.</li>
<li><b>Events &amp; invitations</b>: invitations and mail from event platforms.</li>
<li><b>People</b>: mail from people that does not wait on a reply.</li>
<li><b>Newsletters &amp; reading</b>: subscribed newsletters and other list mail.</li>
<li><b>Not classified</b>: everything no rule matched, so the gap stays visible.</li>
</ul>
<p>Needs you and Not classified stay. All the others you can rename, recolour, reorder, delete or add to, up to 30 categories and 300 rules in all. A rule is plain text you type: a sender, a domain, words in the subject or preview, the mailbox, list mail or a contact tag. There are no regular expressions to learn, and every change can be undone.</p>
<p>If a message is in the wrong place, press <b>Wrong bucket?</b> on its row and choose the right category. That moves the sender there and teaches Mailroom where it belongs. A <a href="/#packs">starter pack</a> adds categories for your kind of work, and you can undo the pack.</p>'''),
     ("What you can do on a row", '''<ul>
<li><b>+ CRM</b> opens the sender's card in your <a href="/simple-crm-for-freelancers/">CRM</a>, and the button reads CRM once they are a contact. Nobody is added from a single message: a person becomes a contact after you have written to each other.</li>
<li><b>Mail</b> opens the message on its own page.</li>
<li><b>Remind me</b> takes a conversation out of the Digest until tomorrow or next week, and it comes back in the same place.</li>
<li><b>+ Opp</b> starts a card on your pipeline from the mail.</li>
<li><b>Wrong bucket?</b> moves the sender to another category.</li>
<li><b>Handled</b> means it is done, and it leaves your Digest. Your mailbox is not changed.</li>
</ul>
<p>Remind me and Handled show on the rows in Needs you.</p>'''),
     ("Replying, with a review and 10 seconds to undo", '''<ol class="steps">
<li><b>Write.</b> Open a message and type in the reply box. It offers quick openings to start from.</li>
<li><b>Review.</b> The review page shows the whole message, the mailbox it goes from and every recipient.</li>
<li><b>Confirm.</b> Tick the box and press Send.</li>
<li><b>Undo, if you want.</b> For 10 seconds you can take it back. After that it goes out through your own mailbox's mail server, and a copy lands in your Sent folder.</li>
</ol>
<p>A reply goes to the person who wrote to you, at their Reply-To address or else their From address. You can untick people on Cc. You cannot add anyone. There is no bulk sending and no scheduled sending. If you switched on <a href="/security/#ai">AI drafts</a>, a draft only fills the reply box. You still review and send it yourself.</p>'''),
     ("Remind me and the morning mail", '''<p>Remind me is for mail you cannot answer yet. Press it, choose tomorrow or next week, and the conversation leaves the Digest and comes back on that day. A reminder date on a contact card and the mail you put off also gather in the Reminders column of your pipeline.</p>
<p>The morning mail is a short email on weekdays, at the time you choose, with up to five people who have waited on you longest and a link to each. Nothing is sent when nobody is waiting. You can switch it off in Settings or with one click in the mail itself.</p>'''),
     ("A unified inbox or a morning page", '''<p>A unified inbox combines your accounts so you can read everything in one list. It is a good tool when you want to read all your mail in one place. The mail is unchanged, so you still sort it, and the work of remembering what needs an answer stays with you.</p>
<p>A morning page leaves the reading to your mail app and answers one question: who needs me? Mailroom is a morning page. If you are happy with your mail app but replies get lost between accounts, that is the lighter fix. You can use both, and Mailroom does not mind which app you answer from.</p>'''),
     ("Which mailboxes connect, and how", '''<ul>
<li><b>Gmail, iCloud, Yahoo and Fastmail</b> connect with an app password: a separate password you create in your provider's account settings and can revoke at any time.</li>
<li><b>Any other provider or your own domain</b> connects by IMAP and SMTP.</li>
<li><b>Outlook, Hotmail and Microsoft 365</b> mailboxes: sign-in is being set up and is not ready yet.</li>
<li>There is no Google sign-in for mail. Up to 5 mailboxes per account.</li>
</ul>
<p>Mailroom only reads. It opens your folders read-only and fetches messages without marking them as read. It never moves, labels, deletes or archives anything. It writes only three things: a reply you confirmed, its copy in your Sent folder, and the welcome mail of the <a href="/lets-stay-in-contact/">contact form</a> if you switch that on. If one mailbox has a problem, the others carry on. <a href="/security/">Privacy and security</a> has the rest.</p>'''),
    ]
    who = ('<p>You run two to five mailboxes, for example a studio address, a personal one and one for a project, and mail that needs an answer gets lost between them. '
           'If you have one mailbox and little mail, your mail app already does this well and you do not need Mailroom.</p>')
    faq = [("Can I see all my email accounts in one place?",
            "Yes, up to five. The Digest lists the mail of all your connected mailboxes on one page, sorted into categories, and each row says which mailbox it came in on."),
           ("Is Mailroom a unified inbox?",
            "No. A unified inbox is for reading all your mail in one list. Mailroom is a morning page that answers who needs you, and you keep your mail app for reading and writing."),
           ("What if a message lands in the wrong category?",
            "Press Wrong bucket? on its row and choose the right one. Mailroom moves that sender and learns from it. You can also write your own rules, and every change can be undone."),
           ("Does Mailroom mark my mail as read?",
            "No. It opens your folders read-only and fetches messages without setting the read flag. It never moves, labels, deletes or archives mail."),
           ("Does it work with Outlook and Microsoft 365?",
            "Not yet. Sign-in for Outlook, Hotmail and Microsoft 365 mailboxes is being set up and is not ready. Gmail, iCloud, Yahoo, Fastmail and any provider with IMAP and SMTP work now.")]
    pillar_page("/multiple-inboxes-one-view/", "Multiple email accounts in one view | Mailroom",
        "See up to five mailboxes on one page, sorted into your own categories, with the mail that needs you first. Mailroom only reads. EUR 50 once, no subscription.",
        "Multiple email accounts in one view", "Several inboxes, one view", "The morning view",
        "Mailroom reads up to five of your mailboxes and puts them on one page, the Digest, sorted into categories you can change. The mail from people who are waiting on you comes first.",
        shot("digest"), sections, who, faq,
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"),
         ("/who-have-i-not-replied-to/", "Who haven't I replied to?"), ("/email-follow-up-reminders/", "Follow-up reminders"),
         ("/email-for-freelancers/", "Email for freelancers")], editable=True)


# ---- B. the CRM ----
def crm_page():
    sections = [
     ("Contacts that come from real conversations", '''<p>A person becomes a contact after a real two-way exchange: they wrote and you answered, or the reverse. Newsletters, no-reply addresses, mailing lists and automatic senders never do, so the list holds people, not noise. You can also add someone by hand with <b>+ New contact</b>. Nothing is saved until you press Save, and Mailroom refuses an address that already belongs to a contact.</p>
<p>If someone is in the list who should not be, press <b>Not a contact</b>. They are hidden, Mailroom stops adding their addresses, and you can bring them back later. The small tick on a card, <b>confirmed</b>, is yours alone: Mailroom never sets it, not from your mail and not from an import.</p>'''),
     ("What a card holds", '''<p>A card holds what you can see and edit: name, more than one email address, job title, company, location, kind of contact, phone, web links, tags, fields of your own, notes and a reminder date. Mailroom adds only dates and counts, such as when you first and last wrote. It never stores message text on a card. The card also lists your conversations with that person and the pipeline card linked to them.</p>
''' + shot("crm-contact")),
     ("Tags and fields of your own", '''<p>Tags are your own labels, in colours: a client, a beat, a city, a stage of friendship. You can have up to 100, with names up to 40 characters. Rename, recolour, merge or delete a tag whenever you like. Beside tags you can add up to 10 custom fields. Each one is text, a date, a link, a phone number or a choice. Every change to tags and fields can be undone. <a href="/#packs">Starter packs</a> bring tags that fit your trade.</p>
<p>The list has a search box, and you can sort it and filter it by discipline.</p>'''),
     ("Reminders and new people", '''<p>Set a reminder date on any card. It shows in the Reminders column of your <a href="/project-pipeline-for-freelancers/">pipeline</a>, so the people you meant to call do not disappear. People you meet in person arrive through the <a href="/lets-stay-in-contact/">contact form</a> as New people at the top of the CRM, and nothing is added until you press Add.</p>'''),
     ("Import your contacts, step by step", '''<p>Bring people in from the places they already live. You get a preview first, and nothing is saved until you press Import.</p>
<ol class="steps">
<li><b>Choose a source.</b> A CSV or Excel file (.xlsx, up to 5 MB and 5,000 rows), a vCard (.vcf) from your phone, Mac, Google or Outlook, a pasted list, or a contacts account over CardDAV (iCloud, Fastmail, Nextcloud or your own server, read-only).</li>
<li><b>Read the preview.</b> It shows what would be added or filled in, before anything is saved.</li>
<li><b>Tick what to replace.</b> Nothing you already wrote is overwritten unless you tick that field.</li>
<li><b>Press Import.</b> Every imported contact carries a note, Imported from the source and the date.</li>
<li><b>Change your mind.</b> For 30 days you can undo the whole import. It removes exactly what it created and puts back what it filled. Anything you edited since is kept and listed.</li>
</ol>
<p>People are matched by email address only, and any address of a contact counts. A match on name alone is never merged by itself. It goes to a list called might be the same person, and the default is to keep both. A contact you hid is not brought back.</p>
<p>Mailroom recognises the export files of Google Contacts, Outlook, LinkedIn connections, HubSpot and Pipedrive. It does not connect to those services. You bring their export file. Files are read in memory and not stored, the rows wait for at most an hour, and you can make up to 10 imports a day.</p>'''),
     ("Merge, hide and export", '''<p>Two cards for one person? Merge them, and undo within 30 seconds. Your contacts can leave at any time as CSV or vCard, and one download holds all your data, with contacts as vCard, CSV and JSON. You can delete everything from inside the app.</p>'''),
     ("What it is not", '''<ul class="ticks nope">
<li>No team sharing. It is for one person.</li>
<li>No email campaigns and no bulk sending.</li>
<li>No data fetched about people from outside sources.</li>
<li>No deal values or forecasts.</li>
<li>No invoices, quotes or contracts.</li>
</ul>
<p>If you need those, this is not the tool. If you need to remember who someone is and when to write to them, it is.</p>'''),
    ]
    who = ('<p>You work for yourself and the people you deal with are your business: clients, bookers, editors, collaborators, press. '
           'You want a card for each of them that mostly fills itself, without a sales team\'s software or a monthly fee.</p>')
    faq = [("Is Mailroom a CRM?",
            "A simple one, for one person. It keeps contacts with tags, fields of your own, notes and reminders, and a pipeline for your projects. It has no team sharing, campaigns, outside data, deal values, invoices or contracts."),
           ("Do I have to type in everyone?",
            "No. A person becomes a contact after a real two-way exchange in your mail. You can also import a list, add someone by hand or let people type their own details through your contact form."),
           ("Can I import contacts from Google, Outlook, LinkedIn, HubSpot or Pipedrive?",
            "Yes, with their export file. Mailroom recognises those files but does not connect to those services. You see a preview first, and you can undo the whole import for 30 days."),
           ("Will an import overwrite what I already have?",
            "Not unless you tick it. People are matched by email address only, a match on name alone keeps both, and nothing you wrote is replaced unless you tick that field."),
           ("Can I take my contacts with me?",
            "Yes. Export contacts as CSV or vCard, or download everything in one file. You can also delete everything from inside the app, and backups are gone after 30 days.")]
    pillar_page("/simple-crm-for-freelancers/", "A simple CRM for freelancers | Mailroom",
        "A simple CRM for freelancers: contacts built from your real mail, tags, notes, reminders and a careful import with undo. EUR 50 once, plus VAT.",
        "A simple CRM for freelancers", "A simple CRM for freelancers", "CRM",
        "Mailroom keeps a card for every person you have really been in touch with, and fills most of them in from your mail. It is made for one person: no team, no campaigns, no deals to forecast.",
        shot("crm-list"), sections, who, faq,
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"),
         ("/lets-stay-in-contact/", "A QR code contact form"), ("/email-for-freelancers/", "Email for freelancers")], editable=True)


# ---- C. the pipeline ----
def pipeline_page():
    sections = [
     ("Boards, stages and outcomes that you name", '''<p>A board is a row of stages that a piece of work moves through. You can have up to 10 boards, one for client work, say, one for gigs and one for a funding round. Each board has 2 to 12 stages that you name. The last stage is the final one, and only that stage has outcomes: 1 to 6 of them, such as Won, Lost or Not now.</p>
<p>Your first board starts as <b>Open, Talking, Waiting on them, Active</b> and <b>Closed</b>, with Won, Lost and Not now as the outcomes. Rename any of it. Mailroom will not let a card be stranded: a stage or outcome that still holds a card cannot be removed, only an empty board can be deleted, and you cannot delete your last board.</p>'''),
     ("What a card holds", '''<p>A card is one piece of work that might happen, or is happening. It has a title, a person, an organisation, a discipline, a next step, a date and notes. It links to the contact and to the conversations about it, and Mailroom reads the headers of those conversations from the mail it already keeps. It stores no message text on the card.</p>
<p>When a piece of work is over you can archive the card. It leaves the board but stays on the contact's card, with its notes.</p>'''),
     ("Start a card from a mail", '''<p>Press <b>+ Opp</b> on a row in the <a href="/multiple-inboxes-one-view/">Digest</a> and the mail becomes a card on your board. Then add the next step and the day it is due.</p>'''),
     ("The Reminders column", '''<p>The first column of the board is not a stage. It is Reminders: your contact reminders and the mail you put off with Remind me, collected in one place.</p>'''),
     ("Colours for your kinds of work", '''<p>A card has a discipline, one word that you pick from your own tags. It colours the card and lets you filter the board, so a board with gigs, teaching and design work reads at a glance. If you rename a tag, the cards that use it follow.</p>'''),
     ("On a computer and on a phone", '''<p>On a computer you drag cards from stage to stage. On a phone you get a list instead, and each card has a <b>Move to</b> button. A card in the final stage carries an outcome such as Won or Lost. Every change can be undone: an edit, a move, an archive, even deleting a card. Moving a card to another board puts it in the stage in the same position, and that can be undone too.</p>'''),
     ("Starter packs bring a board in your words", '''<p>Mailroom has nine starter packs: Academic, Consultant or coach, Music &amp; creative, Home &amp; family, Founder fundraising, Job search, Non-profit or community, PR or agency, and Trade or small shop. A pack adds categories, tags and a board with stages in that trade's words. You see what it adds before you accept, and one press undoes it.</p>'''),
     ("What it is not", '''<ul class="ticks nope">
<li>No automations. Moving a card never sends, schedules or changes any mail.</li>
<li>No time tracking.</li>
<li>No invoicing and no deal values or forecasts.</li>
<li>No client portal.</li>
</ul>
<p>It is a board for what happens next, not for what it is worth.</p>'''),
    ]
    who = ('<p>You have a handful of pieces of work in play at once, such as proposals, bookings, commissions or applications, and you want to see each one with its next step. '
           'If you track hundreds of deals with a team, this is too small for you on purpose.</p>')
    faq = [("What is the pipeline for?",
            "To follow work from the first mail to the end. A card has a title, a person, an organisation, a discipline, a next step, a date and notes, and you move it from stage to stage."),
           ("Can I rename the stages?",
            "Yes. You can have up to 10 boards with 2 to 12 stages each, all named by you. The first board starts as Open, Talking, Waiting on them, Active and Closed, with Won, Lost and Not now as outcomes."),
           ("How do I start a card?",
            "Press + Opp on a mail in your Digest. It becomes a card on your board, and you add a next step and a date."),
           ("Can I use the pipeline on my phone?",
            "Yes. On a phone you get a list instead of columns, and each card has a Move to button. Every change can be undone."),
           ("Does the pipeline track money?",
            "No. There are no deal values, forecasts, invoices, automations, time tracking or client portal.")]
    pillar_page("/project-pipeline-for-freelancers/", "Project pipeline for freelancers | Mailroom",
        "A simple project pipeline for freelancers: boards and stages you name, cards started from a mail, a Reminders column and undo. EUR 50 once, plus VAT.",
        "A project pipeline for freelancers", "A project pipeline for freelancers", "Pipeline",
        "Press + Opp on a mail and it becomes a card on a board, with a person, a next step and a date. The board shows what is waiting, what is moving and what is done, and it is made for one person.",
        shot("pipeline"), sections, who, faq,
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"),
         ("/lets-stay-in-contact/", "A QR code contact form"), ("/email-for-freelancers/", "Email for freelancers")])


# ---- D. the contact form ----
def form_page():
    sections = [
     ("The moment", '''<p>You meet someone after a gig. Or at a conference, at a market stall, in a meeting. They would like to stay in touch. You hold out your phone, or you let them scan the QR code. They type their name and how to reach them, on their own phone, and press Send. That is all they do.</p>
<p>Later, at your desk, their details are waiting in your CRM. You never typed them, and you do not have to read a smudged business card.</p>'''),
     ("Switch it on", '''<p>Open Settings, then Let's stay in contact. The form is off until you switch it on. First you type the name people will see, up to 60 characters, and if you like one line to say hello. When you save, you get your private link and a QR code, and a button that opens the form on your phone.</p>
<p>The guest sees only that name and that line, and nothing else about you or your account.</p>'''),
     ("The private link and the QR code", '''<p>Your link is <code>/hi/</code> followed by 32 random characters. Mailroom stores it encrypted, so you can see it again, and anyone who has it can send you their details. If it ends up where it should not, press <b>Make a new link</b>. The old link stops working at once. Switching the form off and on again also makes a fresh link.</p>
<p>The QR code is made on Mailroom's own server. No QR service sees your link. The form has limits against abuse: a hidden trap field for bots, and a cap on how fast details can come in.</p>'''),
     ("What the guest types", '''<p>A name, and an email address or a phone number. Optionally a company, a role and a note. Phone numbers take a country, and Mailroom cleans them up. The last question is <i>When shall we catch up?</i> with the choices Next week, In a month, In 3 months and No rush, or a day picked up to three years ahead. Nothing else is asked.</p>'''),
     ("Where it lands: New people", '''<p>The details arrive at the top of your CRM as <b>New people</b>, and the CRM tab shows how many are waiting. Mailroom checks whether the person might already be there, by email address, phone number or full name. If so, you see <b>Might already be in your CRM</b> beside the entry.</p>
<ul>
<li><b>Add</b> makes a contact. Their catch-up day becomes the contact's reminder date, and their note goes into the notes.</li>
<li><b>Merge into them</b> fills only the empty fields of the contact who is already there and adds the new address and note.</li>
<li><b>Not the same person</b> keeps the two apart.</li>
<li><b>Dismiss</b> clears an entry you do not want to keep.</li>
</ul>
<p>Each of these can be undone. Nothing is added unless you press, with one exception you choose yourself: <b>Add new people straight away</b>, off until you switch it on. Even then a possible duplicate always waits for you, and no more than 50 people a day are added this way.</p>
''' + shot("people")),
     ("The catch-up day is a reminder", '''<p>If the guest picked a day, the contact you add gets it as an ordinary reminder date. It shows on the card and in the Reminders column of your <a href="/project-pipeline-for-freelancers/">pipeline</a>, next to the other people you meant to write to.</p>'''),
     ("An optional welcome mail", '''<p>You can have Mailroom send a short welcome to each new person. It is off until you switch it on in Settings, under Welcome mail, and switching on needs a subject, a message and one of your mailboxes that can send. You write both texts yourself, up to 150 characters for the subject and 3,000 for the message, with your own links. <code>{first_name}</code> is replaced by the guest's first word when it looks like a name, and by the word "there" when it does not. You see a preview first.</p>
<ul>
<li>It goes from your own mailbox, to the one address the person typed, with no Cc and no attachments.</li>
<li>It goes once per address, ever. Filling in the form again sends nothing more.</li>
<li>At most 30 a day. Above that, entries are kept and no mail is sent.</li>
<li>It waits in the same 10-second undo window as a reply, and a copy lands in your Sent folder.</li>
</ul>
<p>This is the only mail Mailroom sends without you pressing Send. You allowed it by switching it on.</p>'''),
     ("What the guest can count on", '''<ul>
<li>The page shows only your name and your line. Nothing else about you.</li>
<li>It tells them that what they type goes only to you.</li>
<li>Mailroom stores what they typed and nothing about them: no IP address or other trace is kept with the entry.</li>
<li>The page is hidden from search engines.</li>
<li>If you do nothing with an entry, it is deleted after 90 days. An entry you dismiss is deleted after 30 days.</li>
</ul>'''),
     ("What it is not", '''<ul class="ticks nope">
<li>It is a form, not a digital business card. There is no card to share and no profile page.</li>
<li>There is no NFC. You show the QR code or send the link.</li>
<li>It is not a mailing list. Nobody is added to anything or mailed, except the one optional welcome.</li>
</ul>'''),
    ]
    who = ('<p>You meet people in person and want to follow up: musicians and photographers after a job, consultants at a conference, anyone with a market stall or a stand. '
           'If you never meet anyone new face to face, you will not need it.</p>')
    faq = [("What is Let's stay in contact?",
            "A form for the people you meet. You get a private link and a QR code, the other person types their details on their own phone, and the details wait in your CRM for you."),
           ("Is it a digital business card?",
            "No. It is a form. There is no card or profile page, and there is no NFC."),
           ("What if someone is already in my CRM?",
            "Mailroom compares email address, phone number and full name, and says Might already be in your CRM. You choose Add, Merge into them, Not the same person or Dismiss. A possible duplicate always waits for you."),
           ("Can someone who has the link cause trouble?",
            "The form has a trap field for bots and limits on how fast details can come in, and nothing is added to your CRM without your press unless you switched that on. If the link spreads, press Make a new link and the old one stops working."),
           ("Does the welcome mail go to everyone?",
            "Only if you switched it on. It goes once per address, ever, from your own mailbox, at most 30 a day, to the one address the person typed."),
           ("How long are the details kept?",
            "Entries you do not collect are deleted after 90 days, and dismissed entries after 30 days. Once you press Add, the details are a contact in your CRM, which you control.")]
    pillar_page("/lets-stay-in-contact/", "QR code contact form for freelancers | Mailroom",
        "A QR code contact form: people you meet type their own details on their phone and they arrive in your CRM for you to approve. Part of Mailroom, EUR 50 once.",
        "A QR code contact form for the people you meet", "Let's stay in contact", "Contact form",
        "After a gig, at a conference or at a market stall, you hold out your phone or show the QR code. The other person types their own details, and they land in your CRM for you to approve.",
        shot_phone("form"), sections, who, faq,
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"),
         ("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/email-for-freelancers/", "Email for freelancers")])


# ---- E. privacy and security, in plain words ----
OPERATOR = ("Today the person who runs Mailroom could technically see headers, previews, contacts and notes in the database. "
            "The policy is not to read customer mail. Encryption per person, which would end that, is being built. There is no date yet.")


def security_page():
    fig = '''<figure class="facts"><div class="cols">
<div class="col"><h3>Mailroom keeps</h3><ul>
<li>Headers: who, when, subject.</li>
<li>A preview of at most 200 characters per message, for 12 months.</li>
<li>Your contacts, notes, projects, categories and settings.</li>
<li>Your mailbox passwords, encrypted.</li>
<li>What a guest typed on your contact form, until you act on it.</li>
</ul></div>
<div class="col"><h3>Mailroom does not keep</h3><ul>
<li>The full text of any message. It is fetched from your mailbox when you open it.</li>
<li>The messages or drafts used for AI drafts.</li>
<li>Your card number. You enter it at Stripe.</li>
<li>An IP address or other trace of a guest, with their form entry.</li>
<li>The content of a reply, once it has been sent.</li>
</ul></div>
</div><figcaption>What Mailroom stores about you, and what it does not.</figcaption></figure>'''
    sections = [
     ("What Mailroom can do in your mailbox", '''<p>It reads. It opens your folders read-only and fetches messages without marking them as read. It never moves, labels, deletes or archives anything, and it does not create or rename folders.</p>
<p>It writes only three things, and only from one place in the code:</p>
<ol>
<li>A reply you wrote and confirmed, sent through your mailbox's own mail server.</li>
<li>One copy of that reply, saved in your Sent folder after it went out.</li>
<li>The welcome mail of the contact form, if you switched that on. See below.</li>
</ol>
<p>There is no mark as read, no drafts folder, no archive. Each of these rules has its own automated test, and adding a fourth write would be a decision for the owner, not a quiet change.</p>'''),
     ("How you connect", '''<p>Gmail, iCloud, Yahoo and Fastmail connect with an app password: a separate password that you make in your provider's account settings and can revoke there at any time. Revoking it ends Mailroom's access at once. Other providers and your own domain connect by IMAP and SMTP. Sign-in for Outlook and Microsoft 365 is being set up and is not ready.</p>
<p>Mailroom stores your mailbox password encrypted with AES-GCM. The app never shows it again. Its pages say only that a password is set and how many characters it has, and an empty password box when you edit a mailbox means keep the old one. The password is decrypted on the server only when Mailroom checks your mail, tests a connection or sends a reply you confirmed. Because the server has to log in for you, it holds the key it needs to do that.</p>
<p>You sign in to Mailroom itself with a link sent to your email. Each link works once and expires after 15 minutes. There is no Mailroom password to forget or leak.</p>'''),
     ("What is stored, and what is not", '''<p>Mailroom stores headers and a preview of at most 200 characters, never the full text. When you open a message, the full text is fetched live from your mailbox and shown to you, not saved. Mail details are deleted after 12 months.</p>
<p>Mailroom's logs hold ids, counts and the names of error types. They never hold a subject, a message, an address or a password. Every record in the database belongs to one account, and every page reads only the records of the account that is signed in. Asking for someone else's page gets a plain not found.</p>'''),
     ("Where your data lives", '''<p>''' + HOSTING + '''</p>
<p>Backups are encrypted. They are kept for 30 days, so after you delete everything your data is gone from the backups within 30 days.</p>'''),
     ("What is not finished", '''<div class="callout"><p><b>This is the honest part.</b> ''' + OPERATOR + '''</p>
<p>Your mailbox passwords are encrypted in the database, but the server holds the key it needs to use them. If that is a deal-breaker for you, it is better to know now.</p></div>''', "not-finished"),
     ("Sending safeguards", '''<p>Nothing is sent without you, with one exception that you switch on yourself.</p>
<ul>
<li>A reply goes to the person who wrote to you. No form field can set or add a recipient, and you can only untick people on Cc.</li>
<li>You see a review page with the whole message, the mailbox it goes from and every recipient. You tick a box and press Send.</li>
<li>You then have 10 seconds to undo. A reply goes out at most once. If a crash happens mid-send, the reply is marked uncertain and is never retried, so it is never sent twice.</li>
<li>There is no bulk sending and no scheduled sending.</li>
<li>The exception is the welcome mail of the contact form. It is off until you switch it on, it goes to one address, once per address, and at most 30 a day.</li>
<li>When a message has gone out, its text, subject and recipients are wiped. Mailroom keeps only the status, the times and a count.</li>
</ul>'''),
     ("AI drafts", '''<p>AI is optional and does one thing: it writes a first draft in the reply box. It is off until you switch it on in Settings, under AI drafts. It runs only when you press the button. Only the newest message is used, with the quoted history left out, and numbers, codes and other private details are removed first. A message that mentions passwords, codes or keys, or that holds a card number, is not sent at all. A draft is never sent as mail by itself: you still review it and press Send. Mailroom stores neither the message nor the draft.</p>
<p>You choose where the text goes:</p>
<ul>
<li><b>Mailroom's AI</b>: up to 100 drafts a month. The text goes to Anthropic's API, which does not train on it.</li>
<li><b>Your own AI</b>: your own account at Anthropic or OpenAI. You paste your key, it is checked with them, kept encrypted and never shown again. There is no monthly limit. What is sent then goes to your provider, under your agreement with them. If your key fails you are told, and Mailroom's AI is never used instead.</li>
</ul>''', "ai"),
     ("The contact form and the people who fill it in", '''<p>The form is off until you switch it on. A guest sees only your name and your line. Mailroom stores what they typed and no trace of the guest, keeps uncollected entries for 90 days at most and nothing is added to your CRM without your press, unless you switched on adding straight away. <a href="/lets-stay-in-contact/">The contact form</a> has the details.</p>'''),
     ("Your way out", '''<p>Everything can leave, and everything can be deleted, from inside the app.</p>
<ul>
<li><b>Export:</b> one zip with your contacts (vCard, CSV, JSON), projects (CSV, JSON), boards, categories, tags, custom fields, reminders, settings and the entries from your contact form.</li>
<li><b>Delete everything:</b> your account and all its data go, and backups are gone after 30 days.</li>
<li><b>If Mailroom ever closes:</b> at least 90 days of notice and a full export before anything is deleted.</li>
</ul>'''),
     ("Payment", '''<p>Stripe sells Mailroom to you as merchant of record and adds the VAT at checkout. You enter your card at Stripe, not at Mailroom. Mailroom is told that an order is paid and never sees your card number. If you delete your account, the email on your order is blanked and only the order number, amount and status are kept for accounting.</p>'''),
     ("This website", '''<p>This website has no trackers, sets no cookies, shows no cookie banner and loads nothing from other domains. The waitlist stores what the <a href="/privacy/">waitlist privacy note</a> says, and nothing else.</p>'''),
     ("Who is behind it", '''<p>Mailroom is sold by Mailroom by GvK, in Portugal. It is made and run by one person, Guy van Koolwijk. Write to <a href="mailto:support@mailroom.studio">support@mailroom.studio</a>. The legal texts are separate from this page: the <a href="/privacy/">privacy note for this website</a> and the <a href="https://app.mailroom.studio/privacy">privacy policy of the app</a>.</p>
<p>Last checked 20 November 2026.</p>'''),
    ]
    who = ('<p>You are deciding whether to connect your mail to a service run by one person, and you want the facts without the marketing. '
           'Read the part called What is not finished first, because it is the part most pages leave out.</p>')
    faq = [("Can the person who runs Mailroom read my mail?",
            "Not the full text, because it is not stored. But headers, previews, contacts and notes sit in the database, and technically the operator can see them. The policy is not to read customer mail. Encryption per person, which would end that, is being built. There is no date yet."),
           ("What can Mailroom do in my mailbox?",
            "It reads, without marking anything as read. It never moves, labels, deletes or archives. It writes only a reply you confirmed, its copy in your Sent folder and, if you switch it on, the welcome mail of the contact form."),
           ("What is an app password, and can I take it back?",
            "It is a separate password that your mail provider lets you make for one app. You can revoke it in your provider's settings at any time, and Mailroom's access ends at once. Mailroom stores it encrypted and never shows it again."),
           ("Where is my data, and for how long?",
            HOSTING + " Mail details are deleted after 12 months, and backups are encrypted and kept for 30 days."),
           ("How do I leave and take my data with me?",
            "Download everything in one zip from inside the app, and delete everything when you are ready. Backups are gone after 30 days.")]
    pillar_page("/security/", "Mailroom privacy and security, in plain words",
        "What Mailroom can do in your mailbox, what it stores, where it lives and what is not finished yet, written for people deciding whether to connect their mail.",
        "Mailroom privacy and security, in plain words", "Privacy and security", "Privacy and security",
        "This page is for you if you are deciding whether to connect your mail. It says what Mailroom can do in your mailbox, what it keeps, where it lives and what is still not finished.",
        fig, sections, who, faq,
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"),
         ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"), ("/lets-stay-in-contact/", "A QR code contact form"),
         ("/privacy/", "Waitlist privacy note")])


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
    return (["/", "/pricing/", "/faq/", "/multiple-inboxes-one-view/", "/simple-crm-for-freelancers/"] + [p["path"] for p in PAGES] + [p for p, on in LIVE.items() if on] + ["/privacy/"])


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
    home(); pricing(); faq_page(); support_pages(); digest_page(); crm_page(); pipeline_page(); form_page(); security_page(); privacy(); notfound(); sitemap_robots()


if __name__ == "__main__":
    build_pages()
    write("og.svg", OG); write("favicon.svg", FAV)
    upload_list()
    print("built")
