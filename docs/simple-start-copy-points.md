# Mailroom copy check, 18 Dec 2026 (site + app wording)

Report of a read-only helper. Not checked line by line: verify each point before changing text.

All paths are under `/Users/guyvk/mailroom-web/.claude/worktrees/simple-start-audit/`. Site quotes are from the built `site/…/index.html` (page name:line); the same text sits in `docs/site/build.py`, and FAQ answers are repeated in each page's structured data (line 27 or 28), so fix at the source. 39 findings.

## Wrong or stale facts

1. **site/index.html:161, site/security/index.html:83 and :121, site/faq/index.html:61** — "Encryption per person, which would end that, is being built. There is no date yet." — Wrong: it is live (CLAUDE.md invariant 30; the app's own `/security` page, `mailroom_web/templates/legal/security.html:9`; `site/privacy/index.html:52` already says so). — Replace with: "Headers, previews, contacts, notes, projects and form entries are encrypted in the database with a key of your own. Mailroom staff have no screen that shows them. The honest limit: Mailroom works while you are away, so the keys live on the server, and whoever runs the server could in theory change the software to read your data." Rename the heading "What is not finished" to "The honest limit".

2. **site/index.html:83 and :235, faq:51, security:90, multiple-inboxes-one-view:68 and :73, pricing:59, lets-stay-in-contact:84, email-for-freelancers:58, for/consultants:59** — "10 seconds to undo" / "10-second undo". — The app's default is 30 (`mailroom_web/config.py:40`; README: "default 30, like the Mac app"); `deploy/env.example` sets nothing else. I could not see the live server setting. — Replace with "30 seconds", or set `UNDO_SECONDS=10` on the server if 10 is meant.

3. **site/security/index.html:75** — "There is no Mailroom password to forget or leak." — Wrong now: the optional password (PR #135) landed in this checkout during the check (Settings > Logging in). — Replace with: "You log in with a link sent to your email. Each link works once and expires after 4 hours. If you like, you can also set a password in Settings; the email link always keeps working."

4. **site/index.html:118-122, lets-stay-in-contact:53-56, picture descriptions index.html:130 and lets-stay-in-contact:58** — "two ways to add someone", "Hand my phone over", "I'll type it", "A Next person button". — None of these exist in the app. `/m/add` is one form (`mailroom_web/templates/phoneform.html`) with the link "Your form for guests" and the button "Add another person". The screenshot is likely old too. — Replace with: "One tap opens the form, signed in. Type the person in and press Add, or open Your form for guests and hand your phone over. Add another person starts it again."

5. **site/lets-stay-in-contact/index.html:65 and :50, faq:57, privacy:64 and :78** — "Optionally a company, a role and a note … Next week, In a month, In 3 months and No rush … Nothing else is asked."; "press Send". — The form also asks "Where you're based" and has a switch "We talked about a project" (Project, Organisation, Discipline, Next step, When, Notes). There is no "No rush" choice, and the button is "Add" (`phoneform.html:61-131`). The privacy note's list of what a guest's entry holds misses location and project. — Replace with: "A name, and an email address or a phone number. Optionally a company, what they do, where they are based and a note. Then When shall we catch up? with Next week, In a month, In 3 months or a date. They can also add a project you talked about. They press Add." Add "where they are based, a project you talked about" to privacy:64 and :78.

6. **site/index.html:235, faq:51, multiple-inboxes-one-view:70-72, security:89** — "press Review, read the whole message and every recipient, tick the box and press Send". — In the Digest the button is "Send", which opens "Send this reply?" with the whole message, then "Send it" (`mailroom_web/static/m/digest.js:808`, `:896-903`). Review and the tick box exist only on the old reply page. — Replace with: "No reply goes out until you press Send, check the whole message and every recipient in the box that opens, and press Send it."

7. **site/index.html:211 and :235, pricing:81, faq:49** — "Get an invite code. It comes by email right away." / "one email with your own invite code". — Stale once the one-click invite link merges. — Replace with: "Get your invite. One email, with a link that logs you in." The same change makes these app texts stale: `mailroom_web/beta.py:87-91` and `:115-121` (steps "Type this email address and press Email me a link", "Your invite code: …"), `templates/join.html:7`, `templates/invite_only.html:7`.

8. **site/pricing/index.html:85, faq:49** — "It shows the Digest only … The CRM, the pipeline and Settings are switched off in the demo." — True today, wrong once the demo shows CRM and Pipeline. — Replace with: "It shows the Digest, the CRM and the Pipeline with made-up data. Settings is switched off in the demo." In the app, `templates/demo.html:7` and `:9` say "See the Today screen" and "Press Reply, Later or Done on a row"; the buttons are Handled, Remind me and Wrong bucket?. — Replace with: "See the Digest, the CRM and the Pipeline with three pretend mailboxes" and "Press Handled, Remind me or Wrong bucket? on a row."

9. **site/index.html:83, multiple-inboxes-one-view:62, email-follow-up-reminders:54, who-have-i-not-replied-to:58, for/consultants:52** — "Remind me (tomorrow or next week)". — The app offers Tomorrow, Saturday, Monday, In a week, or any day up to a year ahead (`digest.js:511`, `:525`). — Replace with: "Remind me (tomorrow, next week or any day you pick)".

10. **site/multiple-inboxes-one-view/index.html:60** — "+ CRM opens the sender's card in your CRM … Nobody is added from one message." — "+ CRM" opens a new contact with the sender filled in, and its hint reads "Add this sender to the CRM" (`digest.js:601-602`). — Replace with: "+ CRM opens a new contact card with the sender filled in. Nothing is saved until you press Save. It reads CRM once they are a contact."

## Contradictions

11. **site/faq/index.html:59** "Does Mailroom use AI? Only for reply drafts."; **security:96** "does one thing"; **compare/index.html:53** "sorts by rules you write, not by AI"; **compare/superhuman-fyxer:59 and :71** "Not sorted by AI", "The only AI is an optional reply draft" — against **how-mailroom-uses-ai:46** "Mailroom can use AI for two things" and privacy:65. AI sorting is in Settings. — Replace with: "For two optional things: reply drafts, and sorting the mail your own rules do not catch. Both are off until you switch them on." On the compare pages: "By rules you write. AI sorting of what the rules miss is optional and off by default."

12. **site/compare/index.html:78** — "If you work in a team, need invoices and contracts, or use an Outlook or Microsoft 365 mailbox, one of the other kinds of tool may fit you." — The same page, line 67, says Outlook and Microsoft 365 work. — Replace with: "If you work in a team or need invoices and contracts, one of the other kinds of tool may fit you."

13. **Morning mail days** — site/index.html:83 "on the days you pick"; multiple-inboxes-one-view:77 and email-follow-up-reminders:58 "On weekdays"; privacy:66 "the weekday morning mail"; app `templates/m/settings.html:145` and `:149` "On weekdays…", "Yes, on weekdays"; yet `settings.html:135` has tick boxes Mon to Sun, and the mail itself says "You get this mail on weekdays" (`mailroom_web/morning.py:115`). — Use everywhere: "on the days you pick (weekdays to start with)"; the option becomes "Yes"; the mail line becomes "You get this mail on the days you picked, when someone is waiting on you."

14. **site/index.html:200** — "Fair use means those three limits." sits under a list of four lines (the fourth is the refund). AI sorting also has its own limits (200 a month, 100 a day, how-mailroom-uses-ai:74-76) that "Three limits, in numbers" (pricing:85, faq:63) leaves out. — Replace with: "Fair use means the first three: mailboxes, months of mail kept and AI drafts." Add a pricing row: "AI sorting: 200 messages a month with Mailroom's AI, if you switch it on."

15. **site/index.html:168, compare/spreadsheet-notion:61** — "You connect with an app password that you can revoke at any time." / "with an app password for each" — against index.html:180 (Outlook uses a Microsoft sign-in). — Replace with: "You connect with an app password, or a Microsoft sign-in for Outlook. You can take either back at any time."

16. **Closing line on 19 pages, e.g. site/faq/index.html:64** — "Mailroom is not open yet." — against index.html:235 "When can I use it? Now, as a beta tester." — Replace with: "Mailroom is in an invite-only beta. Join the waitlist and your invite comes by email right away."

17. **mailroom_web/templates/data.html:22, changes.html:6** — "The only changes are replies you sent and the copy filed in Sent." / "Nothing else is ever changed." — The site and Settings say three things, including the welcome mail. — Add: "…and the welcome mail of your form, if you switched it on."

## Naming consistency

18. **Today vs Digest (app)** — the tab is "Digest", but: `auth.py:81` "your first Today screen", `notify.py:90` "your Today screen may be out of date", `beta.py:118` "Today then shows who is waiting on you", `templates/m/settings.html:100` "sort mail on Today", `:304` "Categories sort your mail on Today", `static/m/categories.js:136-137` "Hidden from Today." / "Hide on Today", `templates/demo_reply.html:8` and `pile.html:5` "Back to Today". — Replace "Today" with "the Digest" in each.

19. **bucket / category / pile (app)** — `digest.js:1038` "Move this to another bucket, and teach the classifier", `:1217` "Every bucket is hidden.", `:532` and `settings.html:53` "same bucket, same order"; the same screens say "New category", "Settings → Categories". — Keep the button "Wrong bucket?", but use "category" in sentences: "Move this to another category, so Mailroom learns where this sender belongs", "Every category is hidden.", "same category, same order".

20. **Contacts vs CRM (app)** — the tab is "CRM", but: `settings.html:100` "They filter Contacts and the Pipeline", `:103` "a column in Contacts", `static/m/tags.js:174-176` "Column in Contacts", `static/m/pipeline.js:654` "More in Contacts", `beta.py:106` and `:109` "Contacts > Import". — Replace with "the CRM"; in the mail: "In the CRM, + New contact > Import takes .xlsx and .csv files".

21. **Project / opportunity / Pipeline** — `settings.html:7` section title "Archived projects", but its text says "Opportunities you took off the board" and "No archived opportunities" (`:75`, `:78`). `settings.html:128` the box "Projects (plural)" is what renames the Pipeline tab. site/index.html:136 "rename Contacts and Projects" while the tabs read CRM and Pipeline. — Title: "Archived opportunities". Label: "Pipeline tab (plural), for example Projects, Deals". Site: "rename the CRM and Pipeline tabs in your own words".

22. **mailroom_web/static/m/digest.js:489, pipeline.js:575** — "Press + CRM on the message first, then Track." — There is no Track button; it is "+ Opp" (`messageopp.js:18` already says so). — Replace with: "…then + Opp."

23. **Log in vs Sign in (app and site)** — "Log in" on `login.html:6`, the new Settings section "Logging in", "Log out", and the site nav; but `verify.html:10` and `:15` "Ready to sign in", "Sign in to Mailroom", `auth.py:77` "Your Mailroom sign-in link" / "Open this link to sign in", `link_sent.html:6` "a sign-in link". — Use "log in" for Mailroom itself ("Ready to log in", "Your Mailroom log-in link"); keep "Sign in with Microsoft/Google".

24. **mailroom_web/templates/phoneform.html:16 and :24** — the page is headed "Let's stay in touch!" while Settings and the site call it "Let's stay in contact" (the site's picture description says "The Let's stay in contact form"). It is the Mac's heading. — Either rename the heading, or say on the site: "The form is headed Let's stay in touch!".

25. **Names for the main page and the product** — site nav "Morning view" (index.html:35), body text "the Digest", "a morning page" (multiple-inboxes-one-view:79); the mails say "a follow-up desk" (`beta.py:86`, `:112`), a phrase the site never uses. — Site: introduce it once as "the Digest, your morning page", then "the Digest". Mails: "Mailroom is a page you open each morning that shows, across your mailboxes, who you still owe a reply to."

26. **Old names on help pages** — `templates/help/why-waiting.html:7` "listed under Waiting on you" (it is "Needs you"), `:16` "Done removes it" (button: Handled), `:17` "Later hides it" (button: Remind me), `:19` "Mail in the wrong bucket? Move it" (button: Wrong bucket?). Its rule at `:9-11` (you are in To or Cc) also differs from the site's (an address you have written to before). `help/export.html:7` "press Download everything", but the button is "Download my data" (`data.html:9`). — Update to the current button names and the site's rule.

27. **Smaller ones** — (a) The AI button is "Draft a reply" in the Digest (`digest.js:739`) and "Write a first draft with AI" on the old reply page (`reply.html:31`): use "Draft a reply". (b) `static/m/crm.js:895` "You have verified this contact", while the filter and site say "Confirmed": use "confirmed". (c) Header "The Mailroom" (`templates/m/base.html:15`, `base_plain.html:17`) against "Mailroom" everywhere else; it is the Mac's header, your call. (d) Paths are written three ways: "Settings, Mailboxes" (`digest.js:176`), "Settings → Categories" (`digest.js:357`), "Settings > AI drafts" (site): pick one.

## Typos and grammar

28. **site/multiple-inboxes-one-view/index.html:84** — "Outlook, Hotmail and Microsoft 365: connect with a Microsoft sign-in" — stray colon; the two bullets above have none. — "Outlook, Hotmail and Microsoft 365 connect with a Microsoft sign-in, with no app password."

29. **mailroom_web/templates/m/settings.html:300** — "Everything the page knows is wrong, whether or not it is showing." — Reads as "everything is wrong". — "Every problem Mailroom knows about, whether or not it shows on the page."

30. **site/assets/join.js:12, site/join.php:47** — "Tick the box so I may email you about the launch." — "I" here, "we" or "Mailroom" everywhere else. — "Tick the box so we may email you about the launch."

31. **site/simple-crm-for-freelancers/index.html:66** — "Every imported contact carries a note, Imported from the source and the date." — Hard to parse. — 'Every imported contact carries a note, such as "Imported from Google Contacts, 3 December".'

32. **Mails, small** — `beta.py:171` "No more of these: <link>" is curt: use "Stop these check-in mails: <link>". The admin invite mail (`beta.py:85-93`) has no sign-off, while the waitlist mail ends "Welcome aboard, Guy, Mailroom": add the same. `site/privacy/index.html:85` writes "signup" twice; pricing and FAQ write "sign-up".

## Dead links

33. **None dead.** Every internal link and image on the site resolves to a file under `site/`. The app links (`/login`, `/demo`, `/terms`, `/privacy`, `/security`, `/dpa`, `/subprocessors`, `/settings#ai`) all have routes. The anchors `#join`, `#packs`, `/security/#ai` and the FAQ `#q-…` exist.

34. **site/pricing/index.html:55** — "Join the waitlist" links to `/#join`, which leaves for the home page although the pricing page has its own form (`id="join"`) and step 1 says "Leave your address below". Without JavaScript, `site/join.php:24` also sends people to the home page, while pricing:101 says "you return to this page". — Use `href="#join"` on the pricing page; change line 101 to "you return to the home page" or send people back to the page they came from.

## Jargon

35. **site/index.html:235, faq:51, security:73, multiple-inboxes-one-view:83, for/creatives:59** — "connects by IMAP and SMTP" — unexplained. — "connects with the incoming and outgoing server details from your provider (IMAP and SMTP)". The app form already says "Incoming server (IMAP)".

36. **site/index.html:96, faq:53, simple-crm-for-freelancers:63** — "a CardDAV account" / "over CardDAV". — "a contacts account (iCloud, Fastmail, Nextcloud or your own server)", with "CardDAV" in brackets once at most.

37. **site/index.html:201, pricing:79, faq:63, security:112; app templates/unlock.html:11** — "Stripe sells Mailroom to you as merchant of record". — "Stripe handles the sale and is the seller on your receipt (the 'merchant of record'). It adds the VAT at checkout."

38. **site/security/index.html:74** — "encrypted with AES-GCM" — "stored encrypted". **"a country with an EU adequacy decision"** (index.html:160, faq:61, security:80) — "a country whose data protection the EU recognises as equal to its own".

39. **App words a customer cannot place** — `settings.html:100` "(the Mac calls them disciplines)", `static/m/tags.js:130` "Add the Mac's five disciplines", `settings.html:263` "like Mailroom on your Mac": customers have no Mac app; use "(also called disciplines)", "Add five starter disciplines", "Another app can send…". `digest.js:1038` "teach the classifier" (see 19). site/multiple-inboxes-one-view:56 "no regular expressions to learn": use "no codes to learn", as the app does (`settings.html:304`). `digest.js:461` "Save .ics file": "Save calendar file".

## Notes

- The checkout moved while I was reading: at 16:30 it was fast-forwarded to 16545ea (PR #135, the optional password, plus a separate switch for Google Contacts import). Finding 3 and the line numbers for `settings.html`, `auth.py` and `login.html` are from the new state. The invite link and the demo change are not in yet.
- Not checked: the live server's settings (undo seconds, whether Google log-in is on), and the screenshots themselves.
- Price (EUR 50 plus VAT, 14-day refund), 6 mailboxes, 12 months, 200-character preview, 4-hour link, the provider list, 7 starter categories, 9 starter packs and the AI limits all match the code.
- The context-guard hook fired during this run (it reported about 256k tokens); a handover note is on offer if the main session wants one.
