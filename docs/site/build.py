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
# Cloudflare Web Analytics (Guy 13 Dec 2026): cookieless visit counts, dashboard at dash.cloudflare.com > Web analytics >
# mailroom.studio. The token is public by design (it only says which site the counts belong to).
CF_BEACON_TOKEN = "d4ee23b8f2f4415abf12cb6f8fa44996"
ANALYTICS = ("<!-- Cloudflare Web Analytics --><script type='module' src='https://static.cloudflareinsights.com/beacon.min.js' "
             "data-cf-beacon='{\"token\": \"%s\"}'></script><!-- End Cloudflare Web Analytics -->\n" % CF_BEACON_TOKEN)
# One sentence for every place the site talks about tracking, so the claims stay true and the same.
ANALYTICS_NOTE = ("This website sets no cookies and shows no cookie banner. It counts visits with Cloudflare Web Analytics, "
                  "which sets no cookies, stores no IP addresses and does not follow you to other sites.")
DATE = "2026-11-20"
E = html.escape

# OWNER SWITCH. False: every main button says "Start the free beta" and goes to the form on the home page.
# True: sales are open. Every main button says "Buy Mailroom · EUR 50 once" and goes to the app's /buy page (Stripe)
# (Stripe pays, then a sign-in link is mailed), the beta section becomes "Get started" and the "free beta" wording drops.
# Change it, run `python3 docs/site/build.py`, upload the files in docs/site/upload-list.txt.
SALES_OPEN = True

# Pages that later chunks of the sweep build. A link to a page that is False here is not drawn at all (or falls
# back to an anchor on the home page). Chunk 2 and 3 switch their pages on by setting them to True.
LIVE = {
    "/project-pipeline-for-freelancers/": True,
    "/lets-stay-in-contact/": True,
    "/security/": True,
    "/for/creatives/": True,
    "/for/consultants/": True,
    "/for/pr/": True,
    "/for/founders/": True,
    "/compare/": True,
    "/compare/streak/": True,
    "/compare/folk/": True,
    "/compare/honeybook-dubsado/": True,
    "/compare/superhuman-fyxer/": True,
    "/compare/spreadsheet-notion/": True,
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
    return "Buy Mailroom · EUR 50 once" if SALES_OPEN else "Start the free beta"


def cta_href():
    return f"{APP}/buy" if SALES_OPEN else "/#join"


def cta_primary(extra=""):
    return f'<a class="btn{extra}" href="{cta_href()}">{cta_label()}</a>'


def cta_row(note=True):
    row = f'<div class="cta-row">{cta_primary()}\n<a class="btn ghost" href="{APP}/demo">Try the demo</a></div>'
    if note:
        row += '\n<p class="note">Demo with made-up mail, nothing to sign up for. EUR 50 plus VAT, once. 14-day refund.</p>'
    return row


def cta_box():
    lead = ("<b>Mailroom is on sale.</b> EUR 50 plus VAT, once, with a 14-day refund." if SALES_OPEN
            else "<b>The free beta is open.</b> Start it and your invite comes by email right away.")
    return f'<div class="cta-box"><p>{lead}</p>\n{cta_primary()} <a class="btn ghost" href="{APP}/demo">Try the demo</a>\n<p class="note" style="margin:10px 0 0">The demo is open now, with made-up mail.</p></div>'


# ---------------- every question and answer, once ----------------
# Plain text only (no links): the same string is shown on the page and put in the FAQPage data, so they never differ.
# `questions()` is keyed by a short name; HOME_KEYS, PRICING_KEYS and GROUPS pick from it.
HOSTING = "Mailroom is hosted in Switzerland (Infomaniak), a country with an EU adequacy decision."


def questions(sales_open):
    if sales_open:
        when = ("Yes. Press Buy, pay EUR 50 plus VAT once at Stripe, and a sign-in link comes by email to the address you paid with. Then connect your mailboxes. "
                "Mailroom is still new, so say hello at support@mailroom.studio if something is unclear.")
        get_in = ("Press Buy, pay once at Stripe, open the sign-in link that comes to the email you paid with, connect a mailbox and open your Digest. "
                  "Try the demo first if you want to see it with made-up mail.")
    else:
        when = ("Now, as a beta tester. Start the free beta and you get one email with your own invite link right away. "
                "Sales open after the beta. There is no date to promise.")
        get_in = ("In four steps: start the free beta, open the invite link from your email, try Mailroom with your own mailboxes, then buy it once. "
                  "The demo is open to anyone now.")
    Q = {
     "replace": ("Does Mailroom replace my mail app?",
        "No. Keep reading and writing mail where you do now. Mailroom is the page you open each morning to see who needs you. "
        "You can reply from it, but you do not have to."),
     "needs": ("How does Mailroom know who needs me?",
        "The first category, Needs you, holds conversations whose newest message is from a person (not list mail) and that nobody on your side has answered, "
        "and any conversation you named by hand. A line at the top counts them, for example 7 threads need you. "
        "You can change this with your own rules. If a message is in the wrong place, press Wrong bucket? and Mailroom learns from it."),
     "mailboxes": ("Which mailboxes can I connect?",
        "Up to 6. Gmail, iCloud, Yahoo, AOL and Fastmail connect with an app password, a separate password you can revoke at any time: Mailroom opens the page where you make it. "
        "Another provider, or your own domain, needs your address and password; Mailroom finds the mail server, and asks you for it only when it cannot. A domain whose mail is hosted by Google or Microsoft connects the Gmail or Outlook way. Proton Mail does not let other apps read mail. Outlook, Hotmail and Microsoft 365 work with a Microsoft sign-in, with no app password."),
     "changes": ("Does it change anything in my mailbox?",
        "No. It reads your mail without marking anything as read, and it never moves, labels, deletes or archives. "
        "It writes only three things: a reply you wrote and confirmed, the copy of that reply in your Sent folder, "
        "and the welcome mail, if you switch that on."),
     "sends": ("Will it send mail by itself?",
        "No reply goes out until you press Send, check the whole message and every recipient in the box that opens, and press Send it. "
        "You then have 30 seconds to undo. There is no bulk sending and no scheduled sending. "
        "The one exception is the welcome mail of Let's stay in contact. It is off until you switch it on, it goes to the one address a person typed on your form, "
        "once per address, with your own words."),
     "crm_from": ("Where do my contacts come from?",
        "Three places. From your mail: a person becomes a contact after a real two-way exchange, where they wrote and you answered, or the reverse. "
        "Newsletters, no-reply and automatic senders never do. By hand, with + New contact. And by import, or from your contact form."),
     "import": ("Can I import my contacts?",
        "Yes. Import a CSV or Excel file (.xlsx, up to 5 MB and 5,000 rows), a vCard (.vcf) from iPhone, Mac, Google or Outlook, a pasted list, "
        "or a contacts account (iCloud, Fastmail, Nextcloud or your own server, read-only). "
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
        "For two optional things: reply drafts, and sorting the mail your own rules do not catch. Both are off until you switch them on in Settings. Drafts run only when you press the button. "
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
        HOSTING + " " + ANALYTICS_NOTE),
     "operator": ("Can the person who runs Mailroom read my mail?",
        "Not through any screen. The full text is not stored, and what is stored is encrypted with a key of your own. The honest limit: Mailroom works while you are away, "
        "so the keys live on the server, and whoever runs the server could in theory change the software to read your data. "
        "Support can look at your account only if you switch that on, for 24 hours."),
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
        "A page you open each morning. It reads up to six of your mailboxes, sorts them into your own categories and puts the people waiting on you first. "
        "Next to it are a simple CRM, a pipeline for your projects and a contact form for the people you meet. You keep your mail app."),
     "cost": ("What does it cost?",
        "EUR 50 plus VAT, once. There is no monthly fee. Fair use means up to 6 mailboxes, 12 months of mail details kept and 100 AI drafts a month with Mailroom's AI."),
     "lifetime": ("What does lifetime mean?",
        "As long as Mailroom runs. If it ever closes, you get at least 90 days of notice and a full export of your data first."),
     "refund": ("Can I get a refund?",
        "Yes. Ask within 14 days of paying and you get your money back, no questions asked. Write to support@mailroom.studio."),
     "vat": ("Who do I buy from, and what about VAT?",
        "You buy from Mailroom by GvK, in Portugal. Stripe handles the sale and is the seller on your receipt (the merchant of record), and adds the VAT at checkout."),
     "fair": ("What is fair use?",
        "Three limits, in numbers: 6 mailboxes, 12 months of mail details kept, and 100 AI drafts a month with Mailroom's AI (there is no monthly limit if you use your own key). AI sorting, if you switch it on, has its own limit of 200 messages a month with Mailroom's AI. They keep one person's use within what a single payment can carry."),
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
                       "url": offer_url, "description": "One payment, excluding VAT. Fair use: 6 mailboxes, 12 months of mail details kept, 100 AI drafts a month."}}


def faqld(items):
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in items]}


def faq_html(items):
    return "".join(f"<details><summary>{E(q)}</summary><p>{E(a)}</p></details>" for q, a in items)


