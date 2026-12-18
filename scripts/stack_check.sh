#!/usr/bin/env bash
# Nightly full-stack check. Runs in the cloud environment with local Postgres binaries only.
#
#   scripts/stack_check.sh
#
# Starts a throwaway Postgres 16, runs `alembic upgrade head`, starts the web app and the
# worker the way the deploy files do, waits for /health, walks the main journey over HTTP
# against fake IMAP/SMTP servers (scripts/stack_journey.py), then stops web and worker and
# runs an encrypted backup plus the restore test. Everything lives in one temp directory
# that is removed at the end. Prints "STACK CHECK OK", or one line
# "STACK CHECK FAILED: <reason>" on stderr and exits 1. Never touches a real server,
# mailbox or customer data; everything is made up and local.
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
PY="${PYTHON:-$ROOT/venv/bin/python}"
[ -x "$PY" ] || PY=$(command -v python3)
BIN=""
for v in 16 15 14; do [ -x "/usr/lib/postgresql/$v/bin/initdb" ] && BIN="/usr/lib/postgresql/$v/bin" && break; done

TMP=$(mktemp -d /tmp/mrstack.XXXXXX) && [ -d "$TMP" ] || { echo "STACK CHECK FAILED: could not make a temp directory" >&2; exit 1; }
PIDS=()
cleanup() {
  for p in "${PIDS[@]:-}"; do [ -n "$p" ] && kill "$p" 2>/dev/null; done
  sleep 1
  for p in "${PIDS[@]:-}"; do [ -n "$p" ] && kill -9 "$p" 2>/dev/null; done
  if [ -n "$BIN" ] && [ -d "$TMP/pg/data" ]; then as_pg "$BIN/pg_ctl" -D "$TMP/pg/data" -m immediate stop >/dev/null 2>&1; fi
  rm -rf "$TMP"
}
trap cleanup EXIT
trap 'exit 143' INT TERM HUP
fail() {
  echo "STACK CHECK FAILED: $1" >&2
  if [ -n "${STACK_DEBUG:-}" ]; then   # developers only: show the tail of every log (may hold made-up mail)
    for f in "$TMP"/*.log; do echo "--- $f" >&2; tail -n 15 "$f" >&2; done
  fi
  exit 1
}
as_pg() { if [ "$(id -u)" = 0 ]; then runuser -u postgres -- "$@"; else "$@"; fi; }
free_port() { "$PY" -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }

[ -n "$BIN" ] || fail "no PostgreSQL 14-16 server binaries found"
command -v openssl >/dev/null || fail "openssl is missing"
command -v pg_dump >/dev/null || fail "pg_dump is missing"

# 1. Postgres (a private cluster in the temp directory)
mkdir -p "$TMP/pg"
if [ "$(id -u)" = 0 ]; then chown postgres "$TMP/pg" 2>/dev/null; fi
chmod 700 "$TMP/pg"; chmod 711 "$TMP"
PGPORT=$(free_port)
as_pg "$BIN/initdb" -D "$TMP/pg/data" -A trust -U mailroom -E UTF8 --locale=C.UTF-8 >"$TMP/initdb.log" 2>&1 || fail "initdb failed"
as_pg "$BIN/pg_ctl" -D "$TMP/pg/data" -w -l "$TMP/pg/log" \
  -o "-p $PGPORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=$TMP/pg -c fsync=off" start \
  >"$TMP/pgstart.log" 2>&1 || fail "Postgres did not start"
psql -h 127.0.0.1 -p "$PGPORT" -U mailroom -d postgres -qc 'CREATE DATABASE mailroom' >/dev/null 2>&1 \
  || fail "could not create the database"

# 2. Settings the way the deploy env file has them (throwaway values)
export DATABASE_URL="postgresql+psycopg://mailroom@127.0.0.1:$PGPORT/mailroom"
export SCHEMA_MANAGED=alembic
export MAILROOM_SECRET_KEY="stack-check-secret-key-0123456789abcdef"
export KEK_FILE="$TMP/kek"                     # a throwaway key file in the temp dir (slice 67)
( umask 077; openssl rand -hex 32 > "$KEK_FILE" ) || fail "could not make a key file"
unset ALLOW_DEV_KEK
WEBPORT=$(free_port)
export BASE_URL="http://127.0.0.1:$WEBPORT"
export MAIL_BACKEND=console
export ALLOW_PRIVATE_HOSTS=1
export UNDO_SECONDS=1
export SYNC_INTERVAL_SECONDS=5
export STATE_DIR="$TMP/state"; mkdir -p "$STATE_DIR"
export BACKUP_DIR="$TMP/backups"; mkdir -p "$BACKUP_DIR"
export BACKUP_PASSPHRASE="stack-check-passphrase-not-secret"
export DEMO_ENABLED=0
export DOMAIN_LOOKUP=0                         # the work-address lookup (a5) never goes to the internet from a check
# Nothing from the caller's environment may reach a real service or change the outcome.
export HEALTH_URL= PAYMENT_REQUIRED=0 OPERATOR_EMAIL= ADMIN_EMAILS= ANTHROPIC_API_KEY= MS_CLIENT_ID= MS_CLIENT_SECRET= SIGNUP_MODE=open
export NO_PROXY=127.0.0.1,localhost no_proxy=127.0.0.1,localhost
unset PGSSLMODE PGSERVICE PGOPTIONS PGPASSWORD OFFSITE_BUCKET OFFSITE_ENDPOINT OFFSITE_KEY OFFSITE_SECRET MAIL_SMTP_HOST CHECKOUT_URL STRIPE_WEBHOOK_SECRET
for v in $(env | grep -E '^(OFFSITE_|REAL_|MAIL_SMTP_)' | cut -d= -f1); do unset "$v"; done

# A certificate for the fake mail servers; trusted through SSL_CERT_FILE (the app verifies TLS as always).
openssl req -x509 -newkey rsa:2048 -nodes -keyout "$TMP/key.pem" -out "$TMP/cert.pem" -days 2 \
  -subj "/CN=localhost" -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" >/dev/null 2>&1 \
  || fail "could not make a test certificate"
export SSL_CERT_FILE="$TMP/cert.pem"

# 3. Migrations, as the web unit's ExecStartPre does
"$PY" -m alembic upgrade head >"$TMP/alembic.log" 2>&1 || fail "alembic upgrade head failed"

# 4. Web and worker, as the systemd units start them
"$PY" -m uvicorn mailroom_web.app:create_app --factory --host 127.0.0.1 --port "$WEBPORT" >"$TMP/web.log" 2>&1 &
PIDS+=($!)
"$PY" -m mailroom_web.worker >"$TMP/worker.log" 2>&1 &
PIDS+=($!)
ok=""
for _ in $(seq 1 40); do
  if curl -fs "$BASE_URL/health" >/dev/null 2>&1; then ok=1; break; fi
  kill -0 "${PIDS[0]}" 2>/dev/null || fail "the web app stopped while starting"
  sleep 0.5
done
[ -n "$ok" ] || fail "/health did not answer within 20 seconds"
kill -0 "${PIDS[1]}" 2>/dev/null || fail "the worker stopped while starting"

# 5. The journey over HTTP
STACK_BASE_URL="$BASE_URL" STACK_WEB_LOG="$TMP/web.log" STACK_CERT="$TMP/cert.pem" STACK_KEY="$TMP/key.pem" \
  "$PY" "$ROOT/scripts/stack_journey.py" >"$TMP/journey.log" 2>&1
rc=$?
if [ $rc -ne 0 ]; then fail "$(tail -n 1 "$TMP/journey.log" | cut -c1-200)"; fi
kill -0 "${PIDS[0]}" 2>/dev/null || fail "the web app died during the journey"
kill -0 "${PIDS[1]}" 2>/dev/null || fail "the worker died during the journey"
grep -qi "traceback" "$TMP/web.log" "$TMP/worker.log" && fail "a traceback appeared in the web or worker log"

# 6. Stop web and worker, then backup and restore test
for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done
for p in "${PIDS[@]}"; do
  for _ in $(seq 1 20); do kill -0 "$p" 2>/dev/null || break; sleep 0.5; done
  kill -9 "$p" 2>/dev/null
done
PIDS=()
"$PY" -m mailroom_web.backup backup >"$TMP/backup.log" 2>&1 || fail "backup failed"
ls "$BACKUP_DIR"/mailroom-*.bak >/dev/null 2>&1 || fail "backup wrote no file"
"$PY" -m mailroom_web.backup verify >"$TMP/verify.log" 2>&1 || fail "restore test failed"
grep -q "'users': 1" "$TMP/verify.log" || fail "the restore test did not find the journey's user in the backup"

echo "STACK CHECK OK"
