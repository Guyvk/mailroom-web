#!/usr/bin/env bash
# Update a running Mailroom to a release tag, and undo it by itself if it does not come up.
#
#   sudo deploy/update.sh v2026.11.17
#
# 1. back up the database  2. fetch and check out the tag  3. install requirements
# 4. stop web+worker, alembic upgrade head, start  5. health check
# If anything from step 2 on fails: put the old code back, restore the database from the
# backup of step 1, start again, check again, and exit 1 saying what happened.
set -uo pipefail

APP_USER="${APP_USER:-mailroom}"
APP_DIR="${APP_DIR:-/opt/mailroom}"
ETC_DIR="${ETC_DIR:-/etc}"
ENV_FILE="${ENV_FILE:-$ETC_DIR/mailroom/env}"
SYSTEMCTL="${SYSTEMCTL:-systemctl}"
RUN_AS="${RUN_AS:-runuser -u $APP_USER --}"        # "" in tests (already the right user)
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8000/health}"
HEALTH_TRIES="${HEALTH_TRIES:-30}"
HEALTH_WAIT="${HEALTH_WAIT:-2}"
SERVICES="${SERVICES:-mailroom-web.service mailroom-worker.service}"
TAG="${1:-}"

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
fail() { printf 'STOP: %s\n' "$*" >&2; }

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

[[ "$TAG" =~ ^v[0-9]{4}\.[0-9]{2}\.[0-9]{2}(-[0-9]+)?$ ]] || { fail "Give a release tag like v2026.11.17."; exit 2; }
[ -f "$ENV_FILE" ] || { fail "$ENV_FILE not found. Run deploy/setup.sh first."; exit 2; }

exec 9>"$APP_DIR/.update.lock"
flock -n 9 || { fail "Another update is running."; exit 2; }

cd "$APP_DIR" || { fail "$APP_DIR not found."; exit 2; }
load_env "$ENV_FILE"
: "${BACKUP_DIR:=/var/backups/mailroom}"; export BACKUP_DIR
PY="$APP_DIR/venv/bin/python"

healthy() {
  local i
  for i in $(seq 1 "$HEALTH_TRIES"); do
    curl -fsS "$HEALTH_URL" 2>/dev/null | grep -q '"ok"' && return 0
    sleep "$HEALTH_WAIT"
  done
  return 1
}
stop_all()  { for s in $SERVICES; do $SYSTEMCTL stop "$s"; done; }
start_all() { for s in $SERVICES; do $SYSTEMCTL start "$s"; done; }

# The folder belongs to the service user while we run as root: tell git that is fine.
git() { command git -c "safe.directory=$APP_DIR" "$@"; }
OLD_REV="$(git -C "$APP_DIR" rev-parse HEAD)" || { fail "$APP_DIR is not a git checkout."; exit 2; }
if [ "$(git -C "$APP_DIR" describe --tags --exact-match HEAD 2>/dev/null)" = "$TAG" ]; then
  say "Already on $TAG."; healthy && exit 0
fi

say "1/6 Fetch $TAG (nothing is changed yet)"
git -C "$APP_DIR" fetch -q --tags origin || { fail "Could not fetch from the repository. Nothing was changed."; exit 1; }
git -C "$APP_DIR" rev-parse -q --verify "refs/tags/$TAG^{commit}" >/dev/null || { fail "There is no release $TAG. Nothing was changed."; exit 1; }

say "2/6 Stop, then back up (stopped, so the backup is exactly what the rollback restores)"
stop_all || { start_all; fail "Could not stop the services. Nothing was changed."; exit 1; }
BACKUP_FILE=""
if ! $RUN_AS env "BACKUP_DIR=$BACKUP_DIR" "$PY" -m mailroom_web.backup backup; then
  start_all; fail "The backup failed. Nothing was changed."; exit 1
fi
BACKUP_FILE="$(ls -1 "$BACKUP_DIR"/mailroom-*.bak 2>/dev/null | sort | tail -n 1)"
[ -n "$BACKUP_FILE" ] || { start_all; fail "No backup file found. Nothing was changed."; exit 1; }

rollback() {
  fail "$1"
  say "Rolling back to the previous version"
  stop_all || true
  git -C "$APP_DIR" -c advice.detachedHead=false checkout -q -f "$OLD_REV"
  $RUN_AS "$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt" || true
  if ! $RUN_AS "$PY" -m mailroom_web.backup restore "$BACKUP_FILE" --force; then
    fail "The database restore failed. The backup is at $BACKUP_FILE. Restore it by hand (docs/OPERATIONS.md)."
    exit 3
  fi
  start_all
  if healthy; then fail "Rolled back to $OLD_REV; Mailroom is running the old version again. The update to $TAG did NOT happen."; exit 1; fi
  fail "Rolled back but Mailroom still does not answer. Look at: journalctl -u mailroom-web -n 50"
  exit 3
}

say "3/6 Check out $TAG"
git -C "$APP_DIR" -c advice.detachedHead=false checkout -q -f "$TAG" || rollback "Could not check out $TAG."

say "4/6 Install"
$RUN_AS "$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt" || rollback "Installing the requirements failed."

say "5/6 Migrate and start"
( cd "$APP_DIR" && $RUN_AS "$APP_DIR/venv/bin/alembic" upgrade head ) || rollback "The database migration failed."
ensure_kek || rollback "Could not create the key file $KEK_FILE."
# Seal rows stored before field encryption (slice 67): batched, resumable, a no-op once done.
( cd "$APP_DIR" && $RUN_AS "$PY" -m mailroom_web.encrypt_existing ) || rollback "Encrypting the stored data failed."
start_all

say "6/6 Health check"
healthy || rollback "Mailroom did not answer after the update."

mkdir -p "$APP_DIR/.state" 2>/dev/null && echo "$TAG" > "$APP_DIR/.state/release" 2>/dev/null || true
say "Updated to $TAG. Backup of the old state: $BACKUP_FILE"