# ---------------- page frame ----------------
def head(title, desc, path, robots="index,follow", jsonld=None):
    url = BASE + path
    ld = "".join('<script type="application/ld+json">%s</script>\n' % json.dumps(j, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") for j in [ORG] + (jsonld or []))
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
<link rel="stylesheet" href="/assets/style.css?v=6">
{ld}{ANALYTICS}</head>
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


# The legal line in every page's footer (slice 66), the same words as the app's footer.
LEGAL_LINE = f'''<div><b>Mailroom by GvK</b> · NIF/VAT PT304692778<br>
<a href="mailto:support@mailroom.studio">support@mailroom.studio</a></div>
<ul>
<li><a href="{APP}/terms">Terms</a></li><li><a href="/privacy/">Privacy</a></li><li><a href="https://www.livroreclamacoes.pt/Inicio/" target="_blank" rel="noopener">Livro de Reclamações</a></li>
</ul>'''


def foot(script=False):
    s = '<script src="/assets/join.js?v=2" defer></script>\n' if script else ""
    cols = [
        ("Product", [("/multiple-inboxes-one-view/", "The morning view"), ("/simple-crm-for-freelancers/", "CRM"),
                     (href("/project-pipeline-for-freelancers/", "/#pipeline"), "Pipeline"),
                     (href("/lets-stay-in-contact/", "/#form"), "Contact form"), ("/pricing/", "Pricing"),
                     (href("/security/", "/#privacy"), "Privacy and security"), ("/how-mailroom-uses-ai/", "How Mailroom uses AI"),
                     ("/faq/", "Questions"), (f"{APP}/demo", "Try the demo")]),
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
{LEGAL_LINE}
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
    "digest": "The Digest in Mailroom, with the tabs Digest, CRM, Pipeline and Settings: a page headed 8 threads need you, a button for each category and the first messages, each with the sender's address and the buttons CRM, Mail, Remind me, + Opp, Wrong bucket? and Handled.",
    "crm-list": "The CRM list in Mailroom: 25 made-up contacts sorted by name, with company and email address.",
    "crm-contact": "A contact open beside the CRM list in Mailroom: company, email address, a reminder date, notes, a pipeline card and the conversations with that person.",
    "pipeline": "The Pipeline board in Mailroom: a discipline filter, search and Archived at the top, a Reminders column, then columns named Open and Talking, with cards that show a person, a company, a next step and when it is due.",
    "people": "The CRM in Mailroom with a box headed 2 new people: two people who filled in the contact form, with Add and Dismiss buttons, and one flagged Might already be in your CRM.",
    "add": "The Add contact page on a phone: one form where you type a person in.",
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
<div><button class="btn" type="submit" id="joinBtn">Start the free beta</button></div>
<noscript><p class="note">After you press Start the free beta you return to the home page. If the address was valid and the box ticked, your invite is on its way.</p></noscript>
<p id="msg" role="status" aria-live="polite"></p>
</form>'''


def steps():
    if SALES_OPEN:
        items = [("Press Buy.", "Pay EUR 50 plus VAT once at Stripe. 14-day refund."),
                 ("Open your email.", "A sign-in link comes to the address you paid with."),
                 ("Connect your mailboxes.", "Up to six. Type the address and Mailroom shows the steps."),
                 ("Open your Digest.", "Start with a starter pack if you like.")]
    else:
        items = [("Start the free beta.", "Leave your address below."),
                 ("Open your email.", "It comes right away, with a link to start."),
                 ("Try it.", "Connect your own mailboxes and look around."),
                 ("Free for beta testers.", "No payment and no card while you test.")]
    return '<ol class="steps">' + "".join(f"<li><b>{a}</b> {b}</li>" for a, b in items) + "</ol>"


def join_section():
    if SALES_OPEN:
        return f'''<section id="join"><div class="wrap two">
<div>
<span class="label">Get started</span>
<h2>Get started in a few minutes</h2>
<p class="sub">This is how it goes.</p>
{steps()}
</div>
<div>
<div class="price-box"><div class="amount">€50<small>once, plus VAT. 14-day refund.</small></div>
<p style="margin:18px 0 0">{cta_primary()} <a class="btn ghost" href="{APP}/demo">Try the demo</a></p></div>
</div>
</div></section>'''
    return f'''<section id="join"><div class="wrap two">
<div>
<span class="label">Free beta</span>
<h2>Start the free beta</h2>
<p class="sub">The beta is free and open to anyone. Leave your address and a link to start comes by email right away. This is how it goes:</p>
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
    desc = "Open one page each morning and know who needs you. Up to six mailboxes, a simple CRM, simple project management and a phone icon to add people. EUR 50 once."
    items = pick(SALES_OPEN, HOME_KEYS)
    usecases = [(h, t) for h, t in (("/email-for-freelancers/", "Freelancers"), (href("/for/creatives/"), "Musicians and creatives"),
                                    (href("/for/consultants/"), "Consultants and coaches"), (href("/for/pr/"), "PR and small agencies"),
                                    (href("/for/founders/"), "Solo founders")) if h]
    privacy_link = href("/security/")
    price_note = ("EUR 50 plus VAT, once." if SALES_OPEN else "EUR 50 plus VAT, once.")
    body = head(title, desc, "/", jsonld=[app_ld(BASE + "/pricing/"), faqld(items)]) + f'''<div class="hero stack"><div class="wrap">
<div>
<span class="label">For freelancers and independents with several mailboxes</span>
<h1>Open one page each morning. Know who needs you.</h1>
<p class="lead">Mailroom reads up to six mailboxes and sorts them into your own categories, with the people waiting on you first. Next to it: a simple CRM, simple project management on a board, and an Add contact icon on your phone for the people you meet. You keep your mail app. EUR 50 once.</p>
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
 ["Your own categories, up to 30, with rules by sender, domain, words, mailbox, list mail or contact tag. Wrong bucket?, on every row, teaches Mailroom where a message belongs.",
  "On each row: the sender's name and address, then + CRM, Mail, Remind me (tomorrow, next week or any day), + Opp and Handled.",
  "Reply from the page. A reply box offers quick openings, Send shows the whole message and every recipient, and you get 30 seconds to undo.",
  "An optional short mail on the days you pick, with up to 5 people waiting longest. You can switch it off."],
 ("/multiple-inboxes-one-view/", "How the morning view works"), "")}

{pillar("contacts", "CRM", "A CRM that fills itself from your mail",
 "A person becomes a contact after a real two-way exchange: they wrote and you answered, or the reverse. Newsletters and no-reply senders never do. You can add someone by hand too.",
 ["Name, job title, company, location, phone, links, notes and a reminder date, plus tags (up to 100, in colours) and up to 10 fields of your own.",
  "Import a CSV, Excel file, vCard, pasted list or a contacts account. You see a preview first, nothing is overwritten unless you tick it, and you can undo the whole import for 30 days.",
  "Possible duplicates are flagged with the reason, such as the same email address or phone number. Merge two cards (undo for 30 seconds). Hide anyone with Not a contact, and bring them back later.",
  "Filter the list by kind of work, or to show only the people you added on your phone, the new ones or the merged ones.",
  "Search, and export your contacts as CSV or vCard."],
 ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), shot("crm-contact"))}

{pillar("projects", "Projects", "Simple project management, from first mail to done",
 "Every project is a card on a board, with the person, a next step and the day it is due. Press + Opp on a mail and it becomes one, or add it by hand.",
 ["Up to 10 boards, each with 2 to 12 stages you name. The first board starts as Open, Talking, Waiting on them, Active and Closed, with Won, Lost or Not now on the last one.",
  "A Reminders column collects your contact reminders and the mail you put off.",
  "Each card shows when its next step is due, or how many days overdue it is.",
  "A colour on each card for the kind of work, and a filter for it, so you see at a glance what is gigs, teaching or client work.",
  "Finished work goes to the archive with its notes, and you can search it and bring a card back.",
  "Drag cards on a computer. On a phone you get a list with Move to. Every change can be undone."],
 (href("/project-pipeline-for-freelancers/"), "How the pipeline works"), shot("pipeline"), extra_id="pipeline")}

<section id="form"><div class="wrap two">
<div>
<span class="label">On your phone</span>
<h2>Met someone? Add them from your phone.</h2>
<p class="sub">Put the Add contact icon on your phone's home screen. One tap opens it, signed in, on one form where you type a person in, or open your form for guests and hand your phone over.</p>
<ul class="ticks">
<li>Type it yourself: name, email, phone, company, what they do, where they are based and a note. Press Add and it is in your CRM at once, with Open and Undo. Add another person starts the form again.</li>
<li>Hand it over: open Your form for guests and give them your phone, or show them the QR code so they use their own. They arrive in your CRM as New people.</li>
<li>On the form they can also say when you should catch up. The catch-up day becomes a reminder.</li>
<li>A possible duplicate is flagged as Might already be in your CRM. Nothing is added without your press, unless you switch on Add new people straight away.</li>
<li>An optional welcome mail from your own mailbox, in your own words, once per address. It is off until you switch it on.</li>
<li>The QR code is made on Mailroom's server. No QR service is used.</li>
</ul>
{f'<p><a href="{href("/lets-stay-in-contact/")}">How the contact form works</a></p>' if href("/lets-stay-in-contact/") else ""}
</div>
<div>{shot_phone("add")}</div>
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
<p class="sub" style="margin-top:12px">{HOSTING} Your mailbox passwords are encrypted and never shown again, and backups are encrypted. This website sets no cookies and only counts visits, without tracking you.</p>
<p class="sub" style="margin-top:12px"><b>The honest limit.</b> {OPERATOR}</p>
<p style="margin-top:12px">{f'<a href="{privacy_link}">Privacy and security in detail</a> · ' if privacy_link else ""}<a href="{APP}/privacy">Privacy policy of the app</a></p>
</div>
<ul class="ticks">
<li>Export everything in one download, any time: contacts, projects, categories, tags, boards and form entries.</li>
<li>Delete everything from inside the app. Backups are gone after 30 days.</li>
<li>Mailroom never marks mail as read, moves, labels, deletes or archives it.</li>
<li>You connect with an app password, your mailbox password at other providers, or a Microsoft sign-in for Outlook. You can take it back at any time.</li>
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
<li>Outlook, Hotmail and Microsoft 365 connect with a Microsoft sign-in, with no app password. Some work or school accounts need their IT admin to approve Mailroom first.</li>
<li>Gmail connects with an app password, a code of 16 letters that Google makes for you, not with a Google sign-in.</li>
</ul>
</div></section>

<section id="price"><div class="wrap two">
<div>
<span class="label">Price</span>
<h2>EUR 50 once. No subscription.</h2>
<div class="price-box">
<div class="amount">€50<small>one payment, plus VAT</small></div>
<ul class="ticks">
<li>Up to 6 mailboxes</li>
<li>Mail details kept for 12 months</li>
<li>100 AI drafts a month, if you switch them on</li>
<li>14-day refund, no questions asked</li>
</ul>
</div>
</div>
<div>
<p class="sub">Fair use means the first three: mailboxes, months of mail kept and AI drafts. They keep one person's use within what a single payment can carry. Lifetime means as long as Mailroom runs.</p>
<p class="sub" style="margin-top:12px">Stripe handles the sale and is the seller on your receipt (the merchant of record), and adds the VAT at checkout. You buy from Mailroom by GvK, in Portugal.</p>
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
    access = ('<p>Press <b>Buy Mailroom</b>, pay once at Stripe, open the sign-in link that comes to the email you paid with and connect your mailboxes. You can try the demo first.</p>' if SALES_OPEN
              else '<p>Mailroom is in a free beta. Today it goes like this:</p>' + steps() +
              '<p>The demo is open to anyone, with made-up mail and no sign-up.</p>')
    form = ("" if SALES_OPEN else f'''<h2 id="join">Start the free beta</h2>
<p>Leave your address and your invite comes by email right away.</p>
{waitlist_form()}''')
    body = head(title, desc, "/pricing/", jsonld=[app_ld(BASE + "/pricing/"), faqld(items), crumb_ld(crumbs)]) + f'''<div class="wrap narrow prose">
{crumbs_html(crumbs)}
<h1>EUR 50 once. No subscription.</h1>
<p class="lead">One payment, for one person. No monthly fee, no seats and no discount games. The price is the price.</p>
<div class="price-box"><div class="amount">€50<small>one payment, plus VAT</small></div>
<ul class="ticks">
<li>Up to 6 mailboxes</li>
<li>Mail details kept for 12 months</li>
<li>100 AI drafts a month, if you switch them on</li>
<li>14-day refund, no questions asked</li>
</ul>
<p style="margin:18px 0 0">{cta_primary()} <a class="btn ghost" href="{APP}/demo">Try the demo</a></p></div>
<h2>What you get</h2>
<ul>
<li>The Digest: all your mailboxes on one page, in up to 30 categories of your own, with rules and the people waiting on you first.</li>
<li>Replies you check before they go, a 30-second undo and a copy in your Sent folder.</li>
<li>A simple CRM that fills itself from your mail, with import and export, tags, fields of your own, notes and reminders.</li>
<li>A pipeline with up to 10 boards and stages you name.</li>
<li>Let's stay in contact: a private form with a QR code, and an optional welcome mail.</li>
<li>Nine starter packs, and your own words for the tabs.</li>
<li>Optional AI reply drafts, with Mailroom's AI or your own key.</li>
<li>Export everything in one download, and delete everything, whenever you like.</li>
</ul>
<h2>Fair use, in numbers</h2>
<div class="grid3">
<div class="card"><span class="k">Mailboxes</span><h3>6</h3><p>Connect up to six mailboxes to one account.</p></div>
<div class="card"><span class="k">Mail kept</span><h3>12 months</h3><p>Headers and previews older than that are deleted.</p></div>
<div class="card"><span class="k">AI drafts</span><h3>100 a month</h3><p>With Mailroom's AI, if you switch AI drafts on and press the button. Use your own key and there is no monthly limit.</p></div>
</div>
<p>Mailroom reads and stores mail on a server for as long as you use it, and every AI draft costs money to produce. Limits per account keep a one-time price fair to everyone and let one person run it for a long time.</p>
<h2>What lifetime means</h2>
<p>As long as Mailroom runs. If it ever closes, you get at least 90 days of notice and a full export of your data first. Mailroom is run by one person, so the plan is to keep it small and keep it going.</p>
<h2>Refund</h2>
<p>Ask within 14 days of paying and you get your money back, no questions asked. Write to <a href="mailto:support@mailroom.studio">support@mailroom.studio</a>.</p>
<h2>VAT and who you buy from</h2>
<p>The price is EUR 50 plus VAT. Stripe handles the sale and is the seller on your receipt (the merchant of record), and adds the VAT at checkout, depending on where you live. You buy from Mailroom by GvK, in Portugal.</p>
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
  faq=[("What counts as waiting on me?", "A conversation whose last message is from a person, whether or not you have written to them before, where you have not answered. Newsletters and other list mail do not count. You can also put a conversation there by hand."),
       ("Does it clear by itself?", "Yes. When you reply, from any app, the conversation leaves the list once Mailroom sees your answer. You can also press Handled on one that needs no reply, or Remind me to bring it back tomorrow, next week or a day you pick."),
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
<p>Mailroom connects to up to six mailboxes and builds one page, the Digest. Its first category, <b>Needs you</b>, holds the conversations whose last message is from a person, whether or not you have written to them before, and that you have not answered. A line at the top counts them, for example 7 threads need you. In Settings you choose how many days count as waiting.</p>
<p>When you answer in any mail app, the conversation leaves the list. If a message needs no reply, press <b>Handled</b>. If you cannot answer today, press <b>Remind me</b> and choose tomorrow, next week or a day you pick. Mailroom reads your mail without marking anything as read, and it sends nothing unless you write a reply and confirm it.</p>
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
<li><b>Remind me on a mail.</b> On a row in Needs you, press Remind me and choose tomorrow, next week or a day you pick. The conversation leaves the Digest and comes back in the same place on that day.</li>
<li><b>A reminder date on a contact.</b> Set a day on a contact card, for example the day to follow up after a first meeting.</li>
<li><b>A next step and a date on a pipeline card.</b> Each card says what happens next and when.</li>
<li><b>The Reminders column.</b> The first column of your pipeline gathers your contact reminders and the mail you put off, in one place.</li>
<li><b>The morning mail.</b> On the days you pick (weekdays to start with), at a time you choose, a short email lists up to five people who have waited on you longest. It is not sent when nobody is waiting, and you can switch it off.</li>
</ul>
<h2>Chasing someone else</h2>
<p>Mailroom does not notice when a person has not answered you. To keep track of that, put them on a pipeline card in the stage Waiting on them with a next-step date, or set a reminder date on their contact card. The date is your nudge. You write the message yourself.</p>
<h2>What it will not do</h2>
<p>It does not chase other people for you, and it sends nothing by itself. There is no scheduled sending and no bulk sending.</p>
<p>The Digest is described in <a href="/multiple-inboxes-one-view/">multiple email accounts in one view</a>, and the board in <a href="/project-pipeline-for-freelancers/">a project pipeline for freelancers</a>.</p>'''),
 dict(path="/email-for-freelancers/",
  title="Email management for freelancers | Mailroom",
  desc="Email management for freelancers and independents with two to six mailboxes: who needs you, who you know and what is next, in one place. EUR 50 once.",
  h1="Email management for freelancers",
  lead="Clients write to your business address, your personal address and the one you set up for that side project. A late reply costs work.",
  faq=[("Is Mailroom a CRM?", "A simple one. It keeps your contacts with notes and your projects on a board with a next step. It has no invoices, quotes, team sharing or deal values."),
       ("What does it cost?", "EUR 50 plus VAT, once. Fair use: 6 mailboxes, 12 months of mail details kept, 100 AI drafts a month with Mailroom's AI.")],
  body='''<h2>The freelancer problem</h2>
<p>A quote request lands in one mailbox while you are busy in another. By Friday it is five days old. Heavy CRMs are built for sales teams, so many freelancers keep a spreadsheet, or their memory.</p>
<h2>What a lighter tool does</h2>
<p>Mailroom is four small tools that share one account, beside the mail app you already use.</p>
<ul>
<li><b>One page for up to 6 mailboxes.</b> The Digest puts the people waiting on you first. <a href="/multiple-inboxes-one-view/">Multiple email accounts in one view</a> explains it.</li>
<li><b>Contacts that fill themselves.</b> A person becomes a contact after you have written to each other, and you add notes and reminders. See <a href="/simple-crm-for-freelancers/">a simple CRM for freelancers</a>.</li>
<li><b>A pipeline for your projects.</b> Press + Opp on a mail and it becomes a card with a next step and a date. See <a href="/project-pipeline-for-freelancers/">a project pipeline for freelancers</a>.</li>
<li><b>A form for the people you meet.</b> They type their details on their own phone and you approve them. See <a href="/lets-stay-in-contact/">the QR code contact form</a>.</li>
</ul>
<h2>You stay in charge of replies</h2>
<p>No reply goes out until you check it and press Send it, and you have 30 seconds to undo. An AI draft is optional and off until you switch it on.</p>
<h2>What it is not</h2>
<p>It has no invoices or quotes, no team sharing, no email campaigns and no deal values. It is not a mail app either: you keep yours.</p>
<h2>Price</h2>
<p>EUR 50 plus VAT, once, no subscription. Fair use means up to 6 mailboxes, 12 months of mail details kept and 100 AI drafts a month with Mailroom's AI. <a href="/pricing/">All about the price</a>. For how your mail is treated, read <a href="/security/">privacy and security</a>.</p>'''),
]


def segment_links():
    items = [(href("/for/creatives/"), "A CRM for musicians and creatives"), (href("/for/consultants/"), "A CRM for independent consultants"),
             (href("/for/pr/"), "Contact management for PR freelancers"), (href("/for/founders/"), "A simple CRM for solo founders"),
             (href("/compare/"), "Mailroom and the alternatives")]
    items = [(h, t) for h, t in items if h]
    if not items:
        return ""
    return ('<h2>For your kind of work</h2>\n<p>Four pages describe a week in a particular trade, and the last compares Mailroom with the other kinds of tool.</p>\n<ul>'
            + "".join(f'<li><a href="{h}">{t}</a></li>' for h, t in items) + "</ul>")


def support_pages():
    for p in PAGES:
        if p["path"] == "/email-for-freelancers/" and "For your kind of work" not in p["body"]:
            p["body"] += "\n" + segment_links()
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
     ("One page for up to six mailboxes", '''<p>You connect each mailbox once. After that the Digest lists the mail of all of them together. Every row shows the mailbox it came in on, who it is from, the subject and a short preview. Click a row to read the message: Mailroom fetches the full text from your mailbox at that moment and does not keep it. It sits beside your mail app, not instead of it.</p>'''),
     ("What Needs you means", '''<p>Needs you is the first category and the one that matters. A conversation is there when its last message is from a person (not list mail) and you have not answered. You can also put a conversation there by hand. A line at the top counts them, for example <b>7 threads need you</b>. In Settings you choose how many days count as waiting.</p>
<p>Needs you is about mail you owe an answer to. Mailroom does not keep a list of the people who owe you one. To keep track of someone you are waiting for, use the stage Waiting on them on <a href="/project-pipeline-for-freelancers/">a pipeline card</a>, or a reminder date on their contact card.</p>'''),
     ("Seven categories to start with, up to 30 of your own", '''<p>The Digest starts with Needs you, Money &amp; admin, Security &amp; account alerts, Events &amp; invitations, People, Newsletters &amp; reading and Not classified, where everything no rule matched is listed so the gap stays visible.</p>
<p>Needs you and Not classified stay. All the others you can rename, recolour, reorder, delete or add to, up to 30 categories and 300 rules in all. A rule is plain text you type: a sender, a domain, words in the subject or preview, the mailbox, list mail or a contact tag. There are no codes to learn, and every change can be undone. A <a href="/#packs">starter pack</a> adds categories for your kind of work.</p>
<p>If a message is in the wrong place, press <b>Wrong bucket?</b> on its row and choose the right category. That moves the sender there and teaches Mailroom where it belongs.</p>'''),
     ("What you can do on a row", '''<ul>
<li><b>+ CRM</b> opens the sender's card in your <a href="/simple-crm-for-freelancers/">CRM</a> (it reads CRM once they are a contact). Nobody is added from one message.</li>
<li><b>Mail</b> opens the message on its own page.</li>
<li><b>Remind me</b> takes a conversation out of the Digest until tomorrow, next week or any day. It comes back in the same place.</li>
<li><b>+ Opp</b> starts a card on your pipeline from the mail.</li>
<li><b>Wrong bucket?</b> moves the sender to another category.</li>
<li><b>Handled</b> means it is done. It leaves your Digest, and your mailbox is not changed.</li>
</ul>
<p>Remind me and Handled show on the rows in Needs you.</p>'''),
     ("Replying, with a check and 30 seconds to undo", '''<ol class="steps">
<li><b>Write.</b> Open a message and type in the reply box. It offers quick openings.</li>
<li><b>Send.</b> A box shows the whole message, the mailbox it goes from and every recipient.</li>
<li><b>Confirm.</b> Press Send it.</li>
<li><b>Undo, if you want.</b> For 30 seconds you can take it back. Then it goes out through your own mailbox's mail server, and a copy lands in your Sent folder.</li>
</ol>
<p>A reply goes to the person who wrote to you. You can untick people on Cc but not add anyone. There is no bulk or scheduled sending. An <a href="/security/#ai">AI draft</a>, if you switched that on, only fills the reply box.</p>'''),
     ("The morning mail", '''<p>On the days you pick (weekdays to start with), at the time you choose, Mailroom can email you up to five people who have waited on you longest, with a link to each. Nothing is sent when nobody is waiting. You can switch it off in Settings or with one click in the mail.</p>'''),
     ("A unified inbox or a morning page", '''<p>A unified inbox combines your accounts so you can read everything in one list. The mail is unchanged, so remembering what needs an answer stays with you. A morning page leaves the reading to your mail app and answers one question: who needs me? Mailroom is a morning page. If you like your mail app but replies get lost between accounts, that is the lighter fix. You can use both.</p>'''),
     ("Which mailboxes connect, and how", '''<ul>
<li><b>Gmail, iCloud, Yahoo, AOL and Fastmail</b> connect with an app password: a separate password you create in your provider's settings and can revoke at any time. Mailroom opens the page where you make it.</li>
<li><b>Your own domain or another provider</b>: your address and password. Mailroom finds the server, and asks you for it only when it cannot. A domain whose mail is hosted by Google or Microsoft connects the Gmail or Outlook way.</li>
<li><b>Proton Mail</b> cannot be connected.</li>
<li><b>Outlook, Hotmail and Microsoft 365</b>: connect with a Microsoft sign-in, with no app password. Some work or school accounts need their IT admin to approve Mailroom first.</li>
</ul>
<p>Mailroom only reads. It opens folders read-only and never marks mail as read, moves, labels, deletes or archives it. It writes only a reply you confirmed, its copy in Sent, and the welcome mail of the <a href="/lets-stay-in-contact/">contact form</a> if you switch that on. If one mailbox has a problem, the others carry on.</p>'''),
    ]
    who = ('<p>You run two to six mailboxes, for example a studio address, a personal one and one for a project, and mail that needs an answer gets lost between them. '
           'If you have one mailbox and little mail, your mail app already does this well and you do not need Mailroom.</p>')
    faq = [("Can I see all my email accounts in one place?",
            "Yes, up to six. The Digest lists the mail of all your connected mailboxes on one page, sorted into categories, and each row says which mailbox it came in on."),
           ("Is Mailroom a unified inbox?",
            "No. A unified inbox is for reading all your mail in one list. Mailroom is a morning page that answers who needs you, and you keep your mail app for reading and writing."),
           ("What if a message lands in the wrong category?",
            "Press Wrong bucket? on its row and choose the right one. Mailroom moves that sender and learns from it. You can also write your own rules, and every change can be undone."),
           ("Does Mailroom mark my mail as read?",
            "No. It opens your folders read-only and fetches messages without setting the read flag. It never moves, labels, deletes or archives mail."),
           ("Does it work with Outlook and Microsoft 365?",
            "Yes. Outlook, Hotmail and Microsoft 365 work with a Microsoft sign-in, with no app password. Some work or school accounts need their IT admin to approve Mailroom first. Gmail, iCloud, Yahoo, AOL, Fastmail and most other providers work too.")]
    pillar_page("/multiple-inboxes-one-view/", "Multiple email accounts in one view | Mailroom",
        "See up to six mailboxes on one page, sorted into your own categories, with the mail that needs you first. Mailroom only reads. EUR 50 once, no subscription.",
        "Multiple email accounts in one view", "Several inboxes, one view", "The morning view",
        "Mailroom reads up to six of your mailboxes and puts them on one page, the Digest, sorted into categories you can change. The mail from people who are waiting on you comes first.",
        shot("digest"), sections, who, faq,
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"),
         ("/who-have-i-not-replied-to/", "Who haven't I replied to?"), ("/email-follow-up-reminders/", "Follow-up reminders"),
         ("/email-for-freelancers/", "Email for freelancers"), (href("/for/creatives/"), "A CRM for musicians and creatives"),
         (href("/for/consultants/"), "A CRM for independent consultants")], editable=True)


