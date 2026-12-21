# Running Mailroom (operations)

This file is for the person who runs the server. It assumes no programming. Commands are typed as
`root` on the server (log in with SSH), from the folder `/opt/mailroom` (`cd /opt/mailroom` first). Nothing here needs Claude, the builder, or any other project.

## Your routine

- **Every day: nothing.** Mailroom syncs, sends, backs up and watches itself.
- **Every Monday, about 08:00 Lisbon time: read one mail** from Mailroom to `OPERATOR_EMAIL`. The subject says
  "all fine" (nothing to do) or "N open" (read the list below it and follow the matching step in "What each alert
  means"). It also counts the three numbers that matter: people who opened Mailroom on 3+ days in their third week,
  people whose oldest waiting reply is over 7 days old, and people who saw their first Today screen within 10 minutes.
- **When an alert mail arrives** (subject "Mailroom problem: ..."): do the steps for it below. You get one mail when
  a problem starts and one when it is fixed ("Mailroom cleared: ..."), never a stream.
- **Every few months:** run `deploy/check.sh` (see "Check the settings"), and do the update below when a new release exists.
- **Once, soon:** practise the rebuild on a cheap throw-away server (see "Rebuild on a new server").

If you get no Monday mail at all, that itself is the alarm: the worker or the mail settings are down. Run
`systemctl status mailroom-worker mailroom-web` and `journalctl -u mailroom-worker -n 50`.

## What each alert means and what to do

Alert mails carry only fixed words and numbers, never anyone's mail. Look at the logs with
`journalctl -u <unit> -n 100 --no-pager` (units: `mailroom-web`, `mailroom-worker`, `caddy`, `postgresql`).

| Subject says | It means | Do this |
|---|---|---|
| the web app is not answering | `/health` failed 3 times in a row | `systemctl restart mailroom-web`; then `curl http://127.0.0.1:8000/health`. If it does not say `{"status":"ok"}`: `journalctl -u mailroom-web -n 50` (a database that is down: `systemctl restart postgresql`). Still stuck: update to the last good release (`deploy/update.sh <tag>`), or rebuild. |
| the sync worker has stopped | no heartbeat for 10 minutes (the watchdog timer noticed) | `systemctl restart mailroom-worker`; check `systemctl status mailroom-worker`. People's mail stops refreshing and replies are not sent until it runs. |
| the nightly backup or restore test is failing | last backup/restore test failed, or the newest backup is older than 36 hours | `systemctl start mailroom-backup.service`; read `journalctl -u mailroom-backup -n 50`. Usual causes: full disk, wrong `BACKUP_PASSPHRASE`, Postgres role missing `CREATEDB`. A server with no good backup is the most urgent thing to fix. |
| the off-server backup copy is failing or old | the copy to the object storage failed, or nothing arrived in 36 hours | Check the four `OFFSITE_*` settings and that the storage account is active and has room; then `systemctl start mailroom-backup.service`. |
| the monthly restore drill ... failing or overdue | restoring the off-server copy into a scratch database failed or has not succeeded in 40 days | `systemctl start mailroom-drill.service`; read `journalctl -u mailroom-drill -n 50`. "Wrong passphrase" means `BACKUP_PASSPHRASE` was changed: see "Rotate the backup passphrase". |
| the disk is almost full | a disk is over 80% | `df -h` to see which; `journalctl --vacuum-size=200M`; remove old files in `/root`; if `/var/backups/mailroom` is the big one, keep fewer days only with a developer's help. Then rent a bigger disk. |
| the web certificate is about to expire | under 14 days left | Caddy renews by itself; this means it cannot. Check DNS still points here and ports 80 and 443 are open (`ufw status`), then `systemctl restart caddy` and `journalctl -u caddy -n 50`. |
| payment webhook calls are being rejected | 5+ calls with a wrong signature in an hour | `STRIPE_WEBHOOK_SECRET` here differs from the signing secret of the webhook endpoint in Stripe (or the server clock is wrong by more than five minutes). Copy the endpoint's signing secret (starts with `whsec_`) into `/etc/mailroom/env`, then `systemctl restart mailroom-web`. People who paid during this time unlock when Stripe re-sends the event (Developers, Webhooks, the endpoint, the failed event, "Resend"). |
| a mailbox is stale (separate mail) | one customer mailbox has not synced for an hour | Usually the customer changed their password; they get their own mail about it. Only if many mailboxes fail at once look at the worker (`journalctl -u mailroom-worker`). |

## Check the settings

`deploy/check.sh` lists anything still unset or unsafe (for example: a placeholder key, SQLite instead of Postgres,
http instead of https, test orders accepted, a settings file other users can read). It changes nothing and never
prints a secret. Run it after setup and after every settings change. "OK" means nothing to fix; NOTE lines are
optional features that are off.

## Update Mailroom

`deploy/update.sh v2026.11.17` (the release tag). It fetches and checks the release, stops Mailroom for about a minute,
backs up, installs, migrates, starts and checks `/health`. If anything fails it puts the old version and the old data
back by itself and tells you ("did NOT happen"). Then run `deploy/check.sh`. Releases are git tags `vYYYY.MM.DD`.
By default the code comes from `https://github.com/Guyvk/mailroom-web.git`; to depend on nobody, mirror that repo
somewhere you control and set `REPO_URL` (and `git remote set-url origin ...` in `/opt/mailroom`).

## Rotate secrets

Do these in a quiet hour, one at a time. Keep the old value until the new one works.

**1. The app key (`MAILROOM_SECRET_KEY`), which also protects the saved mailbox passwords.**
Rotate if it may have leaked. Everyone's saved passwords are re-encrypted, nobody has to reconnect.
1. `systemctl stop mailroom-web mailroom-worker mailroom-backup.timer`
2. Back up: `cd /opt/mailroom && runuser -u mailroom -- venv/bin/python -m mailroom_web.backup --env-file /etc/mailroom/env backup`
3. Make a new key: `openssl rand -hex 32` and write it down (password manager and printed copy).
4. Give the three values to the shell without leaving them in its history (nothing shows while you paste; press Enter after each):
   `read -rs OLD_SECRET_KEY; read -rs NEW_SECRET_KEY; read -rs DATABASE_URL; export OLD_SECRET_KEY NEW_SECRET_KEY DATABASE_URL`
   (old key, new key, then the `DATABASE_URL` value from `/etc/mailroom/env`). Test first (changes nothing):
   `runuser -m -u mailroom -- venv/bin/python -m mailroom_web.rotate --check`
   It must say `checked N mailbox passwords`. "STOP ... cannot be read" means the old key is wrong: nothing was changed, do not go on.
5. Run the same command without `--check`. It re-encrypts everything in one go (all or nothing). Then `unset OLD_SECRET_KEY NEW_SECRET_KEY DATABASE_URL`.
6. Put the new key in `/etc/mailroom/env` as `MAILROOM_SECRET_KEY=`, then `systemctl start mailroom-web mailroom-worker mailroom-backup.timer`.
7. Sign in and open a message (it reads the mailbox live). If something is wrong: stop, put the OLD key back in the file and restore the
   backup from step 2 (see the rebuild steps 5-6, using the local file).
Side effects, by design: unsubscribe links in already-sent morning mails stop working, and unused export links; people
see "form expired" once and reload.

**2. The backup passphrase (`BACKUP_PASSPHRASE`).** Old backups stay encrypted with the old passphrase, so keep
the old one for 30 days (until they have all rotated out). Put the new passphrase in `/etc/mailroom/env`, then immediately
`systemctl start mailroom-backup.service` so the newest backup and the off-server copy use it. The next drill checks it
end to end. Store the new passphrase offline too, and record the date you may discard the old one (30 days later).

**3. Off-server storage keys (`OFFSITE_*`).** Make a new key pair at the storage provider, put it in `/etc/mailroom/env`,
`systemctl restart mailroom-worker`, run `systemctl start mailroom-backup.service` and check it prints no error, then revoke the old pair.

**4. Mail, payment and database passwords.** `MAIL_SMTP_PASSWORD`: change it at the mail provider, then in the file, then
`systemctl restart mailroom-web mailroom-worker`. `STRIPE_WEBHOOK_SECRET`: roll it in Stripe (the endpoint, "Roll secret") and change it in the file together.
Database password (letters and digits only, so it fits inside the URL): `read -rs PW` (paste the new password, Enter), then
`printf "ALTER ROLE mailroom PASSWORD '%s'\n" "$PW" | runuser -u postgres -- psql -f -`, put the same password in the `DATABASE_URL`
line of `/etc/mailroom/env`, restart both services, then `unset PW`. (This way the password is never on a command line.)

**5. The key file (KEK, `/etc/mailroom/kek`).** It locks every customer's own data key; the data itself does not
change, only those keys are re-wrapped (quick, one small table, all or nothing). Rotate if the file may have leaked.
1. `systemctl stop mailroom-web mailroom-worker mailroom-backup.timer`, then back up (step 2 of item 1).
2. Make the new file next to the old one: `(umask 077; openssl rand -hex 32 > /etc/mailroom/kek.new)`.
3. `read -rs DATABASE_URL; export DATABASE_URL OLD_KEK_FILE=/etc/mailroom/kek NEW_KEK_FILE=/etc/mailroom/kek.new`
4. Test: `venv/bin/python -m mailroom_web.rotate --kek --check` (as root: it must read both files). It must say
   `checked N data keys`; "STOP" means the old file is not the one in use: nothing changed, do not go on.
5. Run it without `--check`, then `mv /etc/mailroom/kek /etc/mailroom/kek.old && mv /etc/mailroom/kek.new /etc/mailroom/kek`,
   `chown root:mailroom /etc/mailroom/kek && chmod 640 /etc/mailroom/kek`, `unset DATABASE_URL`, start the services again.
6. Sign in and open Today. Then put the NEW file in your password manager and on paper (see "Keep these safe") and
   shred the old one (`shred -u /etc/mailroom/kek.old`) once you are sure. Backups made before this day still open with the
   old file only, so keep the old file's offline copy for 30 days, until those backups have rotated out.
   **What rotation does not do:** it only re-wraps the customers' data keys; the data keys themselves (and so the
   sealed data) stay the same. Anyone who has the OLD key file and ANY copy of the database (an old backup, a stolen
   dump) can still open that copy. If the old file leaked, treat every database copy made before the rotation as
   exposed: delete the copies you control, and know that new backups are safe only with the new file.

