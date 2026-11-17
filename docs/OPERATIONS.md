# Running Mailroom (operations)

This file is for the person who runs the server. Slice 20 completes it (daily and weekly routine,
what each alert means, rotating secrets, ending the service). This part covers data safety.

## What protects your data

- **Nightly backup** (03:15): the whole database, encrypted with `BACKUP_PASSPHRASE`, kept 30 days
  in `/var/backups/mailroom`, followed by a restore test into a scratch database.
- **Off-server copy**: right after each backup the new file is copied to S3-compatible EU object
  storage (`OFFSITE_*` settings, see `deploy/env.example`). Only encrypted files leave the server.
  The storage keeps the same 30 days. Off until the four `OFFSITE_*` values are set.
- **Monthly restore drill** (the 2nd, 04:30): downloads the newest off-server copy, decrypts it and
  restores it into a scratch database. If it fails, or does not succeed for 40 days, you get an alert mail.

## Keep these safe, away from the server (a password manager and a printed copy)

1. `MAILROOM_SECRET_KEY` (without it the saved mailbox passwords cannot be read again)
2. `BACKUP_PASSPHRASE` (without it no backup can be opened)
3. The `OFFSITE_*` storage keys
4. `OPERATOR_EMAIL`, `MAIL_*` settings and the domain registrar login

The whole `/etc/mailroom/env` file is the simplest thing to keep a copy of.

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
   `LS_WEBHOOK_SECRET`, `CHECKOUT_URL`, `PAYMENT_REQUIRED`, and the four `OFFSITE_*` values (copy them
   from your saved env file). Keep the new `DATABASE_URL` line as setup wrote it.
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
