# Mailroom (web): rules for working in this repo

Hosted, multi-user version of Mailroom. Python 3.11 (`./venv`), FastAPI +
Jinja2, SQLAlchemy 2. `cryptography` is pinned `<43` (no wheel for this Intel
Mac above that). Never import from `~/Mailroom`; it is the single-user app and
holds real mail and credentials: do not open its `.env`, tokens or data.

Run tests: `venv/bin/python -m pytest -q`. Run the app: `scripts/dev.sh`.

## Hard invariants (each has a test; keep it that way)

1. **Fetching is read-only.** Folders are opened with EXAMINE
   (`select(..., readonly=True)`), messages fetched with `BODY.PEEK[]` only, so
   `\Seen` is never set. Sync and `imap_client.py` never issue STORE, APPEND,
   COPY, MOVE, EXPUNGE, DELETE, CREATE or RENAME. Reading lives in
   `imap_client.py`; widening it is a decision for the owner, not an edit.
   **Only two mailbox writes exist, both in `sender.py` and nowhere else
   (`test_mailbox_writes_confined_to_sender_module`):** (a) SMTP submission of a
   reply the user wrote and confirmed, via the mailbox's own SMTP server, or (slice 59, owner-authorised) the one
   automatic welcome mail of invariant 29;
   (b) one IMAP APPEND (flag `\Seen`) of that same message into the Sent
   folder after the send succeeded. No mark-read, drafts, flags, delete, move
   or archive, ever. Adding a third write is the owner's call.
2. **No mail content or secrets in logs.** Log ids, counts and exception class
   names only. Subjects, bodies, addresses, passwords and AI provider keys count as content (provider error text is never shown or logged: it can echo the key).
   `last_error` shown to users must also be content-free (scrub the password).
   Test: `test_no_message_content_or_password_in_logs`; slice 67 adds a run of sync + CRM + project + intake
   flows asserting no subject, name, address or note in any log (`tests/test_encryption.py`). Crypto errors carry
   no values; sealed values and keys are never logged.
3. **Tenant isolation.** Every customer table has `user_id`. Routes reach
   customer data only through `TenantScope` (`tenant.py`), which needs a user and
   filters every query by it. Someone else's row is a 404, never a 403. The
   worker and the admin page (`admin.py`: counts, plan status, health and three measures, ids only, no
   content, no mailbox columns beyond sync state; `tests/test_admin.py`) are the
   only system-level readers (the worker's purges, `intake.purge_uncollected` and the feedback-screenshot purge included, delete by age and read no row); the worker scopes each sync to the mailbox's own
   `user_id`. `app.py` must not query models directly (a test checks). The admin page has one switch, the
   "Google button" per account (invariant 33); `google_seats` is site-wide (a keyed hash, tied to no account). Since slice 67 this is also cryptographic
   (invariant 30): only `TenantScope` (the signed-in user) and the worker running that user's own job unlock a
   user's data key; the admin page holds none (the "oldest waiting" measure is computed by the worker per user and
   stored as a number, `User.waiting_days_measure`). The only staff paths to content are the support view (`supportview.py`, only while
   the user switched on support access, 24 h) and a feedback screenshot the user ticked to attach; both write the
   user's staff access log (`access_log`, shown under Your data).