Rotating `MAILROOM_SECRET_KEY` (item 1) does not touch the data keys when the key file exists.

After any change run `deploy/check.sh`.

## End the service (kindly, and on a date)

Use this only if Mailroom will stop for good. First **close the checkout** at the payment provider (nobody should
buy something that is closing). Then sign in as an admin, open `/admin`, find **End the service**, type
`END MAILROOM` and press the button. From that moment:
1. New accounts are refused ("Mailroom is closing").
2. Every paying (unlocked) account is mailed its end date: more than 90 days away, noon UTC on the day after day 90, so the whole
   stated date has begun everywhere. The mail says where to download their data (`/data`). The 90 days are kept **per person**: someone
   who could only be told later (the mail server or worker was down, or an account unlocked during the countdown) gets 90+ days from
   the day they were told, and is not deleted before that.
   A mail that fails is retried three times an hour apart, then once a day. People it could not reach are listed on the admin page by
   number: tell them some other way. Someone who was never told is not deleted, except after ten failed tries over more than a week once
   the planned end has passed.
3. Seven days before each person's end they get a final export link (valid 7 days).
4. At each person's end their account and everything in it is deleted (the same as "Disconnect and delete everything"). Accounts that
   never paid get no mail (unpaid accounts get no product mail) and are deleted at the planned end. Backups follow within 30 days.
