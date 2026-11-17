# Mailroom (web): rules for working in this repo

Hosted, multi-user version of Mailroom. Python 3.11 (`./venv`), FastAPI +
Jinja2, SQLAlchemy 2. `cryptography` is pinned `<43` (no wheel for this Intel
Mac above that). Never import from `~/Mailroom`; it is the single-user app and
holds real mail and credentials: do not open its `.env`, tokens or data.

Run tests: `venv/bin/python -m pytest -q`. Run the app: `scripts/dev.sh`.

## Hard invariants (each has a test; keep it that way)

1. **Fetching is read-only.** Folders are opened with EXAMINE
   (`select(..., readonly=True)`), messages fetched with `BODY.PEEK[]` only, so
   `\Seen` is never set. No STORE, APPEND, COPY, MOVE, EXPUNGE, DELETE, CREATE,
   RENAME, ever. All IMAP lives in `imap_client.py`; widening it is a decision
   for the owner, not an edit.
2. **No mail content or secrets in logs.** Log ids, counts and exception class
   names only. Subjects, bodies, addresses and passwords count as content.
   `last_error` shown to users must also be content-free (scrub the password).
   Test: `test_no_message_content_or_password_in_logs`.
3. **Tenant isolation.** Every customer table has `user_id`. Routes reach
   customer data only through `TenantScope` (`tenant.py`), which needs a user and
   filters every query by it. Someone else's row is a 404, never a 403. The
   worker is the one system-level reader and scopes each sync to the mailbox's
   own `user_id`. `app.py` must not query models directly (a test checks).
4. **Passwords are never returned.** Mailbox passwords are AES-GCM encrypted
   (key derived from `MAILROOM_SECRET_KEY`, bound to the user id). Pages show
   only "set (N characters)"; an empty password box on edit means keep.
   Plaintext is decrypted only server-side (sync, Test connection).
5. **No bulk send, ever.** Nothing sends mail on a customer's behalf yet. When
   sending is built: one deliberate press, one recipient taken from the message
   being answered, no loops, no scheduled or bulk send. Same rule as the
   single-user app; changing it is the owner's call.
6. **CSRF on every POST.** A global dependency checks every unsafe request
   against the visitor's cookie (`test_every_post_route_requires_csrf`). New
   forms include `csrf_token`. Magic links are spent by POST, never by GET.
7. **Sign-in links:** random, stored hashed, single use, 15 minutes. Sessions
   are server-side rows, cookie HttpOnly, SameSite=Lax, Secure on https.
8. **Mailbox failures stay local.** One mailbox failing never affects another;
   a failed sync stores nothing but its own `last_error`.
9. **Limits:** max 5 mailboxes per user (server-side); stored mail deleted after 12 months.
10. **Outbound connections to private/loopback addresses are refused** unless
    `ALLOW_PRIVATE_HOSTS=1` (dev/tests): customers type the host.

## Working notes

- Portable SQL only (SQLite dev/tests, Postgres production). No SQLite-only functions.
- Dates are timezone-aware UTC (`UTCDateTime` type refuses naive values).
- Tests inject a fake IMAP (`tests/fakeimap.py`), a memory mailer and a stub
  connection tester; nothing touches the network.
- Design: "Kinetic Utility", tokens in `static/style.css`; blue only for things
  you can press; plain words in the UI; no inline scripts (CSP).
- Adapted from the single-user Mailroom: normalize, classify (owner-specific
  lists removed), imap_route (Sent detection). `redact.py` is NOT ported yet:
  port it before any message text goes to an AI.
