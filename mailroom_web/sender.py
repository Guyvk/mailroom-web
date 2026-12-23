"""Replies. THE ONLY MODULE THAT WRITES TO A CUSTOMER'S MAILBOX OR SENDS MAIL
ON THEIR BEHALF. (Sign-in links go out through mailer.py, from Mailroom's own
address, never from a customer's mailbox.)

Exactly two writes exist, and both live here:

  1. SMTP submission of a reply the user wrote and pressed Send on, through
     the mailbox's own outgoing server. (Slice 59: also the ONE automatic send,
     the welcome mail, queued by welcomescope.py in the same outbox, to the one
     address typed on the intake form, no Cc, handed over by the same guarded
     UPDATE, so at most once.)
  2. IMAP APPEND of that same message, flagged \\Seen, into the mailbox's Sent
     folder, after the send succeeded. If it fails the send still counts as
     done and nothing is ever resent.

No mark-read, no drafts, no flags, no delete/move/archive. Sync stays
read-only (imap_client.py).

Rules, each tested (tests/test_replies.py):
  * Recipients come only from the stored original (Reply-To, else From).
    Nothing here accepts an address from a caller.
  * Cc may only be a subset of the original's other To/Cc addresses.
  * A reply is queued in the outbox and handed to SMTP only after the undo
    window; the hand-off is a guarded state change (queued -> sending), so a
    row goes out at most once, whatever crashes or retries.
  * Logs carry ids, counts and exception class names only.
"""

import hashlib
import html
import imaplib
import json
import logging
import re
import smtplib
import ssl
import time
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from sqlalchemy import select, update

from . import crypto, imap_client
from .imap_client import ImapError
from .models import IntakeEntry, Mailbox, Outbox, utcnow
from .security import DecryptError

log = logging.getLogger("mailroom_web.sender")

TIMEOUT = 30
MAX_BODY_CHARS = 20000
STUCK_AFTER = timedelta(minutes=15)       # a 'sending' row older than this is given up on
BATCH = 20

_ADDR_RE = re.compile(r"^[^@\s,;<>\"()\[\]\\]+@[^@\s,;<>\"()\[\]\\]+\.[^@\s,;<>\"()\[\]\\]+$")


class ReplyError(Exception):
    """A problem with the reply itself; the message is safe to show the user."""


class SendRefused(Exception):
    """The server definitely did not accept the message (nothing was sent)."""


class SendUncertain(Exception):
    """The connection broke after the message may have been handed over."""


# --- the rules (pure functions) ---------------------------------------------

def valid_address(address):
    address = (address or "").strip()
    return address if _ADDR_RE.match(address) else None


def _people(raw_json):
    try:
        return [p for p in json.loads(raw_json or "[]") if isinstance(p, dict)]
    except ValueError:
        return []


def reply_recipients(original):
    """Reply-To if the original has one, else From. Only the stored headers."""
    people = _people(original.reply_to_json)
    to = []
    for p in people:
        addr = valid_address(p.get("email"))
        if addr and addr.lower() not in {t.lower() for t in to}:
            to.append(addr)
    if not to:
        addr = valid_address(original.from_addr)
        if addr:
            to.append(addr)
    if not to:
        raise ReplyError("The message has no address to reply to.")
    return to


def cc_options(original, own_addresses, to):
    """The original's other To/Cc people, minus the user and the main recipient."""
    skip = {a.lower() for a in own_addresses} | {t.lower() for t in to}
    out, seen = [], set()
    for p in _people(original.to_json) + _people(original.cc_json):
        addr = valid_address(p.get("email"))
        if addr and addr.lower() not in skip and addr.lower() not in seen:
            seen.add(addr.lower())
            out.append(addr)
    return out


def validate_cc(options, wanted):
    """The user may only untick. Anything outside `options` is refused (not dropped)."""
    allowed = {o.lower(): o for o in options}
    keep = []
    for address in wanted or []:
        key = str(address).strip().lower()
        if key not in allowed:
            raise ReplyError("A Cc address was not on the original message.")
        if allowed[key] not in keep:
            keep.append(allowed[key])
    return keep


def reply_subject(subject):
    subject = " ".join((subject or "").split())
    if not subject:
        return "Re:"
    return subject if re.match(r"^re:", subject, re.I) else f"Re: {subject}"


