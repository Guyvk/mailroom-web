# Technical and organisational measures (TOMs), Article 32 GDPR

Mailroom (app.mailroom.studio). Annex to the data processing agreement (`/dpa`); the public version is the page
`/security` (`mailroom_web/templates/legal/security.html`), which says the same in plainer words. Order and headings
follow the German practice (the former Annex to § 9 BDSG, still the usual structure for TOMs under Art. 32 GDPR).
Last reviewed: 20 November 2026 (slice 67). Each measure names where it lives or which test holds it.

## 1. Physical access control (Zutrittskontrolle)

- One server at Infomaniak, Switzerland (EU adequacy decision). Physical access to the hardware is controlled by
  Infomaniak in its own data centres under its data processing agreement.
- No office server; no customer data is kept on staff devices. The real-mailbox check and the builder never hold
  customer data (invariants 18 and 20).

## 2. Access control to systems (Zugangskontrolle)

- Firewall (ufw) allows only SSH and HTTP/HTTPS; automatic security updates (`deploy/setup.sh`, tested in
  `tests/test_deploy_scripts.py`). The app runs as the unprivileged user `mailroom` under systemd with
  `NoNewPrivileges` and `ProtectSystem=strict`.
- Customers sign in with single-use magic links (random, stored hashed, 4 hours) with a 6-digit code in the same mail (random, keyed hash, 10 minutes, 5 tries, only in the browser that asked) or, if they set one, a password
  (salted scrypt hash, 10+ characters, rate-limited, `tests/test_password.py`); sessions are server-side rows;
  cookie HttpOnly, SameSite=Lax, Secure on https (invariant 7, `tests/test_auth.py`). CSRF check on every POST
  (invariant 6). Admin pages only for `ADMIN_EMAILS`; anyone else gets the plain 404.

## 3. Access control to data (Zugriffskontrolle)

- Tenant isolation: every customer table has `user_id`; routes reach customer data only through `TenantScope`,
  which filters every query; someone else's row is a 404 (invariant 3, `tests/test_isolation.py`).
- Field encryption at rest (slice 67, `mailroom_web/crypto.py`): content columns are sealed with the customer's own
  data key (DEK). The ORM seals on write and opens on load only when the session unlocked that customer: TenantScope
  for the signed-in customer, or the worker for that customer's own job (sync, sending, morning mail, health notices,
  AI sorting, the waiting measure). Anything else receives sealed placeholders that refuse to become text
  (`tests/test_encryption.py::test_a_session_opens_only_the_users_it_unlocked`).
- The admin page holds no data key and shows counts, plan status and health only
  (`tests/test_encryption.py::test_admin_page_holds_no_content_and_never_opens_anyone_s_data`, `tests/test_admin.py`).
- The public intake form (`/hi/<token>`) opens the owner's data key for each guest request, to show the owner's
  chosen name and intro and to seal the entry; nothing else of the account is read or shown.
- Operator command-line tools that open one account are logged to that account's staff access log (actor `system`):
  `python -m mailroom_web.tokens create`, `scripts/apply_setup.py` (`setupfile.py`, dry run included), and
  `python -m mailroom_web.encrypt_existing` (its one-time trial decryption when sealing, and `--rollback`).
- Two staff paths exist, both visible to the customer: (a) a feedback screenshot, stored only when the customer ticked
  "attach a screenshot (Mailroom support will see it)", deleted after 30 days; (b) the support view, only while the
  customer has switched on "Let Mailroom support see my account for 24 hours" (off by default, ends by itself).
- Mailbox passwords, OAuth refresh tokens, CardDAV app passwords, the intake link and own AI keys are additionally
  encrypted with the app secret (invariant 4) and never shown again.

## 4. Transfer control (Weitergabekontrolle)

- HTTPS only to customers (Caddy, automatic certificates); TLS to mail servers with full certificate checks.
- Backups (`backup.py`) are encrypted with `BACKUP_PASSPHRASE` before they are stored; the off-server copy uploads
  only those encrypted files (invariant 15). Since slice 67 the data inside a backup is additionally sealed per
  customer, and the key file is never in a backup.
- Outbound connections to private/loopback addresses are refused (invariant 10).
- Sub-processors and what each receives: `/subprocessors`. AI requests get only redacted text and fail closed
  (invariant 12).

## 5. Input control (Eingabekontrolle)

- Staff access log (`access_log`, `accesslog.py`): every admin action (invite codes, beta invitations, starting or
  cancelling the end of the service) and every opening of a customer's data that the customer or their own background
  jobs did not make (support view, feedback screenshot), with time, actor id and a fixed code. Shown to the customer
  under Your data and Technical settings ("Mailroom staff access: none" while empty).
- Undo journals for contacts, projects, tags, boards, categories and imports (sealed like the content they hold).
  The outbox journal keeps status, times, ids, counts, a body hash and length; content is wiped when final (invariant 5), except a reply the mail server refused: its text is kept sealed for at most 7 days (owner decision 18 Dec 2026), wiped by the worker by age, on retry-sent or on Delete; encrypted backups can hold it up to 30 days longer.
- Application logs: ids, counts and exception class names only (invariant 2;
  `tests/test_encryption.py::test_sync_crm_project_and_intake_flows_log_no_content`, `tests/test_sync.py`).

## 6. Order control (Auftragskontrolle)

- Processing for customers only under the Art. 28 agreement (`/dpa`) and their instructions (what they press).
- Sub-processors bound by their own DPAs, listed with purpose and location; 30 days' notice before a change.

## 7. Availability control (Verfügbarkeitskontrolle)

- Nightly encrypted backup, 30 days' retention, restored into a scratch database after each run; monthly drill of
  the off-server copy; alerts on failure (`docs/OPERATIONS.md`, invariants 14 and 15).
