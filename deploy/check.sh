#!/usr/bin/env bash
# Lists anything still unset or unsafe in the server's settings. Changes nothing, prints no secrets.
#   deploy/check.sh            (run on the server; reads /etc/mailroom/env)
set -uo pipefail
APP_DIR="${APP_DIR:-/opt/mailroom}"
ENV_FILE="${ENV_FILE:-/etc/mailroom/env}"
PY="${PY:-$APP_DIR/venv/bin/python}"
[ -f "$ENV_FILE" ] || { echo "UNSET: $ENV_FILE does not exist (run deploy/setup.sh first)"; exit 1; }
cd "$APP_DIR" 2>/dev/null || { echo "STOP: $APP_DIR not found"; exit 2; }
exec "$PY" -m mailroom_web.check --env-file "$ENV_FILE"
