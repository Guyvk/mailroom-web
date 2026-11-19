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

- Slices 38-41 (carbon copy of the Mac page), 19 Nov: NOT built. The Mac page (`docs/mac-mailroom/source/build_app.py`) is about 1,900 lines of CSS and 9,400 lines of JavaScript, written as a local-first single-page client (localStorage state, Mac-local endpoints, calendar, chat exports, in-browser sending). A faithful copy means replacing the whole server-rendered UI with a JSON-API client, which is far more than one builder session can do safely, and a half-done swap would break the working app. Question for Guy: (1) Slice 38 alone (shell + Digest) as one reviewable PR per run, accepting that Today/Contacts/Projects/Settings look different from each other until 41 lands? Default if no answer: yes, start with 38 next run, behind the existing pages (no replacement until a view is complete).
- Baseline: `test_postgres` fails on main (time-of-day check), unrelated.
