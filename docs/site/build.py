#!/usr/bin/env python3
"""Generates the static pages in ../../site from the content below.
Run: python3 docs/site/build.py   (no dependencies)"""
import json, os, html, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import siteedit
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "site")
BASE = "https://mailroom.studio"
APP = "https://app.mailroom.studio"
DATE = "2026-11-17"
E = html.escape

LOGO = ('<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="1" y="1" width="24" height="24" rx="4" fill="none" stroke="currentColor" stroke-width="1.5"/>'
        '<path d="M5 9l8 5.5L21 9" fill="none" stroke="#2563eb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 17h6" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>')

FAQ = [
 ("Does Mailroom replace my mail app?",
  "No. Keep reading and writing mail where you do now. Mailroom is the page you open each morning to see who is waiting on you, and what you promised to come back to."),
 ("How can I see who I haven't replied to?",
  "Mailroom looks at the conversations in all your connected mailboxes. A conversation is \"waiting on you\" when the last message is from a real person (not a newsletter or an automatic message), you were a recipient, and you have not answered. The longest wait comes first. It clears by itself when you reply from any app, or you can mark it as needing no reply."),
 ("Can it handle several mailboxes at once?",
  "Yes, that is the point. You can connect up to 5 mailboxes and see them in one list. At launch Gmail, iCloud, Yahoo, Fastmail and mail on your own domain connect with an app password, a separate password you can revoke at any time. Sign-in for Outlook and Microsoft 365 is being set up and is not ready yet."),
 ("Where do my contacts come from?",
  "From your own mail. After you and someone have written to each other, that person appears in Contacts with their name and address. Newsletters, no-reply and automatic mail never do. You can add a job title, phone number, tags and notes, merge two cards that are the same person, or hide one that is not a contact. There is no import from other contact apps yet."),
 ("Does it replace a CRM?",
  "For many freelancers, a simple one is enough. Mailroom keeps your contacts with notes, and a list of projects with a stage, a next step and the date it is due. It does not send invoices or quotes, handle money, run mail campaigns or share with a team."),
 ("Can I use it on my phone?",
  "Yes. Mailroom is a web app made for the phone first, so Today, Contacts and Projects all work at phone width. Nothing to install."),
 ("Does it change anything in my mailbox?",
  "It reads your mail without marking anything as read, and it never deletes, moves, labels or archives. The only two things it ever writes are a reply that you wrote and confirmed (sent through your own mail provider) and a copy of that reply in your Sent folder."),
 ("Will it send mail by itself?",
  "No. A reply goes out only after you press Review, look at the whole message and every recipient, and confirm. You then get a few seconds to undo. There is no bulk sending and no scheduled sending."),
 ("What does Mailroom store, and where?",
  "Headers (who, when, subject) and a short preview of at most 200 characters per message. Your contacts and projects: the names and addresses from those headers, plus whatever you type into them (notes, next steps). The full text of a message is fetched from your mailbox when you open it and is not stored. Mailroom is hosted in Switzerland (Infomaniak), a country with an EU adequacy decision. The full privacy policy is still a draft and will be published before anyone connects a mailbox."),
 ("What about the AI drafts?",
  "They are off until you switch them on in Settings, and they run only when you press the button. Only the newest message is used, and numbers, codes and similar private details are removed first. A message that looks private is not sent at all. When you press the button, the redacted text is sent to Anthropic's API to write the draft; Mailroom does not store it. The draft only fills the reply box: you edit it and you press send. Fair use is 100 drafts a month."),
 ("What does it cost, and what is fair use?",
  "EUR 50 once, excluding VAT. Fair use means up to 5 mailboxes, mail kept for 12 months, and 100 AI drafts a month. There is no monthly fee."),
 ("Can I take my data out, or delete it?",
  "Yes. You can export your data in one download (contacts as vCard, CSV and JSON, and your projects) and delete everything from inside the app, whenever you like."),
 ("Will it remind me to chase people who have not answered me?",
  "Not at launch. Mailroom starts with the replies you owe. You can set Later on any conversation so it comes back on the day you pick. Reminders for people who owe you an answer are not part of the first version."),
 ("When can I use it?",
  "It is not open yet. People on the waitlist are invited first, in a small beta, before sales open. There is no date to promise, and you will get one email when your place is ready."),
]

