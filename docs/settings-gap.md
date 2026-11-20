# Settings: what differs from the Mac app (slice 60, documentation only)

Nothing in the app was changed for this slice. Guy's words (20 Nov): Settings is not the same as the Mac app yet, and it is to be looked at later together with the business information, so Settings is not restyled now.

## Where this comes from

- **Mac side:** `renderSettings()` and `settingsSections()` in `docs/mac-mailroom/source/build_app.py` (around lines 10574-10882; the helper renderers follow it). The Mac source IS present, so this list is read from the real code, in its order. It has 17 cards: Reminders, Handled, Archived projects, Disciplines, iPhone contacts, Welcome mail, Display, Sent, Warnings, Bucket corrections, Not invitations, Local edits, Contact store, Keeping it current, Credentials, Source data, What this page can and cannot do.
- **Web side:** `mailroom_web/templates/m/settings.html` (20 cards, plus `static/m/settings.js`, `categories.js`, `tags.js` and the pages it links to: `/mailboxes`, `/data`, `/start`, `/contacts/import`).
- **Marks:** **same** (same job, same controls), **different** (same job, other controls or less), **missing** (the web could have it, it does not yet), **Mac-only** (needs the Mac, its files or its local endpoint; cannot exist on the web as it is).
- "Cost" is one line on what building it would take. Anything touching an invariant in CLAUDE.md says so; those are the owner's call, not an edit.

## Mac cards, in Mac order