Until the end you can press **Cancel the ending** on the same page: the worker tells everyone who was notified that Mailroom carries
on and nothing is deleted. After the end has passed it cannot be cancelled (deletion may already be under way).
Also do by hand: stop charging (payment provider), and after the 30-day backup window cancel the server, the domain and the object
storage; keep the accounting records the law asks for. Tell your accountant and lawyer before you start.
It needs `STATE_DIR` set (setup does it) and working mail (`MAIL_BACKEND=smtp`). While it runs keep a copy of
`/var/lib/mailroom/ending.json` with your other secrets: it is the countdown, and it is not in the database backup. Refresh your copy after the notices have gone out, and delete it if you cancel.
After a rebuild copy it back to `/var/lib/mailroom/` as the `mailroom` user (otherwise the countdown is gone; an old copy mails some people again). The deletion is real and cannot be undone.

## What protects your data

- **Encryption per customer** (since slice 67): what is stored from mail, contacts, projects, notes, form entries,
  categories and feedback is sealed with each customer's own data key. Those keys are stored only locked by the key
  file `/etc/mailroom/kek` (root:mailroom, mode 640), made by `deploy/setup.sh` on a new server, or by hand once on a
  server that predates field encryption (below); `deploy/update.sh` never makes one. The key file is never in `/etc/mailroom/env`, the database or a backup. **Without it nobody, including you,
  can read any stored data, and no backup can be used.** Keep it offline (next section). The admin page holds no keys and
  shows counts only; the only ways staff see a customer's data are a feedback screenshot the customer chose to attach
  and the support view while the customer switched on support access (Settings, Technical settings, 24 hours). Both
  are written to the customer's staff access log, which they see under Your data.
