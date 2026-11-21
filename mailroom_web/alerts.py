"""Operator alerts: the app watching over itself.

Every alert is a named problem with two states, open and cleared, kept in a small
JSON file (`STATE_DIR/alerts.json`, private, replaced atomically). One mail to
`OPERATOR_EMAIL` when a problem opens, one when it clears; nothing in between, so
a problem that lasts a week is still two mails. A mail that could not be sent is
retried on the next check (the state only changes after a send worked). With no
`OPERATOR_EMAIL` the same transitions are written to the log instead.

Checks (all with injectable fakes in tests):
  web         /health does not answer (3 checks in a row), checked by the worker
  heartbeat   the worker has not written its heartbeat for 10 minutes; checked by a
              separate timer (`python -m mailroom_web.alerts watchdog`) so it still
              works when the worker is the thing that died
  backup      the last backup or restore test failed, or the last good one is old
  disk        a disk is over 80% full
  tls         the web certificate expires within 14 days
  webhook     the payment webhook rejected 5 or more calls in the last hour
              (status written by the web process: `record_webhook_failure`)
Mailbox sync problems are handled in notify.py. A weekly mail on Monday 08:00
Lisbon says "all fine" or lists what is open, with the three measures as counts.

Content rule: alerts hold problem names, counts, percentages and dates. Never a
subject, a name, an address or a message. Logs the same.
"""

import contextlib
import fcntl
import json
import logging
import os
import shutil
import ssl
import socket
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

log = logging.getLogger("mailroom_web.alerts")

HEARTBEAT_MAX_AGE = timedelta(minutes=10)
BACKUP_MAX_AGE = timedelta(hours=36)
DISK_LIMIT_PERCENT = 80
TLS_DAYS = 14
WEBHOOK_LIMIT, WEBHOOK_WINDOW = 5, timedelta(hours=1)
HEALTH_FAILS_NEEDED = 3
RUN_EVERY = timedelta(seconds=60)
WEEKLY_ZONE, WEEKLY_HOUR = "Europe/Lisbon", 8

TITLES = {
    "web": "the web app is not answering",
    "heartbeat": "the sync worker has stopped",
    "backup": "the nightly backup or restore test is failing",
    "offsite": "the off-server backup copy is failing or old",
    "drill": "the monthly restore drill from the off-server copy is failing or overdue",
    "disk": "the disk is almost full",
    "tls": "the web certificate is about to expire",
    "webhook": "payment webhook calls are being rejected",
    "unsealed": "stored data is not all encrypted yet",
}


# --- state -----------------------------------------------------------------------------

def _path(state_dir, name):
    return Path(state_dir) / name


def load_state(state_dir) -> dict:
    try:
        data = json.loads(_path(state_dir, "alerts.json").read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state_dir, state) -> None:
    d = Path(state_dir)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="alerts.", suffix=".tmp")
    with os.fdopen(fd, "w") as f:                      # mkstemp files are private (0600)
        json.dump(state, f)
    os.replace(tmp, _path(state_dir, "alerts.json"))


def write_heartbeat(state_dir, now=None) -> None:
    now = now or datetime.now(timezone.utc)
    try:
        Path(state_dir).mkdir(parents=True, exist_ok=True)
        _path(state_dir, "heartbeat").write_text(now.isoformat())
    except OSError as e:
        log.warning("heartbeat not written error_type=%s", type(e).__name__)


def read_heartbeat(state_dir):
    try:
        return datetime.fromisoformat(_path(state_dir, "heartbeat").read_text().strip())
    except (OSError, ValueError):
        return None


def record_webhook_failure(state_dir, now=None) -> None:
    """Called by the web process when the payment webhook rejects a call. Only a time is kept."""
    if not state_dir:
        return
    now = now or datetime.now(timezone.utc)
    try:
        p = _path(state_dir, "webhook-failures")
        p.parent.mkdir(parents=True, exist_ok=True)
        old = _recent_times(p, now)[-49:]
        p.write_text("\n".join(str(int(t.timestamp())) for t in old + [now]))
    except OSError as e:
        log.warning("webhook failure not recorded error_type=%s", type(e).__name__)


def _recent_times(path, now):
    try:
        lines = path.read_text().split()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            t = datetime.fromtimestamp(int(line), timezone.utc)
        except (ValueError, OverflowError, OSError):
            continue
        if now - t <= WEBHOOK_WINDOW:
            out.append(t)
    return out


# --- the alerter: open / cleared, one mail each --------------------------------------------