NAV = [("/who-have-i-not-replied-to/", "Who haven't I replied to?"),
       ("/email-follow-up-reminders/", "Follow-up reminders"),
       ("/multiple-inboxes-one-view/", "Several inboxes, one view"),
       ("/email-for-freelancers/", "For freelancers"),
       ("/simple-crm-for-freelancers/", "A simple CRM for freelancers")]

def head(title, desc, path, robots="index,follow", jsonld=None):
    url = BASE + path
    ld = "".join('<script type="application/ld+json">%s</script>\n' % json.dumps(j, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") for j in (jsonld or []))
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

def foot(script=False):
    links = "".join(f'<li><a href="{h}">{E(t)}</a></li>' for h, t in NAV)
    s = '<script src="/assets/join.js?v=1" defer></script>\n' if script else ""
    return f'''</main>
<footer><div class="wrap">
<div><b>Mailroom</b> · made by Guy van Koolwijk<br>
<a href="mailto:support@mailroom.studio">support@mailroom.studio</a></div>
<ul>{links}<li><a href="/privacy/">Privacy</a></li><li><a href="{APP}/terms">Terms</a></li></ul>
</div></footer>
{s}</body>
</html>
'''

ORG = {"@context": "https://schema.org", "@type": "Organization", "name": "Mailroom", "url": BASE + "/",
       "logo": BASE + "/favicon.svg", "email": "support@mailroom.studio"}
APPLD = {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Mailroom",
         "url": BASE + "/", "applicationCategory": "BusinessApplication", "operatingSystem": "Web browser",
         "description": "A web app for freelancers: get through your mail easier, manage your contacts better and track new project opportunities.",
         "offers": {"@type": "Offer", "price": "50", "priceCurrency": "EUR", "priceSpecification": {"@type": "UnitPriceSpecification", "price": "50", "priceCurrency": "EUR", "valueAddedTaxIncluded": False},
                    "url": BASE + "/#join", "description": "One payment, excluding VAT. Fair use: 5 mailboxes, 12 months of mail kept, 100 AI drafts a month."}}
def faqld(items):
    return {"@context": "https://schema.org", "@type": "FAQPage",
            "mainEntity": [{"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in items]}

# Pages the browser editor (site/edit/) can change: file -> page id. Keep in step with PAGE_DEFS in site/edit/lib.php.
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

MOCK = '''<div class="app" role="img" aria-label="Illustration of the Today screen: people waiting on a reply are listed first, then reminders that come back today.">
<div class="app-bar"><b>Today</b><span class="pill blue">3 waiting on you</span></div>
<div class="sec-h">Waiting on you</div>
<div class="row"><span class="who">Ana Ribeiro</span><span class="when">2 days</span><span class="what">Re: dates for the March workshop</span><span class="tags"><span class="pill">work</span></span></div>
<div class="row"><span class="who">Studio Noord</span><span class="when">4 days</span><span class="what">Quote for the album artwork</span><span class="tags"><span class="pill warn">longest</span></span></div>
<div class="row"><span class="who">Tom de Wit</span><span class="when">yesterday</span><span class="what">Good to meet you at the conference</span><span class="tags"><span class="pill">personal</span></span></div>
<div class="sec-h">Back today</div>
<div class="row"><span class="who">Lena Hoffmann</span><span class="when">back today</span><span class="what">Re: invoice for September</span><span class="tags"><span class="pill good">later</span></span></div>
</div>
<p class="example">Illustration, not a screenshot. Made-up people. Want the real thing? Try the demo.</p>'''

CONTACT_MOCK = '''<div class="app" role="img" aria-label="Illustration of a contact card: details, notes and what is waiting on you from this person.">
<div class="app-bar"><b>Ana Ribeiro</b><span class="pill">Client</span></div>
<div class="row"><span class="who">Studio Norte</span><span class="when">Designer</span><span class="what">ana@studio-norte.example</span><span class="tags"><span class="pill">first mail 8 months ago</span></span></div>
<div class="sec-h">Notes</div>
<div class="row"><span class="what">Prefers short mails. Pays on time. Spring catalogue in March.</span></div>
<div class="sec-h">Waiting on you</div>
<div class="row"><span class="what">Re: dates for the March workshop</span><span class="when">2 days</span></div>
<div class="sec-h">Projects</div>
<div class="row"><span class="what">Spring catalogue</span><span class="tags"><span class="pill blue">Active</span></span></div>
</div>
<p class="example">Illustration, not a screenshot. Made-up people.</p>'''

PROJECT_MOCK = '''<div class="app" role="img" aria-label="Illustration of the Projects screen: projects grouped by stage, each with a next step.">
<div class="app-bar"><b>Projects</b><span class="pill blue">1 next step due today</span></div>
<div class="sec-h">Talking</div>
<div class="row"><span class="who">Website for a bakery</span><span class="when">due today</span><span class="what">Next: send the quote</span><span class="tags"><span class="pill warn">due</span></span></div>
<div class="sec-h">Waiting on them</div>
<div class="row"><span class="who">Catalogue for Studio Norte</span><span class="when">Fri</span><span class="what">Next: ask about the print date</span></div>
<div class="sec-h">Closed</div>
<div class="row"><span class="who">Logo for a cafe</span><span class="when">won</span><span class="what">Invoice sent</span><span class="tags"><span class="pill good">Won</span></span></div>
</div>
<p class="example">Illustration, not a screenshot. Made-up projects.</p>'''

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

# ---------------- home ----------------
def home():
    title = "Mailroom: your mail, contacts and projects in one place"
    desc = "Get through your mail easier, manage your contacts better and track new project opportunities. A simple web app for freelancers. EUR 50 once, excl. VAT, no subscription. Waitlist open."
    faq_html = "".join(f"<details><summary>{E(q)}</summary><p>{E(a)}</p></details>" for q, a in FAQ)
    body = head(title, desc, "/", jsonld=[ORG, APPLD, faqld(FAQ)]) + f'''<div class="hero"><div class="wrap">
<div>
<span class="label">For freelancers and independents with several inboxes</span>
<h1>Your mail, your contacts and your next projects, in one place.</h1>
<p class="lead">Get through your mail easier, manage your contacts better, and track new project opportunities, to manage your life just a little better. Each morning Mailroom shows who is waiting on you across all your mailboxes, remembers the people you deal with, and keeps your next steps in front of you. You keep your mail app. Mailroom never acts on its own.</p>
<div class="cta-row">
<a class="btn" href="#join">Join the waitlist</a>
<a class="btn ghost" href="{APP}/demo">Try the demo</a>
</div>
<p class="note">The demo is open now, with made-up mail. EUR 50 once, excl. VAT, no subscription.</p>
</div>
<div>{MOCK}</div>
</div></div>

<section id="how"><div class="wrap">
<span class="label">How it works</span>
<h2>Three steps, a few minutes a morning</h2>
<p class="sub">Mailroom is a web app. Nothing to install, and it works on your phone.</p>
<div class="grid3">
<div class="card"><span class="k">01 · Connect</span><h3>Add your mailboxes</h3><p>Up to five: Gmail, iCloud, Yahoo, Fastmail or your own domain. Mailroom reads them. It does not mark anything as read.</p></div>
<div class="card"><span class="k">02 · Open Today</span><h3>See who is waiting on you</h3><p>People who wrote to you and got no answer, longest wait first. Newsletters and automatic mail are kept out of the way.</p></div>
<div class="card"><span class="k">03 · Clear it</span><h3>Reply, Done or Later</h3><p>Reply right there, mark it done, or set Later and it comes back on the day you choose. When the list is empty, you are finished.</p></div>
</div></div></section>

<section id="mail"><div class="wrap two">
<div>
<span class="label">Mail</span>
<h2>Know who you owe a reply to</h2>
<p class="sub">One list across all your mailboxes, longest wait first. Newsletters and automatic mail stay out of the way. Reply, mark it done, or set Later and it comes back on the day you choose.</p>
<p><a href="/who-have-i-not-replied-to/">How the list works</a></p>
</div>
<div>{MOCK}</div>
</div></section>

<section id="contacts"><div class="wrap two">
<div>
<span class="label">Contacts</span>
<h2>Everyone you deal with, built from your mail</h2>
<p class="sub">After you and someone have written to each other, they appear in Contacts. Add a job title, a phone number, tags and notes. See what is waiting on you from them and your latest conversations on one card. Merge doubles, hide what is not a contact. Newsletters never show up.</p>
<p><a href="/simple-crm-for-freelancers/">A simple CRM for freelancers</a></p>
</div>
<div>{CONTACT_MOCK}</div>
</div></section>

<section id="projects"><div class="wrap two">
<div>
<span class="label">Projects</span>
<h2>Track new opportunities, from first mail to won</h2>
<p class="sub">Press Track as project on a conversation and it becomes a project, with the person attached when they are already a contact. Move it from Open to Talking, Waiting on them, Active and Closed (won, lost or not now). Give it a next step and a date: when it is due, it shows on your Today screen.</p>
<p>A board on a computer, a simple list on a phone.</p>
</div>
<div>{PROJECT_MOCK}</div>
</div></section>

<section id="why"><div class="wrap">
<span class="label">Why a follow-up desk</span>
<h2>A unified inbox shows you everything. This shows you what needs you.</h2>
<p class="sub">If you run two to five mailboxes, for example personal, business and a side project, the replies you owe are scattered. A merged inbox puts all the mail in one pile. Mailroom answers one question instead: who is waiting on me? <a href="/multiple-inboxes-one-view/">More on several inboxes in one view</a>.</p>
<ul class="rules">
<li><b>Nothing is sent until you confirm.</b> You see the whole message and every recipient first, then get a few seconds to undo.</li>
<li><b>AI drafts only when you ask.</b> Off by default. A draft only fills the reply box; you edit it and you send it.</li>
<li><b>It never deletes, moves or labels your mail,</b> and it never marks it as read.</li>
<li><b>No bulk mail, no scheduled sends.</b> One reply, to one conversation, that you wrote.</li>
</ul>
</div></section>

<section id="privacy"><div class="wrap">
<span class="label">Your mail stays yours</span>
<h2>Your mail stays in your mailbox</h2>
<p class="sub">Mailroom keeps headers and a short preview (200 characters at most) so it can build your list, plus the contacts and projects you keep in it. The full text of a message is fetched from your mailbox when you open it, and is not stored. You can export your data and delete everything from inside the app at any time. Details in the <a href="/privacy/">privacy note</a>; the full policy and <a href="{APP}/terms">terms</a> are drafts until launch.</p>
</div></section>

<section id="price"><div class="wrap two">
<div>
<span class="label">Price</span>
<h2>EUR 50 once, excluding VAT</h2>
<div class="price-box">
<div class="amount">€50<small>one payment, excluding VAT</small></div>
<ul class="ticks">
<li>No subscription, no monthly fee</li>
<li>Up to 5 mailboxes</li>
<li>Mail kept for 12 months</li>
<li>100 AI drafts a month (optional, off until you switch them on)</li>
</ul>
</div>
<p class="sub" style="margin-top:14px"><b>Fair use</b> means those three limits. They exist so that one person's use stays within what the service can carry for a single payment. The payment is handled by Stripe, who sells Mailroom to you as merchant of record and adds the VAT at checkout.</p>
</div>
<div id="join">
<span class="label">Waitlist</span>
<h2>Be among the first in</h2>
<p class="sub">Mailroom is not open yet. A small beta comes first, then sales. Leave your address and I will write once, when your place is ready.</p>
{waitlist_form()}
</div>
</div></section>

<section id="faq"><div class="wrap">
<span class="label">Questions</span>
<h2>Before you ask</h2>
<div class="faq">{faq_html}</div>
<p class="related">Guides: {" · ".join(f'<a href="{h}">{E(t)}</a>' for h, t in NAV)}</p>
</div></section>
''' + foot(script=True)
    write("index.html", body)

# ---------------- supporting pages ----------------
PAGES = [
 dict(path="/who-have-i-not-replied-to/",
  title="Who haven't I replied to? Emails waiting on you",
  desc="How to find the emails you have not answered yet, across Gmail, iCloud and other mailboxes, and keep the list short each morning.",
  h1="Who haven't I replied to?",
  lead="The honest answer is usually hiding in several inboxes. Here is how to see it in one list, and how Mailroom does it.",
  faq=[("What counts as waiting on me?", "A conversation whose last message is from a real person, where you were a recipient and have not answered. Newsletters and automatic mail do not count."),
       ("Does it clear by itself?", "Yes. When you reply, from any app, the conversation drops off the list. You can also mark one as needing no reply.")],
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
<p>Mailroom connects to up to five mailboxes and builds one list called Today. It groups messages into conversations, finds the ones where the other person spoke last, leaves out newsletters and automatic mail, and shows the longest wait first ("waiting 4 days"). When you answer in any mail app, the item clears on its own. You can set Later to bring a conversation back on a day you pick, or mark one as needing no reply.</p>
<p>It reads your mail without marking anything as read. It does not send anything unless you write the reply and confirm it.</p>
<h2>What it does not do yet</h2>
<p>It lists the replies you owe. It does not yet chase people who owe <em>you</em> an answer. That is not part of the first version.</p>'''),
 dict(path="/email-follow-up-reminders/",
  title="Email follow-up reminders: Later, on the right day",
  desc="What email follow-up reminders are, the two kinds (replies you owe and answers you wait for), and how Mailroom's Later button works.",
  h1="Email follow-up reminders",
  lead="A reminder is only useful if it comes back when you can act on it. Two different needs share the name.",
  faq=[("What is the difference between the two kinds of follow-up?", "One is chasing: you sent something and nobody answered. The other is owing: someone wrote to you and you have not answered. Mailroom's first version covers the second."),
       ("Does Mailroom send follow-ups for me?", "No. It never sends anything on its own. A reply goes out only when you write it and confirm it.")],
  body='''<h2>Two kinds of follow-up</h2>
<ol>
<li><b>Chasing.</b> You sent a message and want a nudge if there is no answer in a few days. Several mail add-ons are built for this.</li>
<li><b>Owing.</b> Someone wrote to you, you could not answer right away, and now you need it to come back before you forget. This is the follow-up most freelancers lose.</li>
</ol>
<h2>How Mailroom handles it</h2>
<p>Mailroom's first version is about the second kind. On any conversation you can press <b>Later</b> and choose tomorrow, next week or a date. On that morning it appears in a section called Back today, with the conversation one press away. Optionally you can get a short morning email with the few people who have waited longest, at a time you pick on weekdays. It is not sent when nothing is waiting.</p>
<h3>What it will not do</h3>
<p>It does not send follow-ups to other people, schedule messages or send in bulk. Reminders for people who have not answered you are not part of the first version.</p>'''),
 dict(path="/multiple-inboxes-one-view/",
  title="Several email accounts in one view | Mailroom",
  desc="Unified inbox or follow-up list? How to keep an eye on two to five mailboxes at once, and where Mailroom fits next to your mail app.",
  h1="Several email accounts, one view",
  lead="If you run more than one mailbox, there are two ways to look at them together. They solve different problems.",
  faq=[("Do I have to give up my mail app?", "No. Mailroom sits beside it. You keep reading and writing mail where you do now."),
       ("How many mailboxes can I connect?", "Up to five per account.")],
  body='''<h2>Option 1: a unified inbox</h2>
<p>A unified inbox is a combined view of all your accounts. It is good when you want to read everything in one place. The mail itself is unchanged: you still sort, archive and answer it, so the work of remembering what needs a reply stays with you. Several full mail apps offer this, and so do some built-in apps.</p>
<h2>Option 2: a follow-up list</h2>
<p>A follow-up list leaves the reading to your mail app and answers one question: who is waiting on me? Mailroom builds that list from all your mailboxes, longest wait first, and drops items off it when you reply.</p>
<h2>Which should you use?</h2>
<ul>
<li>If you want one place to read all mail, use a unified inbox.</li>
<li>If you are happy with your mail app but replies get lost between accounts, a follow-up list is the lighter fix.</li>
<li>You can use both. Mailroom does not mind which app you answer from.</li>
</ul>
<h2>Connecting</h2>
<p>At launch Mailroom connects to Gmail, iCloud, Yahoo, Fastmail and mail on your own domain with an app password, which you can revoke at any time. It reads your mail without marking it as read. Sign-in for Outlook and Microsoft 365 is being set up.</p>'''),
 dict(path="/email-for-freelancers/",
  title="Email follow-up for freelancers | Mailroom",
  desc="Freelancers and independents with 2 to 5 mailboxes: keep track of who is waiting on you without a heavy CRM. EUR 50 once, excl. VAT.",
  h1="Email follow-up for freelancers",
  lead="Clients write to your business address, your personal address and the one you set up for that side project. A late reply costs work.",
  faq=[("Is Mailroom a CRM?", "A simple one. It keeps your contacts with notes and your projects with a stage and a next step. It does not send invoices or quotes, handle money or share with a team."),
       ("What does it cost?", "EUR 50 once, excluding VAT. Fair use: 5 mailboxes, 12 months of mail kept, 100 AI drafts a month.")],
  body='''<h2>The freelancer problem</h2>
<p>A quote request lands in one mailbox while you are busy in another. By Friday it is five days old. Heavy CRMs are built for sales teams, so many freelancers keep a spreadsheet, or their memory.</p>
<h2>What a lighter tool does</h2>
<ul>
<li><b>One list across 2 to 5 mailboxes</b>, longest wait first.</li>
<li><b>Later</b>: come back to a quote on the day you chose.</li>
<li><b>Contacts</b> built from your mail, with notes, so you remember who is who.</li>
<li><b>Projects</b> for new opportunities, with a next step and a date that shows on your Today screen.</li>
<li><b>A morning email</b> (optional) with the few people waiting longest.</li>
<li><b>Replies you stay in charge of.</b> An AI draft is optional and off by default; nothing is sent until you confirm.</li>
</ul>
<h2>What it is not</h2>
<p>It does not send invoices or quotes, handle money or share with a team. See <a href="/simple-crm-for-freelancers/">a simple CRM for freelancers</a> for what it does keep.</p>
<h2>Price</h2>
<p>EUR 50 once, excluding VAT, no subscription. Fair use means up to 5 mailboxes, 12 months of mail kept and 100 AI drafts a month.</p>'''),
 dict(path="/simple-crm-for-freelancers/",
  title="A simple CRM for freelancers | Mailroom",
  desc="A simple CRM for freelancers and independents: contacts built from your mail, new project opportunities with a next step, on your phone. EUR 50 once, excl. VAT.",
  h1="A simple CRM for freelancers",
  lead="Most CRMs are built for sales teams. A freelancer needs less: who is this person, what did we agree, and what is my next step.",
  faq=[("Can I import my contacts from another app?", "Not yet. Contacts come from your own mail: a person appears after you have written to each other. You can export everything, contacts as vCard, CSV and JSON and projects as CSV and JSON."),
       ("Does it work on a phone?", "Yes. Mailroom is a web app made for the phone first. Projects are a list grouped by stage there, and a board with a column per stage on a computer."),
       ("What does it cost?", "EUR 50 once, excluding VAT. Fair use: 5 mailboxes, 12 months of mail kept, 100 AI drafts a month.")],
  body='''<h2>What a freelancer needs from a CRM</h2>
<ul>
<li>Contacts that fill themselves, so you do not type in everyone you write to.</li>
<li>A place for notes: what you agreed, what they prefer, when to follow up.</li>
<li>A short list of new opportunities, each with the one next step and the day it is due.</li>
<li>Nothing that takes a day a month to keep tidy.</li>
</ul>
<h2>How Mailroom does it</h2>
<p><b>Contacts.</b> Mailroom reads your mailboxes (without marking anything as read) and adds a person to Contacts after you and they have written to each other. Newsletters, no-reply and automatic mail never become contacts. A card holds their addresses, organisation, job title, phone, links, tags and your notes, what is waiting on you from them, and your latest conversations. You can merge two cards, and hide anyone who is not a contact.</p>
<p><b>Projects.</b> Press Track as project on a conversation and it becomes a project with the title filled in, and the person too when they are already a contact. Stages are Open, Talking, Waiting on them, Active and Closed, with an outcome of Won, Lost or Not now when it closes. Each project has a next step and a due date; when one is due, it shows on your Today screen in its own section.</p>
<p><b>Mail.</b> Today also lists who is waiting on you for a reply, across up to five mailboxes.</p>
<h2>What it does not do</h2>
<p>It does not send invoices or quotes, handle money or contracts, run mail campaigns or share with a team. Replies go out only when you write them and confirm them. If you need a full sales CRM, this is not one.</p>
<h2>Your data</h2>
<p>Contacts and projects live in your Mailroom account and go out in one export whenever you like. You can delete everything from inside the app; backups of deleted data are gone within 30 days. Mail text is not stored: only headers and a short preview.</p>'''),
]

def support_pages():
    for p in PAGES:
        EDITABLE[p["path"].strip("/") + "/index.html"] = p["path"].strip("/")
        faq_html = "".join(f"<details><summary>{E(q)}</summary><p>{E(a)}</p></details>" for q, a in p["faq"])
        others = " · ".join(f'<a href="{h}">{E(t)}</a>' for h, t in NAV if h != p["path"])
        crumb = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Mailroom", "item": BASE + "/"},
            {"@type": "ListItem", "position": 2, "name": p["h1"], "item": BASE + p["path"]}]}
        c = head(p["title"], p["desc"], p["path"], jsonld=[ORG, faqld(p["faq"]), crumb]) + f'''<div class="wrap narrow prose">
<p class="crumbs"><a href="/">Mailroom</a> / {E(p["h1"])}</p>
<h1>{E(p["h1"])}</h1>
<p class="lead">{E(p["lead"])}</p>
{p["body"]}
<div class="faq">{faq_html}</div>
<div class="cta-box"><p><b>Mailroom is not open yet.</b> Join the waitlist and I will write once, when your place is ready.</p>
<a class="btn" href="/#join">Join the waitlist</a> <a class="btn ghost" href="{APP}/demo">Try the demo</a>
<p class="note" style="margin:10px 0 0">The demo is open now, with made-up mail.</p></div>
<p class="related">More: {others}</p>
</div>
''' + foot()
        write(p["path"] + "index.html", c)

def privacy():
    body = head("Privacy note for the Mailroom waitlist", "What happens to the email address you leave on the Mailroom waitlist: what is kept, why, for how long, and your rights.", "/privacy/") + '''<div class="wrap narrow prose">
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
''' + foot()
    write("privacy/index.html", body)

def notfound():
    body = head("Page not found | Mailroom", "This page does not exist. Go to the Mailroom home page.", "/404.html", robots="noindex,follow").replace('<link rel="canonical" href="https://mailroom.studio/404.html">\n', "") + '''<div class="wrap narrow prose">
<h1>Page not found</h1>
<p class="lead">That address does not exist, or it moved.</p>
<p><a class="btn" href="/">Go to the home page</a></p>
</div>
''' + foot()
    write("404.html", body)

def sitemap_robots():
    urls = ["/"] + [p["path"] for p in PAGES] + ["/privacy/"]
    x = '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    for u in urls:
        x += f"<url><loc>{BASE}{u}</loc><lastmod>{DATE}</lastmod></url>\n"
    write("sitemap.xml", x + "</urlset>\n")
    write("robots.txt", f"User-agent: *\nAllow: /\nDisallow: /join.php\nDisallow: /edit/\n\nSitemap: {BASE}/sitemap.xml\n")

OG = '''<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630">
<rect width="1200" height="630" fill="#f8f9ff"/>
<g transform="translate(80 90) scale(2.2)"><rect x="1" y="1" width="24" height="24" rx="4" fill="none" stroke="#0f172a" stroke-width="1.5"/><path d="M5 9l8 5.5L21 9" fill="none" stroke="#2563eb" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 17h6" stroke="#0f172a" stroke-width="1.5" stroke-linecap="round"/></g>
<text x="160" y="140" font-family="Helvetica,Arial,sans-serif" font-size="44" font-weight="700" fill="#0f172a">Mailroom</text>
<text x="80" y="300" font-family="Helvetica,Arial,sans-serif" font-size="70" font-weight="700" fill="#0f172a">Mail, contacts</text>
<text x="80" y="385" font-family="Helvetica,Arial,sans-serif" font-size="70" font-weight="700" fill="#0f172a">and projects.</text>
<text x="80" y="470" font-family="Helvetica,Arial,sans-serif" font-size="34" fill="#334155">Manage your life just a little better.</text>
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


if __name__ == "__main__":
    home(); support_pages(); privacy(); notfound(); sitemap_robots()
    write("og.svg", OG); write("favicon.svg", FAV)
    upload_list()
    print("built")
