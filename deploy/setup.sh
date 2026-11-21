#!/usr/bin/env bash
# Turn a fresh Debian 12 or Ubuntu 24.04 server into a running Mailroom.
#
#   sudo DOMAIN=app.mailroom.studio deploy/setup.sh [release-tag]
#
# Safe to run again: every step checks first and only changes what is missing. It never
# overwrites /etc/mailroom/env, never recreates the database, never touches your data.
# It creates nothing outside this machine: DNS, the mail account and the payment account
# are yours (the last lines say what is still open).
#
# Every path can be overridden (the tests do) so the script can run against a scratch
# directory with stand-in commands.
set -euo pipefail

DOMAIN="${DOMAIN:-app.mailroom.studio}"
APP_USER="${APP_USER:-mailroom}"
APP_DIR="${APP_DIR:-/opt/mailroom}"
ETC_DIR="${ETC_DIR:-/etc}"
ENV_FILE="${ENV_FILE:-$ETC_DIR/mailroom/env}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/mailroom}"
SYSTEMD_DIR="${SYSTEMD_DIR:-$ETC_DIR/systemd/system}"
CADDYFILE="${CADDYFILE:-$ETC_DIR/caddy/Caddyfile}"
PYTHON="${PYTHON:-python3}"
REPO_URL="${REPO_URL:-https://github.com/Guyvk/mailroom-web.git}"
SRC_REPO="${SRC_REPO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health}"
TAG="${1:-}"
SKIP_OS_CHECK="${SKIP_OS_CHECK:-}"

# Read KEY=VALUE lines the way systemd does (values may hold spaces and <>); never run the file as shell.
load_env() {
  local line k v
  while IFS= read -r line || [ -n "$line" ]; do
    case "$line" in
      [A-Za-z_]*=*) k="${line%%=*}"; v="${line#*=}"; v="${v%\"}"; v="${v#\"}"; export "$k=$v";;
    esac
  done < "$1"
}

say() { printf '==> %s\n' "$*"; }
die() { printf 'STOP: %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" = "0" ] || [ -n "$SKIP_OS_CHECK" ] || die "Run this as root (sudo)."
if [ -z "$SKIP_OS_CHECK" ]; then
  . "$ETC_DIR/os-release" 2>/dev/null || die "Cannot tell which system this is."
  case "${ID:-}:${VERSION_ID:-}" in
    debian:12*|ubuntu:24.04*) ;;
    *) die "This script is for Debian 12 or Ubuntu 24.04 (found ${PRETTY_NAME:-unknown}).";;
  esac
fi
case "$DOMAIN" in *[!A-Za-z0-9.-]*|"") die "DOMAIN must be a plain host name.";; esac
[ -z "$TAG" ] || [[ "$TAG" =~ ^v[0-9]{4}\.[0-9]{2}\.[0-9]{2}(-[0-9]+)?$ ]] || die "A release tag looks like v2026.11.17."

# --- packages -------------------------------------------------------------------
say "Packages"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq postgresql python3-venv python3-pip git ufw caddy curl \
  unattended-upgrades ca-certificates logrotate openssl >/dev/null

# --- the service account and folders ----------------------------------------------
say "Service account and folders"
id "$APP_USER" >/dev/null 2>&1 || useradd --system --home-dir "$APP_DIR" --shell /usr/sbin/nologin "$APP_USER"
mkdir -p "$APP_DIR" "$(dirname "$ENV_FILE")" "$BACKUP_DIR"
chown "$APP_USER": "$APP_DIR"
chmod 700 "$BACKUP_DIR"; chown "$APP_USER": "$BACKUP_DIR"
chmod 750 "$(dirname "$ENV_FILE")"; chown "root:$APP_USER" "$(dirname "$ENV_FILE")"

# --- the code ---------------------------------------------------------------------
say "Code"
# The folder belongs to the service user while we run as root: tell git that is fine.
agit() { git -c "safe.directory=$APP_DIR" -C "$APP_DIR" "$@"; }
if [ -n "$TAG" ] && [ -d "$APP_DIR/.git" ] && [ "$(agit describe --tags --exact-match HEAD 2>/dev/null)" != "$TAG" ]; then
  die "Mailroom is already installed here. Change versions with: deploy/update.sh $TAG (it backs up and can undo itself)."
fi
if [ ! -d "$APP_DIR/.git" ]; then
  git clone -q "$SRC_REPO" "$APP_DIR/.src.$$"
  # The checkout lives in APP_DIR itself (update.sh fetches release tags into it).
  mv "$APP_DIR/.src.$$/.git" "$APP_DIR/.git"
  rm -rf "$APP_DIR/.src.$$"
  agit remote set-url origin "$REPO_URL"
  agit checkout -q -f
fi
if [ -n "$TAG" ]; then
  agit fetch -q --tags origin 2>/dev/null || true
  agit -c advice.detachedHead=false checkout -q -f "$TAG"