- The key file (KEK) is backed up separately and offline (password manager and a printed copy), never with the
  backups, so a lost server can be rebuilt (`docs/OPERATIONS.md`, "Keep these safe" and "Rebuild").
- Watchdog for the worker, health checks, disk and certificate alerts; one failing mailbox never affects another
  (invariant 8).

## 8. Separation control (Trennungskontrolle)

- Logical separation per customer in every query (invariant 3), plus cryptographic separation: one DEK per customer,
  and every sealed value is bound (AES-GCM associated data) to its customer id, table and column, so it cannot be
  opened as another customer's data or in another field
  (`tests/test_encryption.py::test_a_sealed_value_moved_to_another_users_row_does_not_open`).
- The demo is sealed off with made-up data (invariant 17); tests and the stack check never touch real data.

## 9. Encryption and pseudonymisation (Verschlüsselung und Pseudonymisierung, Art. 32(1)(a))

- Algorithm: AES-256-GCM; a fresh random 96-bit nonce per value; associated data
  `mailroom|<table>.<column>|user:<id>`. Values are stored as `mre1:` + base64url(nonce | ciphertext | tag);
  screenshots as bytes with the same scheme.
- Keys: per-customer DEK (32 random bytes) stored only wrapped by the KEK (AES-256-GCM, bound to the customer id) in
  `user_keys`; KEK in `/etc/mailroom/kek` (root:mailroom 0640, made by `deploy/setup.sh` / `deploy/update.sh`; the app
  refuses to start without it and refuses a world-readable file). Development/tests only: `ALLOW_DEV_KEK=1` derives a
  KEK from the app secret.
- Lookups by address use a blind index: HMAC-SHA256 keyed from the customer's DEK, per column
  (`contact_emails.email`, `contacts.email`, `sender_rules.address`, `pile_rules.address`, `tags.name_key`).
- A guard type on every sealed column refuses to send plaintext to the database at all (also in WHERE clauses or
  Core UPDATEs) (`tests/test_encryption.py::test_plaintext_can_never_be_written_to_a_content_column`).
- Sealed per customer: message from/to/cc/reply-to, subject, preview, message ids and threading headers; mailbox label
  and login; contacts (all text fields and addresses); contact field values; tags; projects (title, organisation,
  notes, next step); intake entries and the form's name and intro; welcome mail template; category names, notes and
  rules; corrections; "needs no reply" senders; undo journals; import drafts and runs; sync conflicts; feedback text
  and screenshots; outbox content while queued, and for at most 7 days when the mail server refused the reply; CardDAV account label, URL and login.
- Also sealed: user preferences (`user_prefs.data`: words, tabs, VIP senders), contact-field choices, an
  opportunity's discipline, an intake entry's catch-up day, starter-pack journals (`pack_runs.journal`).
- Not sealed (needed to operate, or meaningless alone): the account email address; payment records; dates, counts,
  flags and ids; thread keys of Done/Later/project links (Message-ID strings, which can name a mail server);
  `mailboxes.imap_host`/`smtp_host`/ports/`sent_folder`; `mailboxes.last_error` and `contact_accounts.last_error`
  (content-free by invariant 2); board, stage and contact-field names (`contact_fields.label`); API token names;
  `feedback.screen` (a path, shown on the admin list); the web server access log.
- Account deletion deletes the DEK and all rows from the live database. Backups hold the wrapped DEKs (they are
  part of the database), so a backup still opens with the KEK until it ages out after 30 days. There is no
  crypto-shredding of backups.
- Known limits: (a) AAD binds a value to user, table and column but not to its row id, so a database writer could
  swap sealed values between rows of the same user and column (not a confidentiality break); (b) KEK rotation only
  re-wraps DEKs, so an old KEK plus an old database copy still opens that copy; (c) backups taken before the first
  seal hold plaintext inside the backup encryption until they age out (30 days), and Postgres keeps old row versions
  (dead tuples, WAL) until VACUUM and WAL recycling reuse the space.
- Rotation: `python -m mailroom_web.rotate --kek` re-wraps all DEKs with a new KEK in one transaction (all or
  nothing); rotating `MAILROOM_SECRET_KEY` re-encrypts the app-secret layer and, only when the KEK is derived from it
  (development), re-wraps the DEKs in the same transaction.
- Migration of rows stored before slice 67: `python -m mailroom_web.encrypt_existing` (`--dry-run`, batches,
  resumable, `--rollback` for a downgrade), run by `deploy/update.sh` (`tests/test_encryption.py::test_migration_*`).

## 10. Regular review (Verfahren zur regelmäßigen Überprüfung, Bewertung und Evaluierung, Art. 32(1)(d))

- Every change runs the full automated test suite, which holds each hard invariant in `CLAUDE.md` (read-only
  fetching, tenant isolation, no content in logs, sealed database and admin page, support access expiry).
- Nightly full-stack check against a throwaway Postgres and fake mail servers (invariant 20).
- These TOMs are reviewed at least once a year and whenever the handling of data changes; the review date is at the top.

## The honest limit

The server must decrypt to fetch mail, send the morning mail and run reminders while the customer is away, so the
keys live on the server. Mailroom staff have no screen in the app that shows content; the support view, an attached
screenshot and the operator command-line tools (`tokens create`, `setupfile`, `encrypt_existing`) are logged and shown
to the customer; database copies and backups made since the first seal are unreadable without the separately kept key
file (backups from before it hold plaintext inside the backup encryption until they age out after 30 days, and rows
stored before it stay plain until `encrypt_existing` has run; the worker alerts the operator while any are left).
But whoever runs the server could in theory change the software to read data. An optional "private mode" (a key
from the customer's own passphrase, background features off) is not built; see `docs/REPORT-NEXT.md`.
