# Inventory: every control, form, route and link of today, and its new place

Made before any change (20 Dec 2026). "Popup:" = a page of the settings popup. Ticked at the end of the run
(column "Checked") against the running app by `tests/test_settings_popup_inventory.py`.

## A. Settings page (`/settings`, `m/settings.html`): the 22 sections

| # | Today | Controls and routes | New place |
|---|---|---|---|
| 1 | Logging in | password form (`POST /settings/password`: current, new, Show button), Remove password form, notice line | Popup: Account |
| 2 | Reminders | People rows (Done, Open mail, link to the contact), Mail rows (Bring it back / Clear), `POST /reminders/{id}/undo`, reminders.js | Digest: Reminders list |
| 3 | Handled | counts, Show them all again, "Keep handled messages" switch (`#showDone`), rows with x (`/m/api/rules/conversation/{id}/undo`, `/m/api/rules/sender/{id}/undo`) | Digest: Handled list (the list and Show them all again); the switch and the never-reply senders: Popup: Digest |
| 4 | Archived projects | rows with Back on the board (`/m/api/projects/{id}/unarchive`), link to the card | Pipeline: Archived list under the board |
| 5 | Pipelines | board forms (`POST /settings/boards`, `/{id}/save`, `/{id}/delete`, `/edits/{id}/undo`), Undo that change | Popup: Pipeline |
| 6 | Disciplines and tags | tag editor (`tags.js`, `#tagroot`) | Popup: Contacts |
| 7 | Contact fields | field editor (`tags.js`, `#fieldroot`) | Popup: Contacts |
| 8 | Morning mail | send yes/no, time, timezone (`POST /settings`) | Popup: Morning mail (yes/no, time); timezone: Popup: Account |
| 9 | Mailboxes | list, link per mailbox, Manage mailboxes, Add a mailbox | Popup: Mailboxes |
| 10 | Display | Night mode radios (`#appearance`), Compact rows (`#p_dense`) | Popup: Look |
| 11 | Words, tabs and rhythm | words (4 boxes), tab order and Hide, Start on, second language, waiting days, morning days, VIP list, count-waiting-from mailboxes, Save, Back to the standard (`POST /settings/prefs`, `/prefs/reset`) | Popup: Words and tabs (words, tabs, start on, reply language, Back to the standard); Popup: Morning mail (days, waiting days, VIP, mailboxes) |
| 12 | Start again | Choose a starter (`/start`), Getting started list | Getting started: a step "Start again" (Help menu) |
| 13 | Sent | rows with tags Not sent / Not sure / Not in Sent, x per line (`data-sent-away`) | Digest: Sent list |
| 14 | Warnings | one row per mailbox with a problem, link to the mailbox | Popup: Mailboxes (on the mailbox itself) and the red dot on the gear |
| 15 | Let's stay in contact | form on/off, name, intro, add straight away, link, QR, Open on my phone, Make a new link, link to `/m/add`, waiting count (`POST /settings/intake`, `/intake/regenerate`) | Popup: Contact form |
| 16 | Welcome mail | on/off, mailbox, subject, message, 3+ links, Save, Send me a test, preview, welcomed count (`POST /settings/welcome`, `/welcome/test`) | Popup: Contact form |
| 17 | AI drafts | drafts on/off, Which AI, usage, sorting on/off, own AI (provider, key, Check and save, model, Use this model, Test the key, Remove my key), help link (`POST /settings/ai`, `/ai/sort`, `/ai/key`, `/ai/model`, `/ai/test`, `/ai/key/remove`) | Popup: AI |
| 18 | Connected apps | token list, Revoke, Make a token, tokens-full message, differences to settle (`POST /settings/tokens`, `/tokens/{id}/revoke`, `/conflicts/{id}/resolve`) | Popup: Connected apps |
| 19 | Buckets | category editor (`categories.js`, `#catroot`) | Popup: Digest |
| 20 | Bucket corrections | rows with x (`/m/api/pile-rules/{id}/undo`) | Popup: Digest (Sender rules) |
| 21 | Imports | import runs with Undo (`POST /import/runs/{id}/undo`), undone note, Import contacts or opportunities (`/contacts/import`) | Popup: Contacts |
| 22 | Your data | link to `/data` | Popup: Your data |

Also on the Settings page: the "All / None" buttons and the section list (gone: replaced by the popup list);
the Saved line, the refused-save message (`#settingsRefused`) and the typed values (`data-typed`) (kept, shown in the popup);
the Log out button (Popup: Account); the "Technical settings" link (Popup: Your data); the page lede and the sentence about what is saved.

## B. The More menu (`m/base.html`) and the `base_plain.html` header

| Today | New place |
|---|---|
| Settings | the gear in the header |
| Add contact (`/m/add`) | the CRM's "+ New contact" (already there); `/m/add` stays as an address |
| Mailboxes (`/mailboxes`) | Popup: Mailboxes |
| Your data (`/data`) | Popup: Your data |
| Help | Help in the header (menu: Getting started, Help pages, Send feedback) |
| Admin (admins only) | link under the settings list (admins only) |
| Feedback (`/feedback?from=`) | Help menu: Send feedback; the Feedback button on every page stays |
| Switch light or dark | Popup: Look |
| "Logged in as ..." | Popup: Account (Email) |
| Log out | Popup: Account |
| Leave the demo (demo) | stays in the header for the demo |
| Close button of the menu | gone with the menu |
| `base_plain.html`: Digest, CRM, Pipeline, Mailboxes, Settings, Feedback tabs, search box, Mailboxes header button, More (Pipeline, Settings, Mailboxes, Your data, Help, Admin, Feedback, theme, account, log out) | the same new header as `m/base.html` |

## C. Loose pages

| Page | Controls | New place |
|---|---|---|
| `/mailboxes` | list, counts, months read, last problem, Sign in with Microsoft again, Edit, Sync now (`POST /mailboxes/{id}/sync`), Add a mailbox, "n of limit", Replies-off note | Popup: Mailboxes (address redirects there) |
| `/mailboxes/new`, `/mailboxes/new/{provider}`, `POST /mailboxes`, `/mailboxes/test` | connect form (providers, servers, test) | stays a page (the guided connect flow), same header |
| `/mailboxes/{id}/edit`, `POST /mailboxes/{id}`, `/{id}/delete` | edit form, test, remove | Popup: Mailboxes: Edit on the row opens the form in the popup, same routes |
| `/data` | download, monthly export, what Mailroom changed (`/data/changes`), staff access, support access link, delete everything (`POST /data/delete`, type delete) | Popup: Your data (address redirects there; the export, changes and delete routes stay) |
| `/settings/technical` | support access on/off (`POST /settings/support`), staff access list, how your data is protected | Popup: Your data |
| `/start` and `/start/preview|apply|runs/{id}/undo` | starters | stays a page, reached from Getting started |
| `/getting-started` | steps, Skip, morning yes/no, Back to the Digest | stays; gains "Start again" |
| `/feedback` | feedback form | stays, from Help |
| `/outbox/{id}` ... | reply status | unchanged |
| `/admin` | admin | link under the list |
