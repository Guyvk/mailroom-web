# Parity D: Settings and every other signed-in page

Mac source: `docs/mac-mailroom/source/build_app.py` settingsSections (10574-10880), renderSettings and folding
(10883-10990), Sent (11516-11640). Web exercised with headless Chromium at 390 px (`/settings` and every section,
`/mailboxes`, `/mailboxes/new`, `/data`, `/help`, `/contacts/import`, `/feedback`, `/settings/technical`, `/start`):
no JS errors, no sideways scroll, every page already drawn in the Mac shell (header, tabs, More). Status after this branch.

| # | Behaviour | Mac line | Web today (exercised) | Status |
|---|-----------|----------|-----------------------|--------|
| 1 | Settings: list of all sections left, folded cards right, All/None, heading folds one, list link opens one and folds the rest, open set remembered | 10883-10970 | Same (per browser) | same |
| 2 | Section badges (counts, "none") | 10574+ | Same | same |
| 3 | Reminders section | 10583 | Area B owns it | area B |
| 4 | Handled: Mac wording, Handled / Still waiting counts, "Show them all again" | 10611 | Was a bare list; now Mac wording, counts (conversations, senders), "Show them all again" (one undo per conversation) | fixed (counts differ: web has no "of N total" in Settings) |
| 5 | Handled: "Mark everything showing handled", "Keep handled messages in the digest" | 10620-10630 | Digest bulk handle and struck-through handled rows live on Today | area C |
| 6 | Archived projects | 10636 | Same, each row has "Back on the board" | same |
| 7 | Disciplines | 10640 | "Disciplines and tags" (CRM/pipeline builder) | not mine |
| 8 | iPhone contacts, Mac sync, Local edits, Contact store, Keeping it current, Source data, What this page can do | 10652, 10760-10870 | Mac-only machinery, not built | out of scope |
| 9 | Welcome mail | 10655 | Per-user web version already exists | same |
| 10 | Display: Night mode, three radios Light / Dark / Match my system with the Mac's explanations, "Right now that means ..." | 10658-10690 | Was a select; now the Mac's radio rows, live follow of the device while the page is open (also on every other page) | fixed |
| 11 | Display: Compact rows (8 px vs 15 px row padding, applied everywhere) | 10724 | Missing; now a checkbox, applied before paint | fixed (per browser) |
| 12 | Display: show match evidence, write the four openings ahead of time | 10692-10708 | Mac matcher / pre-written openings (Anthropic spend) | out of scope / Needs Guy |
| 13 | Display: Clickable links in replies (HTML alternative part) | 10710 | Sender sends plain text only | Needs Guy (changes what leaves the mailbox, area A) |
| 14 | Sent: last 7 days, newest first, cancelled sends not listed, failed shown | 11537 | Listed 15 rows including cancelled, raw status words and error class names | fixed |
| 15 | Sent tags "Not sent" (red) and "Not in Sent" (amber) with plain explanations; "Not sure" for an uncertain send | 11566 | Raw status text | fixed |
| 16 | Sent: x puts a line away, toast "Put away" with Undo, "Nothing has gone out in the last 7 days." | 11611 | No x | fixed (kept in this browser, not the account: no migration) |
| 17 | Sent: subject and "from -> to" per row | 11566 | Not kept by design (invariant 5 wipes content when final) | different, on purpose |
| 18 | Warnings section listing what is wrong, "Nothing is wrong right now." | 10716 | Missing; now lists mailboxes that cannot be read with their fixed message and a link to fix | fixed (no "put away" pill hiding: banner is area C) |
| 19 | Bucket corrections / Not invitations | 10730, 10740 | Category corrections list exists; Not invitations is Calendar | corrections: other builder; calendar: Needs Guy |
| 20 | Credentials (per account fields, Test connection, Add account) | 11684-12240 | `/mailboxes` pages (add, edit, test); Settings has a Mailboxes section linking there | same function, different place |
| 21 | Footer: muted links, no browser-blue underlined links; Feedback as a floating button | footer css 1396 | Footer links were default blue and the Feedback button sat in the text | fixed |
| 22 | Mailboxes, Your data, Help, Import, Feedback, Technical, Start pages inside the Mac header/tabs/More | n/a | Already in the shell (`m/page.html`, `.legacy` body) | same |

## Needs Guy
- "Clickable links in replies": sending an HTML part changes what leaves the mailbox (invariant 1/5).
- "Write the four openings ahead of time": spends AI credit on its own (invariant 12 says AI only on a press).
- Calendar-related settings ("Not invitations"): not built.
- Put-away Sent lines are per browser. Making them per account needs a new column on `outbox` (a migration); not done to avoid clashing with other branches.
