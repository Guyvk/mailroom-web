#!/usr/bin/env bash
# Run this on the Mac BEFORE every rebuild of the sales site (python3 docs/site/build.py).
# It downloads what Guy changed in the browser editor (mailroom.studio/edit) into docs/site/live-edits/,
# so the rebuild keeps his edits. It also fetches a replaced share picture (og.png) and uploaded
# pictures, so the next upload does not put the old ones back. It only reads from the server.
#
# ~/.ftp-mailroom is a curl config file (never committed), for example:
#   url = "ftp://HOST/"
#   user = "USER:PASSWORD"
# The FTP root holds public_html/ and private/ side by side.
set -euo pipefail

CONF="$HOME/.ftp-mailroom"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/live-edits"
SITE="$HERE/../../site"
[ -f "$CONF" ] || { echo "Missing $CONF (see the top of this script)"; exit 1; }

# Larger files arrive empty without TLS 1.2 only (the host's FTP server).
CURL=(curl --silent --show-error --fail --ssl-reqd --tlsv1.2 --tls-max 1.2 --config "$CONF")
BASE="$(sed -n 's/^url *= *"\(.*\)"/\1/p' "$CONF" | head -1)"
BASE="${BASE%/}"
[ -n "$BASE" ] || { echo "No url = \"ftp://...\" line in $CONF"; exit 1; }

mkdir -p "$OUT"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

# 1. The edits: private/edits/<page>.json
if listing="$("${CURL[@]}" --list-only "$BASE/private/edits/" 2>/dev/null)"; then
  n=0
  while IFS= read -r f; do
    f="${f%$'\r'}"
    case "$f" in
      *.json) ;;
      *) continue ;;
    esac
    case "$f" in */*|*..*) continue ;; esac
    "${CURL[@]}" -o "$tmp/$f" "$BASE/private/edits/$f"
    if python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d, dict)' "$tmp/$f" 2>/dev/null; then
      mv "$tmp/$f" "$OUT/$f"; n=$((n+1))
    else
      echo "Skipped $f: it did not arrive complete (empty or not JSON). Run again."
    fi
  done <<<"$listing"
  echo "Edits downloaded: $n file(s) into docs/site/live-edits/"
else
  echo "No edits on the server yet (private/edits/ is empty or missing)."
fi

# 2. A replaced share picture and uploaded pictures (only when they arrive complete)
if "${CURL[@]}" -o "$tmp/og.png" "$BASE/public_html/og.png" 2>/dev/null \
   && [ "$(head -c 8 "$tmp/og.png" | od -An -tx1 | tr -d ' \n')" = "89504e470d0a1a0a" ]; then
  cp "$tmp/og.png" "$SITE/og.png"; echo "Share picture: current one downloaded."
fi
if ul="$("${CURL[@]}" --list-only "$BASE/public_html/img/uploads/" 2>/dev/null)"; then
  mkdir -p "$SITE/img/uploads"
  while IFS= read -r f; do
    f="${f%$'\r'}"
    case "$f" in *.jpg|*.png|*.webp|*.gif) ;; *) continue ;; esac
    case "$f" in */*|*..*) continue ;; esac
    [ -s "$SITE/img/uploads/$f" ] || { "${CURL[@]}" -o "$tmp/$f" "$BASE/public_html/img/uploads/$f" && [ -s "$tmp/$f" ] && mv "$tmp/$f" "$SITE/img/uploads/$f"; }
  done <<<"$ul"
fi
echo "Done. Now run: python3 docs/site/build.py"