fi
chown -R "$APP_USER": "$APP_DIR"
[ -x "$APP_DIR/venv/bin/pip" ] || "$PYTHON" -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
chown -R "$APP_USER": "$APP_DIR/venv"

# --- settings file (created once, never overwritten; written BEFORE the role exists so a
# stopped run can never lose the database password) ---------------------------------------------
NEW_ENV=""
if [ ! -f "$ENV_FILE" ]; then
  say "Creating $ENV_FILE (keep a copy of BACKUP_PASSPHRASE somewhere offline)"
  NEW_ENV=1
  DB_PASSWORD="$(openssl rand -hex 24)"
  umask 027
  {
    echo "MAILROOM_SECRET_KEY=$(openssl rand -hex 32)"
    echo "BACKUP_PASSPHRASE=$(openssl rand -hex 24)"
    echo "DATABASE_URL=postgresql+psycopg://$APP_USER:$DB_PASSWORD@127.0.0.1:5432/mailroom"
    echo "SCHEMA_MANAGED=alembic"
    echo "STATE_DIR=/var/lib/mailroom"
    echo "BACKUP_DIR=$BACKUP_DIR"
    echo "BASE_URL=https://$DOMAIN"
    echo "MAIL_BACKEND=smtp"
    echo "MAIL_FROM=Mailroom <hello@mailroom.studio>"
    echo "MAIL_SMTP_HOST="
    echo "MAIL_SMTP_PORT=587"
    echo "MAIL_SMTP_USER="
    echo "MAIL_SMTP_PASSWORD="
    echo "ADMIN_EMAILS="
    echo "OPERATOR_EMAIL="
    echo "SUPPORT_EMAIL=support@mailroom.studio"
    echo "MAILROOM_DOMAIN=$DOMAIN"
  } > "$ENV_FILE.new"
  chown "root:$APP_USER" "$ENV_FILE.new"; chmod 640 "$ENV_FILE.new"
  mv "$ENV_FILE.new" "$ENV_FILE"
fi
# --- the key-encryption key (slice 67): its own file, root:mailroom 0640, never in the env file or a backup ---
KEK_FILE="${KEK_FILE:-$ETC_DIR/mailroom/kek}"; export KEK_FILE
ensure_kek() {
  [ -s "$KEK_FILE" ] && return 0
  mkdir -p "$(dirname "$KEK_FILE")"
  ( umask 077; openssl rand -hex 32 > "$KEK_FILE.new" ) || return 1
  chown "root:$APP_USER" "$KEK_FILE.new" && chmod 640 "$KEK_FILE.new" && mv "$KEK_FILE.new" "$KEK_FILE" || return 1
  say "NEW KEY FILE $KEK_FILE: copy it OFFLINE now (password manager + a printed copy, docs/OPERATIONS.md)."
  say "Without it nobody, including you, can read any stored data; backups do not contain it."
}
if [ ! -s "$KEK_FILE" ] && [ -z "$NEW_ENV" ]; then
  # An existing install without a key file: mint one only if the database holds no data keys yet. If it does,
  # a new file would lock everyone out: the saved copy must go back instead.
  rc=0
  ( load_env "$ENV_FILE"; cd "$APP_DIR"; runuser -u "$APP_USER" -- "$APP_DIR/venv/bin/python" -m mailroom_web.encrypt_existing --key-status ) || rc=$?
  case $rc in
    0) ;;
    3) die "The database already holds data keys but $KEK_FILE is missing. Put back your saved copy of the key file (docs/OPERATIONS.md); a new one would make all stored data unreadable.";;
    *) die "Could not check the database for data keys; no key file was made.";;
  esac
fi
ensure_kek || die "Could not create the key file $KEK_FILE."

DB_PASSWORD="$(sed -n 's#^DATABASE_URL=[^:]*://[^:]*:\([^@]*\)@.*#\1#p' "$ENV_FILE" | head -n 1)"
[ -n "$DB_PASSWORD" ] || die "$ENV_FILE has no DATABASE_URL with a password."

# --- Postgres -----------------------------------------------------------------------
say "Database"
pg() { runuser -u postgres -- psql -v ON_ERROR_STOP=1 -tA "$@"; }
if [ "$(pg -c "SELECT 1 FROM pg_roles WHERE rolname='$APP_USER'")" != "1" ]; then
  # CREATEDB: the nightly restore test restores into a scratch database. The password goes
  # in on stdin, never on a command line.
  printf "CREATE ROLE %s LOGIN CREATEDB PASSWORD '%s'\n" "$APP_USER" "$DB_PASSWORD" | pg -f -
elif [ -n "$NEW_ENV" ]; then
  # The role is ours but its password was lost with an earlier settings file: set the new one.
  printf "ALTER ROLE %s PASSWORD '%s'\n" "$APP_USER" "$DB_PASSWORD" | pg -f -
