"""Ending the service, honestly: 90 days' notice, a final export link, then a dated delete.

The operator presses one button on /admin (and types a confirmation phrase). That writes
`STATE_DIR/ending.json` with the end date, exactly NOTICE_DAYS after the announcement. The worker then
  1. mails every unlocked account the notice (the date, and where to download their data),
  2. FINAL_EXPORT_DAYS before the end date mails each of them a fresh export link (valid 7 days),
  3. on the end date deletes every account and everything in it (the same deletion as
     "Disconnect and delete everything"); backups are gone after the usual 30 days.
Until the end date the operator can cancel (users are told Mailroom continues). Each step is
idempotent and remembers per user who was mailed, so a restart or a mail failure repeats nothing and
loses nothing. Locked (unpaid) accounts get no product mail (CLAUDE.md invariant 13) but are deleted too.

Logs carry counts and ids only. The mails carry a date, a link to the app and a signed export link:
never mail content.
"""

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
PHRASE = "END MAILROOM"
MAX_TRIES_NOTE = 3


class EndingError(Exception):
    """The message is safe to show the operator."""


def _file(settings):
    return Path(settings.state_dir) / "ending.json" if settings.state_dir else None


def load(settings):
    f = _file(settings)
    if f is None:
        return None
    try:
        data = json.loads(f.read_text())
        return data if isinstance(data, dict) and data.get("end") else None
    except (OSError, ValueError):
        return None


def _save(settings, data):
    f = _file(settings)
    f.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=f.parent, prefix="ending.", suffix=".tmp")
    with os.fdopen(fd, "w") as h:
        json.dump(data, h)
    os.replace(tmp, f)


def end_datetime(state):
    return datetime.fromisoformat(state["end"]).replace(tzinfo=timezone.utc)


def announce(settings, phrase, now) -> dict:
    """Start the countdown. The date is fixed: NOTICE_DAYS from now."""
    if not settings.state_dir:
        raise EndingError("STATE_DIR is not set on this server, so the countdown cannot be kept.")
    if (phrase or "").strip() != PHRASE:
        raise EndingError(f'Type "{PHRASE}" exactly to confirm.')
    if load(settings):
        raise EndingError("The service is already ending. Cancel that first if it was a mistake.")
    state = {"announced": now.isoformat(), "end": (now + timedelta(days=NOTICE_DAYS)).date().isoformat(),
             "notified": [], "final": [], "deleted": False}
    _save(settings, state)
    log.warning("service ending announced end=%s", state["end"])
    return state


def cancel(session_factory, settings, mailer, now) -> int:
    """Stop the countdown (only before the deletion). Tells the people who were notified."""
    state = load(settings)
    if not state:
        raise EndingError("The service is not ending.")
    if state.get("deleted"):
        raise EndingError("The accounts have already been deleted.")
    f = _file(settings)
    told = 0
    for uid in state.get("notified", []):
        with session_factory() as db:
            user = db.get(User, uid)
            email = user.email if user else None
        if email and _send(mailer, email, "Mailroom is not ending after all",
                           "Good news: the end of Mailroom announced earlier is cancelled. "
                           "Nothing will be deleted. Your account carries on as before.\n"):
            told += 1
    f.unlink(missing_ok=True)
    log.warning("service ending cancelled told=%d", told)
    return told


def _send(mailer, to, subject, body) -> bool:
    if isinstance(mailer, ConsoleMailer):
        log.info("ending mail not sent (console mail backend)")
        return True
    try:
        mailer.send(to, subject, body)
        return True
    except Exception as e:
        log.warning("ending mail failed error_type=%s", type(e).__name__)
        return False


def _date_text(state):
    return end_datetime(state).strftime("%d %B %Y")


def process(session_factory, settings, secretbox, mailer, now) -> dict:
    """Run from the worker on every pass. Cheap when nothing is ending."""
    out = {"notified": 0, "final": 0, "deleted": 0}
    state = load(settings)
    if not state or state.get("deleted"):
        return out
    end = end_datetime(state)
    # Never delete earlier than the promised notice, whatever the file says.
    if end - datetime.fromisoformat(state["announced"]) < timedelta(days=NOTICE_DAYS - 1):
        log.warning("ending file refused: notice period too short")
        return out
    changed = False
    with session_factory() as db:
        users = [(u.id, u.email, payments.is_unlocked(db, settings, u))
                 for u in db.scalars(select(User).order_by(User.id))]
    notified, final = set(state.get("notified", [])), set(state.get("final", []))
    for uid, email, unlocked in users:
        if not unlocked:
            continue
        if uid not in notified and now < end:
            if _send(mailer, email, f"Mailroom is ending on {_date_text(state)}",
                     f"Mailroom will stop on {_date_text(state)}, and everything it holds about you will be "
                     f"deleted that day. Your mail itself stays in your own mailbox.\n\n"
                     f"Until then you can download your data any time: {settings.base_url}/data\n"
                     f"A few days before the end we mail you a final download link.\n"):
                notified.add(uid)
                out["notified"] += 1
                changed = True
        if uid not in final and now < end and now >= end - timedelta(days=FINAL_EXPORT_DAYS):
            if _send(mailer, email, "Your final Mailroom data export",
                     f"Mailroom ends on {_date_text(state)}. Here is your final export (contacts, reminders, "
                     "rules and your conversation list). You will be asked to sign in.\n\n"
                     f"{export.download_url(settings, uid, now)}\n\n"
                     "The link works for 7 days. After the end date everything is deleted.\n"):
                final.add(uid)
                out["final"] += 1
                changed = True
    if now >= end:
        from .tenant import TenantScope
        with session_factory() as db:
            ids = list(db.scalars(select(User.id).order_by(User.id)))
        for uid in ids:
            try:
                with session_factory() as db:
                    user = db.get(User, uid)
                    if user is not None:
                        TenantScope(db, user, settings, secretbox).delete_everything()
                        out["deleted"] += 1
            except Exception as e:
                log.warning("ending delete failed user=%s error_type=%s", uid, type(e).__name__)
        with session_factory() as db:
            left = db.scalar(select(User.id).limit(1))
        state["deleted"] = left is None
        state["deleted_at"] = now.isoformat()
        changed = True
        log.warning("service ended deleted=%d", out["deleted"])
    if changed:
        state["notified"], state["final"] = sorted(notified), sorted(final)
        _save(settings, state)
    return out
