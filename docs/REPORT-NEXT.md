# Notes for the next update mail to Guy

(Delete this content once a mail has gone out. Last mail: 17 Nov 17:42. Next one due after 18 Nov 01:42.)

## New since the last mail
- Slices 6-15 were merged earlier (see the git history); all of them are on main.
- Slice 16 Self-serve (#21): a paid order mails the buyer a sign-in link; first sign-in lands on Add a mailbox, then Today. Public Help pages (per provider) and a contact form to SUPPORT_EMAIL (default hello@mailroom.studio).
- Slice 17 Alerts (#23): one mail to OPERATOR_EMAIL when a problem starts and one when it clears (web down, worker stopped, backup failing, disk 80%, certificate expiring, payment webhook rejected), a Monday 08:00 Lisbon summary with the three measures as counts.
- Slice 18 Setup and update (#24): deploy/setup.sh builds a server from scratch, deploy/update.sh <tag> updates and undoes itself when the health check fails. Not run on a real server (none available here).
- Slice 19 Off-server backup (#25): encrypted backups copied to S3-compatible EU storage, monthly restore drill, "Rebuild on a new server" in docs/OPERATIONS.md.
- Slice 20 Runnable without Claude (#26): docs/OPERATIONS.md manual, deploy/check.sh, secret key rotation tool, and an admin "End the service" button (90+ days notice per person, final export, dated delete, cancellable).
- Slice 21 Demo (#28): "Try the demo" at /demo with made-up mail, resets every night; the sales page button should link to BASE_URL/demo (site routine's job).
- Slice 23 Real-mailbox check (#29): scripts/real_check.py reads real mailboxes through a read-only whitelist and prints counts only. Needs a separate routine that holds the REAL_* credentials.
- Slice 24 Beta kit (#30): Feedback button on every screen, admin beta invite mail, day-7 and day-21 check-in mails, feedback list on /admin.
- Slice 25 Stack check (#31): scripts/stack_check.sh runs the whole app against a throwaway Postgres and fake mail servers in ~15 seconds. A nightly routine still has to be created to run it.
- Every slice in the table is now merged except 22 (Fable routine's).

## Questions (reply "1: yes" etc.)
1. Off-server backup: I need an EU object storage account (e.g. Hetzner or Infomaniak): endpoint, bucket and a key pair go into the routine environment / the server's settings file, never by mail. Default: off.
2. "End the service": unpaid accounts get no ending mail (rule: no product mail to unpaid accounts) and are deleted at the planned end. OK, or should they be told too? Default: as is. Please also have your lawyer read the notice wording before it is ever used.
3. The rebuild and update scripts were tested against stand-ins only. Please do one practice run on a cheap throw-away server before launch. Default: nothing goes live.
4. New: please create two routines on claude.ai: a nightly one running scripts/stack_check.sh, and one holding your real mailbox credentials (REAL_* variables) running scripts/real_check.py. Default: neither exists yet.
5. Still open from before: Azure registration (Sign in with Microsoft), merchant of record (Lemon Squeezy or Paddle), EU server, DNS, transactional mail account, legal review.

## Building next
Nothing: all slices are built. Waiting for your answers and for slice 22 (Fable routine).
