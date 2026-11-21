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
(see the PR description; updated per commit)
- Reminders: a follow-up with a note after the date is due on its date and reads "today/tomorrow/in N days" (was "NaN"); an opportunity with a date but no next step reminds; Done/New date wording and 12 s toasts like the Mac; cards redraw after any change made on the CRM or pipeline page.
