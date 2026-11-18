# Notes for the next update mail to Guy

(Delete this content once a mail has gone out. Last mail: 17 Nov 17:42. Next one due after 18 Nov 01:42.)

## New since the last mail
- Slices 6-15 were merged earlier (see the git history); all of them are on main.
- Slice 16 Self-serve (#21): a paid order mails the buyer a sign-in link; first sign-in lands on Add a mailbox, then Today. Public Help pages (per provider) and a contact form to SUPPORT_EMAIL (default hello@mailroom.studio).
- Slice 17 Alerts (#23): one mail to OPERATOR_EMAIL when a problem starts and one when it clears (web down, worker stopped, backup failing, disk 80%, certificate expiring, payment webhook rejected), a Monday 08:00 Lisbon summary with the three measures as counts.
- Slice 18 Setup and update (#24): deploy/setup.sh builds a server from scratch, deploy/update.sh <tag> updates and undoes itself when the health check fails. Not run on a real server (none available here).
- Slice 19 Off-server backup (#25): encrypted backups copied to S3-compatible EU storage, monthly restore drill, "Rebuild on a new server" in docs/OPERATIONS.md.
- Slice 20 Runnable without Claude (#26): docs/OPERATIONS.md manual, deploy/check.sh, secret key rotation tool, and an admin "End the service" button (90+ days notice per person, final export, dated delete, cancellable).
- Remaining: 21 demo, 23 real-mailbox check, 24 beta kit, 25 nightly full-stack check (22 is the Fable routine's). Not built yet in this run.

## Questions (reply "1: yes" etc.)
1. Off-server backup: I need an EU object storage account (e.g. Hetzner or Infomaniak): endpoint, bucket and a key pair go into the routine environment / the server's settings file, never by mail. Default: off.
2. "End the service": unpaid accounts get no ending mail (rule: no product mail to unpaid accounts) and are deleted at the planned end. OK, or should they be told too? Default: as is. Please also have your lawyer read the notice wording before it is ever used.
3. The rebuild and update scripts were tested against stand-ins only. Please do one practice run on a cheap throw-away server before launch. Default: nothing goes live.
4. Still open from before: Azure registration (Sign in with Microsoft), merchant of record (Lemon Squeezy or Paddle), EU server, DNS, transactional mail account, legal review.

## Building next
Slice 21 (demo in the browser), then 23, 24, 25.
