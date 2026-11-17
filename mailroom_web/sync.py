"""Sync one mailbox, read-only and all-or-nothing.

The mail server is read into memory first; only if every step succeeded is
anything written to our database, in one transaction. A mailbox that fails
changes nothing but its own last_error, and never touches another mailbox.

Logging rule: ids, counts and exception class names only. Never a subject,
a body, an address or a password.
"""

import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from . import imap_client, normalize
from .config import Settings
from .imap_client import ImapError
from .models import Mailbox, Message, utcnow
from .security import DecryptError, SecretBox

log = logging.getLogger("mailroom_web.sync")

CHUNK = 50


def real_connect(settings: Settings):
    def connect(params):
        return imap_client.connect_imap(
            params["host"], params["port"], params["username"],
            params["password"], settings.allow_private_hosts)
    return connect


def _read_folder(conn, folder, validity_before, last_uid, since, direction):
    """Read new messages from one folder. Returns a dict; writes nothing."""
    validity = imap_client.examine(conn, folder)
    reset = bool(validity_before and validity and validity != validity_before)
    if reset or last_uid == 0:
        found = imap_client.uid_search(conn, "SINCE", since)
        floor = 0
    else:
        found = [u for u in imap_client.uid_search(conn, "UID", f"{last_uid + 1}:*")
                 if u > last_uid]
        floor = last_uid
    found = sorted(found)
    parsed, skipped = [], 0
    for i in range(0, len(found), CHUNK):
        raws = imap_client.fetch_peek(conn, found[i:i + CHUNK])
        for uid, raw in raws.items():
            try:
                parsed.append(normalize.parse_message(raw, uid))
            except Exception:
                skipped += 1
    unseen = None
    if direction == "inbox":
        unseen = set(imap_client.uid_search(conn, "UNSEEN"))
    return {
        "validity": validity, "reset": reset, "records": parsed,
        "skipped": skipped, "unseen": unseen,
        "last_uid": max(found) if found else floor,
    }


def _store(db, mailbox, direction, result, now):
    """Apply one folder's result inside the caller's transaction."""
    if result["reset"]:
        db.execute(delete(Message).where(Message.mailbox_id == mailbox.id,
                                         Message.direction == direction))
    have = set(db.scalars(select(Message.uid).where(
        Message.mailbox_id == mailbox.id, Message.direction == direction)))
    for rec in result["records"]:
        if rec["uid"] in have:
            continue
        db.add(Message(
            user_id=mailbox.user_id, mailbox_id=mailbox.id, direction=direction,
            uid=rec["uid"], message_id_raw=rec["message_id_raw"],
            in_reply_to=rec["in_reply_to"], references=rec["references"],
            thread_id=rec["thread_id"],
            from_addr=rec["from_addr"], from_name=rec["from_name"],
            to_json=json.dumps(rec["to"]), cc_json=json.dumps(rec["cc"]),
            reply_to_json=json.dumps(rec.get("reply_to") or []),
            subject=rec["subject"],
            date=datetime.fromisoformat(rec["date"]) if rec["date"] else None,
            preview=normalize.make_preview(rec["preview"]), body_text="", bulk=rec["bulk"],
            unread=(rec["uid"] in result["unseen"]) if result["unseen"] is not None else False,
            fetched_at=now))
    db.flush()
    if result["unseen"] is not None:
        # \Seen can change after first sight: re-read it every time.
        for msg in db.scalars(select(Message).where(
                Message.mailbox_id == mailbox.id, Message.direction == "inbox")):
            now_unread = msg.uid in result["unseen"]
            if msg.unread != now_unread:
                msg.unread = now_unread


def wipe_stored_bodies(db, batch=200) -> int:
    """One-off cleanup for rows saved before "store less": keep a preview,
    erase the full text. Idempotent; returns how many rows were wiped."""
    total = 0
    while True:
        rows = list(db.scalars(select(Message).where(Message.body_text != "").limit(batch)))
        if not rows:
            return total
        for m in rows:
            if not m.preview:
                m.preview = normalize.make_preview(m.body_text)
            m.body_text = ""
        db.commit()
        total += len(rows)


def purge_expired(db, settings: Settings, now=None):
    """Retention: drop stored messages older than the retention window."""
    now = now or utcnow()
    cutoff = now - timedelta(days=settings.retention_days)
    res = db.execute(delete(Message).where(
        func.coalesce(Message.date, Message.fetched_at) < cutoff))
    return res.rowcount or 0


def sync_mailbox(session_factory, mailbox_id, settings: Settings, secretbox: SecretBox,
                 connect, now=None) -> bool:
    """Sync one mailbox. Returns True on success. Never raises."""
    now = now or utcnow()
    with session_factory() as db:
        mb = db.get(Mailbox, mailbox_id)
        if mb is None:
            return False
        mb.last_attempt_at = now
        mb.sync_requested = False
        snap = dict(user_id=mb.user_id, host=mb.imap_host, port=mb.imap_port,
                    username=mb.username, sent_folder=mb.sent_folder,
                    in_val=mb.inbox_uidvalidity, in_uid=mb.inbox_last_uid,
                    sent_val=mb.sent_uidvalidity, sent_uid=mb.sent_last_uid)
        enc = mb.password_enc
        db.commit()
    try:
        snap["password"] = secretbox.decrypt(enc, snap["user_id"])
        since = (now - timedelta(days=settings.first_sync_days)).strftime("%d-%b-%Y")
        conn = connect(snap)
        try:
            sent_folder = snap["sent_folder"] or imap_client.find_sent_folder(conn)
            inbox = _read_folder(conn, "INBOX", snap["in_val"], snap["in_uid"],
                                 since, "inbox")
            sent = _read_folder(conn, sent_folder, snap["sent_val"],
                                snap["sent_uid"], since, "sent")
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        with session_factory() as db:
            mb = db.get(Mailbox, mailbox_id)
            if mb is None:
                return False
            _store(db, mb, "inbox", inbox, now)
            _store(db, mb, "sent", sent, now)
            mb.sent_folder = sent_folder
            mb.inbox_uidvalidity, mb.inbox_last_uid = inbox["validity"], inbox["last_uid"]
            mb.sent_uidvalidity, mb.sent_last_uid = sent["validity"], sent["last_uid"]
            mb.last_sync_at = now
            mb.last_error = None
            db.commit()
        log.info("sync ok mailbox=%s inbox_new=%d sent_new=%d skipped=%d",
                 mailbox_id, len(inbox["records"]), len(sent["records"]),
                 inbox["skipped"] + sent["skipped"])
        return True
    except Exception as e:
        if isinstance(e, ImapError):
            message = str(e)
        elif isinstance(e, DecryptError):
            message = "The saved password cannot be read. Please enter it again."
        else:
            message = f"Unexpected problem while syncing ({type(e).__name__})."
        message = message.replace(snap.get("password") or "\0", "***")[:300]
        log.warning("sync failed mailbox=%s error_type=%s", mailbox_id, type(e).__name__)
        with session_factory() as db:
            mb = db.get(Mailbox, mailbox_id)
            if mb is not None:
                mb.last_error = message
                db.commit()
        return False
