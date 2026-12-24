"""Ending the service, honestly: 90 days' notice, a final export link, then a dated delete.

The operator presses one button on /admin (and types a confirmation phrase). That writes
`STATE_DIR/ending.json`. The planned end is noon UTC on the day after (announcement + 90 days), so every
account gets MORE than 90 days and the whole stated date has begun everywhere on earth.

The promise is kept PER PERSON, not just for the announcement:
  * an unlocked account is mailed a notice naming its own end: the planned end, or, for someone who could not be
    told until later (mail was down, the worker was down, an account unlocked during the countdown), 90+ days
    after the day they were actually told. Nobody is deleted before their own end;
  * an unlocked account that was never told is never deleted (unless ten delivery attempts, spread over more than
    a week, all failed and the planned end has passed: the admin page lists those people so the operator tells them
    some other way);
  * FINAL_EXPORT_DAYS before a person's end they get a fresh export link (valid 7 days);
  * at a person's end their account and everything in it is deleted (the same deletion as
    "Disconnect and delete everything"); backups are gone after the usual 30 days.
Locked (unpaid) accounts get no product mail (CLAUDE.md invariant 13); they are deleted at the planned end.
New accounts are refused while the countdown runs (admins excepted, so a second admin can still cancel).
Until the planned end the operator can cancel; the worker then tells the people who were notified.

Safety design (this feature deletes accounts):
* every change of the state file happens under a file lock and re-reads the file first, so a cancel
  can never be undone by a worker pass that started earlier, and two admins cannot both announce;
* each mail is recorded the moment it is sent (a restart repeats nothing);
* a failing address is retried an hour apart three times, then once a day; it is counted on the admin page;
* cancelling is refused once the planned end has passed (deletion may be under way);
* the web routes never read other people's rows: the worker does the mailing and deleting.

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
FAST_TRIES = 3                     # an hour apart; after that once a day
GIVE_UP_AFTER = 10                 # tries (over more than a week) before an unreachable person may be deleted
CANCEL_TRIES = 3
RETRY_FAST, RETRY_SLOW = timedelta(hours=1), timedelta(hours=24)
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
    with open(d / "ending.gate", "a") as gate, open(d / "ending.lock", "a") as f:
        # flock is not first come, first served: the worker, which lets go and takes the lock again for every mail,
        # could overtake a Cancel that was already waiting and mail more people. So everyone queues at the gate
        # first and keeps it until they have the lock: a waiting Cancel is next.
        fcntl.flock(gate, fcntl.LOCK_EX)
        fcntl.flock(f, fcntl.LOCK_EX)
        fcntl.flock(gate, fcntl.LOCK_UN)
        yield


def _atomic_write(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    with os.fdopen(fd, "w") as h:
        json.dump(data, h)
    os.replace(tmp, path)


def load(settings):
    if not settings.state_dir:
        return None
    try:
        data = json.loads((_dir(settings) / "ending.json").read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("end") or not isinstance(data.get("notified"), dict):
        return None
    try:
        if end_datetime(data).tzinfo is None or datetime.fromisoformat(data["announced"]).tzinfo is None:
            return None
    except (KeyError, ValueError, TypeError):
        return None
    data.setdefault("final", [])
    data.setdefault("tries", {})
    return data


def _save(settings, data):
    _atomic_write(_dir(settings) / "ending.json", data)


def end_datetime(state):
    return datetime.fromisoformat(state["end"])


def _end_for(when):
    day = (when + timedelta(days=NOTICE_DAYS)).date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=timezone.utc)


def user_end(state, uid):
    """This person's own end: the planned end, or 90+ days after they were told, whichever is later."""
    told = state["notified"].get(str(uid))
    end = end_datetime(state)
    return max(end, _end_for(datetime.fromisoformat(told))) if told else end


def date_text(state, uid=None, now=None):
    end = user_end(state, uid) if uid is not None and str(uid) in state["notified"] else end_datetime(state)
    if now is not None and (uid is None or str(uid) not in state["notified"]):
        end = max(end, _end_for(now))
    return end.strftime("%d %B %Y")