fi
if [ "$(pg -c "SELECT 1 FROM pg_database WHERE datname='mailroom'")" != "1" ]; then
  pg -c "CREATE DATABASE mailroom OWNER $APP_USER"
fi

# --- migrations -------------------------------------------------------------------------
say "Migrations"
( load_env "$ENV_FILE"; cd "$APP_DIR"; runuser -u "$APP_USER" -- "$APP_DIR/venv/bin/alembic" upgrade head )   # settings travel in the environment, not on a command line
# Seal check once (slice 67): on a fresh install it only writes the "all sealed" mark, so the worker's hourly check
# stays instant; on an older install it seals what was stored before. A failure here is reported, not fatal.
( load_env "$ENV_FILE"; cd "$APP_DIR"; runuser -u "$APP_USER" -- "$APP_DIR/venv/bin/python" -m mailroom_web.encrypt_existing ) \
  || say "The seal check could not run now; the worker will alert you if stored rows are still plain."

# --- services ---------------------------------------------------------------------------
say "Services"
mkdir -p "$SYSTEMD_DIR"
changed=0
for f in "$APP_DIR"/deploy/systemd/*; do
  dest="$SYSTEMD_DIR/$(basename "$f")"
  cmp -s "$f" "$dest" 2>/dev/null || { cp "$f" "$dest"; changed=1; }
done
[ "$changed" = 0 ] || systemctl daemon-reload
systemctl enable --now mailroom-web.service mailroom-worker.service \
  mailroom-backup.timer mailroom-drill.timer mailroom-watchdog.timer >/dev/null

# --- Caddy (TLS) --------------------------------------------------------------------------
say "Web server and certificate"
mkdir -p "$(dirname "$CADDYFILE")"
want="$(mktemp)"
sed "s/{\$MAILROOM_DOMAIN}/$DOMAIN/" "$APP_DIR/deploy/Caddyfile.systemd" > "$want"
if ! cmp -s "$want" "$CADDYFILE" 2>/dev/null; then cp "$want" "$CADDYFILE"; systemctl reload-or-restart caddy; fi
rm -f "$want"
systemctl enable --now caddy >/dev/null

# --- firewall: only SSH, HTTP and HTTPS ---------------------------------------------------------
say "Firewall"
# Every port sshd listens on (sshd -T sees drop-in files too); without it, read the config files.
SSH_PORTS="$("${SSHD:-sshd}" -T 2>/dev/null | awk '/^port [0-9]+$/ {print $2}' || true)"
[ -n "$SSH_PORTS" ] || SSH_PORTS="$(cat "$ETC_DIR/ssh/sshd_config" "$ETC_DIR"/ssh/sshd_config.d/*.conf 2>/dev/null | awk '/^[[:space:]]*Port[[:space:]]+[0-9]+/ {print $2}' || true)"
[ -n "$SSH_PORTS" ] || SSH_PORTS=22
for p in $SSH_PORTS; do ufw allow "$p/tcp" >/dev/null; done     # first, so enabling the firewall cannot lock you out
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw default deny incoming >/dev/null
ufw --force enable >/dev/null

# --- security updates, log rotation --------------------------------------------------------------
say "Automatic security updates and log rotation"
mkdir -p "$ETC_DIR/apt/apt.conf.d" "$ETC_DIR/logrotate.d" "$ETC_DIR/systemd/journald.conf.d"
printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' > "$ETC_DIR/apt/apt.conf.d/20auto-upgrades"
printf '[Journal]\nSystemMaxUse=500M\nMaxRetentionSec=1month\n' > "$ETC_DIR/systemd/journald.conf.d/mailroom.conf"
cat > "$ETC_DIR/logrotate.d/mailroom" <<LR
/var/log/caddy/*.log {
    weekly
    rotate 4
    compress
    missingok
    notifempty
    copytruncate
}
LR

# --- is it alive? ---------------------------------------------------------------------------------
say "Health check"
ok=""
for _ in $(seq 1 30); do
  if curl -fsS "$HEALTH_URL" 2>/dev/null | grep -q '"ok"'; then ok=1; break; fi
  sleep 2
done
[ -n "$ok" ] || die "Mailroom did not answer $HEALTH_URL. See: journalctl -u mailroom-web -n 50"

cat <<MSG

Mailroom is running on this server.
Still yours to do (nothing here can do these):
  1. DNS: an A record for $DOMAIN pointing at this server (the certificate follows by itself).
  2. Fill in MAIL_SMTP_*, ADMIN_EMAILS and OPERATOR_EMAIL in $ENV_FILE, then: systemctl restart mailroom-web mailroom-worker
  3. Keep a copy of BACKUP_PASSPHRASE (in $ENV_FILE) somewhere offline.
Update later with: deploy/update.sh <release-tag>
MSG