- **First update to slice 67 (once).** `deploy/update.sh` never makes a key file: it stops, changing nothing, while
  `/etc/mailroom/kek` is missing. So first make it by hand, as root:
  `(umask 077; openssl rand -hex 32 > /etc/mailroom/kek) && chown root:mailroom /etc/mailroom/kek && chmod 640 /etc/mailroom/kek`
  and copy it offline at once (next section). Only do this on a server that has never had a key file: on one that had,
  put back the saved copy (a new file cannot open the data, and the app refuses to start with it). Then run
  `deploy/update.sh <tag>`. **This first time the update runs the OLD `update.sh` already on the server, which does
  not seal anything**, so seal by hand right after it, with Mailroom stopped:
  `systemctl stop mailroom-web mailroom-worker && cd /opt/mailroom && runuser -u mailroom -- venv/bin/python -m mailroom_web.encrypt_existing --env-file /etc/mailroom/env && systemctl start mailroom-web mailroom-worker`
  (batched, prints only table names and counts, safe to run again; `--dry-run` only counts; `--force` checks every
  row again). Until this has run, rows stored before stay plain: the worker logs the count and sends one operator
  alert ("stored data is not all encrypted yet"), listed in the Monday mail until it clears. From then on
  `deploy/update.sh` runs this step itself on every update (a new release that seals more columns is picked up). Expect a few seconds for a small server and roughly a minute per 100,000 stored messages;
  Mailroom stays stopped until it is done. If anything fails, the update undoes itself as usual. Later updates find
  everything sealed and skip this in a moment.
- **What the first seal leaves behind (honest limits).** Backups made before that update hold the data in plain form
  inside their own backup encryption, until they are deleted after 30 days (and the off-server copies with them).
  Postgres also keeps old versions of changed rows in its files (dead tuples and the write-ahead log) until its
  routine VACUUM and log recycling reuse the space; to shorten that, run `runuser -u postgres -- vacuumdb --all --full`
  in a quiet hour after the first seal (it locks tables while it runs).