| # | Mac card and its controls | Web | Mark | What building it would take |
|---|---|---|---|---|
| 1 | **Reminders**: two groups, People (dates on contacts, Done) and Mail (put off until a morning; goes back where it was) | "Reminders": one list of Later conversations and one of follow-up dates, with an empty-state line. Later rows have an x (stop this reminder); follow-up rows link to the contact, with no Done | different | Add a Done per follow-up and group the headings as the Mac does. Small, template plus one route; tenant-scoped already. |
| 2 | **Handled**: counts (handled of all, still waiting); "Mark everything showing handled"; "Show them all again"; checkbox "Keep handled messages in the digest" | "Handled": a list of conversations marked Done and senders that never need a reply, each with a bring-back x. No counts, no bulk buttons, no keep-in-digest switch | different | Counts are one query. "Show them all again" is a delete of the user's Done rows (undoable). "Keep in digest" is a per-user preference plus a Digest filter. Bulk "mark showing handled" is database only on the web (never a mailbox write; invariant 1 stays), but it needs an undo and a cap. Medium. |
| 3 | **Archived projects**: list, kept on the contact card | "Archived projects": same list, links to the project | same | Nothing. |
| 4 | **Disciplines**: list that colours the pipeline, add and remove, colour | "Disciplines and tags" (tags are the web's disciplines, invariant 24 and 28): create, rename, recolour, move, merge, delete, all undoable | same (web does more) | Nothing; web is a superset. Wording: the web says "tags", the Mac "disciplines" (the page already explains it). |
| 5 | **iPhone contacts**: switch, preview of the first pass, Sync now, "Who is this?" matching, writes cards to Contacts.app and iCloud | none | Mac-only | Needs Contacts.app on the Mac and the endpoint at 127.0.0.1:8765. On the web the nearest things are Connected apps (the Mac connector pushes contacts, invariant 25) and the CardDAV import (read-only). A web "write to the phone" would be a new write and is the owner's call. |
| 6 | **Welcome mail**: on/off, From (account), Subject, Text, links list with drag order and a "Where we met" map pin, live preview, "Send me a test", list of recent welcomes, Supabase status line, daily cap text | "Welcome mail": on/off, Send it from (mailbox), Subject, Message with `{first_name}`, a preview for a guest called Alex, count of people welcomed | different | Missing: link rows with drag order, "Where we met" pin (needs a stored place on the intake entry and a setting), "Send me a test" (one send to the user's own address; sender.py only, owner's call on a new send path), recent list (outbox rows of kind welcome already exist). Supabase line is Mac-only. Medium. |
| 7 | **Display**: Night mode as three radio cards (Light, Dark, Match my system, each explained); "Show match evidence in the contact panel"; "Write the four openings ahead of time"; "Clickable links in replies"; "Compact rows" | "Display": one Appearance select (device, light, dark), stored in the browser only | different | Radio cards: template only. Compact rows: a user preference plus CSS, small. Match evidence: a preference once the contact panel shows evidence. Clickable links in replies sends an HTML part: touches `sender.py`, owner's call. "Write openings ahead" spends API credit without a press and so conflicts with invariant 12 (only on a press): do not build without the owner's decision. |
| 8 | **Sent**: last 7 days, subject, from to recipients, "Not sent" and "Not in Sent" tags with reasons, x to put a line away | "Sent": list of replies and welcomes with status, number of people, error class, "Sent, but not filed in the Sent folder" | different | By design the web keeps no subject or addresses once a reply is final (invariant 5, 2), so the Mac's subject and recipient columns cannot come back. Window (7 days) and put-a-line-away are small. |
| 9 | **Warnings**: everything wrong right now, each with detail; put away with x, "Show again"; also a pill above the digest | none as a card. A failing mailbox shows its content-free `last_error` on the Mailboxes card and in the list at /mailboxes | missing | A per-user health list (mailbox failing, never synced, outbox uncertain, over a limit) built from `TenantScope`, wording fixed and content-free (invariant 2), plus a pill on Today and per-user put-away. Medium. |
| 10 | **Bucket corrections**: list of moved senders, x to undo | "Category corrections": sender, category, date, x | same | Nothing. |
| 11 | **Not invitations**: items marked "This is not an invitation", "Offer it again" | none. The web has no Calendar button on the Events pile, so there is nothing to mark | missing | First needs the Calendar action on the web (an .ics file the browser downloads; no mailbox write). Then the list is a small table. Larger. |
| 12 | **Local edits**: edits in flight, added, pending merges, marked deleted; Review and apply, Export edits, Discard all | none | Mac-only | The Mac stages edits for `apply_edits.py` and `contacts.json`. The web saves each edit at once and has per-edit undo (invariant 23), so there is nothing to apply. Export is covered by Your data. |
| 13 | **Contact store**: totals, with an address, Confirmed, with candidates, met in person, chat exports and profiles, senders matched | none (Your data links to an export) | missing | A counts block from one tenant-scoped query; chat and meeting rows have no web equivalent yet. Small for the first four rows. |
| 14 | **Keeping it current**: mail fetched time, newest message, accounts failing, chat import button, launchd schedule text | "Mailboxes": each mailbox with its last sync or error and Manage / Add | different | The fetch time and failing accounts are there in spirit. Chat import (WhatsApp folder) and launchd text are Mac-only. A "Newest message" line and a "Sync now" would be small (Sync now would be a new route to the worker; check invariant 8). |
| 15 | **Credentials**: edit the `.env` values (API key, passwords) with "stored (N characters)" | per mailbox edit form, password never returned, "set (N characters)" (invariant 4). No API-key box: AI drafts use the server's key | different | The look differs but the rule is the same. A user-held API key would be a new secret store and is the owner's call. |
| 16 | **Source data**: fixed at page build, file names, redaction counts | none | Mac-only | Describes files and a build step. The admin page (`admin.py`) holds the web's counts. A redaction count would need to be stored and is not. |
| 17 | **What this page can and cannot do**: the two writes, read-only fetching, where data goes | Help pages and legal pages exist; no card in Settings | missing | A static card in the web's own words. Do NOT copy the Mac text: it says Handled marks mail read, which the web never does (invariant 1: only SMTP send and one Sent APPEND). Small. |

## Web cards the Mac does not have (no gap to close, but they change the length)

Pipelines (boards), Contact fields, Morning mail, Mailboxes, Words, tabs and rhythm, Start again, Let's stay in contact (intake form and QR), AI drafts, Connected apps (with sync conflicts), Categories, Imports, Your data. Thirteen of the 20 web cards have no Mac card. Order also differs: the web opens with Reminders, Handled, Archived, then its own cards; the Mac's Display, Sent and Warnings sit mid-list. The "All settings" side list with All / None folding is the same idea on both.

## The phone length problem (persona round 6)

`docs/personas/round-6.md`, last line: "Settings is long on the phone". Measured here with the same fixtures at 390 px wide (headless Chrome, `docs/screens/settings-gap/expanded/`):

| | Mac page | Web |
|---|---|---|
| Cards | 17 | 20 |
| All folded (page height) | 2,733 px | 2,276 px |
| All open (page height) | 9,764 px | 17,929 px |
| Sideways scroll | not checked | none |

All open, the web page is about 21 phone screens, nearly twice the Mac. Folded it is shorter than the Mac's, so the length is the open cards, mainly Pipelines (one full form per board), Categories, Disciplines and tags, and Words, tabs and rhythm. Cards start folded on first visit, and each browser remembers its own open set, so a new user sees 2.7 screens; "All" is what makes the long page. The Mac "take me there" move (open one card, fold the rest, scroll to it) exists on the web (`data-go`). Ideas, none built: fold the card forms behind one "Edit" button inside each card, group the 20 cards under four headings (Today, Your people, Your mail, Account), and keep `All` off the phone. Cost: small to medium, template and CSS only, no data change. Not done because Settings is parked until Guy looks at it with the business information.

## Pictures

Side-by-side pictures were produced offline in this sandbox with the repo's own tooling (`tests/visual/compare.py` with `render_mac.py` for the real Mac page, same made-up fixtures, web app on 127.0.0.1; no network, every non-local request blocked). The bundled Playwright browser could not be downloaded here, so headless Google Chrome (`/usr/bin/google-chrome`, via `MAILROOM_CHROMIUM`) was used.

- `docs/screens/settings-gap/settings/{mac,web,diff,side}.png`: the standard compare at 1440 px, cards folded (1.85% of pixels differ).
- `docs/screens/settings-gap/expanded/{mac,web,side}-{desktop,phone}.png`: every card opened (the All button), full page, at 1440 px and at 390 px. In the Mac pictures the cards that ask the local endpoint (iPhone contacts, Welcome mail, Sent, Credentials) show their "Nothing answered on 127.0.0.1:8765" text, because that call is blocked on purpose; they cannot be shown with content without the Mac.

## For the walk-through with Guy

Ask these in order, because answers change the cost above: Is Warnings (9) wanted on the web? Does Welcome mail need links with a map pin and a test send (6)? Is "Write openings ahead" (7) allowed to spend credit, which would change invariant 12? Is Contact store (13) wanted? Should Settings be regrouped for the phone, and should it wait for the business information?
