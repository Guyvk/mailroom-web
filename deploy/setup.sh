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
if [ ! -d "$APP_DIR/.git" ]; then
  git clone -q "$SRC_REPO" "$APP_DIR/.src.$$"
  # The checkout lives in APP_DIR itself (update.sh fetches release tags into it).
  mv "$APP_DIR/.src.$$/.git" "$APP_DIR/.git"
  rm -rf "$APP_DIR/.src.$$"
  git -C "$APP_DIR" remote set-url origin "$REPO_URL"
  git -C "$APP_DIR" checkout -q -f
fi
if [ -n "$TAG" ]; then
  git -C "$APP_DIR" fetch -q --tags origin 2>/dev/null || true
  git -C "$APP_DIR" -c advice.detachedHead=false checkout -q -f "$TAG"
fi
chown -R "$APP_USER": "$APP_DIR"
[ -x "$APP_DIR/venv/bin/pip" ] || "$PYTHON" -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"
chown -R "$APP_USER": "$APP_DIR/venv"

# --- Postgres ---------------------------------------------------------------------
say "Database"
pg() { runuser -u postgres -- psql -v ON_ERROR_STOP=1 -tA "$@"; }
DB_PASSWORD=""
if [ "$(pg -c "SELECT 1 FROM pg_roles WHERE rolname='$APP_USER'")" != "1" ]; then
  DB_PASSWORD="$(openssl rand -hex 24)"
  # CREATEDB: the nightly restore test restores into a scratch database.
  pg -c "CREATE ROLE $APP_USER LOGIN CREATEDB PASSWORD '$DB_PASSWORD'"
fi
if [ "$(pg -c "SELECT 1 FROM pg_database WHERE datname='mailroom'")" != "1" ]; then
  pg -c "CREATE DATABASE mailroom OWNER $APP_USER"
fi

# --- settings file (created once, never overwritten) --------------------------------
if [ ! -f "$ENV_FILE" ]; then
  say "Creating $ENV_FILE (keep a copy of BACKUP_PASSPHRASE somewhere offline)"
  [ -n "$DB_PASSWORD" ] || die "The database role exists but $ENV_FILE does not. Put its DATABASE_URL in that file by hand and run this again."
  umask 027
  {
    echo "MAILROOM_SECRET_KEY=$(openssl rand -hex 32)"
    echo "BACKUP_PASSPHRASE=$(openssl rand -hex 24)"
    echo "DATABASE_URL=postgresql+psycopg://$APP_USER:$DB_PASSWORD@127.0.0.1:5432/mailroom"
    echo "SCHEMA_MANAGED=alembic"
    echo "BASE_URL=https://$DOMAIN"
    echo "MAIL_BACKEND=smtp"
    echo "MAIL_FROM=Mailroom <hello@mailroom.studio>"
    echo "MAIL_SMTP_HOST="
    echo "MAIL_SMTP_PORT=587"
    echo "MAIL_SMTP_USER="
    echo "MAIL_SMTP_PASSWORD="
    echo "ADMIN_EMAILS="
    echo "OPERATOR_EMAIL="
    echo "SUPPORT_EMAIL=hello@mailroom.studio"
    echo "MAILROOM_DOMAIN=$DOMAIN"
  } > "$ENV_FILE"
  chown "root:$APP_USER" "$ENV_FILE"; chmod 640 "$ENV_FILE"
fi

# --- migrations -------------------------------------------------------------------------
say "Migrations"
( load_env "$ENV_FILE"; cd "$APP_DIR"; runuser -u "$APP_USER" -- env "DATABASE_URL=$DATABASE_URL" "SCHEMA_MANAGED=alembic" \
    "MAILROOM_SECRET_KEY=$MAILROOM_SECRET_KEY" "$APP_DIR/venv/bin/alembic" upgrade head )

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
  mailroom-backup.timer mailroom-watchdog.timer >/dev/null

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
SSH_PORT="$(awk '/^[[:space:]]*Port[[:space:]]+[0-9]+/ {print $2; exit}' "$ETC_DIR/ssh/sshd_config" 2>/dev/null || true)"
ufw allow "${SSH_PORT:-22}/tcp" >/dev/null     # first, so enabling the firewall cannot lock you out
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