- **The way back** (only before installing a version older than slice 67; Mailroom stopped, backup taken):
  `venv/bin/python -m mailroom_web.encrypt_existing --rollback` with the same settings and key file. It opens every row
  back to plain text and, when nothing sealed is left, deletes the data keys; only then does `alembic downgrade`
  allow going below revision 0024. Each opened account sees this in its staff access log until the downgrade.
- **Deleting an account** removes its data key and data from the live database at once. Backups still hold both
  (the data key locked by the key file) until they age out after 30 days: there is no "shredding" of backups.
- **A reply the mail server refused** (owner decision 18 Dec 2026): its text, recipients and subject stay in the `outbox` row, sealed
  with the person's own data key, for at most 7 days after the failure. The worker wipes them by age on every pass
  (`sender.purge_failed`, no row read, nothing logged), whether or not the person opens the app; Try again, a sent retry
  and Delete wipe them sooner. A backup made in that time holds the sealed text until it ages out (up to 30 days longer).
  Rows of kind `welcome`, status `uncertain`, `sent` or `cancelled` are still wiped at once.
- **Nightly backup** (03:15): the whole database, encrypted with `BACKUP_PASSPHRASE`, kept 30 days
  in `/var/backups/mailroom`, followed by a restore test into a scratch database.
- **Off-server copy**: right after each backup the new file is copied to S3-compatible EU object
  storage (`OFFSITE_*` settings, see `deploy/env.example`). Only encrypted files leave the server.
  The storage keeps the same 30 days. Off until the four `OFFSITE_*` values are set.
- **Monthly restore drill** (the 2nd, 04:30): downloads the newest off-server copy, decrypts it and
  restores it into a scratch database. If it fails, or does not succeed for 40 days, you get an alert mail.

## Set up Stripe (once, before opening sales)

Stripe is the merchant of record (Managed Payments): Stripe sells Mailroom to your customers, charges and pays the
VAT, and handles refunds. Mailroom only listens for Stripe's signed messages; it never calls Stripe.

1. **Account.** Create an account at stripe.com (a Dutch or Portuguese business is supported). Finish the identity and
   bank steps it asks for.
2. **Managed Payments.** In the Stripe dashboard open Settings, then Managed Payments, and turn it on. Stripe reviews
   your business first (eligibility review). Wait for its yes before selling.
3. **Product.** Products, Add product: name `Mailroom`, one-time price EUR 50 (the price excludes VAT; Stripe adds it at
   checkout). Set the tax code to `txcd_10103001` (SaaS, business use).
4. **Payment Link.** Payment Links, New: pick the product, make sure Managed Payments is on, set the success page to
   `https://app.mailroom.studio/login` (people then wait for the welcome mail with their sign-in link). Copy the link.
5. **Webhook.** Developers, Webhooks, Add endpoint: URL `https://app.mailroom.studio/webhooks/stripe`. Choose these
   events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `charge.refunded`, `refund.created`.
   Save, then reveal the signing secret (starts with `whsec_`).
6. **Put the secrets on the server.** In `/etc/mailroom/env` set `STRIPE_WEBHOOK_SECRET=<the whsec_ value>`,
   `CHECKOUT_URL=<the Payment Link>` and `PAYMENT_REQUIRED=1`. Then `systemctl restart mailroom-web mailroom-worker`
   and run `deploy/check.sh`: it should list nothing for payment.
7. **Try it.** Stripe's test mode sends test events; Mailroom ignores test-mode orders on purpose (unless
   `PAYMENT_ACCEPT_TEST=1` on a throw-away server). Do one real EUR 50 order yourself and refund it: the account unlocks,
   then locks again.

A paid order unlocks the account that signed in with the email used at checkout (or the account whose id the link
carries). A refund of the full price locks it again, for good.

## Friends link and chip-in

Mailroom is on sale for EUR 50 (the website's Buy button goes to `https://app.mailroom.studio/buy`, which sends people to
your Stripe Payment Link). Friends get it free through a private link. Nobody else is offered a free version.

**The private friends link**

