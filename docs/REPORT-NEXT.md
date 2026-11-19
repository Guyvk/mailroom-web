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