@contextlib.contextmanager
def locked(state_dir):
    """One alert pass at a time across processes (the worker and the watchdog timer)."""
    try:
        Path(state_dir).mkdir(parents=True, exist_ok=True)
        f = open(_path(state_dir, "alerts.lock"), "a")
    except OSError:
        yield
        return
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        f.close()


class Alerter:
    def __init__(self, state_dir, mailer, operator_email=""):
        self.state_dir, self.mailer, self.to = state_dir, mailer, operator_email
        self.state = load_state(state_dir)
        self.state.setdefault("open", {})
        self.dirty = False

    def _send(self, subject, body) -> bool:
        if not self.to:
            log.warning("operator alert (no OPERATOR_EMAIL): %s", subject)
            return True
        try:
            self.mailer.send(self.to, subject, body + "\n-- Mailroom (automatic message, no mail content)\n")
            return True
        except Exception as e:
            log.warning("operator alert mail failed error_type=%s", type(e).__name__)
            return False

    def set(self, name, problem, now):
        """problem: a short plain sentence (counts only) or None when all is well."""
        opened = self.state["open"]
        if (problem and name not in opened) or (not problem and name in opened):
            try:
                save_state(self.state_dir, self.state)       # if the state cannot be kept, a mail would repeat every minute
            except OSError as e:
                log.warning("alert state not writable, not mailing error_type=%s", type(e).__name__)
                return
        if problem and name not in opened:
            if self._send(f"Mailroom problem: {TITLES[name]}", f"{problem}\nSince {now:%d %b %Y %H:%M} UTC."):
                opened[name] = {"since": now.isoformat(), "text": problem}
                self.dirty = True
        elif problem:
            if opened[name].get("text") != problem:        # same problem, new numbers: no new mail
                opened[name]["text"] = problem
                self.dirty = True
        elif name in opened:
            if self._send(f"Mailroom cleared: {TITLES[name]}", "It is working again."):
                del opened[name]
                self.dirty = True

    def open_problems(self):
        return {k: v.get("text", "") for k, v in self.state["open"].items()}

    def save(self):
        if self.dirty:
            try:
                save_state(self.state_dir, self.state)
            except OSError as e:
                log.warning("alert state not saved error_type=%s", type(e).__name__)
            self.dirty = False


# --- the checks ---------------------------------------------------------------------------

def fetch_health(url, timeout=10) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:        # operator-configured address
            return r.status == 200 and b'"ok"' in r.read(1000)
    except Exception:
        return False


def cert_expiry(host, port=443, timeout=10):
    ctx = ssl.create_default_context()
    with socket.create_connection((host, port), timeout=timeout) as s:
        with ctx.wrap_socket(s, server_hostname=host) as t:
            not_after = t.getpeercert()["notAfter"]
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(not_after), timezone.utc)


def disk_percent(path) -> int:
    u = shutil.disk_usage(path)
    return round(100 * u.used / u.total) if u.total else 0


def check_heartbeat(al, settings, now):
    beat = read_heartbeat(settings.state_dir)
    if beat is None:
        return          # never started yet: nothing to compare (a fresh install is not an outage)
    age = now - beat
    al.set("heartbeat", (f"The sync worker has not reported for {int(age.total_seconds() // 60)} minutes."
                         if age > HEARTBEAT_MAX_AGE else None), now)


def check_web(al, settings, now, fetch):
    fails = al.state.get("health_fails", 0)
    fails = 0 if fetch(settings.health_url or settings.base_url + "/health") else fails + 1
    if fails != al.state.get("health_fails", 0):
        al.state["health_fails"] = fails
        al.dirty = True
    al.set("web", f"The web app has not answered its health check {fails} times in a row." if fails >= HEALTH_FAILS_NEEDED else None, now)


def check_backup(al, settings, now):
    if not settings.backup_dir:
        return
    d = Path(settings.backup_dir)
    try:
        status = json.loads((d / "status.json").read_text())
    except (OSError, ValueError):
        status = {}
    problem = None
    if status.get("ok") is False:
        problem = f"The last {status.get('kind', 'backup')} failed ({str(status.get('error_class', 'error'))[:40]})."
    else:
        newest = None
        try:
            from .backup import list_backups
            found = list_backups(d)
            newest = found[-1][0] if found else None
        except OSError:
            pass
        if newest is not None and now - newest > BACKUP_MAX_AGE:
            problem = f"The newest backup is {(now - newest).days} days old."
        elif newest is None and (d / "status.json").exists():
            problem = "There is no backup."
    al.set("backup", problem, now)