4. **Passwords are never returned.** (Microsoft and Google refresh tokens are treated exactly like mailbox passwords.) Mailbox passwords are AES-GCM encrypted
   (key derived from `MAILROOM_SECRET_KEY`, bound to the user id; slice 67 seals the rest of the content with the
   user's own data key on top, invariant 30). Pages show
   only "set (N characters)"; an empty password box on edit means keep.
   Plaintext is decrypted only server-side (sync, Test connection, sending a reply, and an AI draft with the user's own AI key). The same holds for the user's own AI provider key (`AiKey`, slice 61, invariant 12): AES-GCM, bound to the user id, shown only as `sk-...last4`, never in the export, removed by delete-everything, re-encrypted by `rotate.py`.
5. **Sending is narrow (replies only).** One reply, to the recipient(s) of the
   stored original (Reply-To, else From); no request field can set or add a To
   address. Cc can only be UNticked from the original's other To/Cc people
   (anything else is refused). Flow: compose -> review page (full message,
   From account, recipients) -> Send needs an explicit `confirm=yes` -> outbox
   row, undo window (`UNDO_SECONDS`, default 30; a "Send now" press only shortens the window of a row already confirmed, `send_now_outbox`) -> the worker hands it to SMTP.
   The hand-off is a guarded UPDATE (queued -> sending); a row goes out at most
   once; a crash mid-send ends as `uncertain`, never retried. If the Sent
   APPEND fails the send still counts as done and is never resent. No bulk
   send, no scheduling beyond the undo window, no multi-recipient fan-out. **The one exception (slice 59, owner decision):** the
   welcome mail of invariant 29 is the ONLY send Mailroom starts without a Send press; it goes through this same outbox
   (kind `welcome`), the same guarded hand-off and the same wipe, to exactly one address (the one typed on the intake form), no Cc.
   Outbox content (body, recipients, subject) is wiped when the row is final;
   the journal keeps status, times, ids, counts, a body hash and length, and
   error class names. **The one exception (owner decision of 18 December 2026):** a `reply` row the mail server
   definitely refused (`failed`; never `uncertain`, `welcome`, `sent` or `cancelled`) keeps its body, recipients and
   subject, sealed with the user's data key like every outbox column, until the retry has been sent (or ended `uncertain`: it may have gone out), the person presses
   Delete, or 7 days after the failure (`sender.purge_failed`, the worker, by age). It also takes that reply's own Handled
   mark off the conversation (only that mark, only if unchanged) and shows a warning on the Digest from the stored row,
   with Try again (opens the normal reply box with the words filled in, then Review, `confirm=yes`, undo window and a NEW
   row; the failed row is never sent) and Delete. In the export; removed by delete-everything. Changing any of this is the owner's call.
6. **CSRF on every POST.** A global dependency checks every unsafe request
   against the visitor's cookie (`test_every_post_route_requires_csrf`). There are three
   exceptions, all called with no cookie: the payment provider's webhook (`/webhooks/stripe`, Stripe: its HMAC signature
   over the raw body is its authentication) and the connected-app sync API (`/api/v1/`, invariant 25: a Bearer token is its authentication);
   that test asserts both answer 401 without valid credentials. The third is the public intake form
   (exactly `POST /hi/<token>`, matched by the full route pattern and no other path or method, invariant 29): a guest has no cookie, the private link token is its authentication (a made-up
   token is a plain 404, asserted by the same test), backed by a honeypot, a per-IP limit, the flood guard and a 16 KB body cap. New
   forms include `csrf_token`. Magic links are spent by POST, never by GET (the sign-in link's page and the invite link's page post themselves with a small script file, and keep their button for browsers without scripts, invariant 7). The 6-digit sign-in code (`POST /auth/code`) is an ordinary CSRF-checked POST.
7. **Sign-in links:** random, stored hashed, single use, 4 hours (owner decision 21 Nov; at most 5 requests per address per 15 minutes).
   **Sign-in code (simple start a8, migration 0030):** the same mail carries a 6-digit code (`secrets.randbelow`), stored only as a keyed hash
   (HMAC from `MAILROOM_SECRET_KEY`, bound to its own link row) on `login_tokens`, compared in constant time. It works only in the browser that asked
   (a random HttpOnly cookie `mr_code`, stored hashed), for 10 minutes, with 5 tries per code (a try is counted and committed before the compare) and
   15 tries per address per 15 minutes, 30 per IP per 10 minutes; spending the code spends its link; the link opened in the browser that asked ends the code, opened in any other
   browser (a phone, a mail scanner) it leaves the code alive there for its 10 minutes; a new request makes
   a new code and the old one is unreachable. Wrong, expired, used, other-browser and unknown-address all get the same wording; the Check your
   email page shows the typed address for every address and the limit message is the same for known and unknown ones; neither codes nor
   addresses are logged. A sign-in link page (`/auth/verify`) says at once when the link is dead and offers a new one; a browser signed in as someone else is asked first, never switched by itself. Tests: `tests/test_signin_code.py`, `tests/test_signin_pages.py`.
   The one-click link in an invite mail (`/auth/welcome`, owner decision 18 Dec) lives 14 days: it can only create the
   invited address's account, never sign in an existing one, and asks first in a browser signed in as someone else. Sessions
   are server-side rows, cookie HttpOnly, SameSite=Lax, Secure on https. **Optional password (owner decision 18 Dec):** set only by a
   signed-in user under Settings > Account; stored as a salted scrypt hash, never logged, shown or exported; 10+ characters; tries are limited
   per address and per IP; unknown address, no password and wrong password get one answer; it never creates an account (the address was proven
   first). Changing or removing it needs the current password or a sign-in less than 30 minutes old, ends all other sessions and mails a
   notice. The email link always keeps working. Settings > Account (the first page of Settings) asks for one box with Show. Tests: `tests/test_password.py`.
8. **Mailbox failures stay local.** One mailbox failing never affects another;
   a failed sync stores nothing but its own `last_error`.
9. **Limits:** max 6 mailboxes per user (server-side); stored mail deleted after 12 months.
10. **Outbound connections to private/loopback addresses are refused** unless
    `ALLOW_PRIVATE_HOSTS=1` (dev/tests): customers type the host.
11. **Store less.** Mail rows hold headers and a preview of at most 200
    characters, never the full text (`Message.body_text` is a legacy column,
    always empty, wiped at startup). Full text is fetched live over IMAP
    (EXAMINE + BODY.PEEK) when the user opens a message and is not stored.
    What is stored (headers, preview, message ids) is sealed with the user's data key (invariant 30).
    Tests: `tests/test_store_less.py`.
12. **AI drafts are narrow.** Off until the user switches it on in Settings;
    only on a press; only the newest message goes (quoted history left out in any
    common language), through `redact.py` first (account and card numbers, ID numbers,
    keys, private links; any number of 4+ digits and any letter+digit token also goes, whatever
    the wording), redacting the whole text before cutting it to length. It
    fails closed: a message that mentions passwords, codes, PINs, tokens or keys, or
    holds a card number, is not sent at all (`redact.looks_private`), and neither is
    one whose newest part cannot be told from the quoted history; a draft only fills the reply box and is never sent on its own (it still
    needs Review and `confirm=yes`); 100 per user per month, counted atomically
    before the call; nothing from the message or the draft is logged or stored.
    Own AI (slice 61): a user may switch to "My own AI" (Settings > AI: provider
    Anthropic or OpenAI, pasted key checked with GET /v1/models on save, model chosen only from that fetched list, validated again before
    use). Provider hosts are fixed in `ai.py` (no user URL), https only, no redirects, private/loopback refused (invariant 10). Everything above
    still applies (redact first, fail closed, newest message only, never sent on its own, nothing logged or stored); with an own key there is
    no monthly cap, but key checks/Test are limited to 10 an hour and own-key drafts to 20 a minute per user; Settings errors travel as fixed codes (`?ai_error=<code>`, wording chosen server-side, no free text); the default model is a preferred one from the fetched list or the user must pick; a provider failure says plainly that THEIR key failed and Mailroom's key is never used instead; demo accounts cannot set a key; the key
    is not Mailroom's sub-processor data flow (privacy page and sub-processors say so). Tests: `tests/test_own_ai.py`.
    Tests: `tests/test_ai.py`, `tests/test_redact.py`.
13. **Payment.** Off unless `PAYMENT_REQUIRED=1`; then an account needs a verified
    paid order (HMAC-checked webhook, idempotent by order id, a refund is final,
    test-mode and under-priced orders never unlock) or a single-use invite code
    (stored hashed) before anything except Unlock, Your data (export/delete), the
    legal pages, sign-out and health works; admins are never locked; no product
    mail goes to a locked account. The webhook logs outcome only, never an email.
    Deleting an account blanks the email on its orders (accounting keeps the
    order number, amount and status until the end of the 10th year after the year of the sale; then the
    worker deletes them, `payments.purge_old`, by age, reading no row). Tests: `tests/test_payment.py`, `tests/test_legal.py`.
    **Sales are open and PAYMENT_REQUIRED stays off (owner decision Guy, 21 Dec 2026).** The public site sells (every Buy button goes to
    `GET /buy`, a 303 to `CHECKOUT_URL`, or a plain "not on sale yet" page); the public free door is OFF: `WAITLIST_AUTO_INVITE` is off unless
    1/true/yes/on, and `POST /waitlist/invite` then sends nothing (same answer). **The private friends link** `/kelp-can-try` (`FRIENDS_LINK`, default on,
    `0` = 404; other casings and a trailing slash 301 to it; noindex, linked nowhere, not in robots.txt) is the only free door: an ordinary
    CSRF-checked POST (NOT in the exemptions of invariant 6) that mails one invite code tied to that address (the old waitlist flow: one per address,
    5 posts per IP per hour, the shared daily cap `WAITLIST_INVITES_PER_DAY`), the same answer page whatever happens, no address in any log.
    **Donations:** a checkout session whose `payment_link` equals `DONATE_LINK_ID` is stored as status `donation`: kept for accounting like an
    order (10-year purge, email blanked on account delete), never unlocks, never mails a sign-in link, never counts as under-priced; a refund of it
    touches nothing else. **The chip-in note** (`donate.py`, `DONATE_URL`; nothing shows while it is empty): only a free account (not demo, not admin,
    no paid order, unlocked by a used invite code) with `users.active_days` >= 10 (one count per local calendar day by one guarded UPDATE on a signed-in
    GET page, never demo) sees one card on the Digest and one line on Settings > Account; "Not now" and "Chip in" hide the card for 60 days
    (`users.donate_hide_until`). The counter is named in the privacy text. Tests: `tests/test_donate.py`, `tests/test_friends_link.py`.
14. **Operator alerts hold no content.** `alerts.py` mails `OPERATOR_EMAIL` fixed wording plus
    counts, percentages and dates only (never a subject, name, address or mailbox label); one mail
    when a problem opens, one when it clears. Test: `tests/test_alerts.py`
    (`test_weekly_mail_lists_open_problems_and_holds_no_content`).
15. **Only encrypted backups leave the server.** The off-server copy (`offsite.py`, S3-compatible EU
    storage, off until `OFFSITE_*` is set) uploads only files already encrypted by `backup.py`, rotated
    at the same `backup_days` (30). Keys and backup content are never logged. Tests:
    `tests/test_offsite.py` (`test_new_backups_are_uploaded_once_and_rotation_matches_the_local_30_days`,
    `test_no_key_or_backup_content_in_the_logs`).
16. **Ending the service is slow, announced, per person and reversible until the planned end.** Only an admin,
    typing the phrase, starts it (`ending.py`, `/admin/end`); the planned end is more than 90 days after the
    announcement, and nobody who was mailed is deleted before 90+ days after their own notice (a person who
    could only be told later keeps the full time); an unlocked account that was never told is not deleted
    (except after ten failed attempts over more than a week, past the planned end). New accounts are refused
    meanwhile (admins excepted). Mails go to unlocked accounts only, are recorded as sent and never repeated; every
    state change is under a file lock after re-reading the file, so a cancel cannot be undone by a running pass;
    cancel is refused after the planned end; the worker (a system-level reader, like `admin.py`) does all
    mailing and deleting, the web routes never read other people's rows. Key rotation (`rotate.py`) is
    all-or-nothing and takes keys from the environment, never arguments. Tests: `tests/test_runnable.py`.
18. **The real-mailbox check can only read.** `scripts/real_check.py` (`realcheck.py`) sends IMAP commands (after the app's own connector has logged in) only through
    `GuardedConn` (LOGIN, CAPABILITY, LIST, EXAMINE, SEARCH, FETCH with BODY.PEEK/FLAGS, LOGOUT; anything else is never sent
    and fails the run) and SMTP only through `GuardedSmtp` (login, quit). It writes to a in-memory database and prints
    counts, timings and fixed labels only. It runs in a separate routine that holds the credentials, never in the builder.
    Tests: `tests/test_realcheck.py`.
17. **The demo is sealed off.** "Try the demo" (`demo.py`, `/demo`) gives a visitor a throw-away account (`User.is_demo`)
    with three made-up mailboxes, made-up contacts and made-up projects (example.* addresses, no real names). Demo accounts: no password or sign-in link;
    never read by the worker, mailed, or counted on `/admin` (`locked_user_ids` always includes them); mail text comes
    from `demo.py`, never from a server; a reply goes nowhere (no outbox row); every route except Today, piles, messages,
    reminders/rules, the Buy page (`/buy`, 21 Dec 2026: the demo's Buy button), the CRM and Pipeline (`/m/crm`, `/m/pipeline` and their JSON routes; owner decision Guy 18 Dec 2026), Help and the
    legal pages is refused 403 for them (`demo_guard`: no settings, import, export, tags settings or `/m/add`); at most 50 projects per demo; deleted every night by the worker
    (`demo.purge`); at most `DEMO_MAX` (200) at once. Tests: `tests/test_demo.py`.
19. **Feedback and check-ins are narrow.** The Feedback button (`/feedback`) saves a note the user wrote (text up to 2000
    characters, the screen path, a PNG/JPEG under 1 MB only when the user ticked "Attach a screenshot (Mailroom support will
    see it)"; a picture chosen without the tick is refused with the note kept in the form, rule 30) per user, sealed (invariant 30), at most 10 a day, mails it once to `SUPPORT_EMAIL` with no auto-reply, and is
    deleted with the account; a screenshot is deleted after 30 days (`beta.purge_screenshots`). Since slice 67 the admin page
    lists feedback without its text (id, user id, date, screen, has screenshot); a screenshot is served only to admins and each
    opening is written to that user's staff access log. Beta invite mails are sent only by an admin from `/admin`. Check-in mails
    (day 7 and day 21 after an invite code was used, `beta.py`) go only to people with a used invite code, never to demo or
    opted-out accounts, are marked sent before sending and never repeated, and carry a one-click opt-out (spent by POST).
    Tests: `tests/test_beta.py`.
20. **The stack check touches nothing real.** `scripts/stack_check.sh` uses a private Postgres cluster, fake IMAP/SMTP
    servers bound to 127.0.0.1 with a throwaway certificate (trusted only through `SSL_CERT_FILE`; the app's TLS checks are
    never loosened), made-up mail, and a temp directory that is removed at the end. It fails with one line and a non-zero exit.
    Tests: `tests/test_stack_check.py`.
21. **Sign-up is invite-only by default.** `SIGNUP_MODE` = `invite` (default) or `open`. In `invite` mode a NEW address gets an account
    only when its sign-in link is spent with a valid unused invite code (typed at login, stored hashed on the link, spent by one guarded
    UPDATE in the same transaction as the account); otherwise no account row is made and the page says "Start the free beta" and asks for the start key (a13, 18 Dec: the words "invite", "invite code" and "waitlist" are gone from the app's pages and mails; the code, `/join?code=` links already mailed and the 50 a day limit are unchanged).
    Slice 68: a valid sign-in link (or Google sign-in) for a new address with no valid code does not dead-end: it makes a single-use ticket (random, stored hashed in `invite_tickets`, bound to that proven address, `magic_link_minutes`, 5 tries, never logged) and the page asks for the code (`POST /auth/invite`, no second mail); an invite mailed from `/admin` carries a hash of that address and only that address can use it (used automatically at its first sign-in); a ticket never signs in an existing account. Tests: `tests/test_confirm_invite.py`. Existing users, `ADMIN_EMAILS`, paid accounts (webhook) and the demo are never blocked; `/login` answers the same for known and
    unknown addresses. Tests: `tests/test_invite_only.py`.
22. **The site editor is narrow.** `site/edit/` (mailroom.studio/edit, PHP, separate from the app) changes only parts build.py marked
    `data-e`, only of the allowlisted pages, only with plain inline formatting and safe links (no script/style/on* attributes,
    no `javascript:`), pictures only into `/img/uploads/` (redrawn by GD) and the share picture `og.png`. One password (hash outside
    the web root), 5 wrong tries = 15 min, CSRF on every POST, 8-hour session, `noindex`. Every save keeps a backup and a
    key->html copy in `private/edits`; a rebuild applies `docs/site/live-edits/` and never wipes it. The builder never uploads
    it and never touches a server. Tests: `tests/test_site_editor.py`, `tests/php/unit.php`.

23. **Contacts are built narrowly and never cross accounts.** A person becomes a contact (`contacts.py`, `TenantScope.sync_contacts`)
    only after a real two-way exchange (they wrote and you answered, or the reverse), never from newsletters, noreply, lists or
    automated senders. A contact holds only what the user can see and edit (name, addresses, organisation, title, phone, https links,
    place, tags, notes, follow-up) plus dates and counts; no message text. Every query filters by `user_id` (someone else's contact is
    a 404); "Not a contact" hides it and stops auto-adding its addresses; edits and merges are undoable (merge: 30 seconds) and every
    merge is logged; contacts are in the export and in delete-everything; demo accounts see only their own made-up contacts (invariant 17), no import or export. "Confirmed" (the Mac's tick) is only ever set by the user (never by sync or import); "+ New contact" saves nothing until Save, is tenant-scoped, refuses an address that already belongs to a contact, and its undo removes only a hand-made (or Let's-stay-in-contact) contact nothing points at; an edit's undo restores only the fields that edit touched. Tests: `tests/test_contacts.py`, `tests/test_carbon_crm.py`.

24. **Projects are the user's own notes.** A project (`projects.py`, `TenantScope`) holds only what the user typed (title, next step and
    date, notes, stage, outcome) plus a link to a contact and to conversations by key; conversation headers are read from the stored
    messages, never text. Stages and outcomes are per user (slice 45, owner decision Guy 19 Nov): a user has up to 10 boards
    (`boards`, `board_stages`, `board_outcomes`, `boardscope.py`, `TenantScope`), each with 2-12 stages of their own naming (the last
    is the one final stage) and 1-6 outcomes that exist only on the final stage; the first board starts as Open, Talking, Waiting on
    them, Active, Closed with Won, Lost, Not now. A stage or outcome that still holds a card can never be removed, and an undo goes
    through the same checks (409), so a card is never stranded; moving a card between boards maps its stage by position and is undoable;
    only an empty board can be deleted, never the last; board changes are journalled in `board_edits` and undoable; boards are in
    the export and in delete-everything; the sync API still speaks the Mac's five fixed stages (mapped by position); demo accounts may
    use the board JSON routes, not Settings. Boards only organise cards: they never send, schedule or touch mail (`boardscope.py`
    imports no IMAP/SMTP code and logs nothing). Tests: `tests/test_boards.py`. Every change (edit, move, archive, delete) is undoable and every query filters by `user_id` (someone else's project, edit or
    contact is a 404); no project field sends, schedules or changes mail. A project's `discipline` (slice 56) is one word the user picked from their own tags (or an old tag's name that stays after the tag is removed); it only colours and filters cards, and renaming a tag renames it on the cards through the tag's undo journal. Projects are in the export and in delete-everything; demo
    accounts see only their own made-up projects (invariant 17). Tests: `tests/test_projects.py`.

25. **Connected apps can only sync contacts and projects.** Personal access tokens (Settings > Connected apps, `tokens.py`) are random,
    shown once, stored hashed, scope `sync` only, at most 5 per user, revocable; `tokens.authenticate` is the only system-level lookup
    (token -> its user), after which everything goes through `TenantScope`. The API (`/api/v1/sync/push`, `/changes`, `syncapi.py`) takes a
    Bearer token instead of a cookie (so it is the one other CSRF exception: no token, 401), is schema-validated, limited to 5 MB and 60
    requests a minute per token, refuses locked accounts, and carries contacts and opportunities only: never mail, mailbox data or
    passwords, and no token can reach a mailbox. A record edited on the web after its last push is never overwritten: it waits as a conflict
    with both versions shown. The connector (`connectors/mac_mailroom/`) opens the Mac database read-only, uses the standard library only
    and prints counts only. Tests: `tests/test_syncapi.py`, `tests/test_mac_connector.py`.

26. **Imports are previewed, matched by email only and undoable.** Contacts > Import (`importer.py`, `importscope.py`,
    `carddav.py`, `googlepeople.py`, `importroutes.py`): a CSV/.xlsx file (5 MB, 5,000 rows, no .xls or macros, zip-bomb guard), a
    vCard, a pasted list, a CardDAV account or Google Contacts all end in the same preview, and nothing is saved until the user
    presses Import. Files are parsed in memory and never stored; the parsed rows wait in `import_drafts` for at most an hour (at
    most 5 per user) and are deleted on confirm or cancel. Matching is by email only (any address of a contact, case-insensitive);
    a name-only match is NEVER merged on its own (it goes to "might be the same person": Keep both is the default); existing
    values are never overwritten unless the user ticks "replace" for that field (never for "check again"); a contact the user
    removed ("Not a contact") is not brought back; every imported contact carries "Imported from <source>, <date>". The whole
    import is undone from the toast or Settings > Contacts > Imports for 30 days: it removes exactly what it created and restores what it
    filled, and anything edited since is kept and listed. 10 imports a day per user; nothing from a file is logged (counts
    only); imported contacts never count as "waiting on you". CardDAV is read-only: only PROPFIND, REPORT and GET leave through
    `GuardedDav`, private hosts are refused on every hop, the app password is encrypted like a mailbox password and never shown.
    Google Contacts (`contacts.readonly`) is hidden until `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` are set and its token is
    never stored. Demo accounts get 403; imports are in the export and in delete-everything. Tests: `tests/test_import.py`.

27. **Categories only sort.** Your own categories and their rules (`categories.py`, `categoryscope.py`, `TenantScope`) decide where mail is
    listed on the Digest and nothing else: no rule can mark read, move, delete, reply, forward or touch a mailbox, and neither module
    imports IMAP/SMTP code or logs. Rules are plain text the user typed (sender, domain, own address, mailbox, subject or stored 200-char
    preview words, list mail, contact tag, built-in kinds): NFKC case-insensitive matching, NO user regex. At most 30 categories and
    300 rules per user; exactly one Needs you and one catch-all, neither deletable. Every query filters by `user_id` (someone else's
    category, rule or undo is a 404); every change is undoable field by field. Starter set = the six piles, equal to `classify()`.
    **AI sorting (slice 62, `aisort.py`, `aisortscope.py`, `AiSort`)** is the one optional extra decider, OFF by default (Settings > AI, needs
    the user's own AI or Mailroom's AI): order is corrections > rules > AI > catch-all. Only mail that would land in the catch-all is asked
    about, in a worker batch per sync (20) with a cap per user per day (100); what leaves is sender address, subject and the stored preview
    (redacted, fail closed) plus category names and notes; the answer is accepted only if it is exactly one of those names (else none).
    The pick is stored as a plain assignment (message id + category id, `ai_sorts`), shown like any sorted mail: NO tag, mark, export
    column or wording reveals it, and the user's correction is an ordinary correction. It never touches a mailbox, never runs for demo or
    locked accounts, a provider error skips quietly and pauses that user 30 minutes (class name only in the log), and an own-AI failure never falls
    back to Mailroom's AI. It cannot stall the worker (invariant 8): replies are handed to SMTP first, each sorting call times out after
    10 s, all sorting in one sweep shares a 60 s budget, the heartbeat is written per call, and 3 provider failures in a row (any users)
    pause all sorting for 10 minutes. Switching sorting off makes the picks stop applying at once; removing the own key or leaving own AI
    switches it off (the user turns it on again on purpose). Deleting a category (and undoing a create) deletes its picks, so that mail is
    asked about again. Settings names the categories not offered (or offered without their note) because redaction changes them.
    Deleted with the message, the category and the account. Tests: `tests/test_ai_sorting.py`.
    Categories are in the export and in delete-everything; demo accounts may use the JSON routes but not Settings. Tests:
    `tests/test_categories.py`.

28. **Tags and contact fields only organise contacts.** Your own tags (`tags.py`, `tagscope.py`, `TenantScope`; name <= 40, colour, order; max
    100 per user) and up to 10 custom contact fields (text, date, https link, phone, choice) hold only what the user typed; contacts keep tag
    names in `Contact.tags`, matched case-insensitively. Neither module imports IMAP/SMTP code or logs; no value is logged. Every query
    filters by `user_id`, existence checks included (someone else's tag, field, contact or undo is a 404). Lengths are checked before any
    pattern. Every change (create, rename, recolour, move, merge, delete, field values) is journalled in `tag_edits` and undoable field by
    field; an undo is refused with 409 when a newer change exists, a name or label is taken, or a limit (100 tags, 10 fields) would be passed;
    import, sync API and undo of a card edit only add tags while there is room. Tags and fields are in the export and in delete-everything;
    demo accounts get 403. Not synced through the sync API (invariant 25 stays contacts and projects). Tests: `tests/test_tags.py`.

29. **The intake form is narrow.** "Let's stay in contact" (`intake.py`, `intakescope.py`, `GET/POST /hi/<token>`, Settings > Contact
    form) is OFF until the user switches it on (a name people will see is required first). The private link `/hi/<32 random characters>` is
    stored hashed (lookup) and encrypted (so the owner can see it again), never in clear; regenerate kills the old link at once; off, unknown,
    locked and demo accounts all answer the same plain 404; `intake.lookup` (link token -> its user) is the only system-level lookup, after
    which everything goes through `TenantScope`. The page is public, `noindex`, and shows the guest only the owner's chosen name and one-line
    intro, nothing else about the account. The POST has no CSRF token (invariant 6): the link token authenticates it, a honeypot field
    (filled = looks like success, nothing stored), at most 10 posts per IP per 10 minutes, 30 entries per user per 10 minutes and 500
    uncollected per user (inserted first, counted after, so parallel posts cannot slip under), a 16 KB body cap refused unread, and 30
    wrong links per IP per 10 minutes. The server cleans everything itself (control characters out, name/company/role 100, email 254,
    note 1000, location 120, project title 160, its organisation 120, discipline 40, next step 200, notes 1000; phone stored as + and
    digits, a typed `+`/`00` wins, national 0 dropped except Italy; catch-up day: the page (a carbon copy of the Mac's `intake/index.html`,
    owner decision, Guy: "same as my app") turns a chip (data-days 7/30/91) into the nearest Monday after today in the browser, like the
    Mac, and sends that date; the server also still turns a chip name into the same Monday; any date must be from today to 3 years, and
    a project date likewise). **The form is the Mac's, field for field (slice 69):** Name, Email, Phone, Company, What you do, Where
    you're based, the three chips + a date, Anything else, the switch "We talked about a project" (Project, Organisation, Discipline,
    Next step, When, Notes; whatever is typed counts whether or not the switch is open; a project needs a title), the trap field
    `website`, Add, "Thanks — you're added." and Add another person. The guest sees no tag names: Discipline is a plain box on the
    guest page (a select of the owner's own tags only on the signed-in `/m/add`). Not copied from the Mac: the phone location ("where we met"):
    an entry holds no trace of the guest's device. Add in the CRM puts the location on the contact and turns a filled project into a
    Project linked to that contact (first board, first stage; discipline = the owner's tag when it matches, else the word as typed),
    in the same transaction; undo takes both back. `/m/add` (the signed-in home-screen page) is the SAME form, saving straight into the
    CRM through `TenantScope` (contact + project, with Undo, CSRF required). Entries (`intake_entries`) hold only what the guest typed, no address or
    other trace of the guest, and wait uncollected for the CRM; the form never sends, schedules or touches mail, neither module
    imports IMAP/SMTP code or logs, and no content is logged. The QR code is made on the server (`segno`, inline SVG, nothing goes to a QR
    service). Entries are in the export (never the link or the settings) and, with the settings, in delete-everything; key rotation (`rotate.py`) re-encrypts the stored link in the same all-or-nothing pass, and a link that cannot be read shows "Make a new link"; switching off then on mints a fresh link; the web server's access log of a `GET /hi/<token>` holds the token (accepted: it is a link the owner hands out, and regenerate ends it); demo accounts get 403 on Settings.
    **New people (slice 58):** entries arrive in the CRM (`/m/crm`) as "New people" (count on the CRM tab, a list at the top, a toast with
    Open). On arrival a possible duplicate is worked out once and stored as an id (`dup_contact_id`): a visible contact of the same user
    with the same email (any of its addresses), the same phone (last 9 digits) or the same full name (2+ words); shown as "Might
    already be in your CRM". Nothing is added, merged or filled without the user's press (`/m/api/people/<id>/add|merge|not-same`, each
    with its undo route), except that Settings > Contact form > "Add new people straight away" (off by default) adds an entry
    that arrives with no possible duplicate; a possible duplicate always waits. Add makes a contact (source `intake`, not counted in the
    50-a-day hand-made cap) with the catch-up day as its follow-up (an ordinary reminder), the note "Added themselves through Let's stay
    in contact on <date>" plus their note, and web addresses in their note moved to links; undo = `discard_contact` (same limits as a
    hand-made contact). "Merge into them" fills only empty fields, adds the address and the note through one journalled contact edit,
    undoable for 30 seconds. "Not the same person" is undoable. Each action is one guarded UPDATE on `collected_at` (an entry is taken
    care of once, and the claim, the contact write and the entry's links to it are ONE transaction: a failure leaves the entry
    untouched), every query filters by `user_id` (someone else's entry is a 404), a demo has one made-up entry of its own. Entries nobody collected
    for 90 days are deleted by the worker (`intake.purge_uncollected`: a system-level job like the other purges, a count only, no row
    read or logged). Never a dead end: Add on an entry whose address already belongs to a hidden contact (or when the user said "Not the
    same person") creates the contact without that address and keeps it in the note; when it belongs to a visible contact Add is refused
    (409) and that contact is stored as the possible duplicate so Merge is offered. "Dismiss" clears an entry with no contact (undo 30
    seconds). Auto-add never creates a contact when the address already belongs to one (hidden too: the entry waits for a press) and has its own ceiling of 50 per user per UTC day (`AUTO_ADD_DAILY`); beyond it entries wait for a press. Nothing the
    guest typed is silently cut: Merge is refused (409, entry left waiting) when notes or links would not fit the contact's limits, and
    links that do not fit on a new contact stay in its note. Only https:// and www. addresses become links (www. needs a word boundary;
    http:// stays in the note). Dismissed entries are deleted by the worker 30 days after the press (a third party's details with no contact). Collected rows stay (export, delete-everything). No entry text is logged.
    Tests: `tests/test_intake.py`, `tests/test_intake_people.py`.
    **The welcome mail (slice 59), the ONE automatic send (owner-authorised amendment of invariants 1 and 5):** Settings > Contact form > Welcome mail
    (`welcome.py`, `welcomescope.py`, `WelcomeSetting`) is OFF until the user switches it on, which needs a subject, a message and a
    mailbox of theirs that can send (an SMTP server and a login that is an address; else the switch says why it cannot). The user
    writes the template (subject up to 150, message up to 3000 characters, plain text, their own links typed in, `{first_name}` filled
    with the guest's first word as plain text, control characters and line breaks stripped, filled in one pass, a preview with "Alex").
    After an entry is stored (never before; a failure here never loses the entry) one outbox row (kind `welcome`) is queued for the
    address typed on the form: ONE recipient, no Cc, no Bcc, no attachments, nothing a request can set except that address. At most
    once per address ever: `welcome_log` holds only an HMAC-SHA256 (keyed from `MAILROOM_SECRET_KEY` and the user id, so the same
    address hashes alike for one user and differently across users) of the address cleaned (NFKC, trimmed, lower case) with a `+tag`
    dropped from the local part and a trailing dot from the domain (mail still goes to the address as typed), unique per user,
    inserted first so parallel posts cannot both win; 30 a day per user (all committed rows of the UTC day are counted after the
    insert, so it can only under-admit; over the cap the log row is removed and the entry marked `skipped`). Only a name-like first
    word (letters, marks, hyphen, apostrophes) is filled in; anything else (dots, slashes, colons, @, digits) reads "there". The mail
    carries `Auto-Submitted: auto-generated`. Cancelling a queued welcome row (the outbox undo) marks the entry `cancelled` and leaves
    the address burned; if queuing fails after the log row, the log row is deleted and the entry marked `failed`. Demo, unknown, off and locked accounts never get one (the form answers 404 for locked
    and demo; the worker skips locked users). `sender.py` is still the only place that sends: the worker hands the row to SMTP by the
    same guarded UPDATE (queued -> sending), at most once; a crash ends `uncertain`, a refusal `failed`, never retried; the content is
    wiped when the row is final; a copy is filed in Sent by the one APPEND like a reply (a failed APPEND never causes a resend); the
    entry carries a mark (`welcome`: queued, sent, failed, uncertain, skipped, cancelled); the Sent list on the Digest shows "Welcome mail to <name>" with
    the time (the name is read from the entry, so no new content is stored). A failure is one quiet log line (class name only) and
    that mark. Welcome settings and the count of welcomed addresses are in the export (never the hashes), settings and log hashes are
    removed by delete-everything. Neither module imports IMAP/SMTP code or logs. **Slice 69 (the Mac's welcome, carbon copy):** the message takes `{first_name}` and `{name}` (the whole name, only when every word looks like a name, else the first name or "there"), plus up to 10 links (label + `https://`/`mailto:` address, sealed `links_json`) added under it as `[label](url)` lines, which go out twice from that one string: text with the address beside the words and an HTML part with real anchors (`sender.render_html`: escape first; only http, https, mailto become an href; no link, no second part). **Send me a test** queues one outbox row (kind `welcome`, no entry) to the sending mailbox's own address only, not saved, not a welcome (no log row, not in the daily cap), at most 10 an hour. A refused save re-shows Settings with everything typed still in the boxes. Tests: `tests/test_welcome_mail.py`, `tests/test_phone_form.py`.

30. **Content is sealed per user; staff see none of it (slice 67).** `crypto.py`: each user has a data key (DEK, 32
    random bytes) stored only wrapped by the KEK (`user_keys`); the KEK is the file `KEK_FILE` (default `/etc/mailroom/kek`,
    root:mailroom 0640, a regular file opened without following symlinks and checked with fstat; made only by
    `deploy/setup.sh`, and only while the database holds no data keys; `update.sh` never mints one and stops while it is
    missing; never in the repo, the env file, the database or a backup). The app, the worker and `encrypt_existing` refuse a
    KEK whose fingerprint/unwrap does not match `user_keys` (`crypto.verify_kek`). A `KEK_FILE` that is set must exist (no
    fallback); `ALLOW_DEV_KEK=1` derives one from the secret only for a development SQLite database (refused for
    Postgres, https `BASE_URL` or `SCHEMA_MANAGED=alembic`; `check.py` flags it). The KEK never appears in a repr
    (`KekBox`). A data key made in a transaction that rolls back is forgotten (`after_soft_rollback`). Content columns (`models._register_encryption`) are `SealedText`/`SealedBytes`: AES-256-GCM, fresh
    random 96-bit nonce per value, AAD = user id + table + column, stored `mre1:...`; the guard type refuses any plaintext
    bind (writes, WHERE, Core UPDATE), so equality lookups use blind indexes (`*_bidx`, HMAC keyed from the DEK, per column,
    via `crypto.bidx`) and search/sort run in Python over the user's own rows. Rows open on load only for a user the
    session unlocked (`crypto.unlock`: TenantScope, or the worker for that user's own job); otherwise they load as `Sealed`
    placeholders that refuse to become text. Never select a sealed column with a column query (`select(Model.col)`):
    load the entity. Address blind indexes are normalised (trim, lower case) inside `Ring.bidx`. Deleting the account
    deletes the DEK from the live database; backups hold wrapped DEKs and age out after 30 days (no shredding of
    backups). Old plaintext rows still read; `python -m mailroom_web.encrypt_existing` seals them (`--dry-run`, batches,
    trial decryption: a value is "sealed" only if it opens, so plain text shaped like `mre1:...` is sealed too; a twin
    made before the seal in a unique blind-index table (contact_emails, sender_rules, pile_rules, tags) is resolved by
    keeping the older row (a correction keeps the newest category), counted, never fatal; writes the mark
    `seal:<fingerprint of the sealed-column list>` in `access_log` only when no table was skipped, so later runs are
    instant until a release seals more columns; `--force` re-checks every row; `--rollback` drops the mark first, opens
    what really opens and deletes the data keys only when nothing sealed is left), run by `deploy/update.sh` and once by
    `deploy/setup.sh`; the FIRST update to slice 67 needs it by hand (OPERATIONS.md), and the worker alerts the operator
    (counts only) while rows are unsealed. Alembic downgrade below 0024/0025 is refused while `user_keys` has any row
    (a value can only really be sealed while a data key exists); the migrations use no live model list.
    Operator CLI tools that open an account (`tokens create`, `setupfile`, `encrypt_existing`) write that account's staff
    access log (actor `system`); the public intake form opens the owner's key per guest request.
    `rotate.py --kek` re-wraps all DEKs all-or-nothing. Support access (`User.support_until`, Settings > Your data (Support access),
    off by default, 24 h, logged) and the staff access log (`access_log`, `accesslog.py`, fixed codes and ids only, shown
    under Your data, "Mailroom staff access: none") are the only ways staff touch content; the other is a feedback
    screenshot the user ticked to attach, and a picture chosen without the tick is never stored (owner decision, point b14:
    the form comes back with "You chose a picture but did not tick the box" and the typed note still in it, nothing is saved
    until the user presses Send again, with the tick or without the picture). Not sealed (documented on
    /security): account email, payments, dates/counts/flags (the day counter of invariant 13 included), thread keys of rules/reminders/project links, board/stage and
    contact-field names, preferences, token names. Honest limit stated on /privacy and /security: the server holds the keys
    to work while the user is away. Tests: `tests/test_encryption.py`; TOMs: `docs/legal/TOMS.md`.

31. **Your own words are rewritten only in fixed text (slice 64).** `words.py` (`Rewriter`, pure text, no database, no
    logging) puts the user's words (Settings > Words and tabs: contact/contacts, project/projects; a missing plural is the word + s)
    in place of Contact(s), CRM, Project(s), Opportunity/ies and Pipeline in templates (a Jinja extension rewrites static
    template text and `{% %}` strings at compile time, never a `{{ value }}`), in the page scripts (`/static/m/*.js` is served
    per user, private and uncached, string literals only; a lone word the source marks `/*w*/` is wording) and in plain
    error lines. User data (names, subjects, notes) never goes through it. Legal pages, admin and signed-out pages keep
    the default words. Words cannot hold `< > & quotes backslash`. Tests: `tests/test_words.py`.

32. **What a user made is theirs; Mailroom never changes it (22 Nov, Guy: "once people start using the app and input things, we can
    never change their settings and labels they made").** USER-MADE = every setting value and every label or organising thing a user created or
    changed: categories and their rules and order, bucket/pile corrections, tags (name, colour, order), disciplines, contact fields, project
    steps/stages and their names, own words (slice 64), welcome-mail text, intake form text, morning-mail and display settings, mailbox names,
    AI settings, and the labels/tags they put on contacts, projects and messages. Once it exists, NO code path other than that user's own
    action may rename, recolour, reorder, merge, re-sort, reset, overwrite, hide or delete it: not migrations, not deploys, not startup or seed
    code, not "apply defaults" or setup scripts (`setupfile.py` / `setupscope.py` now only ADD), not imports or the sync API overwriting a value
    the user set by hand without the preview/undo of invariant 26 (a pushed record that matches a hand-made contact by email only fills its
    empty fields and then waits as a conflict, `syncapi.py`), not admin tools, not new features. ALLOWED: (a) adding NEW things beside theirs
    that are off/empty or clearly new, without changing theirs; (b) new defaults and seeds go ONLY to accounts that do not have that thing yet
    (brand-new accounts, or an area the user has never touched); for existing accounts a new default is at most an OFFER the user clicks
    ("Add the Mac's five disciplines?"), never applied automatically; (c) storage-only changes that leave what the user sees and uses identical
    (encryption/re-keying under invariant 30, column moves, a reversible schema migration that copies values unchanged); (d) the user's own
    delete-everything / account deletion, and deletion the law requires. A migration that must touch user-made rows must keep every value
    exactly and say so in its docstring. When in doubt: do not change it; list it under "Needs Guy". Tests: `tests/test_user_owned.py` (a built
    account snapshotted byte for byte across migrations to head, restart, the worker pass, apply-setup, a sync-API push, previews; plus a guard
    that only the user's own scopes may import or write these tables).

33. **Sign in with Google for a Gmail mailbox is for people the owner knows (23 Dec 2026).** `googlemail.py`, scope `openid email
    https://mail.google.com/` (restricted, unreviewed): never offered to strangers. Permission `users.google_mail` (NULL = on for
    `ADMIN_EMAILS`, else off), set for new accounts of addresses the private friends link mailed, and by the admin page's switch;
    the server refuses `POST /mailboxes/google/start` without it. `GOOGLE_MAIL=0` switches it off everywhere. Google counts at
    most 100 users over the project's life: `google_seats` keeps a keyed hash per address that granted mail access (+3 earlier
    use); the admin page warns at 60 and from 80 the button is offered only for addresses already counted. PKCE, `login_hint`,
    `access_type=offline`; the typed address is kept sealed with the single-use state (`OAuthState.kind="gmail"`, state prefix
    `gm.`), never in a Mailroom URL. It returns through `/login/google/callback`, split strictly by state: a mailbox state never
    logs in or creates an account, a login or contacts state never connects a mailbox; the login request is unchanged. Nothing is
    saved unless the granted scope holds mail access, a refresh token came, the address is verified, it is the one typed and
    IMAP logs in. `auth_type="google"`: the refresh token is sealed like a mailbox password, XOAUTH2 for IMAP and SMTP, tokens
    never logged, shown, exported or revoked. Invariants 1, 2 and 5 apply unchanged. Tests: `tests/test_google_mail.py`.
    **Which mailbox (code flow).** Without the button, `POST /mailboxes/google/hint` asks Google for `openid email` only (state
    prefix `gh.`, same split: it never logs in, creates an account or connects); the confirmed address goes back in a sealed
    30-minute cookie, and is kept in the user's own preferences (`google_addresses`, max 10). A code Google refuses at Add is tried
    on at most 3 of THAT user's other Google addresses (confirmed or already connected), login only, 10 probes per 10 minutes;
    nothing connects without a press (`/mailboxes/google/use-code`, the code sealed for that user for 10 minutes); a refused code
    is never stored, logged or shown. `providers.GOOGLE_CODE_LINK` picks the code page link form. Tests: `tests/test_easy_connect.py`.

## Working notes

- **Simple start (18 Dec 2026, `docs/SIMPLE-START-PLAN.md` on `simple-start-plan`).** After sign-in a new account goes straight to Connect
  (`/mailboxes/new` opens the form for the address it signed in with). Its first sign-in marks it "new" in the existing prefs row
  (`prefs.start`, `startscope.py`; no migration): the morning mail is OFF until it answers yes on the Getting started card (asked once;
  time zone from the browser cookie while the zone is untouched), its starter set leaves Music industry out (it comes with the Music &
  creative set), and the card (skippable at every step, `/getting-started`, linked from Help) shows what is done from real
  state. An account without that mark (every older account) sees none of it (rule 32; `tests/test_simple_start.py`). A work address is
  looked up once (`domainlookup.py`, rule 10's spirit): only a domain (the address's, then its mail host's) goes to two fixed
  hosts (MX, provider database, SRV), no redirects, 2 s, never a host the domain controls, no private names, any failure gives
  address + password; on Connect the app tries `imap.`/`mail.<domain>` (993), password only over a valid certificate, and SRV
  targets only inside the domain or the MX provider; server boxes only when all fail; named in the privacy text; `DOMAIN_LOOKUP=0` switches it off and
  tests never use the network.
- **Add a mailbox is a two-step guide (21 Dec 2026, owner: "build it as simple as can be").** The chooser (`connect.html`) is one address box
  and Continue (the address is POSTed, never in a URL). Gmail, iCloud, Yahoo and Fastmail get `mailbox_add.html`: screen 1 (address as text +
  Change, one line, a drawn picture, one button to the provider's app-password page, "I have the code") and screen 2 (one visible text box,
  Connect, a folded trouble line, one grey line, Back), switched by `static/app.js` on the same page; both stack without scripts. A paste that
  leaves 16 letters/digits (spaces and hyphens ignored) submits by itself; a shorter code shows a message and does not submit. A refused code
  re-renders on screen 2 with the address kept. All wording is per-provider data in `providers.py` (`intro`, `pic`, `caption`, `button`,
  `code_label`, `placeholder`, `code_pattern`, `trouble`, `grey`, `refused`; `quick`, `open_link` and `SHORT_NOTE` are gone). Outlook is one
  screen (Sign in with Microsoft, or "does not work yet" without the key); other providers one screen, address and password, with
  server boxes only after Connect could not find the server. AOL is like Yahoo; Proton gets one sentence. Gmail with the Google
  client has one screen before these two ("which mailbox", invariant 33). No Test connection, Cancel or Advanced on add (Edit keeps them); host/port travel as hidden inputs; server logic
  unchanged (no invariant changed). Tests: `tests/test_connect.py`, `tests/test_simple_start.py`, `tests/test_browser_simple_mailbox.py`.
- **Failures and speed (18 Dec 2026, points b2-b5, b12-b14).** A refused Settings save (a 400/409 from a `/settings/*` POST made
  by a plain form, not by a page script or `/m/api`) shows Settings again with the message on top and what was typed (never
  a password or key) back in the boxes; a mistyped "delete" does the same on Your data. A mailbox problem is always shown through
  `providers.plain_sync_error` (never the server's words) with a next step. The Digest has a small status call
  (`/m/api/digest/status`: counts and a stamp only) for the waiting; its rows carry the "filed here because" reason
  (`TenantScope.filed_for`, same wording as `filed_here`); a read-only request loads each kind of mail once
  (`TenantScope.reuse_lists`). Contacts are scanned from stored mail by the worker for the user's own job after a sync
  (`worker.scan_contacts`, `sync_contacts` through that user's own scope), not on a look. Static scripts and styles whose
  address carries `?v=<release>` may be kept by the browser; a user with their own words (rule 31) gets a private copy
  that is never kept (`&w=1` in its address); pages and API answers carry no such header. Tests: `tests/test_failures_b*.py`;
  `tests/bench_b12_b13.py` measures (not collected).
- **Needs you (owner decision, Guy, 20 Dec 2026: "Make Needs you anyone I haven't answered yet").** ONE function decides it,
  `conversations.waiting_on_you` (used by the Digest, the headline, the pile, the morning mail, the admin "oldest waiting" measure and
  the contact card): a conversation needs you when its newest message is from a person (not list mail, not no-reply, not one of your
  own addresses, no "never waiting" sender rule) and nobody on your side wrote in that conversation after it. A reply in any
  connected mailbox's Sent folder (any mail app) or sent from Mailroom ends it; whether you ever wrote to that address does not matter
  any more (the Mac's "written to before" test, `correspondents`, is gone from this rule). Handled, Remind me, corrections and
  conversation rules work as before; a later message from the person puts it back. One pass over the stored rows, no per-row query.
  The seeded note of the built-in Needs you shows today's meaning (`categories.shown_note`; the stored text is never rewritten, rule 32).
  Tests: `tests/test_needs_you_rule.py`, `tests/test_digest.py`, `tests/test_today.py`, `tests/test_morning.py`.
- **Persona walkthrough fixes (20 Dec 2026).** Links in a live-read message are made by `linkify.py` / `digest.js` (http and https only,
  escaped, new tab, `rel="noopener noreferrer"`) and the message shows date and clock time in the user's zone; the Getting started card
  sits below the Needs you rows; the Digest has no keyboard shortcuts (the Mac has none), only a skip link and focus on the next row after
  Handled; Gmail/iCloud/Yahoo/Fastmail app passwords lose their spaces (other providers' passwords are kept as typed); + Opp on a
  sender who is not in the CRM opens the dialog in its "add a new contact" face, Add makes both (nothing saved before Add); one
  opportunity can be deleted (Undo); several possible duplicates share one box; import preview ticks "Keep both" rows and says how many
  repeated rows were combined; Connected apps is always in the Settings list. Tests: `tests/test_browser_persona_fixes.py` (`-m browser`).
- **One settings popup (20 Dec 2026, `docs/settings-popup/`).** The gear in the header opens Settings over the page you are on
  (`popup.js` fetches `/settings?fragment=1`); `/settings` draws the same popup in place and works without JavaScript (every page is
  in the HTML, only the open one is shown; list items are real links to `/settings?page=<id>`). Pages: Account, Mailboxes, Digest,
  Morning mail, Look, AI, Contact form, then the folded Advanced group: Your data, Contacts, Pipeline, Words and tabs, Connected apps
  (one small template each in `templates/settings/`). Old flags (`?board=`, `?prefs=`, `?password=`, `?intake=`, `?welcome=`, `?tokens=`,
  `?apps=`, `?ai_error=`, `?undone=`), the `#sec-...` and `#ai` anchors, `/settings/technical`, `/mailboxes` and `/data` still land on the
  right page. Reminders, Handled and Sent are lists on the Digest, Archived is under the Pipeline board, Start again is on Getting started.
  The More menu is gone; a stored tab order that holds "settings" stays stored and is just not drawn. Forms that hold half of a stored
  thing post only their half (`/settings/prefs` takes `part=words|rhythm`, `/settings` keeps the values it was not sent): rule 32.
- Portable SQL only (SQLite dev/tests, Postgres production). No SQLite-only functions.
- Dates are timezone-aware UTC (`UTCDateTime` type refuses naive values).
- Tests inject a fake IMAP (`tests/fakeimap.py`), a memory mailer and a stub
  connection tester; nothing touches the network.
- Design: phone first, see `docs/DESIGN.md` (`tests/test_design.py`; browser journeys: `pytest -m browser`). "Kinetic Utility", tokens in `static/style.css`; blue only for things
  you can press; plain words in the UI; no inline scripts (CSP).
- Adapted from the single-user Mailroom: normalize, classify (owner-specific
  lists removed), imap_route (Sent detection). `redact.py` is written fresh here.