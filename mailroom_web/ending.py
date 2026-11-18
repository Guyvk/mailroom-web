"""Ending the service, honestly: 90 days' notice, a final export link, then a dated delete.

The operator presses one button on /admin (and types a confirmation phrase). That writes
`STATE_DIR/ending.json`. The end is a fixed moment: noon UTC on the day after (announcement + 90 days),
so every account gets MORE than 90 days and the whole stated date has started everywhere on earth. The worker then
  1. mails every unlocked account the notice (the date, and where to download their data),
  2. FINAL_EXPORT_DAYS before the end mails each of them a fresh export link (valid 7 days),
  3. at the end deletes every account and everything in it (the same deletion as
     "Disconnect and delete everything"); backups are gone after the usual 30 days.
New accounts are refused while the countdown runs (nobody joins something that is closing).
Until the end the operator can cancel; the worker then tells the people who were notified.

Safety design (this feature deletes accounts):
* every change of the state file happens under a file lock and re-reads the file first, so a cancel
  can never be undone by a worker pass that started earlier, and two admins cannot both announce;
* each mail is recorded the moment it is sent (a restart repeats nothing);
* a mail that fails is retried at most MAX_TRIES times, an hour apart; people who could not be reached are
  counted on the admin page so the operator can tell them by hand;
* the end can never be earlier than NOTICE_DAYS after the announcement, whatever the file says;
* cancelling is refused once the end has passed (deletion may be under way);
* the web routes never read other people's rows: the worker does the mailing and deleting.
Locked (unpaid) accounts get no product mail (CLAUDE.md invariant 13) but are deleted too.

Logs carry counts and ids only. The mails carry a date, a link to the app and a signed export link:
never mail content.
"""

import contextlib
import fcntl
import json
import logging
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from . import export, payments
from .mailer import ConsoleMailer
from .models import User

log = logging.getLogger("mailroom_web.ending")

NOTICE_DAYS = 90
FINAL_EXPORT_DAYS = 7
MAX_TRIES = 3
RETRY_AFTER = timedelta(hours=1)
RUN_EVERY = timedelta(seconds=60)
PHRASE = "END MAILROOM"
_last = {}


class EndingError(Exception):
    """The message is safe to show the operator."""


def _dir(settings):
    return Path(settings.state_dir)


@contextlib.contextmanager
def _locked(settings):
    d = _dir(settings)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / "ending.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load(settings):
    if not settings.state_dir:
        return None
    try:
        data = json.loads((_dir(settings) / "ending.json").read_text())
        return data if isinstance(data, dict) and data.get("end") else None
    except (OSError, ValueError):
        return None


def _save(settings, data):
    d = _dir(settings)
    fd, tmp = tempfile.mkstemp(dir=d, prefix="ending.", suffix=".tmp")
    with os.fdopen(fd, "w") as h:
        json.dump(data, h)
    os.replace(tmp, d / "ending.json")


def end_datetime(state):
    return datetime.fromisoformat(state["end"])


def _end_for(now):
    day = (now + timedelta(days=NOTICE_DAYS)).date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=timezone.utc)


def date_text(state):
    """The stated date: the day the end falls on."""
    return end_datetime(state).strftime("%d %B %Y")


def announce(settings, phrase, now) -> dict:
    """Start the countdown."""
    if not settings.state_dir:
        raise EndingError("STATE_DIR is not set on this server, so the countdown cannot be kept.")
    if settings.mail_backend != "smtp":
        raise EndingError("Mail is not set up (MAIL_BACKEND is not smtp): nobody could be told. Fix that first.")
    if (phrase or "").strip() != PHRASE:
        raise EndingError(f'Type "{PHRASE}" exactly to confirm.')
    with _locked(settings):
        if load(settings):
            raise EndingError("The service is already ending. Cancel that first if it was a mistake.")
        state = {"announced": now.isoformat(), "end": _end_for(now).isoformat(), "notified": [], "final": [],
                 "tries": {}, "gave_up": [], "deleted": False}
        _save(settings, state)
    log.warning("service ending announced end=%s", state["end"][:10])
    return state


def cancel(settings, now) -> int:
    """Stop the countdown. Refused once the end has passed. The worker tells the notified people."""
    if not settings.state_dir:
        raise EndingError("STATE_DIR is not set on this server.")
    with _locked(settings):
        state = load(settings)
        if not state:
            raise EndingError("The service is not ending.")
        if state.get("deleted") or now >= end_datetime(state):
            raise EndingError("The end date has passed and deletion is under way or done. It cannot be cancelled now.")
        # Hand the list of people to tell to the worker, then remove the countdown: one step under the lock.
        pending = {"notified": state.get("notified", []), "told": []}
        d = _dir(settings)
        (d / "ending-cancelled.json").write_text(json.dumps(pending))
        (d / "ending.json").unlink(missing_ok=True)
    log.warning("service ending cancelled to_tell=%d", len(pending["notified"]))
    return len(pending["notified"])


def _send(mailer, to, subject, body) -> bool:
    if isinstance(mailer, ConsoleMailer):
        log.info("ending mail not sent (console mail backend)")
        return False                     # never pretend somebody was told
    try:
        mailer.send(to, subject, body)
        return True
    except Exception as e:
        log.warning("ending mail failed error_type=%s", type(e).__name__)
        return False