DRILL_MAX_AGE = timedelta(days=40)           # monthly drill, plus slack


def _read_status(directory, name):
    try:
        return json.loads((Path(directory) / name).read_text())
    except (OSError, ValueError):
        return {}


def _age(status, now):
    try:
        return now - datetime.fromisoformat(status["at"])
    except (KeyError, ValueError, TypeError):
        return None


def check_offsite(al, settings, now):
    """Only when off-server storage is set up: the nightly copy and the monthly drill."""
    if not (settings.offsite_on and settings.backup_dir):
        al.set("offsite", None, now)
        al.set("drill", None, now)
        return
    if "offsite_since" not in al.state:
        al.state["offsite_since"] = now.isoformat()
        al.dirty = True
    since = al.state["offsite_since"]
    started = datetime.fromisoformat(since)
    up = _read_status(settings.backup_dir, "offsite-status.json")
    age = _age(up, now)
    problem = None
    if up.get("ok") is False:
        problem = f"The last copy to the off-server storage failed ({str(up.get('error_class', 'error'))[:40]})."
    elif (age is None and now - started > BACKUP_MAX_AGE) or (age is not None and age > BACKUP_MAX_AGE):
        problem = "No successful copy to the off-server storage in the last 36 hours."
    al.set("offsite", problem, now)
    dr = _read_status(settings.backup_dir, "drill-status.json")
    dage = _age(dr, now)
    problem = None
    if dr.get("ok") is False:
        problem = f"The last restore drill failed ({str(dr.get('error_class', 'error'))[:40]})."
    elif (dage is None and now - started > DRILL_MAX_AGE) or (dage is not None and dage > DRILL_MAX_AGE):
        problem = "No successful restore drill in the last 40 days."
    al.set("drill", problem, now)


def check_disk(al, settings, now, usage=disk_percent):
    worst = 0
    for p in {"/", settings.state_dir or "/", settings.backup_dir or "/"}:
        try:
            worst = max(worst, usage(p))
        except OSError:
            continue
    al.set("disk", f"A disk is {worst}% full." if worst > DISK_LIMIT_PERCENT else None, now)


def check_tls(al, settings, now, expiry=cert_expiry):
    u = urlparse(settings.base_url)
    if u.scheme != "https" or not u.hostname:
        return
    try:
        left = (expiry(u.hostname, u.port or 443) - now).days
    except Exception as e:
        left = None
        log.warning("tls check failed error_type=%s", type(e).__name__)
        al.set("tls", f"The certificate could not be checked ({type(e).__name__}).", now)
        return
    al.set("tls", f"The certificate expires in {left} days." if left < TLS_DAYS else None, now)


def check_webhook(al, settings, now):
    n = len(_recent_times(_path(settings.state_dir, "webhook-failures"), now))
    al.set("webhook", f"The payment webhook rejected {n} calls in the last hour." if n >= WEBHOOK_LIMIT else None, now)


def run_checks(settings, mailer, now, *, fetch=fetch_health, expiry=cert_expiry,
               usage=disk_percent, force=False, only=None, _last={}):
    """The worker calls this every pass; it runs at most once a minute. Returns the Alerter or None."""
    if not settings.state_dir:
        return None
    if not force and _last.get("t") and now - _last["t"] < RUN_EVERY:
        return None
    _last["t"] = now
    with locked(settings.state_dir):
        return _run_locked(settings, mailer, now, fetch, expiry, usage, only)


def _run_locked(settings, mailer, now, fetch, expiry, usage, only):
    al = Alerter(settings.state_dir, mailer, settings.operator_email)
    steps = {
        "heartbeat": lambda: check_heartbeat(al, settings, now),
        "web": lambda: check_web(al, settings, now, fetch),
        "backup": lambda: check_backup(al, settings, now),
        "offsite": lambda: check_offsite(al, settings, now),
        "disk": lambda: check_disk(al, settings, now, usage),
        "tls": lambda: check_tls(al, settings, now, expiry),
        "webhook": lambda: check_webhook(al, settings, now),
    }
    for name, step in steps.items():
        if only and name not in only:
            continue
        try:
            step()
        except Exception as e:
            log.warning("alert check failed check=%s error_type=%s", name, type(e).__name__)
    al.save()
    return al


