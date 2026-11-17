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
export MAILROOM_SECRET_KEY="${MAILROOM_SECRET_KEY:-dev-only-secret-change-me-0123456789}"
export DATABASE_URL="${DATABASE_URL:-sqlite:///./mailroom_web.db}"
export BASE_URL="${BASE_URL:-http://localhost:8000}"
export MAIL_BACKEND="${MAIL_BACKEND:-console}"
PORT="${PORT:-8000}"

venv/bin/python -m mailroom_web.worker &
WORKER=$!
trap 'kill $WORKER 2>/dev/null || true' EXIT INT TERM

echo "Mailroom (web) on $BASE_URL  - sign-in links are printed below."
venv/bin/uvicorn mailroom_web.app:create_app --factory --reload --port "$PORT"