# ---- B. the CRM ----
def crm_page():
    sections = [
     ("Contacts that come from real conversations", '''<p>A person becomes a contact after a real two-way exchange: they wrote and you answered, or the reverse. Newsletters, no-reply addresses, mailing lists and automatic senders never do, so the list holds people, not noise. You can also add someone by hand with <b>+ New contact</b>. Nothing is saved until you press Save, and Mailroom refuses an address that already belongs to a contact.</p>
<p>If someone is in the list who should not be, press <b>Not a contact</b>. They are hidden, Mailroom stops adding their addresses, and you can bring them back later. The small tick on a card, <b>confirmed</b>, is yours alone: Mailroom never sets it, not from your mail and not from an import.</p>'''),
     ("What a card holds", '''<p>A card holds what you can see and edit: name, more than one email address, job title, company, location, kind of contact, phone, web links, tags, fields of your own, notes and a reminder date. Mailroom adds only dates and counts, such as when you first and last wrote. It never stores message text on a card. The card also lists your conversations with that person and the pipeline card linked to them.</p>
''' + shot("crm-contact")),
     ("Tags and fields of your own", '''<p>Tags are your own labels, in colours: a client, a beat, a city, a stage of friendship. You can have up to 100, with names up to 40 characters. Rename, recolour, merge or delete a tag whenever you like. Beside tags you can add up to 10 custom fields. Each one is text, a date, a link, a phone number or a choice. Every change to tags and fields can be undone. <a href="/#packs">Starter packs</a> bring tags that fit your trade.</p>
<p>The list has a search box, and you can sort it and filter it: by discipline, or to show only the people you added from your phone in the last 30 days, the new ones this week, the imported ones or the merged ones.</p>'''),
     ("Reminders and new people", '''<p>Set a reminder date on any card. It shows in the Reminders column of your <a href="/project-pipeline-for-freelancers/">pipeline</a>, so the people you meant to call do not disappear. People you meet in person arrive through the <a href="/lets-stay-in-contact/">contact form</a> as New people at the top of the CRM, and nothing is added until you press Add. Or you type them in yourself on your phone, with the <a href="/lets-stay-in-contact/">Add contact</a> icon on your home screen.</p>'''),
     ("Import your contacts, step by step", '''<p>Bring people in from the places they already live. You get a preview first, and nothing is saved until you press Import.</p>
<ol class="steps">
<li><b>Choose a source.</b> A CSV or Excel file (.xlsx, up to 5 MB and 5,000 rows), a vCard (.vcf) from your phone, Mac, Google or Outlook, a pasted list, or a contacts account (iCloud, Fastmail, Nextcloud or your own server, read-only).</li>
<li><b>Read the preview.</b> It shows what would be added or filled in, before anything is saved.</li>
<li><b>Tick what to replace.</b> Nothing you already wrote is overwritten unless you tick that field.</li>
<li><b>Press Import.</b> Every imported contact carries a note, such as "Imported from Google Contacts, 3 December".</li>
<li><b>Change your mind.</b> For 30 days you can undo the whole import. It removes exactly what it created and puts back what it filled. Anything you edited since is kept and listed.</li>
</ol>
<p>People are matched by email address only, and any address of a contact counts. A match on name alone is never merged by itself. It goes to a list called might be the same person, and the default is to keep both. A contact you hid is not brought back.</p>
<p>Mailroom recognises the export files of Google Contacts, Outlook, LinkedIn connections, HubSpot and Pipedrive. It does not connect to those services. You bring their export file. Files are read in memory and not stored, the rows wait for at most an hour, and you can make up to 10 imports a day.</p>'''),
     ("Merge, hide and export", '''<p>When two entries might be one person, Mailroom says why, such as the same email address or the same phone number. Two cards for one person? Merge them, and undo within 30 seconds. The card that stays lists what was merged into it. Your contacts can leave at any time as CSV or vCard, and one download holds all your data, with contacts as vCard, CSV and JSON. You can delete everything from inside the app.</p>'''),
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
         ("/lets-stay-in-contact/", "A QR code contact form"), ("/email-for-freelancers/", "Email for freelancers"),
         (href("/for/pr/"), "Contact management for PR freelancers"), (href("/for/creatives/"), "A CRM for musicians and creatives")], editable=True)