def clean_body(body):
    body = (body or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        raise ReplyError("Write something before you send.")
    if len(body) > MAX_BODY_CHARS:
        raise ReplyError(f"Replies can be up to {MAX_BODY_CHARS} characters.")
    return body


_LINK_RE = re.compile(r"\[([^\]\n]+)\]\(([^)\n]*)\)")


def clean_url(url):
    """A space cannot be in an address: it is encoded rather than allowed to stop the match (the Mac's clean_url)."""
    return re.sub(r"\s+", "%20", str(url or "").strip())


def render_plain(body):
    """What the text part says: the reply box's `[words](https://x)` becomes `words <https://x>` (the Mac's
    render_plain). Nobody receives the bracket syntax. Pure text; the review shows this same result."""
    def one(m):
        url = clean_url(m.group(2))
        if not url:
            return m.group(1)
        return f"{m.group(1)} <{url}>" if re.match(r"(?:https?|mailto):", url, re.I) else f"{m.group(1)} ({url})"
    return _LINK_RE.sub(one, body or "")


def render_html(body):
    """The HTML part for a message with links: the text escaped first, then each `[words](url)` becomes an anchor
    (only http, https and mailto may be an href; anything else stays as the plain rendering shows it)."""
    out, last = [], 0
    for m in _LINK_RE.finditer(body or ""):
        out.append(html.escape((body or "")[last:m.start()]))
        url = clean_url(m.group(2))
        if re.match(r"(?:https?|mailto):", url, re.I):
            out.append(f'<a href="{html.escape(url, quote=True)}">{html.escape(m.group(1))}</a>')
        else:
            out.append(html.escape(m.group(1) if not url else f"{m.group(1)} ({url})"))
        last = m.end()
    out.append(html.escape((body or "")[last:]))
    return "".join(out).replace("\n", "<br>\n")


def threading_headers(original):
    """(In-Reply-To, References) from the original; both empty if it has no id."""
    mid = (original.message_id_raw or "").strip().strip("<>")
    if not mid:
        return "", ""
    bare = f"<{mid}>"
    refs = " ".join((original.references or "").split())
    return bare, (f"{refs} {bare}".strip() if refs else bare)


def body_hash(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def build_message(*, from_address, to, cc, subject, body, in_reply_to="", references="", auto=False):
    msg = EmailMessage()
    msg["From"] = from_address
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=False)
    msg["Message-ID"] = make_msgid(domain=from_address.split("@")[-1])
    if auto:
        msg["Auto-Submitted"] = "auto-generated"      # the welcome mail: no auto-replies, no vacation loops
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = references or in_reply_to
    if auto and _LINK_RE.search(body or ""):
        # The welcome mail's links go twice, from the one string: text with the address beside the words, and HTML
        # with a real link (invariant 29). No link, no second part.
        msg.set_content(render_plain(body))
        msg.add_alternative(f"<html><body>{render_html(body)}</body></html>", subtype="html")
    else:
        msg.set_content(body)
    return msg


# --- the two writes -----------------------------------------------------------

class RealTransport:
    """SMTP submission and the Sent-copy APPEND. Tests substitute a fake with the
    same two methods; nothing else in the app talks SMTP to a customer's server."""

    def __init__(self, settings):
        self.allow_private = settings.allow_private_hosts

    def send(self, params, message, recipients):
        host, port = params["smtp_host"], params["smtp_port"]
        try:
            imap_client.check_host(host, self.allow_private)
        except ImapError as e:
            raise SendRefused(str(e))
        ctx = ssl.create_default_context()
        try:
            if port == 465:
                smtp = smtplib.SMTP_SSL(host, port, context=ctx, timeout=TIMEOUT)
            else:
                smtp = smtplib.SMTP(host, port, timeout=TIMEOUT)
                smtp.starttls(context=ctx)
            if params.get("access_token"):         # signed in at Microsoft or Google (XOAUTH2)
                from .msauth import xoauth2_string
                smtp.ehlo()
                smtp.auth("XOAUTH2", lambda challenge=None: xoauth2_string(
                    params["username"], params["access_token"]), initial_response_ok=True)
            else:
                smtp.login(params["username"], params["password"])
        except (OSError, ssl.SSLError, smtplib.SMTPException) as e:
            raise SendRefused(type(e).__name__)
        try:
            smtp.send_message(message, from_addr=params["from_address"],
                              to_addrs=recipients)
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused,
                smtplib.SMTPDataError, smtplib.SMTPHeloError) as e:
            raise SendRefused(type(e).__name__)
        except (OSError, smtplib.SMTPException) as e:
            raise SendUncertain(type(e).__name__)
        finally:
            try:
                smtp.quit()
            except Exception:
                pass

    def file_copy(self, params, raw):
        """APPEND the bytes just sent into Sent, flagged \\Seen. Returns the folder."""
        conn = imap_client.connect_imap(
            params["imap_host"], params["imap_port"], params["username"],
            params.get("password"), self.allow_private,
            access_token=params.get("access_token"))
        try:
            folder = params.get("sent_folder") or imap_client.find_sent_folder(conn)
            # The folder name must be quoted: imaplib does not, and "Sent Items"
            # would otherwise be read as a name plus a flag list.
            typ, _data = conn.append(f'"{folder}"', r"(\Seen)",
                                     imaplib.Time2Internaldate(time.time()), raw)
            if typ != "OK":
                raise ImapError("the server refused the copy")
            return folder
        finally:
            try:
                conn.logout()
            except Exception:
                pass


