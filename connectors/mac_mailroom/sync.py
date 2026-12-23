#!/usr/bin/env python3
"""Mailroom (Mac) -> Mailroom web connector. Python standard library only; runs on the owner's Mac.

Reads contacts and opportunities from the Mac app's database READ-ONLY, pushes the rows changed
since the last run to the web app's sync API, and saves the web-side changes it pulls so the Mac
app can apply them later. It never writes to the Mac database and never prints names, addresses or
text: output is counts only.

    python3 sync.py --dry-run        # counts only, no network, nothing saved
    python3 sync.py                  # push, pull, save state

Token: macOS Keychain (`security find-generic-password -s mailroom-web-sync -w`) or env
MAILROOM_WEB_TOKEN. Base URL: env MAILROOM_WEB_URL (default https://app.mailroom.studio).
State: ~/.config/mailroom-web-sync/state.json. Pulled changes: ~/.config/mailroom-web-sync/web-changes.json.
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SOURCE = "mac_mailroom"
DEFAULT_DB = "~/Mailroom/data/mailroom.db"
DEFAULT_URL = "https://app.mailroom.studio"
CONFIG_DIR = "~/.config/mailroom-web-sync"
BATCH = 500
KINDS = {"person", "organisation", "unknown"}
STAGES = {"open", "talking", "waiting", "active", "closed"}
OUTCOMES = {"won", "lost", "not_now"}


class SyncError(Exception):
    """A failure with a message that holds no mail data (safe to print)."""


# --- reading the Mac database: read-only, always -------------------------------------------
def open_readonly(path):
    p = Path(path).expanduser()
    if not p.is_file():
        raise SyncError("The Mac database was not found.")
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    conn.row_factory = sqlite3.Row
    return conn


def snapshot(path, into):
    """A private copy of the Mac database (and its write-ahead files, if any) to read from, so that
    reading never creates or touches a file next to the real database."""
    src = Path(path).expanduser()
    if not src.is_file():
        raise SyncError("The Mac database was not found.")
    dst = Path(into) / "mailroom.db"
    for suffix in ("", "-wal", "-shm"):
        part = Path(str(src) + suffix)
        if part.is_file():
            shutil.copyfile(part, str(dst) + suffix)
    # The Mac database is in write-ahead mode, and the SQLite in macOS's own Python cannot open such a
    # file read-only once its -wal and -shm are gone (they go when the Mac app closes its last
    # connection): "unable to open database file". So take the COPY out of that mode; the original is
    # never opened.
    conn = sqlite3.connect(str(dst))
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
    finally:
        conn.close()
    return dst


def _list(text):
    """A JSON-in-TEXT list column as a list of strings (empty on anything else)."""
    try:
        v = json.loads(text) if text else []
    except (TypeError, ValueError):
        return []
    return [str(x) for x in v if isinstance(x, (str, int, float))] if isinstance(v, list) else []


def _s(v, n):
    return ("" if v is None else str(v)).strip()[:n]


def map_contact(r):
    kind = _s(r["kind"], 20)
    return {"external_id": _s(r["id"], 100), "name": _s(r["display_name"], 320),
            "kind": kind if kind in KINDS else "unknown", "email": _s(r["email"], 320),
            "other_emails": [_s(e, 320) for e in _list(r["alternate_emails"])][:20],
            "organisation": _s(r["company"], 320), "job_title": _s(r["job_title"], 200),
            "phone": _s(r["phone"], 100), "links": [_s(x, 300) for x in _list(r["links"])][:20],
            "location": _s(r["location"], 200), "tags": [_s(t, 40) for t in _list(r["email_tags"])][:30],
            "notes": _s(r["notes"], 10000), "follow_up": _s(r["follow_up"], 2000),
            "first_contact": _s(r["first_seen_iso"], 40) or None,
            "last_contact": _s(r["last_seen_iso"], 40) or None}


def map_opportunity(r):
    stage, outcome = _s(r["stage"], 20), _s(r["outcome"], 20)
    try:
        rank = float(r["rank"]) if r["rank"] is not None else None
    except (TypeError, ValueError):
        rank = None
    return {"external_id": _s(r["id"], 100), "contact_external_id": _s(r["contact_id"], 100) or None,
            "title": _s(r["title"], 300) or "(untitled)", "organisation": _s(r["organisation"], 320),
            "notes": _s(r["notes"], 10000), "next_step": _s(r["next_step"], 500),
            "due": _s(r["due"], 10), "stage": stage if stage in STAGES else "open",
            "outcome": outcome if (outcome in OUTCOMES and stage == "closed") else "",
            "rank": rank, "archived": bool(r["archived_at"]), "closed": _s(r["closed_at"], 40) or None}


def read_changed(conn, state):
    """(contacts, opportunities, new marks): only rows changed since the last successful run."""
    c_since, o_since = state.get("contacts_since", ""), state.get("opps_since", "")
    crows = conn.execute("SELECT * FROM contacts WHERE updated_at > ? ORDER BY updated_at, id", (c_since,)).fetchall()
    orows = conn.execute("SELECT * FROM opportunities WHERE updated_at > ? ORDER BY updated_at, id", (o_since,)).fetchall()
    marks = {"contacts_since": max([c_since] + [r["updated_at"] for r in crows]),
             "opps_since": max([o_since] + [r["updated_at"] for r in orows])}
    return [map_contact(r) for r in crows], [map_opportunity(r) for r in orows], marks


def _whole_links(links):
    """The intake form cuts a map link at its comma ("...ll=37.7", "-8.6&q=..."): put it back together."""
    out = []
    for x in links or []:
        if out and "maps.apple.com" in out[-1] and not str(x).startswith("http"):
            out[-1] += "," + str(x)
        else:
            out.append(str(x))
    return out


def map_waiting(key, p):
    """A contact still waiting for Apply on the Mac, in the shape map_contact gives."""
    phone = p.get("phone") or ""
    row = {"id": key, "kind": p.get("kind"), "display_name": p.get("display_name"), "email": p.get("email"),
           "alternate_emails": json.dumps(p.get("alternate_emails") or []), "company": p.get("company"),
           "job_title": p.get("job_title"), "phone": ", ".join(phone) if isinstance(phone, list) else phone,
           "links": json.dumps(_whole_links(p.get("links"))), "location": p.get("location"),
           "email_tags": json.dumps([p["discipline"]] if p.get("discipline") else []),
           "notes": p.get("notes"), "follow_up": p.get("follow_up"),
           "first_seen_iso": p.get("first_seen"), "last_seen_iso": p.get("last_seen")}
    return map_contact(row)


def read_waiting(conn, state, web_edited=()):
    """(contacts, their opportunities, new marks) for contacts added on the Mac but not applied yet.
    The Mac page shows them, so the web must have them too. Each is sent once, and again only if its
    content changes (the Mac re-stamps updated_at without changes). Their opportunities go along again
    so they find their contact, except the ones edited on the web: those stay as they are there."""
    sent = dict(state.get("waiting_sent", {}))
    contacts, opps = [], []
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'pending'").fetchone():
        return contacts, opps, sent
    for r in conn.execute("SELECT key, payload FROM pending WHERE kind = 'added' ORDER BY key").fetchall():
        if conn.execute("SELECT 1 FROM contacts WHERE id = ?", (r["key"],)).fetchone():
            continue
        try:
            c = map_waiting(r["key"], json.loads(r["payload"]))
        except (TypeError, ValueError, AttributeError):
            continue
        mark = hashlib.sha256(json.dumps(c, sort_keys=True).encode()).hexdigest()
        if sent.get(r["key"]) == mark:
            continue
        if r["key"] not in sent:
            opps += [map_opportunity(o) for o in conn.execute(
                "SELECT * FROM opportunities WHERE contact_id = ?", (r["key"],)).fetchall() if o["id"] not in web_edited]
        sent[r["key"]] = mark
        contacts.append(c)
    return contacts, opps, sent


# --- state, token, network ------------------------------------------------------------------
def load_json(path, default):
    try:
        return json.loads(Path(path).expanduser().read_text())
    except (OSError, ValueError):
        return default


def save_json(path, data):
    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)     # private from the first byte
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(data, indent=1))
    tmp.replace(p)


def get_token(env=os.environ):
    tok = env.get("MAILROOM_WEB_TOKEN", "").strip()
    if tok:
        return tok
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", "mailroom-web-sync", "-w"],
                             capture_output=True, text=True, timeout=15)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    raise SyncError("No token. Put it in the Keychain (service mailroom-web-sync) or in MAILROOM_WEB_TOKEN.")


def check_url(url):
    u = urllib.parse.urlparse(url)
    if u.scheme == "https" or (u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")):
        return url.rstrip("/")
    raise SyncError("The web address must start with https://.")


def call(base, token, method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method=method, headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/json", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raise SyncError(f"The web app answered {e.code}.") from None
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SyncError(f"Could not reach the web app ({type(e).__name__}).") from None


def merge_changes(old, new):
    """Keep every web change until the Mac app applies it; a newer change to the same record wins."""
    out = {"cursor": new.get("cursor") or old.get("cursor", ""), "contacts": [], "opportunities": []}
    for kind in ("contacts", "opportunities"):
        seen = {}
        for rec in list(old.get(kind, [])) + list(new.get(kind, [])):
            seen[rec.get("id")] = rec
        out[kind] = list(seen.values())
    return out


def run(args, env=os.environ):
    state_path = Path(args.state).expanduser()
    state = load_json(state_path, {})
    with tempfile.TemporaryDirectory() as tmp:
        os.chmod(tmp, 0o700)
        conn = open_readonly(snapshot(args.db, tmp))
        try:
            contacts, opps, marks = read_changed(conn, state)
            edited = {o.get("external_id") for o in load_json(args.changes, {}).get("opportunities", [])}
            w_contacts, w_opps, marks["waiting_sent"] = read_waiting(conn, state, edited)
            contacts += w_contacts
            have = {o["external_id"] for o in opps}
            opps += [o for o in w_opps if o["external_id"] not in have]
        finally:
            conn.close()
    if args.dry_run:
        print(f"dry run: {len(contacts)} contacts and {len(opps)} opportunities would be pushed; nothing sent or saved")
        return 0
    base, token = check_url(args.url), get_token(env)
    totals = {}
    batches = ([{"contacts": contacts[i:i + BATCH], "opportunities": []} for i in range(0, len(contacts), BATCH)]
               + [{"contacts": [], "opportunities": opps[i:i + BATCH]} for i in range(0, len(opps), BATCH)])
    for part in batches:                               # every contact goes first, so projects find theirs
        res = call(base, token, "POST", "/api/v1/sync/push", {"source": SOURCE, **part})
        for k, v in res.items():
            totals[k] = totals.get(k, 0) + v
    state.update(marks)
    save_json(state_path, state)                       # marks move only after every batch went through
    pulled = call(base, token, "GET", "/api/v1/sync/changes?" + urllib.parse.urlencode(
        {"source": SOURCE, "since": state.get("web_cursor", "")}))
    changes_path = Path(args.changes).expanduser()
    save_json(changes_path, merge_changes(load_json(changes_path, {}), pulled))
    state["web_cursor"] = pulled.get("cursor", state.get("web_cursor", ""))
    save_json(state_path, state)
    print("pushed " + (", ".join(f"{k}={v}" for k, v in sorted(totals.items())) or "nothing")
          + f"; pulled {len(pulled.get('contacts', []))} contacts and {len(pulled.get('opportunities', []))} opportunities")
    return 0


def main(argv=None, env=os.environ):
    cfg = CONFIG_DIR
    ap = argparse.ArgumentParser(description="Push Mailroom (Mac) contacts and opportunities to Mailroom web.")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--state", default=f"{cfg}/state.json")
    ap.add_argument("--changes", default=f"{cfg}/web-changes.json")
    ap.add_argument("--url", default=env.get("MAILROOM_WEB_URL", DEFAULT_URL))
    ap.add_argument("--dry-run", action="store_true", help="print counts only; no network, nothing saved")
    args = ap.parse_args(argv)
    try:
        return run(args, env)
    except SyncError as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