def unreached(state):
    """Ids of people a mail has failed for at least FAST_TRIES times and who still have not received it."""
    out = set()
    for key, rec in state["tries"].items():
        kind, _, uid = key.partition(":")
        if rec["n"] >= FAST_TRIES and (uid not in state["notified"] if kind == "notice" else int(uid) not in state["final"]):
            out.add(int(uid))
    return sorted(out)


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
        (_dir(settings) / "ending-cancelled.json").unlink(missing_ok=True)       # no stale "cancelled" mails
        state = {"announced": now.isoformat(), "end": _end_for(now).isoformat(), "notified": {}, "final": [],
                 "tries": {}, "deleted": False}
        _save(settings, state)
    log.warning("service ending announced end=%s", state["end"][:10])
    return state


def cancel(settings, now) -> int:
    """Stop the countdown. Refused once the planned end has passed. The worker tells the notified people."""
    if not settings.state_dir:
        raise EndingError("STATE_DIR is not set on this server.")
    with _locked(settings):
        state = load(settings)
        if not state:
            raise EndingError("The service is not ending.")
        if state.get("deleted") or now >= end_datetime(state):
            raise EndingError("The end date has passed and deletion is under way or done. It cannot be cancelled now.")
        d = _dir(settings)
        # Remove the countdown first: if the process dies in between, nobody is told "it is off" while it is on.
        (d / "ending.json").unlink(missing_ok=True)
        _atomic_write(d / "ending-cancelled.json",
                      {"notified": sorted(int(u) for u in state["notified"]), "told": [], "tries": {}})
    log.warning("service ending cancelled to_tell=%d", len(state["notified"]))
    return len(state["notified"])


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


def _tell_cancelled(session_factory, settings, mailer, now):
    """The worker tells the people who were notified that the ending is off (3 tries each, then dropped)."""
    f = _dir(settings) / "ending-cancelled.json"
    def read():
        try:
            data = json.loads(f.read_text())
            if not isinstance(data, dict) or not isinstance(data.get("notified"), list):
                raise ValueError
        except (OSError, ValueError):
            f.unlink(missing_ok=True)
            return None
        for key, empty in (("told", []), ("tries", {}), ("at", {})):
            if not isinstance(data.get(key), type(empty)):
                data[key] = empty
        return data

    with _locked(settings):
        pending = read()
    if pending is None:
        return 0
    sent = 0
    for uid in pending.get("notified", []):
        with _locked(settings):
            pending = read()                                  # re-read: a newer list may have replaced it
            if pending is None:
                return sent
            if uid in pending["told"]:
                continue
            tries = pending["tries"].get(str(uid), 0)
            last = pending["at"].get(str(uid))
            if tries >= CANCEL_TRIES or (last and now - datetime.fromisoformat(last) < RETRY_FAST):
                continue
            with session_factory() as db:
                user = db.get(User, uid)
                ok = user is not None and payments.is_unlocked(db, settings, user)
                email = user.email if user else None
            delivered = (not ok) or _send(mailer, email, "Mailroom is not ending after all",
                                          "Good news: the end of Mailroom announced earlier is cancelled. Nothing "
                                          "will be deleted. Your account carries on as before.\n")
            if delivered:
                pending["told"].append(uid)
                sent += ok
            else:
                pending["tries"][str(uid)] = tries + 1
                pending["at"][str(uid)] = now.isoformat()
            _atomic_write(f, pending)
        _beat(settings)
    with _locked(settings):
        pending = read()
        if pending is None:
            return sent
        if all(u in pending["told"] or pending["tries"].get(str(u), 0) >= CANCEL_TRIES for u in pending["notified"]):
            f.unlink(missing_ok=True)
    return sent


def _try(state, uid, kind, now):
    """May we try to mail this person about `kind` now? Counts the attempt. An hour apart three times, then daily."""
    key = f"{kind}:{uid}"
    rec = state["tries"].get(key, {"n": 0, "at": None})
    if rec["at"]:
        wait = RETRY_FAST if rec["n"] < FAST_TRIES else RETRY_SLOW
        if now - datetime.fromisoformat(rec["at"]) < wait:
            return False
    state["tries"][key] = {"n": rec["n"] + 1, "at": now.isoformat()}
    return True


def _may_delete(state, uid, unlocked, now) -> bool:
    if now < end_datetime(state):
        return False
    if str(uid) in state["notified"]:
        return now >= user_end(state, uid)                # their own 90+ days, whether or not they are locked now
    if not unlocked:
        return True                                       # never mailed (unpaid): deleted at the planned end
    return state["tries"].get(f"notice:{uid}", {"n": 0})["n"] >= GIVE_UP_AFTER   # unreachable after a week of trying