# ---- C. the pipeline ----
def pipeline_page():
    sections = [
     ("Simple project management", '''<p>Each project is a card with one next step and the day it is due. The card says <i>tomorrow</i>, <i>in 7 days</i> or <i>3 days overdue</i>, so the board shows at a glance what needs doing first. No task lists, no Gantt charts, no team: one person, one board, the next thing to do.</p>
<p>Start a card from a mail with <b>+ Opp</b>, or with <b>+ New opportunity</b> on the board. Open a card and it shows beside the board, where you edit it.</p>'''),
     ("Boards, stages and outcomes that you name", '''<p>A board is a row of stages that a piece of work moves through. You can have up to 10 boards, one for client work, say, one for gigs and one for a funding round. Each board has 2 to 12 stages that you name. The last stage is the final one, and only that stage has outcomes: 1 to 6 of them, such as Won, Lost or Not now.</p>
<p>Your first board starts as <b>Open, Talking, Waiting on them, Active</b> and <b>Closed</b>, with Won, Lost and Not now as the outcomes. Rename any of it. Mailroom will not let a card be stranded: a stage or outcome that still holds a card cannot be removed, only an empty board can be deleted, and you cannot delete your last board.</p>'''),
     ("What a card holds", '''<p>A card is one piece of work that might happen, or is happening. It has a title, a person, an organisation, a discipline, a next step, a date and notes. It links to the contact and to the conversations about it, and Mailroom reads the headers of those conversations from the mail it already keeps. It stores no message text on the card.</p>
<p>When a piece of work is over you can archive the card. It leaves the board but stays on the contact's card, with its notes. <b>Archived</b> lists every archived card, newest change first, with a search box, and you can bring a card back.</p>'''),
     ("Start a card from a mail", '''<p>Press <b>+ Opp</b> on a row in the <a href="/multiple-inboxes-one-view/">Digest</a> and the mail becomes a card on your board. Then add the next step and the day it is due.</p>'''),
     ("The Reminders column", '''<p>The first column of the board is not a stage. It is Reminders: your contact reminders and the mail you put off with Remind me, collected in one place.</p>'''),
     ("Colours for your kinds of work", '''<p>A card has a discipline, one word that you pick from your own tags. It colours the card and lets you filter the board, and the search box finds a card by title, person or company, so a board with gigs, teaching and design work reads at a glance. If you rename a tag, the cards that use it follow.</p>'''),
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
    faq = [("Is this project management?",
            "A simple kind. Every project is a card with a person, a next step and the day it is due, on a board with stages you name. Overdue cards say so. There are no task lists, time tracking or team features."),
           ("What is the pipeline for?",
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
        "Simple project management for freelancers: a board with stages you name, a next step and due day on each card, reminders and undo. EUR 50 once, plus VAT.",
        "A project pipeline for freelancers", "A project pipeline for freelancers", "Pipeline",
        "Press + Opp on a mail and it becomes a card on a board, with a person, a next step and a date. The board shows what is waiting, what is moving and what is done, and it is made for one person.",
        shot("pipeline"), sections, who, faq,
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"),
         ("/lets-stay-in-contact/", "A QR code contact form"), ("/email-for-freelancers/", "Email for freelancers"),
         (href("/for/founders/"), "A simple CRM for solo founders"), (href("/for/consultants/"), "A CRM for independent consultants")])


# ---- D. the contact form ----
def form_page():
    sections = [
     ("The moment", '''<p>You meet someone after a gig. Or at a conference, at a market stall, in a meeting. They would like to stay in touch. You hold out your phone, or you let them scan the QR code. They type their name and how to reach them, on their own phone, and press Add. That is all they do.</p>
<p>Later, at your desk, their details are waiting in your CRM. You typed nothing.</p>'''),
     ("The Add contact icon on your phone", '''<p>Put Add contact, from the More menu, on your phone's home screen. It opens signed in, on one form:</p>
<ul>
<li><b>Type the person in.</b> Press <b>Add</b> and they are a contact at once, with <b>Open</b> and <b>Undo</b>. <b>Add another person</b> starts the form again.</li>
<li><b>Hand your phone over.</b> <b>Your form for guests</b>, once switched on, opens the form people fill in.</li>
</ul>
''' + shot_phone("add")),
     ("Switch it on", '''<p>Open Settings, then Let's stay in contact. The form is off until you switch it on. First you type the name people will see, up to 60 characters, and if you like one line to say hello. When you save, you get your private link and a QR code, and a button that opens the form on your phone.</p>'''),
     ("The private link and the QR code", '''<p>Your link is <code>/hi/</code> followed by 32 random characters. Mailroom stores it encrypted, so you can see it again, and anyone who has it can send you their details. If it ends up where it should not, press <b>Make a new link</b>. The old link stops working at once. Switching the form off and on again also makes a fresh link.</p>
<p>The QR code is made on Mailroom's own server. No QR service sees your link. The form has a hidden trap field for bots and a cap on how fast details can come in.</p>'''),
     ("What the guest types", '''<p>A name, and an email address or a phone number. Optionally a company, what they do, where they are based and a note. The question <i>When shall we catch up?</i> has the choices Next week, In a month and In 3 months, or a day up to three years ahead. They can also add a project you talked about. Then they press <b>Add</b>.</p>'''),
     ("Where it lands: New people", '''<p>The details arrive at the top of your CRM as <b>New people</b>, and the CRM tab shows how many are waiting. Mailroom checks whether the person might already be there, by email address, phone number or full name. If so, you see <b>Might already be in your CRM</b> beside the entry.</p>
<ul>
<li><b>Add</b> makes a contact. Their catch-up day becomes the contact's reminder date, and their note goes into the notes.</li>
<li><b>Merge into them</b> fills only the empty fields of the contact who is already there and adds the new address and note.</li>
<li><b>Not the same person</b> keeps the two apart.</li>
<li><b>Dismiss</b> clears an entry you do not want to keep.</li>
</ul>
<p>Each of these can be undone. Nothing is added unless you press, unless you switch on <b>Add new people straight away</b>. Even then a possible duplicate waits for you, and at most 50 people a day are added this way.</p>
''' + shot("people")),
     ("The catch-up day is a reminder", '''<p>If the guest picked a day, the contact you add gets it as an ordinary reminder date. It shows on the card and in the Reminders column of your <a href="/project-pipeline-for-freelancers/">pipeline</a>, next to the other people you meant to write to.</p>'''),
     ("An optional welcome mail", '''<p>You can have Mailroom send a short welcome to each new person. It is off until you switch it on in Settings, under Welcome mail, and switching on needs a subject, a message and one of your mailboxes that can send. You write both texts yourself, up to 150 characters for the subject and 3,000 for the message, with your own links. <code>{first_name}</code> is replaced by the guest's first word when it looks like a name, and by the word "there" when it does not. You see a preview first.</p>
<ul>
<li>It goes from your own mailbox, to the one address the person typed, with no Cc and no attachments.</li>
<li>It goes once per address, ever. Filling in the form again sends nothing more.</li>
<li>At most 30 a day. Above that, entries are kept and no mail is sent.</li>
<li>It waits in the same 30-second undo window as a reply, and a copy lands in your Sent folder.</li>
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
    faq = [("Can I add someone from my phone?",
            "Yes. Put the Add contact icon on your home screen. It opens signed in, and you either hand your phone over so they type their own details, or type them in yourself. You can undo for 5 minutes."),
           ("What is Let's stay in contact?",
            "A form for the people you meet. You get a private link and a QR code, the other person types their details on their own phone, and the details wait in your CRM for you."),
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
         ("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/email-for-freelancers/", "Email for freelancers"),
         (href("/for/creatives/"), "A CRM for musicians and creatives")])


# ---- E. privacy and security, in plain words ----
OPERATOR = ("Headers, previews, contacts, notes, projects and form entries are encrypted in the database, with a key of your own for each person. "
            "Mailroom staff have no screen that shows them, and the admin page shows counts and health only. "
            "The honest limit: Mailroom works while you are away, so the keys live on the server, and whoever runs the server could in theory change the software to read your data. "
            "Support can look at your account only if you switch that on, for 24 hours, and every look is listed for you.")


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
<li>The content of a reply, once it has been sent. (If the mail server refuses a reply, your words are kept encrypted for at most 7 days so you can try again, then erased.)</li>
</ul></div>
</div><figcaption>What Mailroom stores about you, and what it does not.</figcaption></figure>'''
    sections = [
     ("What Mailroom can do in your mailbox", '''<p>It reads. It opens your folders read-only and fetches messages without marking them as read. It never moves, labels, deletes or archives anything. It writes only three things, and only from one place in the code:</p>
<ol>
<li>A reply you wrote and confirmed, sent through your mailbox's own mail server.</li>
<li>One copy of that reply, saved in your Sent folder after it went out.</li>
<li>The welcome mail of the contact form, if you switched that on. See below.</li>
</ol>
<p>Each of these rules has its own automated test.</p>'''),
     ("How you connect", '''<p>Gmail, iCloud, Yahoo, AOL and Fastmail connect with an app password: a separate password that you make in your provider's account settings and can revoke there at any time. Revoking it ends Mailroom's access. Other providers and your own domain connect with your address and password: Mailroom finds the mail server (IMAP and SMTP) and asks you for it only when it cannot. It sends your password only over a connection with a valid security certificate. A domain whose mail is hosted by Google or Microsoft connects the Gmail or Outlook way. Outlook, Hotmail and Microsoft 365 connect with a Microsoft sign-in instead, with no app password.</p>
<p>Mailroom stores your mailbox password encrypted. The app never shows it again: its pages say only that a password is set and how many characters it has. The server decrypts it only to check your mail, test a connection or send a reply you confirmed. Because the server has to log in for you, it holds the key to do that.</p>
<p>You log in to Mailroom itself with a link sent to your email. Each link works once and expires after 4 hours. If you like, you can also set a password in Settings; the email link always keeps working.</p>'''),
     ("What is stored, and what is not", '''<p>Mailroom stores headers and a preview of at most 200 characters, never the full text. When you open a message, the full text is fetched live from your mailbox and shown to you, not saved. Mail details are deleted after 12 months.</p>
<p>Mailroom's logs hold ids, counts and the names of error types, never a subject, a message, an address or a password. Every record belongs to one account, and a page reads only the records of the account that is signed in.</p>'''),
     ("Where your data lives", '''<p>''' + HOSTING + '''</p>
<p>Backups are encrypted. They are kept for 30 days, so after you delete everything your data is gone from the backups within 30 days.</p>'''),
     ("The honest limit", '''<div class="callout"><p><b>This is the honest part.</b> ''' + OPERATOR + '''</p>
<p>Your mailbox passwords are encrypted in the database too, and the server holds the key it needs to use them. Not everything is sealed: your email address, payment records and dates and counts are stored as they are. If that is a deal-breaker for you, it is better to know now.</p></div>''', "honest-limit"),
     ("Sending safeguards", '''<p>Nothing is sent without you, with one exception that you switch on yourself.</p>
<ul>
<li>A reply goes to the person who wrote to you. No form field can set or add a recipient, and you can only untick people on Cc.</li>
<li>You press Send and a box asks Send this reply? It shows the whole message, the mailbox it goes from and every recipient. You press Send it.</li>
<li>You then have 30 seconds to undo. A reply goes out at most once: after a crash mid-send it is marked uncertain and never retried.</li>
<li>There is no bulk sending and no scheduled sending.</li>
<li>The exception is the welcome mail of the contact form: off until you switch it on, one address, once per address, at most 30 a day.</li>
<li>Once a message has gone out, its text, subject and recipients are wiped. Mailroom keeps only the status and the times.</li>
</ul>'''),
     ("AI drafts", '''<p>AI is optional and does two things, both off until you switch them on in Settings. The first is a draft: it writes a first draft in the reply box, only when you press the button. Only the newest message is used, with numbers, codes and other private details removed first. A message that mentions passwords, codes or keys, or holds a card number, is not sent at all. A draft only fills the reply box, and you still check it and press Send. Mailroom stores neither the message nor the draft.</p>
<p>You choose where the text goes:</p>
<ul>
<li><b>Mailroom's AI</b>: up to 100 drafts a month. The text goes to Anthropic's API, which does not train on it.</li>
<li><b>Your own AI</b>: your own account at Anthropic or OpenAI. You paste your key, it is checked with them, kept encrypted and never shown again. There is no monthly limit. What is sent then goes to your provider, under your agreement with them. If your key fails you are told, and Mailroom's AI is never used instead.</li>
</ul>
<p>The second is sorting, in Settings under AI. It only looks at mail that none of your own rules catch, and it can only pick one of your own category names. It is sent the sender address, the subject and the preview, with private details removed first. It never touches your mailbox, and your own correction always wins. With Mailroom's AI it is limited to 200 messages a month.</p>''', "ai"),
     ("The contact form and the people who fill it in", '''<p>The form is off until you switch it on. A guest sees only your name and your line. Mailroom stores what they typed and no trace of the guest, deletes uncollected entries after 90 days, and adds nothing to your CRM without your press unless you switched that on. <a href="/lets-stay-in-contact/">The contact form</a> has the details.</p>'''),
     ("Your way out", '''<p>Everything can leave, and everything can be deleted, from inside the app.</p>
<ul>
<li><b>Export:</b> one zip with your contacts (vCard, CSV, JSON), projects (CSV, JSON), boards, categories, tags, custom fields, reminders, settings and the entries from your contact form.</li>
<li><b>Delete everything:</b> your account and all its data go, and backups are gone after 30 days.</li>
<li><b>If Mailroom ever closes:</b> at least 90 days of notice and a full export before anything is deleted.</li>
</ul>'''),
     ("Payment", '''<p>Stripe handles the sale and is the seller on your receipt (the merchant of record), and adds the VAT at checkout. You enter your card at Stripe, not at Mailroom. Mailroom is told that an order is paid and never sees your card number. If you delete your account, the email on your order is blanked and only the order number, amount and status are kept for accounting.</p>'''),
     ("This website", '''<p>''' + ANALYTICS_NOTE + ''' Apart from that one script it loads nothing from other domains. The sign-up form stores what the <a href="/privacy/">privacy note of this website</a> says, and nothing else.</p>'''),
     ("Who is behind it", '''<p>Mailroom is sold by Mailroom by GvK, in Portugal. It is made and run by one person at GvK. Write to <a href="mailto:support@mailroom.studio">support@mailroom.studio</a>. The legal texts are separate from this page: the <a href="/privacy/">privacy note for this website</a> and the <a href="https://app.mailroom.studio/privacy">privacy policy of the app</a>.</p>
<p>Last checked 20 November 2026.</p>'''),
    ]
    who = ('<p>You are deciding whether to connect your mail to a service run by one person, and you want the facts without the marketing. '
           'Read the part called The honest limit first, because it is the part most pages leave out.</p>')
    faq = [("Can the person who runs Mailroom read my mail?",
            "Not through any screen. The full text is not stored, and what is stored is encrypted with a key of your own. The honest limit: Mailroom works while you are away, "
        "so the keys live on the server, and whoever runs the server could in theory change the software to read your data. "
        "Support can look at your account only if you switch that on, for 24 hours."),
           ("What can Mailroom do in my mailbox?",
            "It reads, without marking anything as read. It never moves, labels, deletes or archives. It writes only a reply you confirmed, its copy in your Sent folder and, if you switch it on, the welcome mail of the contact form."),
           ("What is an app password, and can I take it back?",
            "It is a separate password that your mail provider lets you make for one app. You can revoke it in your provider's settings at any time, and Mailroom's access ends at once. Mailroom stores it encrypted and never shows it again."),
           ("Where is my data, and for how long?",
            HOSTING + " Mail details are deleted after 12 months, and backups are encrypted and kept for 30 days."),
           ("How do I leave and take my data with me?",
            "Download everything in one zip from inside the app, and delete everything when you are ready. Backups are gone after 30 days.")]
    pillar_page("/security/", "Mailroom privacy and security, in plain words",
        "What Mailroom can do in your mailbox, what it stores, where it lives and its honest limits, written for people deciding whether to connect their mail.",
        "Mailroom privacy and security, in plain words", "Privacy and security", "Privacy and security",
        "This page is for you if you are deciding whether to connect your mail. It says what Mailroom can do in your mailbox, what it keeps, where it lives and where its limits are.",
        fig, sections, who, faq,
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"),
         ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"), ("/lets-stay-in-contact/", "A QR code contact form"),
         ("/privacy/", "Privacy note of this website")])


# ---------------- chunk 3: the four use-case pages ----------------
FOR_YOU = ("For you", "/email-for-freelancers/")
COMPARE_CRUMB = ("Compare", "/compare/")
PACK_UNDO = "You see what a pack adds before you accept it, and you can undo a pack."


def seg_page(path, crumbs, title, desc, h1, label, lead, fig, secs, faq, more, top="", bottom=""):
    """A use-case or compare page: breadcrumb (BreadcrumbList), label, H1, lead, optional top block and picture, H2 sections,
    a FAQ with FAQPage data, the call to action, links, and an optional closing block. Text is written per page below."""
    ld_items = [(n, p or path) for n, p in crumbs]
    body_secs = "".join(f"<h2>{h2}</h2>\n{b}\n" for h2, b in secs)
    links = list(more) + [("/pricing/", "Pricing"), ("/security/", "Privacy and security"), ("/faq/", "All questions")]
    rel = " · ".join(f'<a href="{h}">{t}</a>' for h, t in links if h and h != path)
    body = head(title, desc, path, jsonld=[faqld(faq), crumb_ld(ld_items)]) + f'''<div class="wrap narrow prose">
{crumbs_html(crumbs)}
<span class="label">{label}</span>
<h1>{E(h1)}</h1>
<p class="lead">{lead}</p>
{top}{fig}
{body_secs}<h2>Questions</h2>
<div class="faq">{faq_html(faq)}</div>
{cta_box()}
<p class="related">Keep reading: {rel}</p>
{bottom}</div>
''' + foot()
    write(path + "index.html", body)


def ul(items):
    return "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


def creatives_page():
    secs = [
     ("Your week, without Mailroom", ul([
        "You play on Friday. On Saturday three people say they would love to book you. You keep two phone numbers and one name you will never find again.",
        "A booker writes on Monday to the band address. You were in your personal mailbox that day, and the studio mailbox still holds a brief from last week.",
        "The label's release mail sits between a streaming notification and a receipt.",
        "By Thursday your contacts are spread over your phone, a notes app and three inboxes, and none of them knows about the others."])),
     ("What changes", ul([
        "<b>At the gig.</b> Show the QR code, or hold out your phone. The person types their name, how to reach them and when you should catch up, on their own phone. At your desk they wait in your CRM as New people, and you press Add. See <a href=\"/lets-stay-in-contact/\">the QR code contact form</a>.",
        "<b>On Monday.</b> Open the Digest. The band, studio and personal mailboxes (up to six) are one page, and a booker you have answered before is in Needs you. See <a href=\"/multiple-inboxes-one-view/\">multiple email accounts in one view</a>.",
        "<b>For each enquiry.</b> Press + Opp on the mail. It becomes a card on a Gigs board, with a next step such as send the rider, and a date. See <a href=\"/project-pipeline-for-freelancers/\">a project pipeline for freelancers</a>.",
        "<b>For each person.</b> A card with a tag such as Booker or Press, a note about the room, and a reminder date, so you write to the festival again after the summer. See <a href=\"/simple-crm-for-freelancers/\">a simple CRM for freelancers</a>."])),
     ("The starter pack for your trade", f'''<p>Music &amp; creative adds three categories to the Digest: Bookings &amp; gigs, Labels &amp; releases and Clients &amp; briefs. Each one sorts by words in the subject, such as booking, gig, festival, release, label, brief and proposal. It adds four tags (Booker, Label, Client and Press) and a Gigs board with the stages Enquiry, Talking, Waiting on them, Confirmed and Done, and the outcomes Played, Lost and Not now. {PACK_UNDO}</p>'''),
     ("What it does not do for you", '''<p>It is not a calendar, so a gig is a card with a date, not an entry in a diary. It does not write contracts or riders, send invoices or keep track of money. It has no mailing list for fans and sends no campaigns. Musicians and designers usually keep a calendar app, an invoicing tool or a spreadsheet for the money, and a newsletter service for their fans, next to a tool like this.</p>
<p>Outlook, Hotmail and Microsoft 365 mailboxes connect with a Microsoft sign-in, with no app password. Some work or school accounts need their IT admin to approve Mailroom first.</p>'''),
    ]
    faq = [("Can I use it for my band address, my studio address and my personal one?",
            "Yes. Connect up to six mailboxes. Gmail, iCloud, Yahoo, AOL and Fastmail connect with an app password, and your own domain or another provider with your address and password. A domain whose mail is hosted by Google or Microsoft connects the Gmail or Outlook way."),
           ("Does a person need an app to fill in the QR form?",
            "No. The QR code opens a web page on their own phone, where they type their details. It is a form, not a digital business card, and you can switch it off at any time."),
           ("What if the same person fills in the form twice?",
            "Mailroom compares email address, phone number and full name, and says Might already be in your CRM. You choose Add, Merge into them, Not the same person or Dismiss."),
           ("Does it keep a list of my gigs by date?",
            "No. A gig is a card on the Gigs board with a next step and a date. Mailroom is not a calendar, so keep your gig dates in the calendar app you use now.")]
    seg_page("/for/creatives/", [FOR_YOU, ("Musicians and creatives", None)],
        "CRM for musicians and creatives | Mailroom",
        "A CRM for musicians and creatives: all your mailboxes on one page, plus a QR code form that puts the people you meet after a gig or a shoot into your CRM.",
        "A CRM for musicians and creatives, filled in by the people you meet", "For musicians, designers, photographers and illustrators",
        "A CRM for musicians and creatives has to start where your contacts do: at the merch table, in the studio, after a shoot. Mailroom puts your mailboxes on one page and lets the people you meet type their own details.",
        shot("people"), secs, faq,
        [("/lets-stay-in-contact/", "A QR code contact form"), ("/multiple-inboxes-one-view/", "Multiple email accounts in one view"),
         ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"), ("/email-for-freelancers/", "Email for freelancers")])


def consultants_page():
    secs = [
     ("Your week, without Mailroom", ul([
        "On Tuesday a prospect answers your proposal. They used the address you gave them for the project, not the one on your website.",
        "You have three proposals out. You know the amounts, but not which one you meant to chase on Thursday.",
        "A request for a discovery call, sent through your website, sits in a mailbox you check twice a week.",
        "A client from last spring writes again. You remember it was a good project, but not what you agreed."])),
     ("What changes", ul([
        "<b>Each morning.</b> The Digest lists all your mailboxes on one page, with a line that counts what needs you, such as 7 threads need you. If you cannot answer today, press Remind me and it returns tomorrow, next week or a day you pick. See <a href=\"/multiple-inboxes-one-view/\">multiple email accounts in one view</a>.",
        "<b>Each proposal.</b> Press + Opp on the enquiry. It becomes a card on your Clients board with the person, the company, a next step such as call on Thursday, and a date. See <a href=\"/project-pipeline-for-freelancers/\">a project pipeline for freelancers</a>.",
        "<b>Each client.</b> A contact card with company, job title, notes from the call and a tag. It appears after you have written to each other, and you can set a reminder for the follow-up in March. See <a href=\"/simple-crm-for-freelancers/\">a simple CRM for freelancers</a>.",
        "<b>Each week.</b> The Reminders column of your board gathers contact reminders and the mail you put off, so nothing waits in a place you forgot to look. See <a href=\"/project-pipeline-for-freelancers/\">the pipeline</a>."])),
     ("The starter pack for your trade", f'''<p>Consultant or coach adds three categories to the Digest: Leads &amp; calls, Proposals &amp; contracts and Invoices. They sort by words in the subject, such as enquiry, discovery call, proposal, quote, contract and invoice. The Invoices category lists mail about invoices. It does not make any. The pack adds three tags (Lead, Client and Partner) and a Clients board with the stages Lead, Discovery call, Proposal, Signed and Closed, and the outcomes Won, Lost and Not now. It also renames Projects to Deals, so the tab reads in your words. {PACK_UNDO}</p>'''),
     ("What it does not do for you", '''<p>It does not write proposals, hold contracts or ask for a signature, and it sends no invoices. It has no time tracking, and no deal values or forecasts, so nothing adds up what your pipeline is worth. It has no team sharing, so an associate or an assistant cannot work in your account.</p>
<p>Mailroom sends replies to mail you received. It cannot start a new mail to a prospect, so you write your proposals in your mail app. Independent consultants usually keep a document tool for proposals and contracts, an invoicing tool and a calendar for calls next to a tool like this. If a client gave you a Microsoft 365 mailbox, it connects with a Microsoft sign-in (some work accounts need their IT admin to approve Mailroom first).</p>'''),
    ]
    faq = [("Can I write a new email to a prospect from Mailroom?",
            "No. Mailroom sends replies only, to the person who wrote to you, after a check of the whole message and with 30 seconds to undo. You start a new mail in your mail app."),
           ("Where do I note what was said on a call?",
            "In the notes on the person's contact card. The card also lists your conversations with them and the pipeline card linked to them."),
           ("Is the Invoices category an invoicing tool?",
            "No. It is a category in your Digest that lists mail whose subject mentions invoices or payments. Mailroom makes no invoices."),
           ("Can an assistant see my pipeline?",
            "No. Mailroom is for one person and has no team sharing.")]
    seg_page("/for/consultants/", [FOR_YOU, ("Consultants and coaches", None)],
        "CRM for independent consultants | Mailroom",
        "A CRM for independent consultants and coaches: every mailbox on one page, open proposals on a board with a next step and a date. EUR 50 once, no subscription.",
        "A CRM for independent consultants, without the sales team", "For consultants and coaches",
        "A CRM for independent consultants has to be small enough to open every morning. Mailroom shows who is waiting on you across your mailboxes and keeps each open proposal on a board, with the next step and a date.",
        shot("digest"), secs, faq,
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"),
         ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/email-follow-up-reminders/", "Follow-up reminders")])


def pr_page():
    secs = [
     ("Your week, without Mailroom", ul([
        "Your media list is a spreadsheet from your last job, one from a client and a column of notes only you can read.",
        "A journalist you pitched in March answers in November, from a new address. Nothing tells you who she is or what you pitched.",
        "You want every food journalist who also writes for a weekly, and your columns say it three different ways.",
        "Twelve pitches go out on Tuesday. The answers arrive in three mailboxes."])),
     ("What changes", ul([
        "<b>Tags per beat, client and outlet.</b> Up to 100 tags, each with a colour, and a contact can carry several. Rename, merge or delete a tag when your naming drifts, and undo it. See <a href=\"/simple-crm-for-freelancers/\">a simple CRM for freelancers</a>.",
        "<b>Fields of your own.</b> Up to 10: a choice for the beat, text for the outlet, a date for the last pitch, a link for the portfolio. See <a href=\"/simple-crm-for-freelancers/\">the CRM</a>.",
        "<b>Import the list you have.</b> A CSV or Excel file of up to 5,000 rows, a LinkedIn connections export file or a vCard. You see a preview first, people are matched by email address only, and you can undo the whole import for 30 days. See <a href=\"/simple-crm-for-freelancers/\">how import works</a>.",
        "<b>Answers in one place.</b> A journalist who writes back lands in Needs you in the Digest, and her card lists your conversations. Follow each pitch on a Pitches board. See <a href=\"/multiple-inboxes-one-view/\">the Digest</a> and <a href=\"/project-pipeline-for-freelancers/\">the pipeline</a>."])),
     ("The starter pack for your trade", f'''<p>PR or agency adds two categories to the Digest: Press &amp; pitches and Clients. They sort by words in the subject, such as press, pitch, embargo, interview and campaign. It adds four tags (Journalist, Outlet, Client and Freelancer) and a Pitches board with the stages Idea, Pitched, Follow-up, Interested and Closed, and the outcomes Covered, Declined and Not now. {PACK_UNDO}</p>'''),
     ("What it does not do for you", '''<p>It is not a media database. It holds the people you enter, import or write to, and it finds no journalists and no addresses for you. It does not send a pitch to a list: there is no mail merge, no campaign and no bulk sending. Each reply is one message that you review. It does not follow coverage or report to clients, and it has no team sharing, so a second person at your agency cannot use your account.</p>
<p>PR freelancers usually keep a media database or monitoring service, a mail merge or newsletter tool for sending, and a shared document for client reports next to a contact tool like this.</p>'''),
    ]
    faq = [("Can one journalist have several tags?",
            "Yes. A contact can carry several tags, such as a beat and an outlet. You can rename, recolour, merge or delete a tag whenever you like, and undo it."),
           ("Can I import my media list from a spreadsheet?",
            "Yes. Save it as CSV or Excel (.xlsx, up to 5 MB and 5,000 rows). You see a preview before anything is saved, people are matched by email address only, and you can undo the whole import for 30 days."),
           ("Can I send a pitch to my whole list?",
            "No. Mailroom has no mail merge, campaigns or bulk sending. It sends one reply at a time, after you review it."),
           ("Does it find journalists' email addresses?",
            "No. It adds no data from outside sources. Contacts come from your mail, your imports, your contact form and what you type.")]
    seg_page("/for/pr/", [FOR_YOU, ("PR and small agencies", None)],
        "Contact management for PR freelancers | Mailroom",
        "Contact management for PR freelancers: tags per beat, client and outlet, fields of your own and a careful import with undo. EUR 50 once, no subscription.",
        "Contact management for PR freelancers: tags, fields and import", "For PR freelancers and small agencies",
        "In PR the contact book is the business. Mailroom keeps one card for each journalist and client, with tags you name and fields you add, and it fills in people from your mail as you write to each other.",
        shot("crm-list"), secs, faq,
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/multiple-inboxes-one-view/", "Multiple email accounts in one view"),
         ("/project-pipeline-for-freelancers/", "A project pipeline for freelancers")])


def founders_page():
    secs = [
     ("Your week, without Mailroom", ul([
        "An investor says to send the deck when you have the March numbers. You mean to. The thread is three weeks down.",
        "A pilot customer asks a question on the address you use for the product. You are in your personal inbox, answering an advisor.",
        "Investors are in one spreadsheet and customers in another, and you remember the rest.",
        "You are alone, so nobody asks whether you followed up with her."])),
     ("What changes", ul([
        "<b>Two boards.</b> The pack brings an Investors board with the stages Intro, Pitch, Diligence, Term sheet and Closed. Add a second board for customers with stages you name, such as Trial, Pilot and Paying. You can have up to 10 boards. See <a href=\"/project-pipeline-for-freelancers/\">a project pipeline for freelancers</a>.",
        "<b>A next step on every card.</b> Each card holds a next step and a date, such as send the March numbers on 3 December. The Reminders column collects the rest. See <a href=\"/project-pipeline-for-freelancers/\">the pipeline</a>.",
        "<b>Mail that matters first.</b> The Digest has an Investors category and a Customers category. An investor who writes and has not had your answer yet is in Needs you. See <a href=\"/multiple-inboxes-one-view/\">multiple email accounts in one view</a>.",
        "<b>A card for each person.</b> Tag them Investor, Customer or Advisor, keep notes on what they asked, and set a reminder date. See <a href=\"/simple-crm-for-freelancers/\">a simple CRM for freelancers</a>."])),
     ("The starter pack for your trade", f'''<p>Founder fundraising adds two categories to the Digest: Investors, which sorts by words such as investor, term sheet, pitch deck, due diligence and fundraising, and Customers, which sorts by words such as customer, demo, trial and pilot. It adds three tags (Investor, Customer and Advisor) and one board, Investors, with the outcomes Invested, Passed and Later. The customer board is yours to make. {PACK_UNDO}</p>'''),
     ("What it does not do for you", '''<p>It has no cap table. It has no deal values or forecasts, so the pipeline does not add up what you are raising, and Invested is a label, not an amount. It stores no documents, so a data room or a shared deck lives somewhere else. It sends no investor updates: there are no campaigns and no bulk sending. It has no billing for customers.</p>
<p>It has no team sharing, so when you hire your first colleague, they cannot use your account. Solo founders usually keep a spreadsheet for the cap table and the numbers, a document-sharing tool for the deck and a billing tool for customers next to a tool like this.</p>'''),
    ]
    faq = [("Can I keep investors and customers apart?",
            "Yes. Each has its own board, and the pack adds a category for each in the Digest. You can have up to 10 boards, each with 2 to 12 stages that you name."),
           ("Does it track how much I have raised?",
            "No. There are no deal values or forecasts. A card has a next step, a date and notes, and a final outcome such as Invested, Passed or Later."),
           ("Can a co-founder use it too?",
            "Not in the same account. Mailroom is for one person and has no team sharing."),
           ("What happens to a card that moves to another board?",
            "It goes to the stage in the same position on the other board, and you can undo the move.")]
    seg_page("/for/founders/", [FOR_YOU, ("Solo founders", None)],
        "Simple CRM for solo founders | Mailroom",
        "A simple CRM for solo founders: one board for investors, one for customers, and one page for the mail from both. EUR 50 once, no subscription.",
        "A simple CRM for solo founders: investors on one board, customers on another", "For solo founders",
        "A simple CRM for solo founders has to hold two kinds of conversation without mixing them: the investors you are courting and the customers you are winning. Mailroom gives each its own board, and one morning page for the mail from both.",
        shot("pipeline"), secs, faq,
        [("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"), ("/multiple-inboxes-one-view/", "Multiple email accounts in one view"),
         ("/simple-crm-for-freelancers/", "A simple CRM for freelancers")])


# ---------------- chunk 3: the compare hub and five compare pages ----------------
# Facts about other tools come only from the list in docs/site/GROWTH-PLAN.md (their makers' own public pages, 20 Nov 2026).
# No competitor prices in numbers, no claims beyond that list. Tools are named in plain text only.
CHECKED = "As of 20 November 2026, from what the makers say about their own tools in public. Tools change: look at their site for today's features and prices."
WRONG = 'Something here wrong or out of date? Write to <a href="mailto:support@mailroom.studio">support@mailroom.studio</a> and it gets fixed.'
CHECK = "Check their site"


def tm_line(names):
    return " ".join(f"{n} is a trademark of its owner. Mailroom is not affiliated with it." for n in names)


def sbs(caption, heads, rows):
    """Side by side. A table on a wide screen; on a phone every row becomes a stacked card (see .sbs in style.css)."""
    th = "".join(f'<th scope="col">{E(h)}</th>' for h in heads)
    trs = ""
    for r in rows:
        cells = "".join(f'<td data-label="{E(heads[i])}">{c}</td>' for i, c in enumerate(r[1:], 1))
        trs += f'<tr><th scope="row">{r[0]}</th>{cells}</tr>\n'
    return f'<table class="sbs"><caption>{caption}</caption><thead><tr>{th}</tr></thead>\n<tbody>\n{trs}</tbody></table>'


def mr_is(extra=""):
    return ('<p>Mailroom is a web app for one person. It reads up to six mailboxes and puts them on one page, sorted into your own categories, with the mail that needs you first. '
            'Beside that it has a simple CRM, a pipeline for your projects and a contact form for the people you meet. You keep your mail app. '
            'It costs EUR 50 plus VAT, once, with a 14-day refund. It is new, and the tools on this page have been on sale longer.</p>' + extra)


def compare_page(path, title, desc, h1, crumb, lead, tool, tool_html, mr_html, table, pick_tool, pick_mr, both, faq, more, tms):
    secs = [(f"What {tool} is", tool_html), ("What Mailroom is", mr_html), ("Side by side", table),
            (f"Pick {tool} if", ul(pick_tool)), ("Pick Mailroom if", ul(pick_mr)), ("Can you use both?", both)]
    top = f'<div class="datebox"><p>{CHECKED}</p></div>\n'
    bottom = f'<p class="wrong">{WRONG}</p>\n<p class="small">{tm_line(tms)}</p>\n'
    seg_page(path, [COMPARE_CRUMB, (crumb, None)], title, desc, h1, "Compare", lead, "", secs, faq, more, top=top, bottom=bottom)


def streak_page():
    compare_page("/compare/streak/", "Mailroom and Streak: which fits a freelancer?",
        "Streak is a CRM inside Gmail. Mailroom is a page of its own for one person and many kinds of mailbox. When to pick which. Checked 20 Nov 2026.",
        "A Streak alternative for mail that is not only Gmail", "Mailroom and Streak",
        "Streak is a CRM that lives inside Gmail. Mailroom is a separate page that reads up to six mailboxes of several kinds, for one person. If you use Gmail and want your pipeline inside your inbox, Streak is built for that, and if your mail is not only Gmail or you want to pay once, Mailroom may fit.",
        "Streak",
        '<p>Streak is a CRM that works inside Gmail as a browser extension. It needs a Gmail or Google Workspace account. It has pipelines and mail merge, and it is made for teams as well as individuals. Paid plans are a subscription per user, and a free plan exists. Their pricing page has today\'s plans.</p>',
        mr_is("<p>It connects Gmail, iCloud, Yahoo, Fastmail and most other providers, and Outlook or Microsoft 365 mailboxes with a Microsoft sign-in.</p>"),
        sbs("Streak and Mailroom, side by side. Streak facts are from its makers' public pages.", ["Topic", "Streak", "Mailroom"], [
            ("Where it works", "Inside Gmail, as a browser extension", "On a web page of its own, beside whichever mail app you use"),
            ("Mailboxes", "A Gmail or Google Workspace account", "Up to 6: Gmail, iCloud, Yahoo, Fastmail, most other providers, and Outlook or Microsoft 365 with a Microsoft sign-in"),
            ("Made for", "Teams as well as individuals", "One person. No team sharing"),
            ("Pipelines", "Yes", "Yes: up to 10 boards with stages you name"),
            ("Mail to many people", "Mail merge", "None. One reply at a time, each one reviewed"),
            ("Price", "A subscription per user, and a free plan exists. See their pricing page", "EUR 50 plus VAT, once, with a 14-day refund")]),
        ["You live in Gmail or Google Workspace and want the pipeline inside it.",
         "You work with other people who need to see the same pipeline.",
         "You want mail merge.",
         "You would like to start on a free plan."],
        ["You are one person and have no use for team features.",
         "Your mail is not only Gmail: you also use iCloud, Yahoo, Fastmail or your own domain.",
         "You prefer a page of its own to a browser extension.",
         "You want to pay once."],
        "<p>Possibly. Mailroom reads your Gmail mailbox and changes nothing in it, so you could keep Streak for a shared pipeline and use Mailroom for the morning page. The two would hold separate lists of people, and you would pay for both.</p>",
        [("Does Mailroom work inside Gmail like Streak?", "No. Mailroom is a separate web page, not a browser extension. It connects to your Gmail mailbox with an app password and reads it from there."),
         ("Does Mailroom work with iCloud or Fastmail?", "Yes. iCloud, Yahoo and Fastmail connect with an app password, and most other providers work too. Outlook and Microsoft 365 mailboxes connect with a Microsoft sign-in."),
         ("Does Mailroom have mail merge?", "No. It has no mail merge, campaigns or bulk sending. Replies go out one at a time, after you review them.")],
        [("/project-pipeline-for-freelancers/", "A project pipeline for freelancers"), ("/compare/", "Mailroom and the alternatives")],
        ["Streak"])


def folk_page():
    compare_page("/compare/folk/", "Mailroom and folk: which fits one person?",
        "folk is a CRM aimed at teams. Mailroom is a simple CRM for one person that starts from your mail. What each does and when to pick which. Checked 20 Nov 2026.",
        "A folk alternative for one person", "Mailroom and folk",
        "folk is a CRM aimed at teams. Mailroom is a simple CRM for one person that starts from your mail. If you want to add people from LinkedIn and send email sequences with a team, folk is built for that, and if you work alone and your people come from your mail and from meeting them, Mailroom is sized for it.",
        "folk",
        "<p>folk is a CRM aimed at teams, sold as a subscription per member. It has a browser extension, folkX, to add people from LinkedIn and the web, contact enrichment, email sequences and campaigns, and pipelines. Their site has today's plans and features.</p>",
        mr_is("<p>People become contacts after a real two-way exchange in your mail, by hand, from an import file or from your own contact form. Nothing is fetched about them from outside.</p>"),
        sbs("folk and Mailroom, side by side. folk facts are from its makers' public pages.", ["Topic", "folk", "Mailroom"], [
            ("Made for", "Teams", "One person. No team sharing"),
            ("Adding people", "A browser extension (folkX) for LinkedIn and the web, and contact enrichment", "From your mail after a two-way exchange, by hand, from an import file or from your contact form. No enrichment"),
            ("Email to many people", "Sequences and campaigns", "None. One reply at a time, each one reviewed"),
            ("Pipelines", "Yes", "Yes: up to 10 boards with stages you name"),
            ("Mail that needs you", CHECK, "The Digest: up to 6 mailboxes on one page, with the people waiting on you first"),
            ("Price", "A subscription per member", "EUR 50 plus VAT, once, with a 14-day refund")]),
        ["You work in a team that shares one list of people.",
         "You want to add people straight from LinkedIn and the web with an extension.",
         "You want contact enrichment.",
         "You want to send email sequences or campaigns."],
        ["You work alone and have no use for team features.",
         "Your people come from your mail and from meeting them, not from a list.",
         "You do not want sequences or campaigns, and you like that every reply is reviewed.",
         "You want one page for the mail from several mailboxes.",
         "You want to pay once."],
        "<p>If folk lets you export your people as a CSV file (check their site), Mailroom can import it. You see a preview first, nothing you already wrote is overwritten unless you tick it, and you can undo the whole import for 30 days. A LinkedIn connections export file works the same way.</p>",
        [("Does Mailroom find or enrich contact details?", "No. It adds no data from outside sources. People come from your mail, your imports, your contact form and what you type."),
         ("Can Mailroom send email sequences?", "No. There are no sequences, campaigns or bulk sending. Replies go out one at a time, after you review them."),
         ("Can I add people from LinkedIn?", "Not by connecting to it. Mailroom reads the export file of your LinkedIn connections, shows a preview and saves nothing until you press Import.")],
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/compare/", "Mailroom and the alternatives")],
        ["folk"])


def honeybook_page():
    compare_page("/compare/honeybook-dubsado/", "Mailroom and HoneyBook or Dubsado: what do you need?",
        "HoneyBook and Dubsado run client work with proposals, contracts and invoices. Mailroom is a simple CRM with none. When to pick which. Checked 20 Nov 2026.",
        "HoneyBook, Dubsado, or a simple CRM without invoices", "Mailroom and HoneyBook or Dubsado",
        "HoneyBook and Dubsado are client-management platforms, with proposals, contracts and invoices. Mailroom has none of those: it is a morning page for your mail with a simple CRM and a pipeline. If you need to propose, sign and bill in one tool, pick one of them. If you only need to know who is waiting on you, Mailroom is enough.",
        "HoneyBook or Dubsado",
        "<p>HoneyBook is a client-management platform for service businesses, with proposals, contracts with e-signature, invoices, online payments, scheduling and automations. It is a monthly or yearly subscription, plus payment processing fees. It is offered to businesses in a limited list of countries, so check that it is offered in your country.</p>"
        "<p>Dubsado is a client-management platform with forms, proposals, contracts, invoices with payment plans, a scheduler, automated workflows and a client portal. It is a monthly or yearly subscription.</p>",
        mr_is(),
        sbs("HoneyBook, Dubsado and Mailroom, side by side. Facts about the other two are from their makers' public pages.", ["Topic", "HoneyBook and Dubsado", "Mailroom"], [
            ("Proposals and contracts", "Both: proposals and contracts. HoneyBook has e-signature", "No proposals, no contracts"),
            ("Invoices and payments", "Both: invoices. HoneyBook has online payments, Dubsado has payment plans", "No invoices, no payments"),
            ("Scheduling and workflows", "HoneyBook: scheduling and automations. Dubsado: a scheduler and automated workflows", "None. Moving a card never sends or changes any mail"),
            ("Clients and forms", "Dubsado has forms and a client portal", "A contact form for people you meet, with a QR code. No client portal"),
            ("Your mail", CHECK, "Reads up to 6 mailboxes and shows who needs you on one page"),
            ("Price", "A monthly or yearly subscription. HoneyBook adds payment processing fees", "EUR 50 plus VAT, once, with a 14-day refund")]),
        ["You want proposals, contracts and invoices in the same tool as your client records.",
         "You want clients to pay online, or to sign a contract with e-signature.",
         "You want scheduling and automated workflows, or a client portal.",
         "You want to use HoneyBook and it is offered in your country."],
        ["You already have a way to write proposals, sign contracts and send invoices.",
         "You want to see the mail that needs you, from several mailboxes, on one page.",
         "You want contacts to come from your mail instead of from a form you set up.",
         "You do not want a monthly or yearly subscription."],
        "<p>Yes, because they do different jobs. Mailroom reads mail and never touches invoices, contracts or payments. Whether two tools are worth it is for you to judge.</p>",
        [("Does Mailroom send invoices or contracts?", "No. It has no invoices, quotes, contracts, payments, scheduling or automations."),
         ("Can a client log in to Mailroom?", "No. There is no client portal. The contact form is for people you meet: they type their details and you decide what to do with them."),
         ("Is HoneyBook offered where I live?", "HoneyBook is offered to businesses in a limited list of countries, so check that it is offered in your country. Mailroom is sold by Mailroom by GvK in Portugal, and Stripe adds the VAT at checkout.")],
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/compare/", "Mailroom and the alternatives")],
        ["HoneyBook", "Dubsado"])


def superhuman_page():
    compare_page("/compare/superhuman-fyxer/", "Mailroom, Superhuman Mail and Fyxer: which fits?",
        "Superhuman Mail is an email app, Fyxer an AI assistant on Gmail and Outlook. Mailroom is a page beside your mail app. When to pick which. Checked 20 Nov 2026.",
        "Superhuman or Fyxer, or a page beside your mail app?", "Mailroom, Superhuman and Fyxer",
        "Superhuman Mail replaces the app you read mail in, and Fyxer is an AI assistant on top of Gmail and Outlook. Mailroom replaces nothing: it is a page beside your mail app that shows who needs you. If you use Gmail or Microsoft 365 and want AI to sort and draft, pick one of them. If some mailboxes are of other kinds, Mailroom connects them.",
        "Superhuman Mail or Fyxer",
        "<p>Superhuman Mail is an email app: it replaces the app you read mail in. It works with Gmail and Microsoft 365 or Outlook accounts only, has AI features for writing and triage, and is a subscription per person with no free plan.</p>"
        "<p>Fyxer is an AI assistant that works on top of Gmail and Outlook. It sorts mail into categories, drafts replies in your tone for you to review, and takes meeting notes. It is a subscription.</p>",
        mr_is("<p>Outlook and Microsoft 365 mailboxes connect with a Microsoft sign-in, with no app password. Some work or school accounts need their IT admin to approve Mailroom first.</p>"),
        sbs("Superhuman Mail, Fyxer and Mailroom, side by side. Facts about the other two are from their makers' public pages.", ["Topic", "Superhuman Mail", "Fyxer", "Mailroom"], [
            ("What it is", "An email app that replaces the one you read mail in", "An AI assistant on top of Gmail and Outlook", "A page beside your mail app, with a CRM and a pipeline"),
            ("Mailboxes", "Gmail and Microsoft 365 or Outlook accounts only", "Gmail and Outlook", "Gmail, iCloud, Yahoo, Fastmail, most other providers, and Outlook or Microsoft 365"),
            ("Sorting", "AI features for triage", "Sorts mail into categories", "Your own categories, by rules you write. AI sorting of what the rules miss is optional and off by default"),
            ("Writing", "AI features for writing", "Drafts replies in your tone for you to review", "An optional AI draft when you press the button, newest message only. You review it"),
            ("Meetings", CHECK, "Takes meeting notes", "None"),
            ("Price", "A subscription per person, no free plan", "A subscription", "EUR 50 plus VAT, once, with a 14-day refund")]),
        ["Your mail is Gmail or Microsoft 365 or Outlook.",
         "You want your mail app replaced by one with AI built in (Superhuman Mail).",
         "You want AI to sort your mail and draft replies in your tone (Fyxer).",
         "You want meeting notes (Fyxer)."],
        ["You want to keep the mail app you have.",
         "Some of your mailboxes are iCloud, Yahoo, Fastmail or your own domain.",
         "You want to write your own sorting rules, and use AI only if you switch it on.",
         "You want a CRM and a pipeline on the same page.",
         "You want to pay once."],
        "<p>Yes. Mailroom connects to your mailbox, not to your mail app, so it does not matter which app you read in. It reads the mailbox and changes nothing. You would pay for both.</p>",
        [("Does Mailroom work with Outlook or Microsoft 365 mailboxes?", "Yes. They work with a Microsoft sign-in, with no app password. Some work or school accounts need their IT admin to approve Mailroom first. Gmail, iCloud, Yahoo, Fastmail and most other providers work too."),
         ("Does Mailroom sort my mail with AI?", "By rules you write, and Wrong bucket? teaches it. AI sorting of the mail your rules miss is optional and off by default. The other optional AI is a reply draft that you ask for and review before sending."),
         ("Do I have to stop using my mail app?", "No. Mailroom sits beside the app you read mail in.")],
        [("/multiple-inboxes-one-view/", "Multiple email accounts in one view"), ("/compare/", "Mailroom and the alternatives")],
        ["Superhuman Mail", "Fyxer"])


def spreadsheet_page():
    compare_page("/compare/spreadsheet-notion/", "Spreadsheet or Notion as a CRM: is it enough?",
        "For many freelancers a spreadsheet or a Notion template is enough. When it is, when Mailroom starts to earn its place, and how to move. Checked 20 Nov 2026.",
        "When a spreadsheet or a Notion template is enough, and when it is not", "A spreadsheet or Notion",
        "For many freelancers a spreadsheet is all the CRM they need. A Notion template is the same idea with more room. This page says when to stay with one, and when Mailroom starts to earn its place.",
        "a spreadsheet or Notion template",
        "<p>A spreadsheet or a Notion template is free or nearly free, and endlessly flexible. You type everything in yourself, and nothing arrives from your mail. You get no reminders unless you build them. Your data stays in a tool you already use.</p>",
        mr_is("<p>It is less flexible than a blank sheet. It gives you contact cards with up to 10 fields of your own, and boards with stages you name.</p>"),
        sbs("A spreadsheet or Notion template and Mailroom, side by side.", ["Topic", "Spreadsheet or Notion template", "Mailroom"], [
            ("Cost", "Free or nearly free", "EUR 50 plus VAT, once"),
            ("Shape", "Whatever you build, endlessly flexible", "Fixed shapes: contact cards with up to 10 fields of your own, and boards with stages you name"),
            ("Getting people in", "You type everything in", "From your mail after a two-way exchange, from an import, from a QR code form, or by hand"),
            ("Reminders", "None unless you build them", "Reminder dates, Remind me on a mail, and an optional morning mail"),
            ("Your mail", "Nothing arrives from it, and the tool needs no access to it", "Reads up to 6 mailboxes, never changing them, once you connect each one"),
            ("Where the data sits", "In a tool you already use", "On Mailroom's server in Switzerland. One download exports everything")]),
        ["You have a few dozen people and you know most of them.",
         "You enjoy building a sheet that fits the way you work.",
         "You do not want to give any tool access to your mail.",
         "You want to spend nothing, and your data is already in a tool you use."],
        ["You have lost a reply since you last updated the sheet.",
         "Typing people in has become a chore, so the sheet is out of date.",
         "You want people to arrive from your mail, and reminders without building them.",
         "You use several mailboxes and want them on one page."],
        "<p>Yes. Save your sheet as a CSV or Excel file (.xlsx, up to 5 MB and 5,000 rows) and import it. You see a preview first, people are matched by email address only, and you can undo the whole import for 30 days. Keep the sheet until you trust the result.</p>",
        [("Is a spreadsheet really enough?", "For many people, yes. If you have a few dozen contacts, you remember to update them and you rarely lose track of a reply, you do not need a CRM."),
         ("Can I import my spreadsheet into Mailroom?", "Yes, as a CSV or Excel file. You see a preview before anything is saved, and you can undo the whole import for 30 days."),
         ("What do I give up by moving from a spreadsheet?", "Some flexibility, and some privacy: Mailroom has fixed shapes, and it needs a password or sign-in for each mailbox you connect. You get contacts from your mail, reminders and a morning page, and you can export everything in one download.")],
        [("/simple-crm-for-freelancers/", "A simple CRM for freelancers"), ("/compare/", "Mailroom and the alternatives")],
        ["Notion"])


def compare_hub():
    path = "/compare/"
    secs = [
     ("Mail apps", '''<p>A mail app replaces the one you read and write mail in. Superhuman Mail is one: it works with Gmail and Microsoft 365 or Outlook accounts, has AI features for writing and triage, and is a subscription per person. Mailroom does not replace your mail app. It sits beside it and shows who needs you across up to six mailboxes. <a href="/compare/superhuman-fyxer/">Mailroom, Superhuman Mail and Fyxer</a></p>'''),
     ("AI layers on Gmail or Outlook", '''<p>Fyxer is an AI assistant on top of Gmail and Outlook. It sorts mail into categories, drafts replies in your tone for you to review and takes meeting notes. Pick one if you want AI to do the sorting and the first drafts. Mailroom sorts by rules you write (AI sorting of what the rules miss is optional and off by default), and drafts only when you press the button.</p>'''),
     ("Team CRMs", '''<p>Streak works inside Gmail, and folk is aimed at teams. Their paid plans are subscriptions, per user or per member. Pick one if more than one person needs the same list. Mailroom is for one person, with no team sharing. <a href="/compare/streak/">Mailroom and Streak</a> · <a href="/compare/folk/">Mailroom and folk</a></p>'''),
     ("Client-management suites", '''<p>HoneyBook and Dubsado run client work: proposals, contracts, invoices and more, for a monthly or yearly subscription. Pick one if you need to propose, sign and bill in one place. Mailroom has none of that. It fits if you already have a way to bill. <a href="/compare/honeybook-dubsado/">Mailroom and HoneyBook or Dubsado</a></p>'''),
     ("A spreadsheet or a Notion template", '''<p>Free or nearly free, and endlessly flexible. For many freelancers it is enough, and if it is working for you, keep it. Mailroom starts to earn its place when typing people in becomes a chore and replies get lost between mailboxes. <a href="/compare/spreadsheet-notion/">When a spreadsheet or Notion is enough</a></p>'''),
     ("Spark and HEY", '''<p>Spark is an email app with a combined inbox for several accounts. HEY is an email service with its own address and its own way of screening mail. Both are where you read mail. Mailroom sits beside the mail app you keep, so it has no page against them.</p>'''),
     ("What Mailroom has and does not have", sbs("Mailroom only, with no other tool in the table.", ["What", "Mailroom"], [
        ("Works beside any mail app", "Yes"),
        ("Gmail, iCloud, Yahoo, Fastmail, most other providers", "Yes, up to 6 mailboxes"),
        ("Outlook and Microsoft 365 mailboxes", "Yes, with a Microsoft sign-in"),
        ("Simple CRM, pipeline and contact form", "Yes"),
        ("AI reply drafts", "Optional, when you press the button. You review every draft"),
        ("Sharing with a team", "No. It is for one person"),
        ("Invoices, contracts and payments", "No"),
        ("Scheduling, automations, sequences and campaigns", "No"),
        ("Contact enrichment, meeting notes", "No"),
        ("Price", "EUR 50 plus VAT, once, with a 14-day refund"),
        ("Age", "New")]) + "<p>Prices of the other tools are not printed here. Their own sites have the numbers.</p>"),
    ]
    top = f'<div class="datebox"><p>{CHECKED}</p></div>\n'
    bottom = f'<p class="wrong">{WRONG}</p>\n<p class="small">{tm_line(["Superhuman Mail", "Fyxer", "Streak", "folk", "HoneyBook", "Dubsado", "Notion", "Spark", "HEY"])}</p>\n'
    faq = [("Is Mailroom the right tool for everyone?", "No. It is for one person who has several mailboxes. If you work in a team or need invoices and contracts, one of the other kinds of tool may fit you."),
           ("Why are there no prices of the other tools here?", "They change, so a number printed here would soon be out of date. Their own sites have today's prices."),
           ("Can I use Mailroom with a tool on this page?", "Mailroom connects to your mailbox, not to your mail app, so it sits beside the mail app you keep. Each page says more.")]
    seg_page(path, [("Compare", None)], "Mailroom and the alternatives, by kind of tool",
        "Mailroom and the alternatives: mail apps, AI layers, team CRMs, client suites and a spreadsheet. When each fits, and when Mailroom does. Checked 20 Nov 2026.",
        "Mailroom and the alternatives", "Compare",
        "Five kinds of tool do jobs that overlap with Mailroom. Each is the right choice for some people, and Mailroom is not the right choice for everyone. This page says which is which.",
        "", secs, faq,
        [("/compare/streak/", "Streak"), ("/compare/folk/", "folk"), ("/compare/honeybook-dubsado/", "HoneyBook and Dubsado"),
         ("/compare/superhuman-fyxer/", "Superhuman and Fyxer"), ("/compare/spreadsheet-notion/", "A spreadsheet or Notion")], top=top, bottom=bottom)



# The privacy page is made from the same file as the app's /privacy (one source). Only {{ limits.NAME }} and {{ app }}
# may appear in it; SITE_LIMITS must equal the app's legal_limits() for the default settings (tests/test_legal.py).
PRIVACY_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "mailroom_web", "templates", "legal", "privacy_text.html")
# The server's autopilot builds the site from `git archive HEAD site docs/site` only, so mailroom_web/ is not there.
# A full checkout refreshes this copy on every build; the autopilot reads it. tests/test_site.py keeps the two equal.
PRIVACY_COPY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "privacy_text.html")
SITE_LIMITS = {"retention_months": 12, "backup_days": 30, "ai_limit": 100, "mailbox_limit": 6, "session_days": 30, "link_life": "4 hours"}


def shared_text(source, copy, limits):
    """A text the app and the site share: read from the app's template (refreshing the copy in docs/site), or from
    that copy when only site/ and docs/site are present (the autopilot)."""
    import re
    name = os.path.basename(source)
    if os.path.exists(source):
        raw = open(source, encoding="utf-8").read()
        if not os.path.exists(copy) or open(copy, encoding="utf-8").read() != raw:
            open(copy, "w", encoding="utf-8").write(raw)
    else:
        raw = open(copy, encoding="utf-8").read()
    src = re.sub(r"\{#.*?#\}\n?", "", raw, flags=re.S)
    src = re.sub(r"\{\{\s*limits\.(\w+)\s*\}\}", lambda m: str(limits[m.group(1)]), src)
    src = re.sub(r"\{\{\s*app\s*\}\}", APP, src)
    if "{{" in src or "{%" in src:
        raise SystemExit(f"{name} uses template code build.py cannot fill")
    return src


def privacy_text():
    return shared_text(PRIVACY_SOURCE, PRIVACY_COPY, SITE_LIMITS)


def privacy():
    body = head("Privacy policy of Mailroom", "How Mailroom treats your data and the data of the people in your mail: what is kept, where, why, for how long, who can see it and your rights.", "/privacy/") + \
        '<div class="wrap narrow prose">\n<p class="crumbs"><a href="/">Mailroom</a> / Privacy</p>\n' + privacy_text() + "</div>\n" + foot()
    write("privacy/index.html", body)


# "How Mailroom uses AI" (slice 65): the same text as the app's /help/ai, from one source, like the privacy page.
# Only {{ limits.NAME }} and {{ app }} may appear in it; AI_LIMITS must equal the app's ai_text_limits() for the
# default settings (tests/test_ai_page.py). tests/test_ai_page.py also keeps the copy in docs/site equal.
AI_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "mailroom_web", "templates", "help", "ai_text.html")
AI_COPY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ai_text.html")
AI_LIMITS = {"ai_limit": 100, "ai_sort_limit": 200, "ai_sort_daily": 100, "preview_chars": 200, "draft_chars": 6000,
             "own_drafts_minute": 20}


def ai_page():
    path = "/how-mailroom-uses-ai/"
    crumbs = [("How Mailroom uses AI", path)]
    body = head("How Mailroom uses AI | Mailroom",
                "What AI does in Mailroom and what it never does: exactly what is sent, where it goes, the limits, and how to switch it off or remove your own key.",
                path, jsonld=[crumb_ld(crumbs)]) + \
        '<div class="wrap narrow prose">\n' + crumbs_html([("How Mailroom uses AI", None)]) + "\n<h1>How Mailroom uses AI</h1>\n" + \
        shared_text(AI_SOURCE, AI_COPY, AI_LIMITS) + \
        '<p class="related">More: <a href="/security/">Privacy and security</a> · <a href="/privacy/">Privacy policy</a> · <a href="/pricing/">Pricing</a></p>\n</div>\n' + foot()
    write("how-mailroom-uses-ai/index.html", body)


def notfound():
    pages = [("/multiple-inboxes-one-view/", "The morning view"), ("/simple-crm-for-freelancers/", "A simple CRM for freelancers"),
             (href("/project-pipeline-for-freelancers/"), "The pipeline"), (href("/lets-stay-in-contact/"), "The contact form"),
             (href("/compare/"), "Mailroom and the alternatives"), ("/email-for-freelancers/", "Email for freelancers"),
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
    return (["/", "/pricing/", "/faq/", "/multiple-inboxes-one-view/", "/simple-crm-for-freelancers/"] + [p["path"] for p in PAGES] + [p for p, on in LIVE.items() if on] + ["/how-mailroom-uses-ai/", "/privacy/"])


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
    home(); pricing(); faq_page(); support_pages(); digest_page(); crm_page(); pipeline_page(); form_page(); security_page(); creatives_page(); consultants_page(); pr_page(); founders_page(); compare_hub(); streak_page(); folk_page(); honeybook_page(); superhuman_page(); spreadsheet_page(); ai_page(); privacy(); notfound(); sitemap_robots()


if __name__ == "__main__":
    build_pages()
    write("og.svg", OG); write("favicon.svg", FAV)
    upload_list()
    print("built")
