# Mailroom (web)

**A standalone web app:** people use Mailroom in their browser, by themselves, with nothing to install and no help needed. Sold at mailroom.studio. Plan: https://claude.ai/artifact/7m4bVKkTgvZqZ6RmPEaSqp

A follow-up desk that tells you who you owe a reply to, across every mailbox.
Customers connect mailboxes over IMAP with app passwords. Mailroom reads; the only things it ever writes are a reply you wrote and confirmed (sent through the mailbox's own SMTP server, after a short undo window) and a copy of that reply in the mailbox's Sent folder.

## Run it (development)

```sh
/Users/guyvk/.local/bin/python3.11 -m venv venv
venv/bin/pip install -r requirements-dev.txt
cp .env.example .env        # optional; dev.sh has throwaway defaults
scripts/dev.sh              # web on :8000 plus the sync worker
```

Open http://localhost:8000, enter an email address, and copy the sign-in link
from the server log (the console mailer prints it instead of sending it).
Add a mailbox: type the address, press **Continue**, get the code at your provider (Gmail, iCloud, Yahoo, Fastmail), paste it and Mailroom connects by itself (Outlook uses Sign in with Microsoft). The worker syncs it within about
15 seconds (**Sync now** on the Mailboxes page asks for an immediate pass).
For a server on localhost or a private network set `ALLOW_PRIVATE_HOSTS=1`;
otherwise such hosts are refused on purpose.

Run the pieces separately:

```sh
venv/bin/uvicorn mailroom_web.app:create_app --factory --reload
venv/bin/python -m mailroom_web.worker          # loop; --once for one pass
```

## Real-mailbox check (read-only)

`scripts/real_check.py` runs the normal sync against real mailboxes given as
`REAL_<NAME>_IMAP_HOST`, `_IMAP_PORT`, `_USER`, `_PASSWORD`, `_SMTP_HOST`, `_SMTP_PORT`, into a
throwaway database, through a whitelist that refuses everything but LOGIN, CAPABILITY, LIST, EXAMINE,
SEARCH, FETCH (BODY.PEEK) and LOGOUT. SMTP is login only. It prints counts and timings, never mail.
Run it only in the separate routine that holds the credentials.

## Nightly full-stack check

`scripts/stack_check.sh` starts a throwaway Postgres 16, runs `alembic upgrade head`, starts web and worker
as the deploy units do, waits for `/health`, walks the main journey over HTTP against fake IMAP/SMTP servers
on local sockets (sign in, connect, sync, Today, open, Later, reply once with one Sent copy, export), then
makes an encrypted backup and runs the restore test. It prints `STACK CHECK OK`, or one line
`STACK CHECK FAILED: <reason>` and exits 1 (`STACK_DEBUG=1` shows log tails). About 15 seconds; needs the
Postgres server binaries, `openssl` and `pg_dump`, no Docker. It touches nothing real.

## Tests

```sh
venv/bin/python -m pytest -q
```

Browser journeys (slice 22) are kept out of that normal run by the `browser` marker, because they need Chromium:

```sh
venv/bin/pip install -r requirements-browser.txt
venv/bin/python -m playwright install chromium     # once; skipped where a Chromium is already at /opt/pw-browsers
venv/bin/python -m pytest -m browser               # about a minute
MAILROOM_SCREENS=docs/screens venv/bin/python -m pytest -m browser   # also refresh the screenshots in docs/screens/
```

No network: IMAP is a fake server (`tests/fakeimap.py`) that records every
command, so tests assert that nothing but EXAMINE / SEARCH / FETCH BODY.PEEK[]
is ever issued.

## Configuration (environment)

| Variable | Meaning |
|---|---|
| `MAILROOM_SECRET_KEY` | Required, 16+ chars. Encrypts mailbox passwords, signs CSRF. Changing it makes saved passwords unreadable. |
| `DATABASE_URL` | SQLAlchemy URL. SQLite for dev; Postgres (`postgresql+psycopg://...`, install the driver) in production. |
| `BASE_URL` | Public URL. `https://` turns on Secure cookies. Used in sign-in links. |
| `MAIL_BACKEND` | `console` (log the link) or `smtp`. |
| `MAIL_FROM`, `MAIL_SMTP_*` | Sender and server for the smtp backend. |
| `SYNC_INTERVAL_SECONDS` | Worker: how often each mailbox is synced (default 180). Failures back off (x2 each time, up to an hour). |
| `OPERATOR_EMAIL` | Optional: mail an alert when a mailbox has not synced for an hour (a log line is always written). |
| `UNDO_SECONDS` | Seconds between pressing Send and the hand-off to SMTP (default 30, like the Mac app). |
| `ANTHROPIC_API_KEY`, `AI_MODEL` | AI drafts. Off until the key is set; model defaults to `claude-sonnet-5-5`. Each user also switches it on in Settings; 100 drafts a month. |
| `AI_SORT_MONTHLY_LIMIT` | Messages a month that Mailroom's AI may sort for one user who switched on AI sorting (slice 62; default 200, separate from drafts; 0 = none). Your own AI key has no monthly cap. At most 100 a day and 20 per sync either way. |
| `ADMIN_EMAILS` | Comma-separated addresses that may open `/admin` (counts and the three measures; ids only). Nobody is admin if unset. |
| `SUPPORT_EMAIL` | Where the Help contact form goes (default support@mailroom.studio). One mail to this address, no auto-reply. |
| `PAYMENT_REQUIRED`, `STRIPE_WEBHOOK_SECRET`, `CHECKOUT_URL` | Payment (Stripe Managed Payments, webhook only: the app never calls Stripe). Off unless `PAYMENT_REQUIRED=1`, which needs `STRIPE_WEBHOOK_SECRET`. `CHECKOUT_URL` is the Stripe Payment Link. Webhook URL to register: `BASE_URL` + `/webhooks/stripe`. |
| `MS_CLIENT_ID`, `MS_CLIENT_SECRET`, `MS_TENANT` | Sign in with Microsoft. Off until `MS_CLIENT_ID` is set. Tenant defaults to `common`. Redirect URI to register: `BASE_URL` + `/mailboxes/microsoft/callback`. |
| `DEMO_ENABLED`, `DEMO_MAX` | Try-it demo at `/demo` (made-up mail, resets nightly). On by default; `DEMO_ENABLED=0` switches it off; at most `DEMO_MAX` (200) demo accounts at once. Link the sales page's "Try the demo" button to `BASE_URL/demo`. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | "Continue with Google" on the login and join pages (`googlelogin.py`, scope `openid email profile` only, no review needed, never touches a mailbox) and Google Contacts import (read-only). Both hidden until both are set. Google sign-in redirect URI: `BASE_URL` + `/login/google/callback` (add `https://app.mailroom.studio/login/google/callback` to the existing OAuth client; the consent screen must be In production, External). Needs a Google Cloud project with the People API and OAuth verification for the sensitive `contacts.readonly` scope. Redirect URI: `BASE_URL` + `/import/google/callback`. |
| `GOOGLE_MAIL` | "Sign in with Google" for a Gmail mailbox (`googlemail.py`, scope `openid email https://mail.google.com/`, restricted, unverified: only people the owner knows, `users.google_mail`, at most 100 Google accounts ever; no new offers from 80). On whenever the Google client is configured; `0` switches it off everywhere (connected Google mailboxes then stop syncing until it is on again). Uses the same return address, `BASE_URL` + `/login/google/callback`, so nothing changes at Google. |
| `GOOGLE_LOGIN`, `GOOGLE_CONTACTS` | Switches for the two, both off unless `1`. Log-in needs the redirect URI `<BASE_URL>/login/google/callback` on the OAuth client; Contacts needs Google's verification first. |
| `SIGNUP_MODE`, `WAITLIST_URL` | `invite` (default): a new address needs an unused invite code (made in /admin) when it spends its sign-in link; `open` lets anyone sign up. Existing users, `ADMIN_EMAILS`, paid accounts and the demo are never blocked. `WAITLIST_URL` is where the invite-only page sends people. |
| `CARBON_VIEWS` | Comma list of finished carbon-copy views that replace the old pages. Default `today,crm` (the Digest at `/m/today`, the CRM at `/m/crm`); set it empty (`CARBON_VIEWS=`) to get the old Today and Contacts pages back. |
| `ALLOW_PRIVATE_HOSTS` | Dev only: allow mailbox hosts on private networks. |

## Layout

```
mailroom_web/
  app.py        FastAPI app factory, routes, CSRF, security headers
  auth.py       magic links (hashed, single use, 15 min) and sessions
  conversations.py  threading + the "waiting on you" rule (per conversation)
  tenant.py     TenantScope: the only door to customer data (user_id on every query)
  models.py     users, login_tokens, sessions, mailboxes, messages
  security.py   AES-GCM password encryption, token hashing, CSRF tokens
  imap_client.py  read-only IMAP (EXAMINE, BODY.PEEK[]), Sent-folder detection, test connection
  sync.py       per-mailbox, atomic sync; retention
  worker.py     python -m mailroom_web.worker
  normalize.py  message parsing (adapted from single-user Mailroom)
  classify.py   generic bucket rules (adapted, owner-specific lists removed)
  notify.py     mails to the user (failed an hour / works again) and the operator alert
  timeago.py    "3 minutes ago"
  providers.py  Connect screen text per provider, host/port presets, plain error messages
  msauth.py     Sign in with Microsoft: OAuth2 code + PKCE, refresh, XOAUTH2 helpers
  morning.py    the weekday morning mail (time + timezone per user, unsubscribe token)
  realcheck.py  read-only real-mailbox check (scripts/real_check.py): whitelist of IMAP commands, counts only
  setupscope.py, setupfile.py  apply one account's setup file (categories, tag colours), dry run first (scripts/apply_setup.py)
  demo.py       the try-it demo: seeds a throw-away account with made-up mail, nightly purge
  beta.py       beta kit: invite mail, day-7/day-21 check-ins, feedback helpers
  ai.py         AI reply drafts (Anthropic Messages API, fake in tests)
  redact.py     strips secrets from text before it goes to the AI
  export.py     Your data: the export zip and the 7-day download link token
  exports_mail.py  the monthly "your export is ready" mail (a link, never the data)
  admin.py      the /admin page data: counts, error classes, the three measures (ids only)
  backup.py     encrypted backups, 30-day rotation, restore, restore test (python -m mailroom_web.backup)
  payments.py   the payment webhook (HMAC), paid orders, invite codes, who is unlocked
  digest.py     "Waiting on you" + recent mail (feeds today.py)
  today.py      the Today screen: Waiting, Back today (Later), summary line, six piles
  sender.py     replies: the ONLY mailbox writes (SMTP send + Sent APPEND), outbox sender
  mailer.py     console / memory / smtp mailers (sign-in links)
  templates/, static/   Kinetic Utility look, light + dark
tests/
scripts/dev.sh
```

## Behaviour notes

- **Waiting on you**: an inbound message (last 30 days) from an address you
  have sent mail to before, not list mail, not a no-reply address, not you, with
  no later mail from you to that address and none in that thread, in any of
  your mailboxes. Role addresses (support@, info@...) need two sends. One row
  per thread.
- **Everything else**: inbound mail from the last 14 days, newest first, in
  simple buckets (people, money, security, events, newsletters, automated).
- **Sync**: the first sync reads the newest 30 days of INBOX and Sent, each following pass adds one older month up to 12 ("3 of 12 months read"), then new UIDs only;
  the unread flag is re-read every sync; a changed UIDVALIDITY re-syncs that
  folder; stored mail older than 12 months is deleted each sweep.
- **Errors**: each mailbox's last error is stored and shown. A failed sync
  writes nothing else.

## Store less (slice 3)

Sync stores headers plus a 200-character preview. Opening a message
(`/messages/<id>`) reads the full text live from the mailbox, read-only, and
shows it without saving it. On startup, `init_db` adds the `preview` column to
an older database and wipes any full bodies stored before this slice.

## Waiting on you (slice 4)

A conversation (threaded by Message-ID / In-Reply-To / References, falling back
to the same subject plus a shared person) is "waiting on you" when its last
message is from a person (not no-reply, bulk, list or automated), you are in To
or Cc, and nothing of yours in Sent came later, from any app or mailbox. Rows
show "waiting 4 days", longest first. Under More: "Needs no reply" (one
conversation) and "Never needs a reply from this sender", each remembered in
`conversation_rules` / `sender_rules` (new tables, created automatically) and
undoable from the bar shown right after. Sync re-reads read/unread flags on every run.

## Today (slice 5)

`/` is Today: Back today (reminders that came due), Waiting on you (longest
wait first), one quiet line for everything else ("46 newsletters, 9 about
money"), and an "You are done" empty state. Row actions: Reply, Done (= the
"needs no reply" rule, undoable), Later (tomorrow, next week, or a day; a
`reminders` row tied to the last message, so a newer message from the other
person brings it back at once; undoable). Six piles (People, Money, Security,
Events, Newsletters, Other) at `/piles/<pile>`; "Wrong pile?" stores a per-user
`pile_rules` correction for that sender, undoable. Keys: j k e r l / ?.
New tables are created automatically.

## Fresh mail (slice 6)

The worker syncs each mailbox every few minutes. A failing mailbox is retried
with backoff (interval x2 per failure, at most an hour); "Sync now" always goes.
Pages say "checked 3 minutes ago" and "3 of 12 months read". After an hour of
failure the user gets one plain mail, and one when it works again. When any
mailbox has not synced for an hour the worker logs an operator alert (ids only)
and mails `OPERATOR_EMAIL` if set. Old databases get the new mailbox columns
automatically.

## Connect flow (slice 7)

Add a mailbox starts with a provider choice (or an email address, which picks the
provider). Gmail, iCloud, Yahoo and Fastmail show step-by-step app-password
instructions with hosts and ports filled in; "own domain / other" shows generic
steps; Outlook, Hotmail and Microsoft 365 show a disabled "Sign in with Microsoft"
(slice 8) and are refused if typed in by hand. Test connection answers in plain
words (`providers.plain_error`); the form says what an app password opens and what
Mailroom does with it. After saving, Today refreshes by itself until the first sync
(newest month first, so within about a minute).

## Sign in with Microsoft (slice 8)

OAuth2 authorization code + PKCE (`offline_access`, `IMAP.AccessAsUser.All`,
`SMTP.Send`). The refresh token is stored encrypted in `password_enc` (like a
password, bound to the user; `auth_type = "microsoft"`, `password_len = 0`) and is
never shown or logged; each sync/open/send trades it for a short-lived access
token (rotated refresh tokens are saved) and logs in with XOAUTH2 on IMAP and
SMTP. A pending sign-in is a hashed single-use `state` row (10 minutes, bound to
the user). Revoked sign-in gives a plain "Sign in with Microsoft again" message.
The OAuth `code` appears once in the callback URL (single use, useless without
the PKCE verifier). Built and tested against a fake client only; needs the Azure
app registration to go live.

## Morning mail (slice 9)

Settings (new page) holds the morning mail switch, time (default 08:00) and
timezone (default UTC; the page preselects the browser's zone). On weekdays after
that local time the worker mails the 3-5 people waiting longest (up to five, plus
"and N more"), each with a link to the message. Nothing is sent when nobody is
waiting; each day is handled once; a mail more than 6 hours late is skipped. It goes
through the app's own mailer, never a customer's mailbox. Links carry no login: a
deep link sends you to sign-in and then back to the page (`?next=`, same-site paths
only). Each mail has an unsubscribe link (`List-Unsubscribe` header too) that opens a
page with one button (a POST, so mail scanners cannot trigger it). The dev console
mailer never prints these mails (they hold names and subjects); it logs a count.

## AI draft on a press (slice 10)

Settings has an AI switch (off by default; hidden until `ANTHROPIC_API_KEY` is set). On the reply page a
button asks for a first draft: the message is fetched live (read-only), cleaned by
`redact.py`, and sent with a fixed system prompt (the email is treated as untrusted
data). A message that mentions passwords, codes, PINs, tokens or keys is never sent to the
AI (the user is told to write it themselves); everything else is cleaned of account and
card numbers, ID numbers, keys and private links, with earlier quoted mail left out.
Known limit: earlier quoted mail is recognised by common markers (`>` lines, "On ... wrote:", Outlook header blocks, forward lines in many languages); an HTML-only mail whose history has no marker at all may send that history. Pattern-based cleaning cannot be perfect, which is why the feature is off until the owner sets `ANTHROPIC_API_KEY` and each user switches it on.
The draft only fills the reply box with a note saying it is AI-written and what
was removed; sending still needs Review and Send. The counter (100 a month) is
reserved atomically before the call and refunded if the call fails.

## Your data (slice 11)

`/data`: download one zip (contacts as vCard and CSV, reminders, corrections, "needs
no reply" rules, conversation list as CSV and JSON; headers only, no mail text),
switch on a monthly mail with a download link (valid 7 days, needs sign-in, signed per
user), see every change Mailroom made to your mailboxes (`/data/changes`, from the
outbox journal: replies sent and Sent copies), and "Disconnect and delete everything"
(type `delete`): every row of the user is deleted and the page says backups are gone
after 30 days (`backup_days`).

## Legal pages (slice 12)

`/privacy`, `/terms`, `/subprocessors`, `/dpa` are public, plain-language drafts, each
headed "Draft, not yet reviewed", linked from every page footer. Placeholders in
square brackets ([Owner: ...]) mark what only the owner can fill in: contact address,
company details, governing law, sub-processor names. Not legal advice; review before beta.

## Admin and measures (slice 13)

`/admin` (404 for anyone not in `ADMIN_EMAILS`) shows counts (users, mailboxes, synced in the
last hour, failing), replies by state, error classes (sync and send, as fixed labels) and,
per user id: days opened in the third week (days 14-20 after sign-up, from `user_days`),
age in days of the oldest "waiting on you" item, and minutes from sign-up to the first Today
screen with data (`users.first_today_at`). Days are UTC dates. The measures only mean something for users created after this slice was deployed (nothing is back-filled), and the third-week figure shows "-" until that week has begun. Only ids and numbers: a test fills the database
with distinctive content and checks none of it can appear.

## Ready to host (slice 14)

- `GET /health` (public, no data): `{"status":"ok"}` or 503.
- Alembic: `migrations/`, baseline `0001`; run `alembic upgrade head` on every deploy (`alembic stamp head` for a database
  made by `create_all`). A test fails if `models.py` and the migrations disagree: add a revision with every schema change.
- `deploy/`: `Dockerfile`, `docker-compose.yml` (web, worker, Postgres 16, backup loop, Caddy), `Caddyfile` for
  `app.mailroom.studio`, systemd units and a backup timer, `env.example`, and `deploy/README.md` (the steps). Nothing
  creates a server or an account.
- Backups: nightly, encrypted (AES-GCM, scrypt key from `BACKUP_PASSPHRASE`), 30-day rotation, followed by a restore test
  into a scratch database. That rotation is the promise on /privacy and /data.
- Postgres is tested for real: `tests/test_postgres.py` starts a throwaway local cluster (skipped if the server binaries
  are missing) and runs migrations, the whole user flow, isolation and backup/restore on it. `MAILROOM_TEST_PG=1 pytest`
  runs every test that uses the `site` fixture on Postgres.

## Payment (slice 15)

With `PAYMENT_REQUIRED=1` an account is locked until it has a paid order (EUR 50 excluding VAT, from a signed
Stripe `checkout.session.completed` / `async_payment_succeeded` webhook, matched by the signed-in email address or the
`client_reference_id` the buy link carries) or an invite code (the admin makes
single-use codes on `/admin`; only hashes are stored). Locked accounts can reach only `/unlock`, Your data, the legal
pages and sign-out. Refunds lock again and are final. Test-mode and under-priced orders never unlock. Built and tested
against recorded fake payloads (`tests/payloads/`); to go live the owner follows "Set up Stripe" in `docs/OPERATIONS.md` (slice 28: Stripe replaced Lemon Squeezy).

## Next slices (not built)

- Replies: built in slice 2 (see `sender.py`). Still open: attachments, reply-all beyond the Cc ticks, quoting the original, an outbox/history page, and a real SMTP run-through (untested against a live server).
- Schema change: `messages.reply_to_json` and the `outbox` table were added without migrations; an existing dev DB needs `ALTER TABLE messages ADD COLUMN reply_to_json TEXT DEFAULT '[]'` (the outbox table is created automatically). Messages synced before this slice have no Reply-To stored and reply to From until re-synced.
- Contacts: built in slice 31. Projects: built in slice 32. The Mac connection was built in slice 33.
- Key rotation for `MAILROOM_SECRET_KEY` (version prefix `v1:` is already in the ciphertext).
- Rate limit on "Test connection"; per-IP limit on sign-in requests; periodic purge of expired tokens/sessions.
- Drop stored messages that were deleted on the server; skip very large messages; a message detail view.
- Real SMTP mailer is written but untested against a live server.

## Self-serve from sale to use (slice 16)

A paid webhook (first delivery only) mails the buyer a sign-in link; the first
sign-in of an account with no mailbox lands on Add a mailbox, then Today. `/help`
(public, also readable while locked) has per-provider app password steps, connect
errors, why someone is waiting, export, delete and the limits; `/help/contact`
(sign in needed, 5 per hour) sends one mail to `SUPPORT_EMAIL`. Limits (6 mailboxes,
100 AI drafts, 12 months) were already enforced; messages at the limit are plain.
Walk-through test: `tests/test_selfserve.py`.

## Looks after itself: alerts (slice 17)

`mailroom_web/alerts.py`. Set `OPERATOR_EMAIL` and `STATE_DIR` (and `BACKUP_DIR`, optional
`HEALTH_URL`). Each problem (web not answering /health, worker heartbeat older than 10
minutes, backup or restore test failed or newest backup older than 36 hours, disk over 80%,
certificate expiring within 14 days, 5+ rejected payment webhook calls in an hour) sends one
mail when it opens and one when it clears; state lives in `STATE_DIR/alerts.json`. The worker
checks once a minute; the worker's own death is caught by `deploy/systemd/mailroom-watchdog.timer`
(every 5 minutes, `python -m mailroom_web.alerts watchdog`; the compose file has a `watchdog` service for the same). Monday 08:00 Lisbon: a weekly
mail, "all fine" or the open problems, plus the three measures as counts. Alerts never carry
mail content, names or subjects. Tests: `tests/test_alerts.py`.

## Safe setup and updates (slice 18)

`deploy/setup.sh` (fresh Debian 12 / Ubuntu 24.04 to a running Mailroom, safe to re-run) and
`deploy/update.sh <tag>` (backup, fetch tag, install, migrate, restart, health check, automatic
rollback of code and database). Releases are tags `vYYYY.MM.DD`. See `deploy/README.md`.
Tests: `tests/test_deploy_scripts.py` (no Docker here, so system commands are stand-ins).

## Data survives a dead server (slice 19)

`mailroom_web/offsite.py`: after each nightly backup the encrypted file is copied to S3-compatible EU
object storage (`OFFSITE_ENDPOINT`, `OFFSITE_BUCKET`, `OFFSITE_ACCESS_KEY`, `OFFSITE_SECRET_KEY`, optional
`OFFSITE_REGION`, `OFFSITE_PREFIX`; off until set), same 30-day rotation. `python -m mailroom_web.backup offsite | drill | fetch DIR`.
Monthly restore drill (`mailroom-drill.timer`) with alerts when it or the copy fails or is overdue.
`docs/OPERATIONS.md` has "Rebuild on a new server". Tests: `tests/test_offsite.py` (a fake S3 that checks the
AWS signature). Needs from Guy only to go live: an EU object storage account.

## Runnable without Claude (slice 20)

`docs/OPERATIONS.md` is the manual for a non-developer (routine, every alert and its steps, update, secret rotation,
rebuild, ending the service). `deploy/check.sh` (`python -m mailroom_web.check`) lists anything unset or unsafe in the
server's settings. `python -m mailroom_web.rotate` re-encrypts saved mailbox passwords under a new `MAILROOM_SECRET_KEY`.
`/admin` has "End the service" (90 days' notice, final export link, dated delete, cancellable). A test checks that
nothing the server runs refers to Guy's Mac, Hestia, PressDesk or the builder. Tests: `tests/test_runnable.py`.

## Phone first (slice 22)

`docs/DESIGN.md` is the design: principles, type and spacing scale, colours in light and dark with their contrast,
one layout per screen at 390 px and how it grows at 768 and 1000 px. On a phone the main places are a bar along the
bottom (Today, Mailboxes, Feedback, More); Later, More and "Wrong pile?" open as a sheet from the bottom edge; every
press target is at least 44 px; nothing scrolls sideways from 320 px up. From 768 px the same links sit in the top
bar. The keys (j, k, r, e, l, /, ?) are unchanged and Escape closes a sheet. An address that matches no page now
shows the plain "Not found" page. `tests/test_design.py` (normal run) checks the colour contrast of the tokens, that
the design file and the stylesheet agree, and that no template has inline style or script.
`tests/test_browser_journeys.py` (`pytest -m browser`) walks sign-up, connect, Today, Later, Done, reply with undo,
send, piles, settings, help, admin, feedback, export, delete and the demo in Chromium at 390 x 844 and 1280 x 800,
and on every step checks sideways scroll (also at 320 and 768 px), press-target size, axe-core's WCAG A/AA rules in
light and contrast again in dark. Screenshots of every step: `docs/screens/phone/`, `docs/screens/desktop/` and a
few in `docs/screens/tablet/`, numbered in the order of the journey.

## Edit the sales site in the browser (slice 30)

Guy edits mailroom.studio himself at `https://mailroom.studio/edit` (PHP, `site/edit/`, ported from his
own editor in `docs/site/editor-reference/`). One password, chosen with a one-time setup code; hash, History and a
copy of every edit live outside the web root (`private/` next to `public_html/`). 5 wrong tries = 15 minutes,
CSRF on every POST, 8-hour session, `noindex` + `Disallow: /edit/`. Editable: headings, paragraphs, FAQ, button and link
text on the home, four topic pages and privacy; share picture (1200 x 630, GD). `docs/site/build.py` writes the `data-e`
marks (`docs/site/siteedit.py`) and applies `docs/site/live-edits/*.json` over its text, so a rebuild never wipes an edit:
run `docs/site/pull-edits.sh` on the Mac first. Guide for Guy: `docs/site/EDITING.md`. Tests: `tests/test_site_editor.py`
(real `php -S` flow; needs `php-cli php-gd`), `tests/php/unit.php`. Nothing is uploaded from the cloud.

## Contacts (slice 31)

`/contacts` lists the people and organisations a user has a real two-way exchange with (built from synced headers by
`TenantScope.sync_contacts`, rules in `contacts.py`: never newsletters, noreply, lists or automated senders). A card
(`/contacts/<id>`) has editable details (undo), notes, "Waiting on you" conversations, the latest conversations
(headers only) and merge (30-second undo, logged in `contact_merges`) and "Not a contact" (hidden, never re-added, undo).
Today rows and the message view link the sender's name to the card. The export zip has `address_book.csv/json/vcf`;
delete-everything removes contacts. Tables: `contacts`, `contact_emails`, `contact_edits`, `contact_merges` (migration 0007).
Tests: `tests/test_contacts.py`, browser journey `test_contacts_journey`.

## Import contacts and projects (slice 37)

`/contacts/import` (also linked from an empty Contacts page and Settings > Imports) brings people in six ways, all ending in
the same preview-then-confirm step (`/import/<token>`): a CSV or .xlsx file (`mailroom_web/importer.py`: delimiters and
encodings detected, columns guessed in English, Dutch, Portuguese, German, French and Spanish, Google/Outlook/LinkedIn/HubSpot/
Pipedrive recognised, a mapping table the user can change, a sheet picker), a vCard (2.1/3.0/4.0), a pasted list, a CardDAV
account (`carddav.py`; iCloud, Fastmail, Nextcloud or own server; read-only through `GuardedDav`; "Check again" only adds and
fills empty fields), Google Contacts (`googlepeople.py`; hidden until `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set,
redirect URI `BASE_URL` + `/import/google/callback`, scope `contacts.readonly`), and projects from a file (title, contact,
stage with Dutch words, outcome, next step, due date). Matching, replace, undo and limits are in `importscope.py` and CLAUDE.md
invariant 26. Contacts > Export CSV / vCard moves them out again. Tables: `import_drafts`, `import_runs`, `contact_accounts`,
`contacts.imported_from` (migration 0010). New dependency: `openpyxl` (read-only). Tests: `tests/test_import.py`,
browser journey `test_import_journey`.

## Projects (slice 32)

`/projects`: a board with a column per stage on a computer (drag a card to another column or in front of another card; `static/projects.js`),
a list grouped by stage on a phone with a "Move to..." sheet (no drag needed). A card page (`/projects/<id>`) edits title, contact,
organisation, notes, next step and its due date, and shows the linked conversations (headers only). "Track as project" on a message and on a
Today row creates a project from the subject and sender and links the conversation. Due next steps show on Today under "Next steps due";
Today only says "You are done" when none is due. Undo for every change, soft delete (cleaned up after a day). Tables: `projects`,
`project_threads`, `project_edits` (migration 0008). Tests: `tests/test_projects.py`, browser journey `test_projects_journey`.

## Connect the Mac app (slice 33)

Settings > Connected apps makes personal access tokens (shown once, stored hashed, scope `sync`, max 5; operator CLI
`python -m mailroom_web.tokens create --email <address> --name <label>`). The JSON API `POST /api/v1/sync/push` (contacts and
opportunities, upserted by source + external id, contacts merge with auto-built ones by email) and `GET /api/v1/sync/changes?since=`
(web-side edits for the source) take `Authorization: Bearer <token>`; 5 MB and 60 requests a minute per token. A record edited on the
web after its last push is not overwritten: it is listed under Settings > Connected apps with both versions and a choice.
`connectors/mac_mailroom/sync.py` (standard library only) reads the Mac database read-only and pushes changed rows; see its README
(install steps for Claude on the Mac, launchd template). Migration 0009. Tests: `tests/test_syncapi.py`, `tests/test_mac_connector.py`.
The 60-a-minute limit is counted per worker process. Nothing here was run against a real Mac database or the live server.

## Sales site: mail, contacts and projects (slice 34)

`docs/site/build.py` now presents three things (mail, contacts, projects) on the home page, with made-up illustrations, an updated FAQ and
share text, and a new guide `/simple-crm-for-freelancers/` (nav, sitemap, upload list and the browser editor's page list). It claims only what
slices 31-33 built; Microsoft sign-in is live (20 Nov). The editor marks (`data-e`) are rebuilt by `build.py`; a live edit whose part
changed is skipped with a warning (fingerprint check), and `docs/site/live-edits/` does not exist yet in the repo, so no edit was dropped here.
Screenshots at 390 and 1280 px: `docs/screens/site/`. Nothing was uploaded; Claude on the Mac pulls live edits, rebuilds and uploads.

## Carbon copy of the Mac page: Digest (slice 38)

Today is now the Digest, a copy of the Mac page's markup, CSS and script (`templates/m/`, `static/m/mac.css`, `static/m/digest.js`,
JSON under `/m/api/`, all through `TenantScope`). `/` redirects to `/m/today` while `CARBON_VIEWS` contains `today` (the default); the old
Today template still exists behind `CARBON_VIEWS=` and is deleted when the old pages are retired. The Digest has the six piles in the Mac
pill style with "Needs you" first, threads that fold, messages that open in place with the live text, Done / Remind me / + Opp with undo
toasts, and the reply box in place: Acknowledge / Yes, will do / Need more / Not now (English or Dutch, flip button, greeting from the
sender's first name), Draft a reply (the AI rules of slice 10, unchanged: off until switched on, on a press, redacted, counted, fills the box
only), Copy text, Cc ticks, and Review (then `confirm=yes` and the undo window as before). On opening the page the Mac's toasts appear: the
undo bar left by the old pages' actions, Back today, Next steps due and mailboxes that could not be read. The Mac buckets "Music industry" and
"Product & service mail" are rules for the Mac owner's own mail and have no pile here, so they are left out; Mac "Not classified" is the
"other" pile. Phone: only media-query changes in `static/m/web.css` (pills scroll sideways, rows wrap, toasts at the bottom). Compare with
`venv/bin/python -m tests.visual.compare digest` (needs `requirements-browser.txt`): 1.24 % of pixels differ at 1440x900; pictures in
`docs/screens/carbon/digest/` (`web-reply.png`, `web-390.png` are web only). Tests: `tests/test_carbon.py`, `tests/test_carbon_digest_finish.py`.

## Carbon copy of the Mac page: CRM and contact panel (slice 39)

`/m/crm` is the Mac CRM view: lede, filter select, tag select (the Mac's discipline select), Shuffle, count line, the sticky `.clist`
table with tick boxes and sortable headers, the bulk bar (Tag, Merge, Not a contact, Restore, Clear) and the contact panel on the right
(view mode, Edit mode, reminder row that writes through, Pipeline lines, conversation headers, Not a contact). JS is `static/m/crm.js`
(no inline script, delegated clicks), data comes from `GET /m/api/contacts` and `/m/api/contacts/{id}` through `TenantScope`; every write
(`edit`, `hide`, `show`, `merge`, with their undo routes) is a CSRF POST that returns an Undo for the toast. Merges stay undoable for 30
seconds and logged; "Not a contact" rows are listed under the filter of that name; a demo account has its own made-up contacts. `/contacts` and `/contacts/{id}`
redirect here while `CARBON_VIEWS` contains `crm` (default); the old pages and their POST routes stay for the tests and old links.
Left out (no equivalent here): candidate addresses, meetings, chat export, profile.

Slice 42 makes the list match the Mac exactly: tick column (`contacts.confirmed`, set only by the user: panel Confirmed button, bulk
Confirm / Unconfirm), Name, Company, Address, Status (empty unless a row is "Not a contact"), no date or tag chips, the header button
`+ New contact` (menu: Write one yourself / Import from a file or account; `POST /m/api/contacts/new` saves only on Save, its undo
`/discard` removes a hand-made contact), the reminder as a date box, and a field-scoped Undo for edits. Check: `venv/bin/python -m
tests.visual.compare digest pipeline opp crm contact settings` (all at most 3 %; Mac-only extras are left out, not faked). Screenshots and the visual compare: `venv/bin/python -m tests.visual.compare crm contact` ->
`docs/screens/carbon/{crm,contact}/`. Tests: `tests/test_carbon_crm.py`.

## Carbon copy of the Mac page: Pipeline and opportunity panel (slice 40)

`/m/pipeline` is the Mac Pipeline view: Reminders column first (contacts' follow-up dates and conversations put off with Later, dashed cards,
"Make it an opportunity"), then Open, Talking, Waiting on them, Active, Closed; fixed-width columns, the board scrolls sideways; drag a card to
move or reorder it (into Closed the card asks Won / Lost / Not now first; a select "Move to..." on every card is the keyboard and phone way);
header slot with a tag filter (the Mac's discipline select; the web filters by the contact's tags), search and "+ New opportunity" (the Mac
dialog: title, contact picked from your contacts, organisation, next step, date, notes). The opportunity panel docks on the right (view, Edit
with every field saving as you go, back link to the contact, Archive, "Back on the board" for archived ones). JS is `static/m/pipeline.js`; data
from `GET /m/api/pipeline` and `/m/api/projects/{id}` through `TenantScope`; every write (`create`, `edit`, `move`, `archive`, `unarchive`,
`delete`, each with an undo route) is a CSRF POST that gives the toast an Undo. An outcome exists only on Closed; nothing here sends, schedules or
changes mail; a demo account has its own made-up projects. A failed save keeps what was typed (field, dialog or panel) and redraws the board from the server. The
CRM panel's Pipeline lines and "+ New", Digest "+ Opp" and "Next steps due" open this panel. `/projects` and `/projects/{id}` redirect here while
`CARBON_VIEWS` contains `pipeline` (default); the old pages and POST routes stay. Left out (no equivalent): files, Write from an opportunity,
discipline list, "new contact" inside the dialog, Open in Mail.app. Compare: `venv/bin/python -m tests.visual.compare pipeline opp` ->
`docs/screens/carbon/{pipeline,opp}/` (1.7 % / 3.1 % pixels differ at 1440x900; `web-390.png` web only). Tests: `tests/test_carbon_pipeline.py`.

## Settings, carbon copy (slice 41)

`/settings` is the Mac page's Settings: a sticky "All settings" card (All / None) and folded section cards, nothing open the
first time, the open ones remembered in the browser (`static/m/settings.js`, key `mr-settings-open`). Sections: Reminders,
Handled, Archived projects, Disciplines and tags, Display (light/dark/device), Morning mail, Mailboxes, AI drafts, Connected
apps, Sent (the reply journal: counts and status only), Bucket corrections, Imports, Your data. Rows with a x post to the existing
tenant-scoped undo routes (`/m/api/...`). Template `templates/m/settings.html`; the lists come from new `TenantScope` readers
(`handled_rows`, `sender_rule_rows`, `pile_rule_rows`, `outbox_journal`, `follow_up_contacts`). Tests: `tests/test_carbon_settings.py`.
Not done: login, join and connect pages still use the old card style.

## Your own categories (slice 43)

The six piles are now the user's own list. Each user has categories (name, colour, order, short note, hidden), exactly one
"Needs you" (first; renamed or recoloured, never deleted, decided by the waiting-on-you logic) and one catch-all (last, "Not
classified"). Existing users and new accounts start with today's six piles as the starter set (migration `0012` seeds everyone; a
new account is seeded on first read), each holding one built-in detector that is exactly what `classify()` decided, so nothing
changes until someone edits. Rules (`categories.py`): sender, domain, which of my addresses it came to, mailbox, subject or stored
preview contains, list mail yes/no, contact tag, built-in kinds. Plain case-insensitive matching after NFKC; no regex. At most 30
categories and 300 rules. Order per message, at read time: Needs you logic, corrections ("wrong category", per sender), categories
top to bottom (first matching rule wins), catch-all. A new category goes to the top so its rules beat the built-in ones. Categories
only sort: they never touch a mailbox. Where: the "+" pill and "+ New" in the Wrong bucket menu on the Digest, Settings > Categories
(`static/m/categories.js`), JSON under `/m/api/categories`. Every change is undoable (`category_edits`, field by field).
Demo accounts may use the JSON routes (not Settings). Categories are in the export and in delete-everything. Tests:
`tests/test_categories.py`.


## Your own tags and contact fields (slice 44)

Tags (the Mac "disciplines") are a managed list per user: name, colour, order (`tags.py`, `tagscope.py`, tables `tags`, `tag_edits`,
migration 0013). Contacts still keep the names as text in `Contact.tags`, so import, sync and export work as before; the list is
registered from that text (the migration turned every existing free-text tag into a managed tag, losslessly, coloured with the hue the
Pipeline always gave it, so the default board looks the same). Settings > Disciplines and tags: add, rename (contacts and category rules
follow), recolour, move, merge into another tag, delete; each undoable and refused with 409 when stale. The contact panel's Edit mode picks
tags with buttons; the CRM filter, bulk Tag, the Pipeline filter and discipline line, and category rules ("sender has contact tag", picked
from your tags) use the same list. Up to 10 contact fields (`contact_fields`, `contact_field_values`): text, date, link, phone, choice;
shown in the panel (Edit mode, saved with the card in one undo) and optionally as a column in Contacts (`static/m/xcols.css`). Max 100 tags,
10 fields, also on undo. JSON under `/m/api/tags`, `/m/api/contact-fields`, `/m/api/tag-edits/{id}/undo`. Tests: `tests/test_tags.py`.
