# Deploying Mailroom (nothing here creates a server or an account)

Two ways to run it; pick one. Both need: an EU server you rent, DNS for `app.mailroom.studio`
pointing at it, and a transactional mail account (SMTP details for `MAIL_*`).

## Easiest on a plain server: setup.sh and update.sh (no Docker)
On a fresh Debian 12 or Ubuntu 24.04 server, as root:
`DOMAIN=app.mailroom.studio deploy/setup.sh v2026.11.17` (the tag is optional). It makes the service user, installs
Postgres, Caddy (certificate), firewall (SSH, 80, 443 only), automatic security updates, log limits, the systemd
units and timers, creates `/etc/mailroom/env` once with fresh secrets, makes the key file `/etc/mailroom/kek` (only when the
database holds no data keys yet; copy it offline at once), migrates and checks `/health`. Run it again
any time: it only changes what is missing and never rewrites your settings file or touches your data.
Update: `deploy/update.sh v2026.11.17`. It stops at once (changing nothing) if the key file is missing: it never makes one. It fetches and checks the tag first (nothing changes if it is missing), then stops Mailroom for a minute, backs up, checks out the tag, installs, migrates, seals rows stored before field encryption, restarts and checks
health. If anything fails it puts the old code and the backed-up database back by itself and says so (exit 1).
Releases are git tags named `vYYYY.MM.DD` (`-2` for a second one that day). Tested with `tests/test_deploy_scripts.py`
(real git, real backup and restore, stand-ins for apt, systemctl, Postgres, curl: no real server was touched).

## A. Docker Compose
1. `cp deploy/env.example deploy/.env` and fill it in (long random values, no "change-me" left; keep `BACKUP_PASSPHRASE` somewhere offline too).
2. The key file (field encryption, slice 67), BEFORE the first `docker compose up` or `run` (if the file is missing,
   Docker creates an empty directory at that path and the app refuses to start). Only on a NEW install with an empty database:
   `sudo mkdir -p /etc/mailroom && (umask 077; openssl rand -hex 32 | sudo tee /etc/mailroom/kek >/dev/null) && sudo chown 10001:10001 /etc/mailroom/kek && sudo chmod 600 /etc/mailroom/kek`
   (10001 is the container user; the file lives outside the repository and the Docker build context, and
   `.dockerignore`/`.gitignore` refuse any `kek` file anyway). Copy it offline at once (password manager and paper): without it no stored data and
   no backup can be read, and it is deliberately not in `.env`, the image or the backups. On an install that already
   has data, put back your saved copy instead; a new key file would make the data unreadable (the app refuses to start
   with a key file that does not match). Set `KEK_PATH` in `.env` if the file lives elsewhere (never inside this repository).
3. `docker compose -f deploy/docker-compose.yml up -d db`
4. `docker compose -f deploy/docker-compose.yml run --rm web alembic upgrade head`, then seal any rows stored by a
   version before field encryption (safe to run every time; with the app stopped):
   `docker compose -f deploy/docker-compose.yml run --rm web python -m mailroom_web.encrypt_existing`
5. `docker compose -f deploy/docker-compose.yml up -d`
6. Check `https://app.mailroom.studio/health` answers `{"status":"ok"}`.

**An existing Docker install from before field encryption (slice 67), once:** stop it
(`docker compose -f deploy/docker-compose.yml down`, the data volumes stay), make the key file exactly as in step 2
(this one time, because that database has no data keys yet: `python -m mailroom_web.encrypt_existing --key-status`
inside the web container exits 0; if it exits 3, the database already has keys, so put back the saved copy instead),
copy it offline, pull the new release, then steps 3, 4 (migrate, then seal: this is the step that encrypts what is
already stored) and 5. If a directory appeared at `/etc/mailroom/kek` because the stack was started before the file
existed, remove that empty directory first (`sudo rmdir /etc/mailroom/kek`).

## B. systemd (no Docker)
Install Postgres 16, create the role (`CREATE ROLE mailroom LOGIN CREATEDB PASSWORD ...`, CREATEDB is needed by the nightly restore test) and database, copy the code to `/opt/mailroom`,
make a venv (`pip install -r requirements.txt`), put the environment in `/etc/mailroom/env`
(same variables as `env.example`, with `DATABASE_URL=postgresql+psycopg://...`), copy
`deploy/systemd/*` to `/etc/systemd/system/`, then
`systemctl enable --now mailroom-web mailroom-worker mailroom-backup.timer`.
Use `deploy/Caddyfile` (or an nginx equivalent) in front of port 8000.

## Migrations
In production set `SCHEMA_MANAGED=alembic` (the examples do): then the app and worker never create or alter tables, they only
refuse to start until `alembic upgrade head` has been run, so there is no race between a starting process and a migration.
In development (unset) the app still creates tables itself.

`alembic upgrade head` on every deploy (the systemd unit and the steps above do it). A database made by
the development `create_all` is adopted with `alembic stamp head`. After changing `mailroom_web/models.py`
run `alembic revision --autogenerate -m "what changed"` and commit the file; a test fails if the models
and the migrations disagree.

## Backups and restore
Nightly encrypted backup with a 30-day rotation (`python -m mailroom_web.backup backup`), followed by a
restore test into a scratch database (`... backup verify`). This is the promise on /privacy and /data:
deleted data is gone from backups after 30 days. Copy the backup directory off the server too.
Restore: `BACKUP_PASSPHRASE=... DATABASE_URL=... python -m mailroom_web.backup restore FILE [--force]`
into an empty database (stop web and worker first). Practise a restore before you need one.

## Not done by the builder
Creating the server, DNS, the mail account, TLS issuance, and a real run-through of all of the above.