def _beat(settings):
    from . import alerts
    alerts.write_heartbeat(settings.state_dir)


def _tell_cancelled(session_factory, settings, mailer):
    """The worker tells the people who were notified that the ending is off."""
    f = _dir(settings) / "ending-cancelled.json"
    try:
        pending = json.loads(f.read_text())
    except (OSError, ValueError):
        return 0
    told = set(pending.get("told", []))
    sent = 0
    for uid in pending.get("notified", []):
        if uid in told:
            continue
        with session_factory() as db:
            user = db.get(User, uid)
            ok = user is not None and payments.is_unlocked(db, settings, user)
            email = user.email if user else None
        if ok and not _send(mailer, email, "Mailroom is not ending after all",
                            "Good news: the end of Mailroom announced earlier is cancelled. Nothing will be "
                            "deleted. Your account carries on as before.\n"):
            continue                                       # tried again on a later pass
        told.add(uid)
        sent += 1
        pending["told"] = sorted(told)
        f.write_text(json.dumps(pending))
        _beat(settings)
    if len(told) >= len(pending.get("notified", [])):
        f.unlink(missing_ok=True)
    return sent


def _try(state, uid, kind, now):
    """May we try to mail this person about `kind` now? Counts attempts; gives up after MAX_TRIES."""
    key = f"{kind}:{uid}"
    rec = state["tries"].get(key, {"n": 0, "at": None})
    if rec["n"] >= MAX_TRIES:
        if uid not in state["gave_up"]:
            state["gave_up"].append(uid)
        return False
    if rec["at"] and now - datetime.fromisoformat(rec["at"]) < RETRY_AFTER:
        return False
    state["tries"][key] = {"n": rec["n"] + 1, "at": now.isoformat()}
    return True


def process(session_factory, settings, secretbox, mailer, now, force=False) -> dict:
    """Run from the worker on every pass; it acts at most once a minute. Cheap when nothing is ending."""
    out = {"notified": 0, "final": 0, "deleted": 0}
    if not settings.state_dir:
        return out
    if not force and _last.get(settings.state_dir) and now - _last[settings.state_dir] < RUN_EVERY:
        return out
    _last[settings.state_dir] = now
    if (_dir(settings) / "ending-cancelled.json").exists():
        _tell_cancelled(session_factory, settings, mailer)
    state = load(settings)
    if not state or state.get("deleted"):
        return out
    end = end_datetime(state)
    # Never earlier than the promised notice, whatever the file says.
    if end - datetime.fromisoformat(state["announced"]) < timedelta(days=NOTICE_DAYS):
        log.warning("ending file refused: notice period too short")
        return out
    with session_factory() as db:
        users = [(u.id, u.email, payments.is_unlocked(db, settings, u))
                 for u in db.scalars(select(User).order_by(User.id))]
    if now < end:
        for uid, email, unlocked in users:
            if not unlocked:
                continue
            for kind in ("notice", "final"):
                if kind == "final" and now < end - timedelta(days=FINAL_EXPORT_DAYS):
                    continue
                with _locked(settings):
                    state = load(settings)                       # a cancel may have happened meanwhile
                    if not state or state.get("deleted"):
                        return out
                    done = state["notified" if kind == "notice" else "final"]
                    if uid in done or not _try(state, uid, kind, now):
                        _save(settings, state)
                        continue
                    if kind == "notice":
                        subject = f"Mailroom is ending on {date_text(state)}"
                        body = (f"Mailroom will stop on {date_text(state)} (after 12:00 UTC), and everything it "
                                "holds about you will be deleted then. Your mail itself stays in your own mailbox.\n\n"
                                f"Until then you can download your data any time: {settings.base_url}/data\n"
                                "A few days before the end we mail you a final download link.\n")
                    else:
                        subject = "Your final Mailroom data export"
                        body = (f"Mailroom ends on {date_text(state)}. Here is your final export (contacts, reminders, "
                                "rules and your conversation list). You will be asked to sign in.\n\n"
                                f"{export.download_url(settings, uid, now)}\n\n"
                                "The link works for 7 days. After the end everything is deleted.\n")
                    if _send(mailer, email, subject, body):
                        done.append(uid)
                        out["notified" if kind == "notice" else "final"] += 1
                    _save(settings, state)                        # recorded at once: a restart repeats nothing
                _beat(settings)
        return out
    # The end has come: delete every account, one at a time, checking the countdown is still on.
    for uid, _email, _unlocked in users:
        with _locked(settings):
            state = load(settings)
            if not state or state.get("deleted"):
                return out
            try:
                from .tenant import TenantScope
                with session_factory() as db:
                    user = db.get(User, uid)
                    if user is not None:
                        TenantScope(db, user, settings, secretbox).delete_everything()
                        out["deleted"] += 1
            except Exception as e:
                log.warning("ending delete failed user=%s error_type=%s", uid, type(e).__name__)
        _beat(settings)
    with _locked(settings):
        state = load(settings)
        if state:
            with session_factory() as db:
                left = db.scalar(select(User.id).limit(1))
            state["deleted"] = left is None
            state["deleted_at"] = now.isoformat()
            _save(settings, state)
    log.warning("service ended deleted=%d", out["deleted"])
    return out
