# Growth plan for mailroom.studio

Written 20 November 2026 by the site sweep routine. This is the plan the site is built from.
The builders work from sections 3 to 9 and the truth table in section 2. Status is at the bottom.

## 0. Read this first: what the research could and could not do

- **Competitor pages could not be opened.** Page fetching is blocked in this session (same as the
  17 November research). Everything about competitors comes from web search summaries, where
  possible limited to the vendor's own domain. So the site states only **what kind of tool** a
  competitor is, never a price in numbers, and every comparison page carries a date and "check
  their site". Third-party price lists disagreed with each other for every vendor checked
  (Superhuman, Fyxer, folk, Streak, HEY, Spark, HoneyBook, Dubsado), which is the second reason
  not to print numbers.
- **The live site and the live demo could not be reached either.** Screenshots are taken from the
  same app code run locally with made-up data (the demo data and the made-up fixtures in
  `tests/visual/`). They are real screens of the real app, labelled "made-up data".
- No keyword volumes (no Search Console, no keyword tool). The keyword map is judged from what
  the search engine returned and from intent. Search Console after launch will beat it.
- The app was checked against `main` (commit 0346db3) file by file. Several things in the brief
  are **not true on main today** and the site does not claim them. See the truth table.

## 1. Positioning

**One sentence:** Mailroom is the morning desk for people who work for themselves and run several
mailboxes: one screen for the mail that needs you, the people you deal with and the work you are
chasing, paid for once.

**Main promise (the headline idea):** *Open one page each morning and know who needs you.*
Everything else (CRM, pipeline, the contact form) hangs off that habit.

**Why this and not "all-in-one":** every competitor found is either a mail app (Spark, HEY,
Superhuman), an AI layer on Gmail/Outlook (Fyxer), a team CRM (folk, Streak, HubSpot) or a
client-billing suite (HoneyBook, Dubsado). All are subscriptions; a search for a simple freelancer
CRM sold once returned none. Mailroom's honest gap in the market is three things together:

1. **Beside your mail app, not instead of it.** Nothing to migrate, any mailbox (not only Gmail).
2. **Sized for one person.** No seats, no sales-team words, set up in minutes with a starter pack.
3. **EUR 50 once.** No monthly fee, in a category where everything is monthly.

**Tone:** plain words, short sentences, specific numbers (5 mailboxes, 200 characters, 10 seconds
to undo), honest "what it does not do" on every page. Honesty is the brand: the buyer is trusting
a one-person company with access to their mail.

**Brand line under the logo / in titles:** "Mailroom: mail, people and projects on one page".
Seller name in schema and price sections: "Mailroom by GvK".

## 2. Truth table (what the site may say, checked against `main` on 20 Nov 2026)