def process(session_factory, settings, secretbox, mailer, now, force=False) -> dict:
    """Run from the worker on every pass; it acts at most once a minute. Cheap when nothing is ending."""
    out = {"notified": 0, "final": 0, "deleted": 0}
    if not settings.state_dir:
        return out
    if not force and _last.get(settings.state_dir) and now - _last[settings.state_dir] < RUN_EVERY:
        return out
    _last[settings.state_dir] = now
    if (_dir(settings) / "ending-cancelled.json").exists():
        _tell_cancelled(session_factory, settings, mailer, now)
    state = load(settings)
    if not state or state.get("deleted"):
        return out
    if end_datetime(state) - datetime.fromisoformat(state["announced"]) < timedelta(days=NOTICE_DAYS):
        log.warning("ending file refused: notice period too short")
        return out
    with session_factory() as db:
        users = [(u.id, u.email, payments.is_unlocked(db, settings, u))
                 for u in db.scalars(select(User).where(User.is_demo.is_(False)).order_by(User.id))]
    # 1. Notices and final export links, each recorded at once. A mailer that cannot send (the console
    # backend) mails nobody and counts no attempt, so nobody can be "given up on" without a real try.
    if isinstance(mailer, ConsoleMailer):
        log.warning("ending: mail backend cannot send, notices paused")
        users_to_mail = []
    else:
        users_to_mail = users
    for uid, email, unlocked in users_to_mail:
        if not unlocked:
            continue
        for kind in ("notice", "final"):
            with _locked(settings):
                state = load(settings)                       # a cancel may have happened meanwhile
                if not state or state.get("deleted"):
                    return out
                told = str(uid) in state["notified"]
                if kind == "notice" and told:
                    continue
                if kind == "final":
                    due = told and uid not in state["final"]
                    if not due or not (user_end(state, uid) - timedelta(days=FINAL_EXPORT_DAYS) <= now < user_end(state, uid)):
                        continue
                if not _try(state, uid, kind, now):
                    continue
                if kind == "notice":
                    subject = f"Mailroom is ending on {date_text(state, uid, now)}"
                    body = (f"Mailroom will stop on {date_text(state, uid, now)} (after 12:00 UTC), and everything it "
                            "holds about you will be deleted then. Your mail itself stays in your own mailbox.\n\n"
                            f"Until then you can download your data any time: {settings.base_url}/data\n"
                            "A few days before the end we mail you a final download link.\n")
                else:
                    subject = "Your final Mailroom data export"
                    body = (f"Mailroom ends for you on {date_text(state, uid)}. Here is your final export (contacts, "
                            "reminders, rules and your conversation list). You will be asked to log in.\n\n"
                            f"{export.download_url(settings, uid, now)}\n\n"
                            "The link works for 7 days. After the end everything is deleted.\n")
                if _send(mailer, email, subject, body):
                    if kind == "notice":
                        state["notified"][str(uid)] = now.isoformat()
                        out["notified"] += 1
                    else:
                        state["final"].append(uid)
                        out["final"] += 1
                _save(settings, state)                        # recorded at once: a restart repeats nothing
            _beat(settings)
    # 2. Deletion, one account at a time, only for people whose own end has come.
    for uid, _email, unlocked in users:
        with _locked(settings):
            state = load(settings)
            if not state or state.get("deleted") or not _may_delete(state, uid, unlocked, now):
                if not state or state.get("deleted"):
                    return out
                continue
            try:
                from .tenant import TenantScope
                with session_factory() as db:
                    user = db.get(User, uid)
                    if user is not None and payments.is_unlocked(db, settings, user) == unlocked:
                        TenantScope(db, user, settings, secretbox).delete_everything()
                        out["deleted"] += 1
                        state = load(settings)               # never write back an old copy: a cancel may have removed it
                        if state:
                            for key in (f"notice:{uid}", f"final:{uid}"):
                                state["tries"].pop(key, None)
                            _save(settings, state)
            except Exception as e:
                log.warning("ending delete failed user=%s error_type=%s", uid, type(e).__name__)
        _beat(settings)
    if out["deleted"] or (state and now >= end_datetime(state)):
        with _locked(settings):
            state = load(settings)
            if state:
                with session_factory() as db:
                    left = db.scalar(select(User.id).where(User.is_demo.is_(False)).limit(1))
                if left is None and not state.get("deleted"):
                    state["deleted"] = True
                    state["deleted_at"] = now.isoformat()
                    _save(settings, state)
    if out["deleted"]:
        log.warning("service ending deleted=%d", out["deleted"])
    return out