def report_unsealed(settings, mailer, count, now):
    """Slice 67: rows stored before field encryption that are still plain (a count only). Opens a problem (one mail)
    while any are left and clears it when none are; the Monday mail lists it while it is open."""
    if not settings.state_dir:
        return
    with locked(settings.state_dir):
        al = Alerter(settings.state_dir, mailer, settings.operator_email)
        al.set("unsealed", (f"{count} stored rows are still plain. Stop Mailroom and run: "
                            "python -m mailroom_web.encrypt_existing (docs/OPERATIONS.md).") if count else None, now)
        al.save()


# --- the weekly mail ----------------------------------------------------------------------

def measure_counts(data) -> dict:
    users = data["users"]
    third = [u["third_week_days"] for u in users if u["third_week_days"] is not None]
    mins = [u["minutes_to_first_today"] for u in users if u["minutes_to_first_today"] is not None]
    waits = [u["oldest_waiting_days"] for u in users if u["oldest_waiting_days"] is not None]
    return {
        "users": data["counts"]["users"],
        "mailboxes": data["counts"]["mailboxes"],
        "mailboxes_failing": data["counts"]["mailboxes_failing"],
        "third_week_users": len(third), "third_week_3plus_days": sum(1 for d in third if d >= 3),
        "waiting_users": len(waits), "waiting_over_7_days": sum(1 for d in waits if d > 7),
        "first_today_users": len(mins), "first_today_within_10_min": sum(1 for m in mins if m <= 10),
    }


def weekly_due(state, now) -> bool:
    local = now.astimezone(ZoneInfo(WEEKLY_ZONE))
    today = local.strftime("%Y-%m-%d")
    return (local.weekday() == 0 and local.hour >= WEEKLY_HOUR and local.hour < WEEKLY_HOUR + 6
            and state.get("weekly") != today)


_weekly_try = {}


def send_weekly(session_factory, settings, secretbox, mailer, now, al=None) -> bool:
    """Monday 08:00 Lisbon (and up to six hours late). Returns True when it was sent."""
    if not settings.state_dir:
        return False
    if al is None:
        last = _weekly_try.get(settings.state_dir)
        if last is not None and now - last < timedelta(minutes=15):
            return False                                  # a failing send is retried every 15 minutes, not every pass
        with locked(settings.state_dir):
            return send_weekly(session_factory, settings, secretbox, mailer, now,
                               al=Alerter(settings.state_dir, mailer, settings.operator_email))
    if not weekly_due(al.state, now):
        return False
    _weekly_try[settings.state_dir] = now
    from . import admin, payments
    from .models import User
    from sqlalchemy import select
    with session_factory() as db:          # "oldest waiting" is worked out per user by their own job (slice 67)
        uids = set(db.scalars(select(User.id).where(User.is_demo.is_(False)))) - set(payments.locked_user_ids(db, settings))
    admin.measure(session_factory, settings, secretbox, uids, now)
    with session_factory() as db:
        counts = measure_counts(admin.collect(db, settings, secretbox, now))
    problems = al.open_problems()
    lines = ["All fine. Nothing needs you this week." if not problems else
             "Open problems:\n" + "\n".join(f"- {TITLES.get(k, k)}: {v}" for k, v in problems.items()),
             "",
             "The numbers:",
             f"- People with an account: {counts['users']}; mailboxes: {counts['mailboxes']} ({counts['mailboxes_failing']} failing)",
             f"- Opened on 3 or more days in their third week: {counts['third_week_3plus_days']} of {counts['third_week_users']}",
             f"- Oldest waiting item over 7 days old: {counts['waiting_over_7_days']} of {counts['waiting_users']}",
             f"- First Today screen within 10 minutes of signing up: {counts['first_today_within_10_min']} of {counts['first_today_users']}"]
    if al._send("Mailroom weekly: " + ("all fine" if not problems else f"{len(problems)} open"), "\n".join(lines)):
        al.state["weekly"] = now.astimezone(ZoneInfo(WEEKLY_ZONE)).strftime("%Y-%m-%d")
        al.dirty = True
        al.save()
        return True
    return False


# --- the watchdog (separate tiny timer) -----------------------------------------------------

def main(argv=None):
    import sys
    from .config import load_settings
    from .mailer import make_mailer
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if (argv or sys.argv[1:2]) != ["watchdog"]:
        print("usage: python -m mailroom_web.alerts watchdog", file=sys.stderr)
        return 2
    settings = load_settings()
    run_checks(settings, make_mailer(settings), datetime.now(timezone.utc), force=True, only={"heartbeat"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
