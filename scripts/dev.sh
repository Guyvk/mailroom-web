#!/usr/bin/env bash
# Run the web app and the sync worker for local development.
# Reads .env if present; otherwise uses throwaway dev values.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -d venv ]; then
  echo "No venv. Create it first:  /Users/guyvk/.local/bin/python3.11 -m venv venv && venv/bin/pip install -r requirements-dev.txt" >&2
  exit 1
fi
if [ -f .env ]; then set -a; . ./.env; set +a; fi
export MAILROOM_SECRET_KEY="${MAILROOM_SECRET_KEY:-dev-only-secret-not-for-production-0123456789}"
export DATABASE_URL="${DATABASE_URL:-sqlite:///./mailroom_web.db}"
export BASE_URL="${BASE_URL:-http://localhost:8000}"
export MAIL_BACKEND="${MAIL_BACKEND:-console}"
# Field encryption (slice 67): a development key derived from the secret, unless a KEK_FILE is set.
[ -n "${KEK_FILE:-}" ] || export ALLOW_DEV_KEK="${ALLOW_DEV_KEK:-1}"
# Seal rows an older version stored in this dev database (a no-op once done). It stops here with a clear message
# if this database was sealed with another key (a different MAILROOM_SECRET_KEY or key file).
if ! venv/bin/python -m mailroom_web.encrypt_existing; then
  echo "This development database cannot be opened with this key. Use the MAILROOM_SECRET_KEY (or KEK_FILE) it was" >&2
  echo "made with, or start a fresh one: DATABASE_URL=sqlite:///./mailroom_web_new.db scripts/dev.sh" >&2
  exit 1
fi
PORT="${PORT:-8000}"

venv/bin/python -m mailroom_web.worker &
WORKER=$!
trap 'kill $WORKER 2>/dev/null || true' EXIT INT TERM

echo "Mailroom (web) on $BASE_URL  - sign-in links are printed below."
venv/bin/uvicorn mailroom_web.app:create_app --factory --reload --port "$PORT"
