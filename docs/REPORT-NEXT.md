# Notes for the next update mail to Guy

(Empty. Last mail: 18 Nov 02:20. Next one due after 18 Nov 10:20, only if something happened.)

Open questions already mailed (1-5: object storage, unpaid accounts at end of service, practice run, two routines, accounts/legal). Do not ask again.

- Slice 22 (phone first) merged: every screen redesigned for the phone (bottom bar, sheets from the bottom, bigger buttons), browser tests at phone and computer size, screenshots in `docs/screens/`. Design is in `docs/DESIGN.md`. No questions.
- Slice 30 merged (PR #43): edit the sales site at mailroom.studio/edit. Nothing uploaded. To go live, Claude on the Mac must run `docs/site/pull-edits.sh`, build, upload (list includes `edit/`) and give Guy a setup code (see `docs/site/EDITING.md`). Also fixed a time-of-day flake in `test_postgres`. All plan slices are now built.

- Slices 31-34 merged (19 Nov): Contacts (PR #48), Projects (PR #49), Mac sync API + connector (PR #50), sales site on mail/contacts/projects (PR #51). Nothing uploaded or deployed.
  - To go live with the site: Claude on the Mac runs `docs/site/pull-edits.sh`, rebuilds, uploads and checks the warnings about edits whose part moved (home page keys shifted).
  - To connect the Mac app: Guy says yes, then Claude on the Mac follows `connectors/mac_mailroom/README.md` (token from Settings > Connected apps, dry run first). The production server needs `alembic upgrade head` (migrations 0007-0009).
  - No questions. All plan slices (1-34) are built.

- Slice 35 (19 Nov): the web app now looks like the Mac app (tokens, header with "The Mailroom" and tabs, lede lines, pills row, dense contact list with docked card, pipeline columns that scroll sideways, folded settings sections, toasts with Undo; light and dark). Screenshots in `docs/screens/mac-look/`. Left out because they change behaviour: a message opening in place on Today, counts on the tabs, search and + New in the header. Ask Guy if he wants those as the next slice. `test_postgres` fails on main by itself (a "waiting 3 or 4 days" time-of-day check), unrelated to this slice.


- Slice 37 (19 Nov): import contacts and projects (PR #57). Contacts > Import: CSV/Excel with a column-mapping step, vCard, pasted list, CardDAV (iCloud, Fastmail, Nextcloud, read-only), Google Contacts (built against fakes, hidden until `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` are set; needs a Google Cloud project + OAuth verification for the sensitive `contacts.readonly` scope), projects from a file; preview first, undo for 30 days, export as CSV/vCard. Needs `alembic upgrade head` (migration 0010) and `pip install -r requirements.txt` (openpyxl) on the server. The sales-site FAQ line ("Can I bring my contacts?") was NOT added: the builder never edits `site/`; the site routine can add it.
  - Not mine, found on the way: after slice 36 the Contacts list header ("Name / Company / Address", the "24 hours ago" tags) fails the colour-contrast check in `test_contacts_journey`, and `test_postgres` still fails on a time-of-day check. No questions.
- Slice 38 claimed 2026-11-19 13:37 by cloud builder.

- Slice 38 step a (19 Nov): the carbon-copy shell is in at `/m/today` (Mac header and tabs, header slot, toast column, right panel frame, `static/m/mac.css` copied whole, JSON `GET /m/api/digest`, `CARBON_VIEWS` setting). Not linked from the app yet; old pages unchanged. Next: 38b (digest threads and cards), 38c (reply in place, toasts, switch Today on). No questions.
- Slice 38 step b (19 Nov): Digest threads, bucket sections, message cards that open in place (live text), Done / Remind me / + Opp with undo toasts, JSON under `/m/api/`. Reply box in place + switching Today on come in 38c.
- Baseline: `test_postgres` fails on main (time-of-day check), unrelated.
- 19 Nov 17:50 run: 38b merged (PR #61). Next run: 38c (reply box in place, reminder toasts, switch Today on via CARBON_VIEWS), then 39-41. No questions.
- 19 Nov 19:10 run: harness merged (PR #64, `venv/bin/python -m tests.visual.compare <view>`; also fixed the `test_postgres` flake) and Digest merged (PR #65): 1.24% pixels differ at 1440x900, `CARBON_VIEWS=today` switch exists but stays OFF. Open before switching on: Mac buckets Music industry / Product / Not classified have no piles here (counts differ), no Draft-a-reply/Copy text/language flip/Mac reminder toasts in the reply box, old pages' undo bars not shown on `/m/today`, 390 px check not done, fable look at side.png after those. Next run: finish those, then 39 (CRM), 40 (Pipeline), 41 (Settings). No questions. Last mail still 19 Nov 14:57.
- Slice 38e claimed 2026-11-19 19:02 by cloud builder (Digest leftovers + switch Today on).
- 19 Nov run (38e, PR #67): Digest finished and Today switched on by default (`CARBON_VIEWS` default `today`; `CARBON_VIEWS=` turns it off). Reply box has Draft a reply (same AI rules), Copy text, English/Dutch flip; toasts for old undo bars, Back today, Next steps due, mailbox problems; 390 px fixed; 1.24 % pixels differ. Mac buckets Music industry / Product left out (no piles here). The old Today template is still in the repo (many tests use it); delete it when the old pages are retired. No fable reviewer ran (no subagent tool in that run): the PR was left as a draft for a review. Next: 39 CRM, 40 Pipeline, 41 Settings. No questions.
- Slice 39 (19 Nov): CRM and contact panel copied from the Mac page at `/m/crm` (list, sort, filter, Shuffle, bulk Tag / Merge / Not a contact, panel with view and Edit mode, reminder, Pipeline lines, conversations). Switched on by default (`CARBON_VIEWS=today,crm`); `/contacts` redirects there. About 6 % of pixels differ at 1440x900 (extra status chips and the Mac's random order). Left out: confirmed tick, candidates, meetings, chat export, "+ New contact". Pipeline lines still open the old project page until slice 40. No questions.
- Slice 40 claimed 2026-11-19 20:09 by cloud builder.