1. Send your friends this link: `https://app.mailroom.studio/kelp-can-try`
2. They type their email address, tick the box and press Send my link. Mailroom mails them their own start link, from you.
   The page says the same thing whoever types what, so it never shows who already has an account.
3. Limits: 5 tries per place (IP address) per hour, and at most `WAITLIST_INVITES_PER_DAY` (default 50) new links a day,
   shared with the old door. One link per address.
4. The page is not listed anywhere (no link, no sitemap, not in robots.txt, `noindex`). Any other spelling
   (`/Kelp-can-try`, a trailing slash) goes to the lowercase one.
5. **To switch it off:** in `/etc/mailroom/env` set `FRIENDS_LINK=0`, then `systemctl restart mailroom-web`. The page then
   answers 404. Remove the line (or set `FRIENDS_LINK=1`) to switch it on again.
6. The old public free door (`POST /waitlist/invite`, used by the website's join form) is **off** now. It only turns on
   with `WAITLIST_AUTO_INVITE=1`. Leave it unset.

**The chip-in note for friends**

A friend (a free account: not you, not someone who paid) who has opened Mailroom on 10 different days sees one small
card on the Digest: "Enjoying Mailroom? You use it for free as a friend." with Chip in and Not now. Not now (or pressing
Chip in) hides it for 60 days. Friends also see one line on Settings > Account. Nothing shows until you set `DONATE_URL`.

1. In Stripe: Payment Links, New. Product `Support Mailroom`. Turn Managed Payments on. Price type: **Customers choose
   what to pay**, suggested EUR 10, minimum EUR 2. Success page: `https://app.mailroom.studio/`.
2. Copy the link (starts with `https://buy.stripe.com/`) and its id (starts with `plink_`, shown on the link's page).
3. In `/etc/mailroom/env` add:
   `DONATE_URL=<the Payment Link>` and `DONATE_LINK_ID=<the plink_ id>`
4. Restart: `systemctl restart mailroom-web mailroom-worker`, then run `deploy/check.sh`.
5. A gift arrives at the same webhook as an order. Mailroom stores it as a `donation` (kept for accounting like an
   order). It never unlocks anything and never mails a sign-in link. Without `DONATE_LINK_ID` a gift would be read as an
   under-priced order, so always set both.

## Keep these safe, away from the server (a password manager and a printed copy)

1. `MAILROOM_SECRET_KEY` (without it the saved mailbox passwords cannot be read again)
2. `BACKUP_PASSPHRASE` (without it no backup can be opened)
3. **The key file `/etc/mailroom/kek`** (64 characters; without it no stored data and no backup can ever be read).
   Copy it into the password manager (`cat /etc/mailroom/kek` once, on your own screen, then clear the screen) and
   print it on paper kept somewhere safe. It is deliberately NOT in the env file and NOT in the backups, so it needs
   its own copy. When rebuilding a server, put it back at `/etc/mailroom/kek` (root:mailroom, mode 640) before starting Mailroom.
4. The `OFFSITE_*` storage keys
5. `OPERATOR_EMAIL`, `MAIL_*` settings and the domain registrar login

The whole `/etc/mailroom/env` file is the simplest thing to keep a copy of, plus the key file on its own.

## Nightly full-stack check

`scripts/stack_check.sh` (run by a nightly routine, never on the live server) starts a private Postgres, runs the
migrations, starts web and worker, walks the main journey against fake mail servers, then does a backup and restore
test. It ends with `STACK CHECK OK`, or one line `STACK CHECK FAILED: <reason>`. A failure means something in the
newest code does not work end to end: do not update the live server to that version until it passes again.

## Rebuild on a new server (aim: running again within an hour)

Use this when the server is gone or broken beyond repair. Mail itself is not lost: it lives in your
customers' own mailboxes. What the app stores (accounts, rules, reminders) comes back from the backup.
Everything after your last nightly backup (at most about a day) is lost; people's mailboxes simply sync again.

1. **New server.** Rent a fresh server in the EU running the **same Debian/Ubuntu release as the old one, or
   a newer one** (a backup made by a newer Postgres cannot be read by an older one). Log in as root.
2. **Get the code and install** (about 10 minutes):
   `apt-get update && apt-get install -y git`
   `git clone https://github.com/Guyvk/mailroom-web.git /root/mailroom-src && cd /root/mailroom-src`
   `DOMAIN=app.mailroom.studio deploy/setup.sh <the release tag you were running, e.g. v2026.11.17>`
   Setup finishes with a working but empty Mailroom and a fresh `/etc/mailroom/env`.
3. **Put the old secrets back.** Edit `/etc/mailroom/env`: replace `MAILROOM_SECRET_KEY` and
   `BACKUP_PASSPHRASE` with your saved copies, and fill in `MAIL_*`, `ADMIN_EMAILS`, `OPERATOR_EMAIL`,
   `STRIPE_WEBHOOK_SECRET`, `CHECKOUT_URL`, `PAYMENT_REQUIRED`, and the four `OFFSITE_*` values (copy them
   from your saved env file). Keep the new `DATABASE_URL` line as setup wrote it.
   **Put the old key file back too:** setup made a NEW `/etc/mailroom/kek`, which cannot open the restored data. Replace
   its content with your saved copy (`(umask 077; cat > /etc/mailroom/kek)`, paste, Enter, Ctrl-D; then
   `chown root:mailroom /etc/mailroom/kek && chmod 640 /etc/mailroom/kek`).
4. **Stop everything that could write:**
   `systemctl stop mailroom-web mailroom-worker mailroom-backup.timer mailroom-drill.timer`
   (If the nightly backup runs on the empty new database before you restore, it becomes the newest copy on the
   storage. Stopping the timers prevents that. If it happened anyway, pick the right file in step 5 with `--list`
   and `--name`.)
5. **Fetch the newest good off-server backup:**
   `cd /opt/mailroom`
   `runuser -u mailroom -- venv/bin/python -m mailroom_web.backup --env-file /etc/mailroom/env fetch --list`
   shows the files on the storage (newest last). Then download one (leave `--name` out for the newest):
   `runuser -u mailroom -- venv/bin/python -m mailroom_web.backup --env-file /etc/mailroom/env fetch /var/backups/mailroom/restore --name mailroom-20261117T031500Z.bak`
6. **Restore it** (replaces everything in the new, empty database):
   `runuser -u mailroom -- venv/bin/python -m mailroom_web.backup --env-file /etc/mailroom/env restore --force /var/backups/mailroom/restore/<that file>`
   Replies that were waiting to be sent at backup time are set aside, never sent twice (the restore says how many).
   Then delete the downloaded copy so no extra copy of customer data stays behind: `rm -r /var/backups/mailroom/restore`
7. **Start:** `systemctl start mailroom-web mailroom-worker mailroom-backup.timer mailroom-drill.timer`
   and check `curl http://127.0.0.1:8000/health` answers `{"status":"ok"}`.
8. **DNS.** Point the `app.mailroom.studio` A record at the new server's address. The certificate arrives
   by itself within a few minutes of DNS updating. Tell the payment provider nothing: the webhook address is unchanged.
9. **Check:** sign in, open Today, press "Check now" on a mailbox. Open `/admin` (counts look like before).
10. The next night's backup and the off-server copy continue by themselves. Note the date in your log.

Nothing in this procedure deletes anything on the old storage, so you can start again from step 5 as long as the
copy you need is still within its 30 days.

### Walk-through that was tested

`tests/test_offsite.py::test_rebuild_on_a_new_server_from_the_offsite_copy_alone` runs steps 5 and 6 against
a fake object storage: a brand-new empty server gets the data back from the off-server copy alone, using only
the passphrase and storage settings. `tests/test_deploy_scripts.py` covers step 2 (setup.sh) against a scratch
directory. The whole procedure has not been run on a real server (nothing here creates one); do a practice
run on a cheap throw-away server once before you need it.