# --- the outbox sender --------------------------------------------------------

def _class_label(exc):
    """Class name, plus the detail only if it is a bare identifier (an exception
    class name or a fixed code), so no address or text can reach the journal."""
    detail = str(exc)
    ok = re.fullmatch(r"[A-Za-z]{1,40}", detail)
    return type(exc).__name__ + (":" + detail if ok else "")


FAILED_KEEP_DAYS = 7      # owner decision 18 Dec 2026: the text of a reply that failed to send is kept (sealed) at most this long


def _wipe(values):
    values.update(body_text="", to_json="[]", cc_json="[]", subject="",
                  in_reply_to="", references="")
    return values


def wipe_failed_text(db, user_id, message_ref, except_id=None):
    """Wipe the kept text of failed replies to one message of one user (a retry went out, the person pressed
    Delete, or a newer failure holds the text). Only rows of that user; the journal stays."""
    q = update(Outbox).where(Outbox.user_id == user_id, Outbox.message_ref == message_ref,
                             Outbox.kind == "reply", Outbox.status == "failed")
    if except_id is not None:
        q = q.where(Outbox.id != except_id)
    return db.execute(q.values(**_wipe({}))).rowcount or 0


def failure_reason(error_class):
    """The reason a reply was not sent, in plain words, from the stored class label. Fixed sentences only:
    server text is never shown (it can hold an address or a key)."""
    e = (error_class or "")
    if "MailboxGone" in e:
        return "The mailbox it was to be sent from is no longer in Mailroom."
    if "NoSmtpServer" in e:
        return "That mailbox has no outgoing (sending) server set up."
    if "LoginNotAnAddress" in e:
        return "That mailbox's login is not an email address, so it cannot send."
    if "Unreadable" in e:
        return "Mailroom could not read the saved password for that mailbox."
    if "Authentication" in e or "SMTPNotSupported" in e or "Connect" in e or "SSL" in e or "Timeout" in e or "OSError" in e \
            or "gaierror" in e or "Refused" in e and "Recipients" not in e:
        return "The mail server could not be reached or did not accept the login."
    if "Recipients" in e or "DataError" in e or "SenderRefused" in e:
        return "The mail server refused the message or the address."
    return "The mail server did not accept the message."


def purge_failed(db, now) -> int:
    """The worker's 7-day wipe, by age: a failed reply's text goes FAILED_KEEP_DAYS after the failure (the
    claim time, `started_at`, is the failure time to within seconds). No row is read; nothing is logged."""
    res = db.execute(update(Outbox).where(
        Outbox.kind == "reply", Outbox.status == "failed",
        Outbox.started_at <= now - timedelta(days=FAILED_KEEP_DAYS)).values(**_wipe({})))
    return res.rowcount or 0


def _mark_entry(db, user_id, entry_id, value):
    """The mark on a welcome mail's intake entry (own user's entry only)."""
    if entry_id:
        db.execute(update(IntakeEntry).where(IntakeEntry.id == entry_id, IntakeEntry.user_id == user_id)
                   .values(welcome=value))


