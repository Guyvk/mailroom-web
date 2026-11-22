# Parity: CRM + Pipeline (behaviour inventory)

Mac source: `docs/mac-mailroom/source/build_app.py`. Row-by-row tables, each with Mac and web line cites:

| Part | File | Rows | same | different | missing | web-only |
|---|---|---|---|---|---|---|
| CRM list | `part-crm-list.md` | 80 | 25 | 38 | 11 | 6 |
| Contact drawer | `part-crm-drawer.md` | 98 | 27 | 43 | 21 | 7 |
| Pipeline | `part-pipeline.md` | 89 | 38 | 35 | 8 | 8 |
| Reminders + Write | `part-reminders-write.md` | 58 | 10 | 29 | 1 | 4 (+11 needs-Guy, 3 n/a) |

Statuses come from reading Mac and web code (written by reading, not yet every row clicked in a browser). A row is
only counted fixed in the "Fixed" list below once a test covers it. About a third of "different" rows follow from
CLAUDE.md invariants or the server model (undo through the server, tags instead of discipline, per-user boards).

## Needs Guy (not built)
- **Write to a contact / opportunity** (sends a NEW message): conflicts with invariants 1 and 5 (replies only).
- **Attachments on opportunities** (upload, files list, 25 MB): new stored content, storage and privacy decision (invariants 2, 11, 30).
- **Per-address labels** (personal/business) and several addresses as rows: schema change.
- Mac's five default disciplines seeded as tags: changes existing users' tags.

## Fixed
- Reminders: a follow-up with a note after the date is due on its date and reads "today/tomorrow/in N days" (was "NaN"); an opportunity with a date but no next step reminds; Done/New date wording and 12 s toasts like the Mac; cards redraw after any change made on the CRM or pipeline page.
- Pipeline: put-off mail that has already landed leaves the Reminders column; "Nothing closed yet."; toasts last 30 s like the Mac.
- Contact panel: phones are a comma list formatted like the Mac's `formatPhone` when you leave the box and one dial link each; web addresses typed in Notes move to Links on save; Escape steps from edit back to view (saving), `e` opens Edit; open-contact links respect an unsaved draft; leaving the page with an unsaved new contact warns; "Reminder set / cleared" toast wording.
- Merge: notes joined with the Mac's rule line (skipped when already contained), both phone numbers kept, an empty main address is filled.
- CRM list: name sort puts rows with only an email in order; search sees notes up to 5000 characters; Bulk Restore has Undo; Add on a new person opens the contact; the list picks up new people when the tab returns (at most once a minute).

## Still different (not done in this run)
Per-address rows with labels, attachments, Write, "Add a new contact" face in the opportunity dialog, digest `+ Opp` dialog,
inline contact editing beside the board, duplicate-reason text, intake-toast per entry, "Not a contact" typed-DELETE confirm
(web keeps its plain confirm because removal is undoable), `edited`/`new`/`duplicate?` tag meanings, Phone-days/Merged filters. See the part files.

## Part 2 (branch parity-deep-crm-pipeline-2)
Every fix obeys invariant 32 (nothing here changes what a user made; filters only show).

### Group 1: CRM list filters and tags (done, tested incl. browser)
- D2/E9/K8 "From your phone · 30 days" filter: contacts that filled in Let's stay in contact in the last 30 days (newest first, a day tag on each row); the day comes from the note the Add action writes (newest wins, a merge keeps it) or an intake contact's creation day (`carbon_crm.phone_at`).
- D3 "New this week" and "Merged" filters (the web's meaning of new/+N; the `edited`/`new`/`duplicate?` meaning stays Needs Guy).
- E15 the reminder column prints the whole follow-up text with its when-text, like the Mac.
- E5/H4 pipeline failure toast titles "Not moved", "Not archived", "Not brought back".

### Group 2: New people announcements (done, API + JS-source tests; no browser test: the live fixture has no intake form)
- K2/K3 one toast per new person (up to three, else one summary), title "NAME added themselves", body in the Mac's words adapted to the web model ("Waiting in New people"); a possible duplicate or a failed welcome mail is a `warn` toast; the welcome mail result (queued / sent / failed / none) is told in the toast; 30 s; Open scrolls to that person's card.
- G2/K5 the duplicate hint now says why ("same email" / "same phone" / "same name", worked out on read, nothing new stored) and carries the Mac's line "Worked out when the form entry came in. Nothing is merged unless you say so."