| Topic | True today, may be said | Must NOT be said (yet) |
|---|---|---|
| Morning view | The Digest: one page for all mailboxes, sorted into your own categories; first category "Needs you" = people waiting on you; counts line "7 threads need you". Up to 30 categories, rules by sender, domain, words, mailbox, list mail, contact tag. "Wrong bucket?" teaches it. | "Shows who you are waiting on" for mail. There is no list of people who owe you a reply. (A pipeline stage is called "Waiting on them" and you can set "Remind me" on a mail: say that instead.) |
| Starter packs | Nine: Academic, Consultant or coach, Music & creative, Home & family, Founder fundraising, Job search, Non-profit or community, PR or agency, Trade or small shop. Each adds categories, tags, a board and its own words; can be undone. | |
| Row actions | "+ CRM", "Mail", "Remind me" (tomorrow, next week), "+ Opp", "Wrong bucket?", "Handled". | |
| Replies | Reply box with quick openings; Review page shows the whole message and every recipient; tick + Send; 10 seconds to undo; sent through your own mail provider; a copy lands in your Sent folder. | Bulk send, scheduled send, automatic replies (the one exception is the welcome mail below). |
| Morning mail | Optional short mail on the days you pick with up to 5 people waiting longest; not sent when nobody is waiting; one-click off. (It is on by default: say "you can switch it off", not "off by default".) | |
| Mailboxes | Up to 5. Gmail, iCloud, Yahoo, Fastmail with an app password; any other provider or own domain by IMAP/SMTP. | Outlook / Hotmail / Microsoft 365 mailboxes: work with a Microsoft sign-in, no app password (live since 20 Nov); some work/school accounts need their IT admin to approve Mailroom first. No Google sign-in for mail. |
| Reading only | Never marks read, moves, labels, deletes or archives. Only writes: a reply you confirmed, its copy in Sent, and the welcome mail you switched on. | |
| CRM | Contacts appear after a real two-way exchange (never newsletters/noreply); "+ New contact" by hand; name, job title, company, location, kind, phone, links, tags (up to 100, coloured), up to 10 custom fields (text, date, link, phone, choice), notes, a reminder date, "confirmed" tick; merge (undo 30 s); "Not a contact" (restorable); search; export CSV or vCard. | Team sharing, email campaigns, enrichment, deal values/forecasts, invoices, quotes, contracts. |
| Import | CSV or Excel (.xlsx, 5 MB, 5,000 rows); vCard (.vcf: iPhone/Mac Contacts, Google Contacts, Outlook exports); a pasted list; a contacts account by CardDAV (iCloud, Fastmail, Nextcloud or own server; read-only). Recognises the export files of Google Contacts, Outlook, LinkedIn connections, HubSpot and Pipedrive. Preview first; matched by email only; nothing overwritten unless ticked; undo the whole import for 30 days. | "Connect LinkedIn/Outlook" (it is their **export file**). Google Contacts sign-in (hidden until configured: do not mention). |
| Pipeline | Up to 10 boards; 2 to 12 stages you name; outcomes on the last stage (starts as Open, Talking, Waiting on them, Active, Closed; Won, Lost, Not now); a card has title, person, organisation, discipline, next step, date, notes; "+ Opp" from a mail; Reminders column (contact reminders and mail you put off); discipline colour on the card; drag on a computer, a list with "Move to" on a phone; every change can be undone. | Automations, time tracking, invoicing, client portal. |
| Let's stay in contact | Off until switched on. A private link + QR code; guest types name, email, phone, company, role, a note, "when shall we catch up?"; lands in the CRM as "New people"; possible duplicates flagged ("Might already be in your CRM": Add / Merge into them / Not the same person / Dismiss); nothing added without a press unless you switch on "Add new people straight away"; the catch-up day becomes a reminder. Welcome mail: off until switched on; your own subject and text with {first_name}; from your own mailbox; once per address ever; at most 30 a day. QR made on Mailroom's server, no QR service. | "Digital business card" (it is a form, not a card). NFC. |
| Own words | Rename Contacts and Projects to your own words; reorder or hide tabs; choose the start tab; set how many days count as waiting; VIP list. | |
| AI | Drafts only. Off until you switch it on; only when you press; newest message only; numbers, codes and private details removed first; a message that looks private is not sent at all; nothing stored. In Settings > AI you choose **Mailroom's AI** (100 drafts a month; the text goes to Anthropic's API, which does not train on it) or **your own AI** (slice 61, merged 20 Nov): your own account at Anthropic or OpenAI; you paste your key, it is checked with them, kept encrypted and never shown again; no monthly limit; what is sent then goes to your provider under your agreement with them (if the key fails you are told, Mailroom's AI is never used instead). | "AI sorting" (slice 62, not built). Any other provider name. |
| Privacy | Stores headers and a preview of at most 200 characters, never the full text; full text fetched live when you open a message; mail details deleted after 12 months; mailbox passwords encrypted (AES-GCM) and never shown; backups encrypted; hosted in Switzerland (Infomaniak), a country with an EU adequacy decision; no trackers on the site; export everything in one zip (contacts as vCard, CSV, JSON; projects CSV, JSON; categories, tags, boards, form entries); delete everything from inside the app, backups gone after 30 days. | **"Mailroom staff cannot read your data."** The app's privacy page says today: policy is not to read customer mail, but technically the operator can see headers and previews in the database. Slice 67 is building per-user encryption to end that. The site says exactly this: what is true today, and what is being built, with no date. |
| Price | EUR 50 plus VAT, once; lifetime (as long as Mailroom runs) with fair use: 5 mailboxes, 12 months of mail details kept, 100 AI drafts a month; Stripe sells as merchant of record and adds VAT at checkout; 14-day refund, no questions asked (owner's decision, 20 Nov; slice 66 writes it into the terms). | Any discount, deadline, "limited", "X seats left". |
| Access | Invite-only beta: waitlist first, then an invite code, then buying. The demo is open to anyone with made-up mail, no sign-up. | "Buy now" before Guy opens sales (one switch in `build.py`, section 8). |
| Demo | Digest only, three made-up mailboxes; Handled, Remind me, Wrong bucket?, new category, open and reply (reply goes nowhere). CRM, Pipeline and Settings are switched off in the demo. | "Try everything in the demo." |
| Proof | Screenshots with made-up data; the rules the software enforces; the seller's name and country. | Customers, testimonials, ratings, user counts, press, awards, "trusted by". None exist. |

## 3. Who buys, in priority order

| # | Segment | Why they buy | Pillar that hooks them | Starter pack |
|---|---|---|---|---|
| 1 | **Creative freelancers** (musicians, designers, photographers, illustrators, writers) | Several addresses (personal, studio, band/project), work arrives by mail, meet people at gigs and events, hate admin and subscriptions | Digest + "Let's stay in contact" QR | Music & creative |
| 2 | **Independent consultants and coaches** | 2 to 4 client-side and own mailboxes, a handful of open proposals, need to look reliable | Digest + pipeline with next steps | Consultant or coach |
| 3 | **PR people and one-person agencies** | Contact book is the business; tags per beat/client; many threads at once | CRM with tags and import | PR or agency |
| 4 | **Solo founders** | Investor and customer conversations across addresses; a light pipeline | Pipeline boards | Founder fundraising |
| 5 | Trades and small shops, job seekers, academics, non-profits | Real but smaller; served by starter packs, no page of their own yet | Digest | their packs |

The buyer in every segment: one person, pays with their own card, decides in one sitting, is
wary of handing over mail access. So the page must answer, in order: what is it, will it mess
with my mail, what does it cost, who is behind it, can I try it without risk.

## 4. The home page, section by section

Order follows the buyer's questions. Real screenshots throughout. One primary action everywhere.

1. **Header.** Logo · Features (menu or links: Morning view, CRM, Pipeline, Contact form) ·
   Pricing · Privacy & security · Log in · **[primary button]**. On a phone: logo, Log in, button;
   the rest in the footer and a plain "Menu" details element (no script).
2. **Hero.**
   - Label: "For freelancers and independents with several mailboxes"
   - H1 (chosen): **"Open one page each morning. Know who needs you."**
   - H1 option B: "All your mailboxes, your people and your projects on one page."
   - H1 option C: "The morning desk for people who work for themselves."
   - Subhead: "Mailroom reads up to five mailboxes and sorts them into your own categories, with
     the people waiting on you first. Next to it: a simple CRM, a pipeline for your projects and
     a contact form for the people you meet. You keep your mail app. EUR 50 once."
   - Buttons: primary "Join the waitlist" (until sales open, then "Buy Mailroom · EUR 50 once"),
     secondary "Try the demo" (no sign-up).
   - Note line: "Demo with made-up mail, nothing to sign up for. EUR 50 plus VAT, once. 14-day refund."
   - Picture: real Digest screenshot (desktop on wide screens, phone on small), caption "The
     Digest, with made-up mail."
3. **Trust strip** (four short facts, not logos): "Reads, never changes your mailbox" · "Nothing
   is sent until you confirm" · "Hosted in Switzerland" · "Pay once, 14-day refund".
4. **The problem** (three lines, no picture). H2: "Three mailboxes. One of them is hiding a
   client." Short paragraph: mail that needs you sits between receipts and newsletters, in
   whichever mailbox you did not open today.
5. **Pillar 1, the Digest.** H2: "Every mailbox, sorted your way, on one page". Bullets: needs-you
   first; your own categories and rules; Handled / Remind me / reply with review and undo; morning
   mail. Link: "How the morning view works" -> `/multiple-inboxes-one-view/`.
6. **Pillar 2, CRM.** H2: "A CRM that fills itself from your mail". Bullets: contacts after a real
   exchange; tags, custom fields, notes, reminders; import with preview and 30-day undo. Link ->
   `/simple-crm-for-freelancers/`. Screenshot: CRM list.
7. **Pillar 3, Pipeline.** H2: "From first mail to won, with the next step in view". Bullets:
   boards with your own stages; "+ Opp" from a mail; reminders column; colours per discipline.
   Link -> `/project-pipeline-for-freelancers/`. Screenshot: pipeline board.
8. **Pillar 4, Let's stay in contact.** H2: "Met someone? Hand them your phone." Bullets: QR and
   private link; they type their own details; lands as New people; optional welcome mail from your
   own mailbox. Link -> `/lets-stay-in-contact/`. Screenshot: the form at phone size.
9. **Made for your kind of work.** H2: "Starts in your own words". The nine starter packs as
   chips; links to the four use-case pages.
10. **AI, optional.** H2: "AI only when you ask for it". Off by default, drafts only, private
    details removed, you review and send. (When slice 65 merges: link to `/how-mailroom-uses-ai/`.)
11. **Privacy.** H2: "Your mail stays in your mailbox". What is stored, where, what is being
    built. Link -> `/security/` and the legal privacy page.
12. **What it is not.** H2: "What Mailroom does not do". Not a mail app, no invoices or
    contracts, no team sharing, no campaigns, no Outlook mailboxes yet. (Honesty converts: the
    wrong buyer leaves, the right one trusts the rest.)
13. **Price.** H2: "EUR 50 once. No subscription." Price box, fair-use limits, refund, Stripe/VAT
    line, "who you are buying from: Mailroom by GvK, Portugal". Link -> `/pricing/`.
14. **Waitlist form** (`#join`, unchanged fields) with "how it goes": 1 waitlist, 2 invite code by
    email, 3 try it, 4 buy once.
15. **FAQ** (10 questions, FAQPage schema) + link to `/faq/`.
16. **Footer.** Product, Guides, Compare, For you columns; the legal line untouched (slice 66).

## 5. Page list

| Path | Page | State |
|---|---|---|
| `/` | Home | rewrite |
| `/multiple-inboxes-one-view/` | Pillar: the Digest (morning view) | rewrite (URL kept) |
| `/simple-crm-for-freelancers/` | Pillar: CRM | rewrite (URL kept) |
| `/project-pipeline-for-freelancers/` | Pillar: projects and pipeline | new |
| `/lets-stay-in-contact/` | Pillar: the contact form and QR | new |
| `/pricing/` | Pricing: once, fair use, refund, what a subscription would have cost in principle (no competitor numbers) | new |
| `/security/` | Privacy and security for buyers, in plain words (not the legal page) | new |
| `/faq/` | All questions, grouped | new |
| `/who-have-i-not-replied-to/` | Guide | update |
| `/email-follow-up-reminders/` | Guide | update |
| `/email-for-freelancers/` | Use case: freelancers in general | update |
| `/for/creatives/` | Use case: musicians, designers, photographers | new |
| `/for/consultants/` | Use case: consultants and coaches | new |
| `/for/pr/` | Use case: PR people and small agencies | new |
| `/for/founders/` | Use case: solo founders | new |
| `/compare/` | Hub: Mailroom and the alternatives, by kind of tool | new |
| `/compare/streak/` | Mailroom and Streak | new |
| `/compare/folk/` | Mailroom and folk | new |
| `/compare/honeybook-dubsado/` | Mailroom and HoneyBook or Dubsado | new |
| `/compare/superhuman-fyxer/` | Mailroom and Superhuman or Fyxer | new |
| `/compare/spreadsheet-notion/` | Mailroom or a spreadsheet / Notion template | new |
| `/privacy/` | Legal privacy note | **not touched** (slice 66) |
| `/how-mailroom-uses-ai/` | AI page | **slice 65 builds it**; link to it once it exists |
| `/backup-coming-soon/` | Holding page | stays noindex, never uploaded |

Not built on purpose: pages for Spark and HEY (they are mail apps; Mailroom sits beside a mail
app, so "versus" would mislead; they are covered in one paragraph on `/compare/`), Clay/Mesh and
Boomerang (too far from the product or too uncertain to describe from summaries).

## 6. Keyword map

Intent: I = wants to learn, C = comparing tools, T = ready to act.

| Page | Primary term | Secondary terms | Intent |
|---|---|---|---|
| `/` | email and CRM for freelancers | multiple mailboxes one page, morning email digest, simple CRM one-time payment, Mailroom | C/T |
| `/multiple-inboxes-one-view/` | multiple email accounts in one view | all inboxes on one page, email digest for several accounts, sort email into categories, unified inbox alternative | C |
| `/simple-crm-for-freelancers/` | simple CRM for freelancers | personal CRM, CRM without subscription, contact manager with tags and notes, import contacts CSV vCard | C |
| `/project-pipeline-for-freelancers/` | project pipeline for freelancers | simple sales pipeline for one person, kanban board for client work, track leads freelance, next step reminders | C |
| `/lets-stay-in-contact/` | QR code contact form | collect contacts at events, lead capture form for freelancers, add people to CRM from a QR code, welcome email after meeting | C |
| `/pricing/` | Mailroom pricing | CRM one-time payment, pay once CRM, lifetime email tool, no subscription CRM | T |
| `/security/` | Mailroom privacy and security | is it safe to connect my email, app password email tool, email tool hosted in Switzerland, GDPR CRM freelancers | C |
| `/faq/` | Mailroom questions | does Mailroom work with Gmail / iCloud / Outlook | C/T |
| `/who-have-i-not-replied-to/` | who haven't I replied to | unanswered emails, emails waiting for my reply, find emails I forgot to answer | I |
| `/email-follow-up-reminders/` | email follow-up reminders | remind me about an email later, snooze email across accounts | I/C |
| `/email-for-freelancers/` | email management for freelancers | freelancer inbox system, client email several addresses | I/C |
| `/for/creatives/` | CRM for musicians and creatives | CRM for photographers, booking contacts, gig contacts | C |
| `/for/consultants/` | CRM for independent consultants | client pipeline for consultants, coach CRM simple | C |
| `/for/pr/` | contact management for PR freelancers | media contacts list tags, press contacts CRM simple | C |
| `/for/founders/` | simple CRM for solo founders | fundraising pipeline tracker, investor contacts board | C |
| `/compare/` | simple CRM alternatives for freelancers | email tool alternatives, pay once alternative | C |
| `/compare/streak/` | Streak alternative | CRM without Gmail, Streak alternative for iCloud | C |
| `/compare/folk/` | folk CRM alternative | folk alternative for one person | C |
| `/compare/honeybook-dubsado/` | HoneyBook alternative | Dubsado alternative simple, CRM without invoicing | C |
| `/compare/superhuman-fyxer/` | Superhuman alternative | Fyxer alternative, email assistant without subscription | C |
| `/compare/spreadsheet-notion/` | Notion CRM template alternative | spreadsheet CRM freelancers, when to stop using a spreadsheet | I/C |

Rules: one primary term per page, in the title, the H1 (naturally), the first paragraph and the
URL. Titles under 60 characters, descriptions 140 to 160, each unique. No keyword stuffing; a
sentence that reads oddly to a person is rewritten.

## 7. Internal linking

- Home links to every pillar, to pricing, security, FAQ, and (through the footer) to guides, use
  cases and the compare hub.
- Every pillar links to: the two neighbouring pillars, pricing, security, and the one or two
  use-case pages where it is the hook.
- Every use-case page links to the three pillars it leans on, and to pricing.
- Every compare page links to the hub, to the pillar that answers that competitor's job, and to
  pricing. The hub links to all compare pages.
- Guides link up to their pillar (`who-have-i-not-replied-to` and `email-follow-up-reminders` ->
  the Digest pillar; `email-for-freelancers` -> all four pillars).
- Breadcrumbs (and BreadcrumbList schema) on every page below home: Mailroom / Section / Page.
- Anchor text says what the page is ("a simple CRM for freelancers"), never "click here".
- Footer on every page: Product (4 pillars, Pricing, Privacy & security, FAQ, Demo), Guides (3),
  For you (4 + freelancers), Compare (hub). The legal line is left exactly as slice 66 has it.

## 8. Conversion plan

- **One switch.** `SALES_OPEN = False` at the top of `docs/site/build.py`. False: primary button
  "Join the waitlist" -> `/#join`. True: primary button "Buy Mailroom · EUR 50 once" ->
  `https://app.mailroom.studio/login` (sign in, then Unlock), the waitlist section becomes "Get
  started", and the "not open yet" wording drops. Guy flips it (or asks) when sales open.
- **Secondary action everywhere: "Try the demo"**, with "no sign-up, made-up mail" beside it. A
  demo that asks for nothing is the strongest honest proof a new product has.
- **Path today:** visit -> demo and/or waitlist (`join.php`) -> Guy sends an invite code -> account
  -> connect a mailbox -> buy on Unlock. The home page shows these four steps so nobody wonders
  what "waitlist" means.
- **Risk reversers next to every primary button:** "EUR 50 plus VAT, once" · "14-day refund, no
  questions asked" · "Export or delete everything, any time".
- **Trust without testimonials:** real screenshots; hard rules the software enforces (reads only,
  confirm before send, 10-second undo); what is stored (200 characters); where (Switzerland); who
  sells it (Mailroom by GvK, Portugal, a named person, a support address that is answered); the
  "what it does not do" list; a dated privacy/security page that admits what is not finished.
- **Pricing psychology used honestly:** the anchor is the *shape* of the alternative ("most tools
  in this space charge every month, per person") without numbers; the price is shown once, large,
  with what it includes; fair-use limits are stated as numbers so "lifetime" is believable; the
  lifetime worry ("will you still be here?") is answered directly: what happens if Mailroom ever
  closes (90 days notice, full export; slice 66 adds the refund rule to the terms) and why a
  one-time price can work (limits per account, low running costs, no investors).
- **No fake urgency.** No countdowns, no "only N left", no discounts.
- **Form:** email, optional name, two optional questions (kept: they tell Guy who is coming). Same
  field names and storage. The form lives on home and on `/pricing/`; other pages link to `/#join`.

## 9. Technical SEO checklist

- [ ] Unique `<title>`, meta description, canonical, Open Graph and Twitter tags on every page.
- [ ] One `<h1>` per page; headings in order; descriptive link text.
- [ ] JSON-LD: `Organization` (name "Mailroom by GvK", url, logo, email, country PT) on every page;
      `SoftwareApplication` with `Offer` (EUR 50, VAT not included) on home and pricing; `FAQPage`
      where a visible FAQ exists (text identical to the page); `BreadcrumbList` below home.
      No `AggregateRating`, no `Review` (there are none).
- [ ] `sitemap.xml` lists every indexable page with a true `lastmod`; `robots.txt` allows all,
      disallows `/join.php` and `/edit/`, names the sitemap.
- [ ] `backup-coming-soon/` stays `noindex, nofollow` and out of the sitemap and the upload list.
- [ ] 404 page `noindex`, with links to home and the pillars.
- [ ] Clean lower-case URLs with a trailing slash; no page reachable under two addresses.
- [ ] Speed: no frameworks, no web fonts, one small stylesheet, one tiny script only where the
      form is; screenshots as WebP with `width`/`height`, `loading="lazy"` below the fold, hero
      image not lazy, a small phone-sized variant via `srcset`/`<picture>`; pages well under 300 KB
      on a phone.
- [ ] Accessible: skip link, labels, visible focus, alt text that says what the screenshot shows,
      contrast in light and dark, tap targets of 44 px, no sideways scroll at 390 px.
- [ ] No trackers, no cookies, no cookie banner, nothing loaded from another domain.
- [ ] Comparison pages: dated, factual, no prices, a "tell us if something here is wrong" line.
- [ ] After launch (Guy, by hand): add the site to Google Search Console and Bing Webmaster Tools
      (DNS TXT record), submit the sitemap, and look at real queries monthly.

## 10. What to measure, without trackers

| Question | Where the number comes from |
|---|---|
| How many people visit, and which pages? | Hestia/Apache access log: count GET 200 for `.html`/directory paths per day, bots filtered by user agent. A 20-line script on the Mac over the downloaded log is enough. |
| Where do they come from? | `Referer` in the same log (search engines, links). Search Console for the queries themselves. |
| How many try the demo? | The app's own log: `GET /demo` then `POST /demo` per day (count only). |
| How many join? | `join.php`: lines in `waitlist.csv` per day; "Total on the list" is already in each notice mail. |
| Which page convinced them? | Add a hidden `from` field to the form later (the page path only). Needs one more CSV column, so it is a decision for Guy; not done in this sweep. |
| Do joiners buy? | The app's admin page: invites used, accounts unlocked. |

Targets for the first 90 days (to be corrected once there is a baseline): demo starts / home visits
above 15 %; waitlist joins / home visits above 5 %; invite -> connected mailbox above 50 %.

## 11. Content plan

**Days 1 to 30 (this sweep builds it):** home, four pillars, pricing, security, FAQ, four use-case
pages, compare hub and five compare pages, three refreshed guides, real screenshots.
By hand (Guy): Search Console + Bing, check the comparison pages against the competitors' sites,
decide on opening sales.

**Days 31 to 60:** one guide a week answering a question people type, each linking to its pillar:
"How to manage several email accounts as a freelancer", "A CRM in a spreadsheet: when it stops
working", "How to collect contacts at a gig or a conference without business cards", "How to
import LinkedIn connections into a CRM", "App passwords: what they are and how to revoke one"
(Gmail, iCloud, Yahoo, Fastmail, one page each: these are searched and nobody explains them
plainly), "What a fair lifetime price means". Add `/how-mailroom-uses-ai/` links when slice 65
lands; update AI and privacy copy when slices 61, 62 and 67 merge (truth table first, then copy).

**Days 61 to 90:** pages for the remaining starter packs that show search demand (trades, job
search, non-profit, academic); a "what changed" page (dated product notes: fresh content and a
trust signal); first real customer words **only if** people give them in writing and agree; a
second look at titles and descriptions using Search Console data; Outlook pages once Microsoft
sign-in is live.

## 12. Build chunks

1. **Foundation and home:** generator restructure (`SALES_OPEN` switch, header, footer columns,
   schema helpers), real screenshots, new home, `/pricing/`, `/faq/`, sitemap, 404, share picture.
2. **Pillars and trust:** the four pillar pages, `/security/`, the three refreshed guides.
3. **Segments and comparisons:** four `/for/` pages, `/compare/` hub and five compare pages.

Rules for every chunk: only `site/`, `docs/site/` and the site's own test file
`tests/test_site.py` (kept true to the new copy); never `mailroom_web/`, never `site/privacy/`,
never the footer legal line; `join.php` untouched; the site stays generated by
`docs/site/build.py` and `pytest tests/test_site.py tests/test_site_editor.py` stays green.

## Status

- 20 Nov 2026: plan written (this file). Build chunks: see the pull requests named "Site sweep".
- 20 Nov 2026, chunk 2 (branch `site-sweep-2`): the four pillars, `/security/` and the three guides are built and live in `LIVE`
  (the Digest and CRM pages keep their URLs and editor ids). Slice 61 ("my own AI") is merged, so the truth table row "AI" now says so;
  AI sorting is still not built. One more real screenshot, `people-*` ("New people" in the CRM after two made-up guests filled in the
  form), is made by `docs/site/shots.py people`. Security and home now say the operator could technically see "headers, previews,
  contacts and notes". Chunk 3 followed (below).
- 20 Nov 2026, chunk 3 (branch `site-sweep-3`): the four `/for/` pages (creatives, consultants, PR, founders), the `/compare/` hub and five compare
  pages are built and live in `LIVE`; the footer "For you" and "Compare" columns, home section 9, the pillar pages, `/email-for-freelancers/`,
  the 404 page and the sitemap link to them. Compare pages use only the fact list in the brief (their makers' pages, 20 Nov 2026), print no
  competitor prices and carry the date, a "wrong or out of date" line and a trademark line. Left for the owner:
  1. Check every compare page against the makers' own sites by hand (and redo the date line when you do).
  2. Add the site to Google Search Console and Bing Webmaster Tools, submit the sitemap.
  3. Flip `SALES_OPEN` in `docs/site/build.py` when sales open.
  4. Link `/how-mailroom-uses-ai/` when slice 65 lands.
  5. Update the privacy and security copy when slice 67 (encryption per person) lands.
  6. Text changed in the browser editor on the rewritten pages was replaced by this sweep (the live edits could not be read from the cloud). Re-apply anything that is missed.
  7. New pages are not in the browser editor yet (`site/edit/lib.php` and `EDITABLE` list the old seven). Say if they should be.
  8. The seller wording differs: the waitlist privacy note says "the Netherlands", the new pages say "Mailroom by GvK, Portugal" (slice 66 owns the note and the footer legal line).
  9. The refund (14 days) and the closing promise (90 days notice, full export) are on the site; they must also be in the terms (slice 66).
- Not done in this sweep: a page per remaining starter pack, the weekly guides of days 31 to 90, a `from` field on the waitlist form.