def settle_restored(database_url) -> int:
    """After a restore from backup: any reply that was queued or sending when the backup was
    taken may already have gone out from the old server. Never send it again (at most once):
    it becomes `uncertain` and its content is wiped, like a crash mid-send."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    engine = create_engine(database_url)
    try:
        with Session(engine) as db:
            for uid, eid in db.execute(select(Outbox.user_id, Outbox.entry_id).where(
                    Outbox.kind == "welcome", Outbox.status.in_(("queued", "sending")))).all():
                _mark_entry(db, uid, eid, "uncertain")
            res = db.execute(update(Outbox).where(Outbox.status.in_(("queued", "sending"))).values(
                **_wipe({"status": "uncertain", "error_class": "RestoredFromBackup"})))
            # The kept words of a refused reply go too: they may have been sent or deleted after the backup.
            db.execute(update(Outbox).where(Outbox.kind == "reply", Outbox.status == "failed").values(**_wipe({})))
            db.commit()
            return res.rowcount or 0
    finally:
        engine.dispose()


def _finish(session_factory, outbox_id, expect, **values):
    """Guarded final transition; content is wiped in the same statement, with ONE exception (owner decision
    18 Dec 2026): a reply that the mail server definitely refused (`failed`) keeps its body, recipients and
    subject, sealed as before, until a retry is sent (or may have gone out), it is deleted, or FAILED_KEEP_DAYS pass. Uncertain,
    sent, cancelled and welcome rows are wiped at once."""
    with session_factory() as db:
        row = db.execute(select(Outbox.user_id, Outbox.kind, Outbox.entry_id, Outbox.message_ref).where(
            Outbox.id == outbox_id)).first()
        keep = values.get("status") == "failed" and row is not None and row.kind == "reply"
        if keep:
            values.update(in_reply_to="", references="")          # worked out again from the original on a retry
        res = db.execute(update(Outbox).where(
            Outbox.id == outbox_id, Outbox.status == expect).values(**(values if keep else _wipe(values))))
        if res.rowcount == 1 and row is not None and row.kind == "welcome":
            _mark_entry(db, row.user_id, row.entry_id, values.get("status", ""))
        if res.rowcount == 1 and row is not None and row.kind == "reply" and row.message_ref is not None:
            if keep:                      # one saved text per conversation: the newest failure holds it
                wipe_failed_text(db, row.user_id, row.message_ref, except_id=outbox_id)
            elif values.get("status") in ("sent", "uncertain"):
                # The retry went out, or may have gone out: never offer the same words for sending again.
                wipe_failed_text(db, row.user_id, row.message_ref)
        db.commit()
        return res.rowcount == 1


def _unhandle(session_factory, settings, secretbox, outbox_id):
    """A reply that failed puts its conversation back in the Digest: through the user's own scope (their own
    background job). Never raises; logs a class name only."""
    try:
        from .models import User
        from .tenant import TenantScope
        with session_factory() as db:
            row = db.get(Outbox, outbox_id)
            user = db.get(User, row.user_id) if row is not None else None
            if row is not None and user is not None and not user.is_demo:
                TenantScope(db, user, settings, secretbox).unhandle_failed_reply(outbox_id)
    except Exception as e:
        log.warning("unhandle failed outbox=%s error_type=%s", outbox_id, type(e).__name__)


def _send_one(session_factory, outbox_id, settings, secretbox, transport, now, ms=None, gm=None):
    # 1. Claim. One conditional UPDATE: only a queued, due row can become
    #    'sending', and only one caller can win it.
    with session_factory() as db:
        res = db.execute(update(Outbox).where(
            Outbox.id == outbox_id, Outbox.status == "queued",
            Outbox.send_after <= now).values(status="sending", started_at=now))
        db.commit()
        if res.rowcount != 1:
            return False
        row = db.get(Outbox, outbox_id)
        crypto.unlock(db, row.user_id)          # the user's own send, handed over by their own background job
        mb = db.scalar(select(Mailbox).where(
            Mailbox.id == row.mailbox_id, Mailbox.user_id == row.user_id))
        snap = dict(user_id=row.user_id, body=row.body_text, subject=row.subject,
                    to=json.loads(row.to_json), cc=json.loads(row.cc_json),
                    irt=row.in_reply_to, refs=row.references, kind=row.kind)
        mbs = None if mb is None else dict(
            smtp_host=mb.smtp_host, smtp_port=mb.smtp_port, imap_host=mb.imap_host,
            imap_port=mb.imap_port, username=mb.username, sent_folder=mb.sent_folder,
            enc=mb.password_enc, auth_type=mb.auth_type, mailbox_id=mb.id)
    password = None
    try:
        if snap["kind"] == "welcome" and (len(snap["to"]) != 1 or snap["cc"]):
            raise SendRefused("NotOneRecipient")           # the welcome mail has exactly one recipient, no Cc
        if mbs is None:
            raise SendRefused("MailboxGone")
        if not mbs["smtp_host"]:
            raise SendRefused("NoSmtpServer")
        if not valid_address(mbs["username"]):
            raise SendRefused("LoginNotAnAddress")
        from . import msauth
        creds = msauth.mailbox_secret(
            snap["user_id"], mbs["auth_type"], mbs["enc"], secretbox, ms,
            msauth.saver(session_factory, mbs["mailbox_id"], snap["user_id"]), gm=gm)
        password = creds.get("password")
        params = dict(mbs, from_address=mbs["username"], **creds)
        message = build_message(from_address=mbs["username"], to=snap["to"],
                                cc=snap["cc"], subject=snap["subject"],
                                body=snap["body"], in_reply_to=snap["irt"],
                                references=snap["refs"], auto=snap["kind"] == "welcome")
        transport.send(params, message, snap["to"] + snap["cc"])
    except SendRefused as e:
        _finish(session_factory, outbox_id, "sending", status="failed",
                error_class=_class_label(e))
        _unhandle(session_factory, settings, secretbox, outbox_id)
        log.warning("send failed outbox=%s error_type=SendRefused", outbox_id)
        return False
    except SendUncertain as e:
        _finish(session_factory, outbox_id, "sending", status="uncertain",
                error_class=_class_label(e))
        log.warning("send uncertain outbox=%s error_type=SendUncertain", outbox_id)
        return False
    except Exception as e:
        cls = "Unreadable password" if isinstance(e, DecryptError) else type(e).__name__
        _finish(session_factory, outbox_id, "sending", status="failed", error_class=cls[:64])
        _unhandle(session_factory, settings, secretbox, outbox_id)
        log.warning("send failed outbox=%s error_type=%s", outbox_id, type(e).__name__)
        return False

    # 2. The mail has gone. Mark it sent (and wipe the content) BEFORE filing the
    #    copy, so nothing after this point can lead to a second send.
    _finish(session_factory, outbox_id, "sending", status="sent", sent_at=now)
    filed, file_err = True, None
    try:
        transport.file_copy(params, message.as_bytes())
    except Exception as e:                     # the send still counts as done
        filed, file_err = False, type(e).__name__[:64]
    with session_factory() as db:
        db.execute(update(Outbox).where(Outbox.id == outbox_id).values(
            filed=filed, file_error_class=file_err))
        db.commit()
    log.info("send ok outbox=%s filed=%s", outbox_id, filed)
    return True


def process_due(session_factory, settings, secretbox, transport, now=None, ms=None,
                skip_users=frozenset(), gm=None):
    """Send every queued reply whose undo window has passed. Never raises.
    Returns the number sent. Also gives up on rows stuck in 'sending' (a crash):
    they are marked failed, never retried."""
    now = now or utcnow()
    sent = 0
    try:
        with session_factory() as db:
            stuck = [r for r in db.scalars(select(Outbox.id).where(
                Outbox.status == "sending", Outbox.started_at <= now - STUCK_AFTER))]
            q = select(Outbox.id).where(Outbox.status == "queued", Outbox.send_after <= now)
            if skip_users:
                q = q.where(Outbox.user_id.not_in(list(skip_users)))
            due = list(db.scalars(q.order_by(Outbox.id).limit(BATCH)))
        for oid in stuck:
            _finish(session_factory, oid, "sending", status="uncertain",
                    error_class="Interrupted")
        for oid in due:
            try:
                if _send_one(session_factory, oid, settings, secretbox, transport, now, ms=ms, gm=gm):
                    sent += 1
            except Exception as e:
                log.warning("send crashed outbox=%s error_type=%s", oid, type(e).__name__)
    except Exception as e:
        log.warning("outbox pass failed error_type=%s", type(e).__name__)
    return sent
