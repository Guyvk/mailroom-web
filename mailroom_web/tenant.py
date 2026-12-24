"""The only door to customer data.

Every read and write of a customer table goes through TenantScope, which
cannot be built without a user and puts `user_id == scope.user.id` on every
query. A row that belongs to someone else is indistinguishable from a row
that does not exist: 404. Routes must not query models directly (a test
checks this).
"""

import json
import time
import re
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy import delete, func, or_, select, update

from .config import Settings
from . import sender
from . import categories as cat_mod, ai as ai_mod, classify, msauth, contacts as contacts_mod, projects as projects_mod
from .models import (InviteTicket, AccessLog, UserKey, AiKey, AiSort, WelcomeLog, WelcomeSetting, IntakeEntry, IntakeSetting, PackRun, UserPref, Board, BoardEdit, BoardOutcome, BoardStage, Tag, TagEdit, ContactField, ContactFieldValue, Category, CategoryEdit, CategoryRule, ImportDraft, ImportRun, ContactAccount, ApiToken, SyncConflict, Project, ProjectEdit, ProjectThread, Contact, ContactEdit, ContactEmail, ContactMerge, Feedback, InviteCode, LoginToken, Payment, UserDay, ConversationRule, Mailbox, Message, OAuthState, Outbox, PileRule,
                     Reminder,
                     SenderRule, Session, User, utcnow)
from .redact import describe
from . import security, crypto
from .security import DecryptError, SecretBox
from .importscope import ImportMixin
from .categoryscope import CategoryMixin
from .aisortscope import AiSortMixin
from .tagscope import TagMixin
from .boardscope import BoardMixin
from .prefscope import PrefMixin
from .startscope import StartMixin
from .intakescope import IntakeMixin
from .welcomescope import WelcomeMixin
from .setupscope import SetupMixin
from .packscope import PackMixin
from . import googlemail
from . import tags as tags_mod


GOOGLE_STATE = -1          # OAuthState.mailbox_id marker: this sign-in is for Google Contacts


class MailboxLimitReached(Exception):
    pass


class TokenLimitReached(Exception):
    pass


class TenantScope(StartMixin, WelcomeMixin, IntakeMixin, SetupMixin, PackMixin, PrefMixin, BoardMixin, ImportMixin, CategoryMixin, AiSortMixin, TagMixin):
    def __init__(self, db, user: User, settings: Settings, secretbox: SecretBox):
        if user is None or user.id is None:
            raise ValueError("TenantScope requires a user")
        self.db, self.user, self.settings, self.box = db, user, settings, secretbox
        self.ms = None                 # the Microsoft OAuth client, set by the app
        self.gm = None                 # the Google mailbox OAuth client (googlemail.py), set by the app
        self._lists = None             # b12: when set (a read-only request), one loaded list per kind of mail
        # Slice 67: this scope may open this user's sealed content (and nobody else's) in this session.
        crypto.unlock(db, user.id)

    # --- mailboxes ---------------------------------------------------------
    def mailboxes(self):
        return list(self.db.scalars(
            select(Mailbox).where(Mailbox.user_id == self.user.id).order_by(Mailbox.id)))

    def has_mailbox(self, imap_host: str, username: str) -> bool:
        """True when this user already connected that login on that server (compared without case)."""
        host, name = (imap_host or "").strip().lower(), (username or "").strip().lower()
        return any(mb.imap_host.strip().lower() == host and mb.username.strip().lower() == name
                   for mb in self.mailboxes())

    def mailbox(self, mailbox_id: int) -> Mailbox:
        mb = self.db.scalar(select(Mailbox).where(
            Mailbox.id == mailbox_id, Mailbox.user_id == self.user.id))
        if mb is None:
            raise HTTPException(404, "Not found")
        return mb

    def mailbox_count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(Mailbox).where(
            Mailbox.user_id == self.user.id)) or 0

    def create_mailbox(self, *, label, imap_host, imap_port, username, password,
                       smtp_host, smtp_port) -> Mailbox:
        if self.mailbox_count() >= self.settings.mailbox_limit:
            raise MailboxLimitReached()
        mb = Mailbox(user_id=self.user.id, label=label, imap_host=imap_host,
                     imap_port=imap_port, username=username,
                     password_enc=self.box.encrypt(password, self.user.id),
                     password_len=len(password), smtp_host=smtp_host,
                     smtp_port=smtp_port, sync_requested=True)
        self.db.add(mb)
        self.db.commit()
        return mb

    def update_mailbox(self, mailbox_id, *, label, imap_host, imap_port, username,
                       password, smtp_host, smtp_port) -> Mailbox:
        mb = self.mailbox(mailbox_id)
        if mb.auth_type != "password":
            # Signed in at Microsoft or Google: only the name can be edited here.
            mb.label = label
            self.db.commit()
            return mb
        moved = (mb.imap_host, mb.imap_port, mb.username) != (imap_host, imap_port, username)
        if moved:
            # Different server or login: UID positions and stored mail belong
            # to something else. Start from scratch.
            self.db.execute(delete(Message).where(Message.mailbox_id == mb.id,
                                                  Message.user_id == self.user.id))
            mb.sent_folder = mb.inbox_uidvalidity = mb.sent_uidvalidity = None
            mb.inbox_last_uid = mb.sent_last_uid = 0
            mb.months_read = mb.fail_count = 0
            mb.failing_since = None
            mb.failure_mail_sent = mb.operator_alerted = False
        mb.label, mb.imap_host, mb.imap_port = label, imap_host, imap_port
        mb.username, mb.smtp_host, mb.smtp_port = username, smtp_host, smtp_port
        if password:                       # empty box = keep the saved one
            mb.password_enc = self.box.encrypt(password, self.user.id)
            mb.password_len = len(password)
        mb.sync_requested = True
        mb.last_error = None
        self.db.commit()
        return mb

    def delete_mailbox(self, mailbox_id):
        mb = self.mailbox(mailbox_id)
        self.db.delete(mb)
        self.db.commit()

    def request_sync(self, mailbox_id):
        mb = self.mailbox(mailbox_id)
        mb.sync_requested = True
        self.db.commit()
        return mb

    def saved_password(self, mailbox_id) -> str:
        """Plaintext for server-side use only (Test connection); never rendered."""
        mb = self.mailbox(mailbox_id)
        if mb.auth_type != "password":
            raise HTTPException(404, "Not found")      # holds a token, not a password
        return self.box.decrypt(mb.password_enc, self.user.id)

    # --- messages ----------------------------------------------------------
    def message_count(self, mailbox_id=None) -> int:
        q = select(func.count()).select_from(Message).where(Message.user_id == self.user.id)
        if mailbox_id is not None:
            q = q.where(Message.mailbox_id == mailbox_id)
        return self.db.scalar(q) or 0

    def reuse_lists(self):
        """b12: for the rest of this READ-ONLY request every ask for stored mail is answered from one load per kind
        (inbox, sent). The same rows for the same user; nothing here may write mail rows."""
        self._lists = {}
        return self

    def messages(self, direction: str, since: datetime | None = None):
        if self._lists is not None:
            full = self._lists.get(direction)
            if full is None:
                full = self._lists[direction] = list(self.db.scalars(select(Message).where(
                    Message.user_id == self.user.id, Message.direction == direction)))
            if since is None:
                return list(full)
            return [m for m in full if (m.date or m.fetched_at) >= since]      # the same test as the query's coalesce
        q = select(Message).where(Message.user_id == self.user.id,
                                  Message.direction == direction)
        if since is not None:
            q = q.where(func.coalesce(Message.date, Message.fetched_at) >= since)
        return list(self.db.scalars(q))

    def sync_stamp(self) -> str:
        """b12: a short text that changes whenever a sync stored mail or finished (counts and times only): the page
        compares it to know whether a full look is needed."""
        n, top = self.db.execute(select(func.count(), func.max(Message.id)).where(Message.user_id == self.user.id)).one()
        boxes = "|".join(f"{b.id}.{int(b.last_sync_at.timestamp()) if b.last_sync_at else 0}.{b.months_read}.{1 if b.last_error else 0}"
                         for b in self.mailboxes())
        return f"{n}.{top or 0}.{boxes}"

    def digest_status(self) -> dict:
        """b12: the small answer the Digest asks while it waits (first sync, Fetch): only what the page needs."""
        boxes = self.mailboxes()
        return {"checking": len([b for b in boxes if b.sync_requested]),
                "reading": len([b for b in boxes if not b.last_sync_at and not b.last_error]),
                "stamp": self.sync_stamp()}

    def message(self, message_id: int) -> Message:
        msg = self.db.scalar(select(Message).where(
            Message.id == message_id, Message.user_id == self.user.id))
        if msg is None:
            raise HTTPException(404, "Not found")
        return msg

    def read_full_message(self, message_id: int, connect) -> dict:
        """Fetch one message's full text live (read-only) and return it for
        display. Nothing fetched here is stored. 404 for anyone else's."""
        from . import imap_client, normalize
        msg = self.message(message_id)
        mb = self.mailbox(msg.mailbox_id)
        if self.user.is_demo:                     # made-up mail: no server is ever contacted
            from . import demo
            return {"message": msg, "mailbox": mb, "text": demo.full_text(msg)}
        if msg.direction == "inbox":
            folder, validity = "INBOX", mb.inbox_uidvalidity
        else:
            folder, validity = mb.sent_folder, mb.sent_uidvalidity
        if not folder:
            raise imap_client.ImapError("this mailbox has not been read yet")
        def save(new_enc):
            mb.password_enc = new_enc
            self.db.commit()
        creds = msauth.mailbox_secret(self.user.id, mb.auth_type, mb.password_enc,
                                      self.box, self.ms, save, gm=self.gm)
        params = dict(user_id=self.user.id, host=mb.imap_host, port=mb.imap_port,
                      username=mb.username, **creds)
        conn = connect(params)
        try:
            raw = imap_client.fetch_message(conn, folder, msg.uid, validity)
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return {"message": msg, "mailbox": mb,
                "text": normalize.parse_message(raw, msg.uid)["full_text"]}

    # --- replies -----------------------------------------------------------
    def reply_context(self, message_id: int) -> dict:
        """What the compose/review pages show. Recipients are derived here from
        the stored original and nowhere else. 404 for anyone else's message."""
        msg = self.message(message_id)
        if msg.direction != "inbox":
            raise HTTPException(404, "Not found")
        mb = self.mailbox(msg.mailbox_id)
        own = {m.username for m in self.mailboxes() if "@" in m.username}
        own |= {m.from_addr for m in self.messages("sent")
                if m.mailbox_id == mb.id and m.from_addr}
        to = sender.reply_recipients(msg)
        return dict(message=msg, mailbox=mb, to=to,
                    cc_options=sender.cc_options(msg, own, to),
                    subject=sender.reply_subject(msg.subject),
                    can_send=bool(mb.smtp_host) and sender.valid_address(mb.username) is not None)

    def check_reply(self, message_id, body, cc_wanted) -> dict:
        """Validate a draft; returns the context plus clean body and chosen Cc.
        Raises sender.ReplyError (safe to show)."""
        ctx = self.reply_context(message_id)
        if not ctx["can_send"]:
            raise sender.ReplyError("This mailbox has no outgoing (SMTP) server set up. "
                                    "Add one under Mailboxes first.")
        ctx["body"] = sender.clean_body(sender.render_plain(body))
        ctx["cc"] = sender.validate_cc(ctx["cc_options"], cc_wanted)
        return ctx

    def queue_reply(self, message_id, body, cc_wanted, now=None) -> Outbox:
        now = now or utcnow()
        if self.user.is_demo:               # invariant 17: nothing can leave from a demo account, whatever route asks
            raise sender.ReplyError("This is the demo: a reply goes nowhere.")
        ctx = self.check_reply(message_id, body, cc_wanted)
        digest = sender.body_hash(ctx["body"])
        # Double-press / retry guard: the same reply to the same message is
        # refused while one is in flight or was sent in the last 10 minutes.
        # This user's sends take turns (held until the commit below), so two presses at the same moment cannot both
        # find nothing and both queue. FOR NO KEY UPDATE on Postgres; SQLite (development) has no row locks.
        self.db.execute(select(User.id).where(User.id == self.user.id).with_for_update(key_share=True))
        recent = self.db.scalars(select(Outbox).where(
            Outbox.user_id == self.user.id, Outbox.message_ref == message_id,
            Outbox.body_hash == digest,
            Outbox.status.in_(("queued", "sending", "sent")),
            Outbox.created_at >= now - timedelta(minutes=10))).first()
        if recent is not None:
            return recent
        irt, refs = sender.threading_headers(ctx["message"])
        row = Outbox(
            user_id=self.user.id, mailbox_id=ctx["mailbox"].id, message_ref=message_id,
            status="queued", created_at=now,
            send_after=now + timedelta(seconds=self.settings.undo_seconds),
            body_hash=digest, body_len=len(ctx["body"]), to_count=len(ctx["to"]),
            cc_count=len(ctx["cc"]), body_text=ctx["body"],
            to_json=json.dumps(ctx["to"]), cc_json=json.dumps(ctx["cc"]),
            subject=ctx["subject"], in_reply_to=irt, references=refs)
        self.db.add(row)
        self.db.commit()
        self.no_reply_conversation(message_id, outbox_id=row.id)   # Handled on send, stored here (the Mac's saveHandled)
        return row

    def outbox_item(self, outbox_id: int) -> Outbox:
        row = self.db.scalar(select(Outbox).where(
            Outbox.id == outbox_id, Outbox.user_id == self.user.id))
        if row is None:
            raise HTTPException(404, "Not found")
        return row

    def send_now_outbox(self, outbox_id: int, now=None) -> bool:
        """"Send now" skips the rest of the undo window of a reply that was already confirmed: one guarded
        UPDATE of a still-queued row's send_after. It cannot start a send, change a word or a recipient."""
        self.outbox_item(outbox_id)
        res = self.db.execute(update(Outbox).where(
            Outbox.id == outbox_id, Outbox.user_id == self.user.id,
            Outbox.status == "queued").values(send_after=now or utcnow()))
        self.db.commit()
        return res.rowcount == 1

    def cancel_outbox(self, outbox_id: int, now=None) -> bool:
        """Undo. Only a still-queued row can be cancelled (guarded UPDATE)."""
        row = self.outbox_item(outbox_id)
        res = self.db.execute(update(Outbox).where(
            Outbox.id == outbox_id, Outbox.user_id == self.user.id,
            Outbox.status == "queued").values(
                status="cancelled", cancelled_at=now or utcnow(), body_text="",
                to_json="[]", cc_json="[]", subject="", in_reply_to="", references=""))
        if res.rowcount == 1:                          # a reply that was handled on send comes back with its words
            for r in self.db.scalars(select(ConversationRule).where(
                    ConversationRule.user_id == self.user.id, ConversationRule.outbox_id == outbox_id)):
                self.db.delete(r)
        if res.rowcount == 1 and row.kind == "welcome" and row.entry_id:
            # the address stays burned in welcome_log (never welcomed twice); the entry says it was cancelled
            self.db.execute(update(IntakeEntry).where(IntakeEntry.id == row.entry_id, IntakeEntry.user_id == self.user.id)
                            .values(welcome="cancelled"))
        self.db.commit()
        return res.rowcount == 1


    # --- a reply that failed to send (owner decision 18 Dec 2026) ----------------------------------------
    def unhandle_failed_reply(self, outbox_id: int) -> bool:
        """Take off the Handled mark that this reply put on its conversation, and only that one, and only if it
        is still as the reply left it (a mark made by hand, or one the person pressed again over newer mail,
        stays). The conversation is back in the Digest."""
        row = self.outbox_item(outbox_id)
        if row.kind != "reply" or row.status != "failed" or row.message_ref is None:
            return False
        rule = self.db.scalar(select(ConversationRule).where(
            ConversationRule.user_id == self.user.id, ConversationRule.outbox_id == row.id))
        if rule is None:
            return False
        keys = self.thread_keys_all()
        made = max([m.id for m in self.messages("inbox") + self.messages("sent")
                    if keys.get(m.id, m.thread_id or f"msg{m.id}") == rule.thread_key
                    and m.fetched_at <= row.created_at] + [row.message_ref])
        if rule.through_id is not None and rule.through_id != made:
            return False                                   # the person changed it since
        self.db.delete(rule)
        self.db.commit()
        return True

    def failed_replies(self, now=None) -> list:
        """The warnings on the Digest, from stored state: replies the mail server refused whose saved text is
        still here. One per conversation (the newest), none while a new try for that message is in flight."""
        now = now or utcnow()
        rows = self.db.scalars(select(Outbox).where(
            Outbox.user_id == self.user.id, Outbox.kind == "reply", Outbox.status == "failed",
            Outbox.started_at > now - timedelta(days=sender.FAILED_KEEP_DAYS)).order_by(Outbox.id.desc())).all()
        live = [r for r in rows if r.body_text]
        if not live:
            return []
        busy = {r for r in self.db.scalars(select(Outbox.message_ref).where(
            Outbox.user_id == self.user.id, Outbox.kind == "reply", Outbox.status.in_(("queued", "sending"))))}
        out, seen = [], set()
        for r in live:
            if r.message_ref in seen or r.message_ref in busy:
                continue
            seen.add(r.message_ref)
            msg = self.db.scalar(select(Message).where(Message.id == r.message_ref, Message.user_id == self.user.id)) \
                if r.message_ref is not None else None
            out.append({"id": r.id, "to": json.loads(r.to_json or "[]"), "subject": r.subject,
                        "reason": sender.failure_reason(r.error_class), "when": r.started_at,
                        "message_id": r.message_ref if msg is not None and msg.direction == "inbox" else None,
                        "can_retry": msg is not None and msg.direction == "inbox",
                        "keep_until": (r.started_at + timedelta(days=sender.FAILED_KEEP_DAYS)).isoformat()})
        return out

    def failed_reply(self, outbox_id: int, now=None) -> Outbox:
        """One failed reply with its saved text; 404 for anyone else's, for one with no text left, or any other kind."""
        now = now or utcnow()
        row = self.outbox_item(outbox_id)
        if (row.kind != "reply" or row.status != "failed" or not row.body_text
                or row.started_at is None or row.started_at <= now - timedelta(days=sender.FAILED_KEEP_DAYS)):
            raise HTTPException(404, "Not found")
        return row

    def discard_failed_reply(self, outbox_id: int) -> bool:
        """Delete: the saved text of this conversation's failed replies goes. The journal row stays. Safe to press twice."""
        row = self.outbox_item(outbox_id)
        if row.kind != "reply" or row.status != "failed" or row.message_ref is None:
            raise HTTPException(404, "Not found")
        n = sender.wipe_failed_text(self.db, self.user.id, row.message_ref)
        self.db.commit()
        return n > 0

    def failed_replies_json(self) -> list:
        """For the export: the person's own unsent words, while they are still kept."""
        out = []
        for r in self.db.scalars(select(Outbox).where(
                Outbox.user_id == self.user.id, Outbox.kind == "reply", Outbox.status == "failed")
                .order_by(Outbox.id)):
            if r.body_text:
                out.append({"failed": r.started_at.isoformat() if r.started_at else "",
                            "to": json.loads(r.to_json or "[]"), "cc": json.loads(r.cc_json or "[]"),
                            "subject": r.subject, "text": r.body_text})
        return out

    # --- "needs no reply" rules (remembered, undoable) ----------------------
    def conversation_rule_keys(self) -> set:
        return set(self.db.scalars(select(ConversationRule.thread_key).where(
            ConversationRule.user_id == self.user.id)))

    def sender_rule_addresses(self) -> set:
        return {r.address for r in self.db.scalars(select(SenderRule).where(
            SenderRule.user_id == self.user.id))}

    def _thread_key_of(self, msg):
        return self.thread_keys_all().get(msg.id, msg.thread_id or f"msg{msg.id}")

    def thread_keys_all(self) -> dict:
        """{message id: conversation key} for every stored message (one pass over this user's rows)."""
        from . import conversations
        if self._lists is not None and "keys" in self._lists:
            return self._lists["keys"]
        pool = self.messages("inbox") + self.messages("sent")
        own = {m.username.lower() for m in self.mailboxes() if "@" in m.username}
        own |= {m.from_addr.lower() for m in pool if m.direction == "sent" and m.from_addr}
        keys = conversations.thread_keys(pool, own) if pool else {}
        if self._lists is not None:
            self._lists["keys"] = keys
        return keys

    def filed_context(self, data=None, now=None) -> dict:
        """b13: what `filed_for` needs, worked out once. `data` is the Digest's own build (today.build_today), so a
        whole page of rows is answered from one pass; without it the Digest is built here, as it always was."""
        if data is None:
            from . import today
            data = today.build_today(self, now)
        first = next((c for c in self.categories() if c.kind == "needs_you"), None)
        cats = self.categories()
        return {"need_keys": {r.key for r in list(data["waiting"]) + list(data["back"])},
                "need_name": first.name if first else "Needs you",
                "labels": {mb.id: mb.label for mb in self.mailboxes()},
                "sorter": self.sorter(), "names": {cat_mod.bid(c): c.name for c in cats},
                "pile_rules": self.pile_rules(), "keys": self.thread_keys_all()}

    def filed_for(self, msg, ctx) -> dict | None:
        """Where the Digest files this message and why (the Mac's "filed here because ..."): the bucket name and one
        plain sentence. Mail you sent is not filed anywhere. The wording is exactly what `filed_here` always said."""
        if msg.direction != "inbox":
            return None
        from . import digest
        key = ctx["keys"].get(msg.id, msg.thread_id or f"msg{msg.id}")
        if key in ctx["need_keys"]:
            return {"bucket": ctx["need_name"], "reason": "the newest message is from a person and nobody has answered it"}
        cb, why = classify.classify(msg.from_addr, msg.subject, msg.preview, msg.bulk)
        row = digest._row(msg, ctx["labels"], cb, why)
        b = ctx["sorter"].bucket_for(row)
        if (msg.from_addr or "").lower() in ctx["pile_rules"]:
            why = "you moved mail from this sender here"
        elif b != cb:
            why = "one of your own bucket rules puts it here"
        return {"bucket": ctx["names"].get(b, b), "reason": why}

    def filed_here(self, msg, now) -> dict | None:
        """The same answer for one message, built on its own (the opened-message call without the Digest rows)."""
        if msg.direction != "inbox":
            return None
        return self.filed_for(msg, self.filed_context(now=now))

    def thread_key(self, msg):
        return self._thread_key_of(msg)

    def handled_marks(self) -> dict:
        """{conversation key: (through_id, created_at)}: what Handled covers (the Mac's per-message HANDLED set)."""
        return {r.thread_key: (r.through_id, r.created_at) for r in self.db.scalars(
            select(ConversationRule).where(ConversationRule.user_id == self.user.id))}

    def correspondents(self) -> dict:
        """{address: times you wrote to it}: every To and Cc of every message you sent (the Mac's `correspondents()`)."""
        tally = {}
        for m in self.messages("sent"):
            for raw in (m.to_json, m.cc_json):
                for item in json.loads(raw or "[]"):
                    a = (item.get("email") or "").strip().lower()
                    if a:
                        tally[a] = tally.get(a, 0) + 1
        return tally

    def no_reply_conversation(self, message_id: int, outbox_id=None) -> ConversationRule:
        """Handled: mark the messages of this conversation that are stored now. A later message in it is new again
        (the Mac marks the message, not the conversation for ever)."""
        msg = self.message(message_id)
        keys = self.thread_keys_all()
        key = keys.get(msg.id, msg.thread_id or f"msg{msg.id}")
        through = max([i for i, k in keys.items() if k == key] + [msg.id])
        rule = self.db.scalar(select(ConversationRule).where(
            ConversationRule.user_id == self.user.id, ConversationRule.thread_key == key))
        if rule is None:
            rule = ConversationRule(user_id=self.user.id, thread_key=key, through_id=through, outbox_id=outbox_id)
            self.db.add(rule)
        else:
            rule.through_id = max(rule.through_id or 0, through)
        self.db.commit()
        return rule

    def never_reply_sender(self, message_id: int) -> SenderRule:
        """Mail from this message's sender never needs a reply."""
        msg = self.message(message_id)
        addr = (msg.from_addr or "").lower()
        if not addr:
            raise HTTPException(404, "Not found")
        rule = self.db.scalar(select(SenderRule).where(
            SenderRule.user_id == self.user.id,
            SenderRule.address_bidx == crypto.bidx(self.db, self.user.id, "sender_rules.address", addr)))
        if rule is None:
            rule = SenderRule(user_id=self.user.id, address=addr)
            self.db.add(rule)
            self.db.commit()
        return rule

    def undo_rule(self, kind: str, rule_id: int):
        model = {"conversation": ConversationRule, "sender": SenderRule}.get(kind)
        row = self.db.scalar(select(model).where(
            model.id == rule_id, model.user_id == self.user.id)) if model else None
        if row is None:
            raise HTTPException(404, "Not found")
        self.db.delete(row)
        self.db.commit()

    def rule_note(self, kind: str, rule_id: int):
        """Text for the undo bar, or None if there is no such rule of this user's."""
        model = {"conversation": ConversationRule, "sender": SenderRule}.get(kind)
        row = self.db.scalar(select(model).where(
            model.id == rule_id, model.user_id == self.user.id)) if model else None
        if row is None:
            return None
        if kind == "sender":
            return f"Mail from {row.address} will never show as waiting on you."
        return "That conversation is marked as needing no reply."

    # --- Later (reminders) and pile corrections ------------------------------
    def reminders(self) -> dict:
        """{thread_key: Reminder} for this user."""
        return {r.thread_key: r for r in self.db.scalars(
            select(Reminder).where(Reminder.user_id == self.user.id))}

    def set_reminder(self, message_id: int, remind_on: datetime) -> Reminder:
        msg = self.message(message_id)
        if msg.direction != "inbox":
            raise HTTPException(404, "Not found")
        key = self._thread_key_of(msg)
        row = self.db.scalar(select(Reminder).where(
            Reminder.user_id == self.user.id, Reminder.thread_key == key))
        if row is None:
            row = Reminder(user_id=self.user.id, thread_key=key,
                           message_id=msg.id, remind_on=remind_on)
            self.db.add(row)
        else:
            row.message_id, row.remind_on = msg.id, remind_on
        self.db.commit()
        return row

    def reminder(self, reminder_id: int):
        return self.db.scalar(select(Reminder).where(
            Reminder.id == reminder_id, Reminder.user_id == self.user.id))

    def undo_reminder(self, reminder_id: int):
        row = self.reminder(reminder_id)
        if row is None:
            raise HTTPException(404, "Not found")
        self.db.delete(row)
        self.db.commit()

    def pile_rules(self) -> dict:
        """{address: pile} corrections for this user."""
        return {r.address: r.pile for r in self.db.scalars(
            select(PileRule).where(PileRule.user_id == self.user.id))}

    def set_pile(self, message_id: int, pile: str) -> PileRule:
        """Legacy name of "wrong category": pile is a bucket id (money, c12, ...)."""
        return self.set_category(message_id, pile)[0]

    # --- lists for Settings (slice 41): this user's rows, headers only -----------
    def handled_rows(self) -> list:
        """[(ConversationRule, subject)] newest first; the subject comes from a stored message of that conversation."""
        rules = list(self.db.scalars(select(ConversationRule).where(ConversationRule.user_id == self.user.id)
                                     .order_by(ConversationRule.created_at.desc(), ConversationRule.id.desc())))
        if not rules:
            return []
        pool = self.messages("inbox") + self.messages("sent")
        own = {m.username.lower() for m in self.mailboxes() if "@" in m.username}
        own |= {m.from_addr.lower() for m in pool if m.direction == "sent" and m.from_addr}
        from . import conversations
        keys = conversations.thread_keys(pool, own)
        subj = {}
        for m in sorted(pool, key=lambda m: (m.date or m.fetched_at, m.id)):
            subj[keys.get(m.id, m.thread_id or f"msg{m.id}")] = m.subject
        return [(r, subj.get(r.thread_key, "")) for r in rules]

    def sender_rule_rows(self) -> list:
        return list(self.db.scalars(select(SenderRule).where(SenderRule.user_id == self.user.id)
                                    .order_by(SenderRule.created_at.desc(), SenderRule.id.desc())))

    def pile_rule_rows(self) -> list:
        return list(self.db.scalars(select(PileRule).where(PileRule.user_id == self.user.id)
                                    .order_by(PileRule.created_at.desc(), PileRule.id.desc())))

    def outbox_journal(self, limit: int = 15) -> list:
        """The journal of replies (status, times, counts; content is wiped once a row is final), newest first."""
        return list(self.db.scalars(select(Outbox).where(Outbox.user_id == self.user.id)
                                    .order_by(Outbox.created_at.desc(), Outbox.id.desc()).limit(limit)))

    def follow_up_contacts(self) -> list:
        """Visible contacts with a follow-up date, soonest first."""
        rows = [c for c in self.db.scalars(self._visible_contacts()) if c.follow_up]
        return sorted(rows, key=lambda c: (c.follow_up, c.id))

    def pile_rule(self, rule_id: int):
        return self.db.scalar(select(PileRule).where(
            PileRule.id == rule_id, PileRule.user_id == self.user.id))

    def undo_pile_rule(self, rule_id: int):
        row = self.pile_rule(rule_id)
        if row is None:
            raise HTTPException(404, "Not found")
        self.db.delete(row)
        self.db.commit()

    # --- Sign in with Microsoft ---------------------------------------------
    def start_oauth(self, verifier: str, mailbox_id: int | None = None) -> str:
        """Remember a pending sign-in; returns the `state` to send to Microsoft."""
        from .security import hash_token, new_token
        if mailbox_id is not None and mailbox_id != GOOGLE_STATE:
            self.mailbox(mailbox_id)                       # 404 if not yours
        now = utcnow()
        self.db.execute(delete(OAuthState).where(OAuthState.expires_at < now))
        state = new_token()
        self.db.add(OAuthState(
            user_id=self.user.id, state_hash=hash_token(state),
            verifier_enc=self.box.encrypt(verifier, self.user.id), mailbox_id=mailbox_id,
            expires_at=now + timedelta(minutes=10)))
        self.db.commit()
        return state

    def finish_oauth(self, state: str, google=False):
        """Spend a pending sign-in: (verifier, mailbox_id) or None. Single use,
        and only for the user who started it."""
        from .security import hash_token
        row = self.db.scalar(select(OAuthState).where(
            OAuthState.state_hash == hash_token(state or ""),
            OAuthState.user_id == self.user.id))
        if row is None:
            return None
        self.db.delete(row)
        self.db.commit()
        if row.expires_at < utcnow() or row.kind or (row.mailbox_id == GOOGLE_STATE) != google:
            return None
        return self.box.decrypt(row.verifier_enc, self.user.id), row.mailbox_id

    def save_microsoft_mailbox(self, email: str, refresh_token: str,
                               mailbox_id: int | None = None, sending: bool = True) -> Mailbox:
        """Add the Microsoft mailbox, or refresh the sign-in of an existing one
        (which must be the same account)."""
        enc = self.box.encrypt(refresh_token, self.user.id)
        if mailbox_id is not None:
            mb = self.mailbox(mailbox_id)
            if mb.auth_type != "microsoft" or mb.username.lower() != email.lower():
                raise ValueError("different account")
            mb.password_enc, mb.sync_requested, mb.last_error = enc, True, None
            mb.smtp_host = msauth.SMTP_HOST if sending else ""
            self.db.commit()
            return mb
        if self.mailbox_count() >= self.settings.mailbox_limit:
            raise MailboxLimitReached()
        mb = Mailbox(user_id=self.user.id, label=email, imap_host=msauth.IMAP_HOST,
                     imap_port=msauth.IMAP_PORT, username=email, password_enc=enc,
                     password_len=0, smtp_host=msauth.SMTP_HOST if sending else "",
                     smtp_port=msauth.SMTP_PORT, auth_type="microsoft",
                     sync_requested=True)
        self.db.add(mb)
        self.db.commit()
        return mb

    # --- Sign in with Google for a mailbox (googlemail.py) ---------------------
    def start_google_mail(self, verifier: str, email: str, mailbox_id: int | None = None,
                          hint: bool = False) -> str:
        """A pending Google mailbox sign-in, bound to this user. The typed address is kept encrypted with it."""
        from .security import hash_token, new_token
        if mailbox_id is not None:
            self.mailbox(mailbox_id)                       # 404 if not yours
        now = utcnow()
        self.db.execute(delete(OAuthState).where(OAuthState.expires_at < now))
        prefix, kind = ((googlemail.HINT_PREFIX, googlemail.HINT_KIND) if hint
                        else (googlemail.STATE_PREFIX, googlemail.STATE_KIND))
        state = prefix + new_token()
        self.db.add(OAuthState(
            user_id=self.user.id, state_hash=hash_token(state), kind=kind,
            verifier_enc=self.box.encrypt(verifier, self.user.id), mailbox_id=mailbox_id,
            data_enc=self.box.encrypt(email, self.user.id), expires_at=now + timedelta(minutes=10)))
        self.db.commit()
        return state

    def finish_google_mail(self, state: str, hint: bool = False):
        """Spend it: (verifier, mailbox_id, typed address) or None. Single use, only for the user who started it,
        and only a state of this kind."""
        from .security import hash_token
        row = self.db.scalar(select(OAuthState).where(
            OAuthState.state_hash == hash_token(state or ""), OAuthState.user_id == self.user.id,
            OAuthState.kind == (googlemail.HINT_KIND if hint else googlemail.STATE_KIND)))
        if row is None:
            return None
        out = (row.expires_at, row.verifier_enc, row.mailbox_id, row.data_enc)
        res = self.db.execute(delete(OAuthState).where(OAuthState.id == row.id))
        self.db.commit()
        if res.rowcount != 1 or out[0] < utcnow():
            return None
        return self.box.decrypt(out[1], self.user.id), out[2], self.box.decrypt(out[3], self.user.id)

    def add_google_address(self, address: str) -> None:
        """Remember that this user showed Google holds this address for them (kept in their own sealed preferences,
        in the export and gone with the account). Newest first, at most 10."""
        key = googlemail.same_key(address)
        have = [a for a in self.prefs().get("google_addresses", []) if googlemail.same_key(a) != key]
        self.set_prefs({"google_addresses": [address.lower()] + have[:9]})

    def other_google_addresses(self, address: str, limit: int = 3) -> list:
        """This user's OWN other Google addresses: confirmed at Google, or connected here. Never anyone else's."""
        seen, out = {googlemail.same_key(address)}, []
        boxes = [mb.username for mb in self.mailboxes()
                 if (mb.imap_host or "").lower() in (googlemail.IMAP_HOST, "imap.googlemail.com")]
        for a in self.prefs().get("google_addresses", []) + boxes:
            if "@" in a and googlemail.same_key(a) not in seen:
                seen.add(googlemail.same_key(a))
                out.append(a.lower())
        return out[:limit]

    def gmail_connected(self, address: str) -> bool:
        """Is this Gmail mailbox already here, however it was connected or spelled?"""
        key = googlemail.same_key(address)
        return any((mb.imap_host or "").lower() in (googlemail.IMAP_HOST, "imap.googlemail.com")
                   and googlemail.same_key(mb.username) == key for mb in self.mailboxes())

    def save_google_mailbox(self, email: str, refresh_token: str, mailbox_id: int | None = None) -> Mailbox:
        """Add the Google mailbox, or renew the permission of an existing one (which must be the same account)."""
        enc = self.box.encrypt(refresh_token, self.user.id)
        if mailbox_id is not None:
            mb = self.mailbox(mailbox_id)
            if mb.auth_type != "google" or googlemail.same_key(mb.username) != googlemail.same_key(email):
                raise ValueError("different account")
            mb.password_enc, mb.sync_requested, mb.last_error = enc, True, None
            self.db.commit()
            return mb
        if self.mailbox_count() >= self.settings.mailbox_limit:
            raise MailboxLimitReached()
        mb = Mailbox(user_id=self.user.id, label=email, imap_host=googlemail.IMAP_HOST,
                     imap_port=googlemail.IMAP_PORT, username=email, password_enc=enc,
                     password_len=0, smtp_host=googlemail.SMTP_HOST,
                     smtp_port=googlemail.SMTP_PORT, auth_type="google",
                     sync_requested=True)
        self.db.add(mb)
        self.db.commit()
        return mb

    # --- settings (morning mail) ----------------------------------------------
    def update_morning(self, enabled: bool, time_text: str, zone: str):
        from . import morning
        if not morning.valid_time(time_text) or not morning.valid_zone(zone):
            raise ValueError("bad settings")
        u = self.user
        # morning_last_date is never cleared: switching off and on again must not
        # send a second mail on a day that already had one.
        u.morning_enabled, u.morning_time, u.timezone = enabled, time_text, zone
        self.db.merge(u)
        self.db.commit()

    # --- AI drafts (only on a press, counted, redacted) ---------------------------
    def set_ai(self, enabled: bool):
        self.user.ai_enabled = enabled
        self.db.merge(self.user)
        self.db.commit()

    def ai_usage(self, now=None):
        """(used this month, monthly limit)."""
        now = now or utcnow()
        used = self.user.ai_count if self.user.ai_month == now.strftime("%Y-%m") else 0
        if self.own_ai_active() is not None:
            return used, 0                                # own key: no cap (0 = no limit)
        return used, self.settings.ai_monthly_limit

    def _reserve_draft(self, now) -> bool:
        """Count one draft, atomically; False when the month's limit is reached."""
        month = now.strftime("%Y-%m")
        uid = self.user.id
        self.db.execute(update(User).where(
            User.id == uid, (User.ai_month.is_(None)) | (User.ai_month != month))
            .values(ai_month=month, ai_count=0))
        res = self.db.execute(update(User).where(
            User.id == uid, User.ai_enabled.is_(True),
            User.ai_count < self.settings.ai_monthly_limit)
            .values(ai_count=User.ai_count + 1))
        self.db.commit()
        self.db.refresh(self.user)
        return res.rowcount == 1

    def _refund_draft(self):
        self.db.execute(update(User).where(User.id == self.user.id, User.ai_count > 0)
                        .values(ai_count=User.ai_count - 1))
        self.db.commit()
        self.db.refresh(self.user)

    # --- bring your own AI (slice 61): the user's own key, encrypted, never returned ----------
    def _ai_throttle(self, bucket, limit, window):
        """Per-user sliding window (limiter lives on the app; none when used directly)."""
        lim = getattr(self, "ai_limiter", None)
        if lim is not None and not lim.allow((self.user.id, bucket), limit, window, time.monotonic()):
            raise ai_mod.AiError(ai_mod.ERROR_TEXT["slow_down"], "slow_down")

    def own_ai(self):
        return self.db.scalar(select(AiKey).where(AiKey.user_id == self.user.id))

    def own_ai_active(self):
        row = self.own_ai()
        return row if row is not None and row.active and row.key_enc else None

    def own_ai_state(self):
        """What the page may show: never the key, only provider, `sk-...last4`, model and list."""
        row = self.own_ai()
        if row is None:
            return None
        return {"provider": row.provider, "name": ai_mod.PROVIDERS[row.provider]["name"],
                "hint": ai_mod.key_hint(row.last4), "model": row.model, "active": row.active,
                "models": json.loads(row.models_json or "[]")}

    def _own_provider(self, row, http, model=None, timeout=60):
        try:
            key = self.box.decrypt(row.key_enc, self.user.id)
        except DecryptError:
            raise ai_mod.AiError(ai_mod.ERROR_TEXT["unreadable"], "unreadable")
        return ai_mod.make_provider(row.provider, key, row.model if model is None else model, http,
                                    self.settings.allow_private_hosts, timeout)

    def save_own_key(self, provider, raw_key, http=None):
        """Check the key with the provider (GET /v1/models), keep it encrypted, keep the model list.
        Raises AiError (safe to show); a key that fails is not stored."""
        if self.user.is_demo:
            raise HTTPException(403)
        self._ai_throttle("check", 10, 3600)
        key = ai_mod.clean_key(raw_key)
        if provider not in ai_mod.PROVIDERS:
            raise ai_mod.AiError(ai_mod.ERROR_TEXT["bad_provider"], "bad_provider")
        if key is None:
            raise ai_mod.AiError(ai_mod.ERROR_TEXT["bad_key"], "bad_key")
        models = ai_mod.make_provider(provider, key, "", http, self.settings.allow_private_hosts).list_models()
        row = self.own_ai()
        if row is None:
            row = AiKey(user_id=self.user.id, provider=provider)
            self.db.add(row)
        keep = row.model if row.provider == provider and row.model in models else ""
        row.provider, row.key_enc = provider, self.box.encrypt(key, self.user.id)
        # Never silently "first in the list": a known good default, else the user picks.
        row.last4, row.models_json, row.model = key[-4:], json.dumps(models), keep or ai_mod.default_model(provider, models)
        row.active, row.updated_at = True, utcnow()
        self.db.commit()

    def test_own_key(self, http=None):
        """Ask the provider for the model list again (this proves the key still works) and refresh it."""
        row = self.own_ai()
        if row is None:
            raise HTTPException(404)
        self._ai_throttle("check", 10, 3600)
        models = self._own_provider(row, http).list_models()
        row.models_json = json.dumps(models)
        if row.model not in models:
            row.model = ai_mod.default_model(row.provider, models)
        self.db.commit()

    def set_own_model(self, model):
        row = self.own_ai()
        if row is None:
            raise HTTPException(404)
        if model not in json.loads(row.models_json or "[]"):
            raise ai_mod.AiError(ai_mod.ERROR_TEXT["bad_model"], "bad_model")
        row.model, row.updated_at = model, utcnow()
        self.db.commit()

    def set_ai_source(self, own: bool):
        row = self.own_ai()
        if own and (row is None or not row.key_enc):
            raise ai_mod.AiError(ai_mod.ERROR_TEXT["no_key"], "no_key")
        if row is not None:
            if row.active and not own:                 # leaving the user's own AI: sorting must be switched on again on purpose
                self.user.ai_sort_enabled = False
                self.db.merge(self.user)
            row.active = own
            self.db.commit()

    def remove_own_key(self):
        if self.own_ai_active() is not None:           # sorting was going to that key: off until switched on again
            self.user.ai_sort_enabled = False
            self.db.merge(self.user)
        self.db.execute(delete(AiKey).where(AiKey.user_id == self.user.id))
        self.db.commit()

    def ai_draft(self, message_id: int, connect, ai, now=None, own_http=None) -> dict:
        """A first draft for a reply, from the live message text. 404 for someone
        else's message. Raises ai_mod.AiError (safe to show). With "My own AI" chosen the draft
        goes to the user's own provider with their key: no monthly cap, and a failure is shown as
        their key failing, never retried with Mailroom's key."""
        now = now or utcnow()
        self.reply_context(message_id)                    # 404 unless an inbox message of ours
        own = self.own_ai_active()
        if own is None and ai is None:
            raise ai_mod.AiError("AI drafts are not available yet.")
        if not self.user.ai_enabled:
            raise ai_mod.AiError("AI drafts are switched off. Turn them on under Settings > AI.")
        if own is not None:
            if own.model not in json.loads(own.models_json or "[]"):
                raise ai_mod.AiError("Pick a model under Settings > AI first.", "bad_model")
            self._ai_throttle("draft", ai_mod.OWN_DRAFTS_PER_MINUTE, 60)
            client = self._own_provider(own, own_http)
        else:
            client = ai
            if not self._reserve_draft(now):
                raise ai_mod.AiError(f"You have used all {self.settings.ai_monthly_limit} AI "
                                     "drafts for this month.")
        try:
            full = self.read_full_message(message_id, connect)
            subject, text, counts = ai_mod.build_request(full["message"].subject, full["text"])
            body = client.draft(subject, text)
        except Exception as e:
            if own is None:
                self._refund_draft()
            if isinstance(e, (ai_mod.AiError, HTTPException)):
                raise
            raise ai_mod.AiError("Could not read the message to draft a reply. Try again "
                                 "in a moment.")
        return {"body": body, "removed": describe(counts)}

    # --- contacts (slice 31) ---------------------------------------------------------
    def _own_addresses(self, pool):
        own = {m.username.lower() for m in self.mailboxes() if "@" in m.username}
        own |= {m.from_addr.lower() for m in pool if m.direction == "sent" and m.from_addr}
        return own

    def sync_contacts(self):
        """Add contacts for people with a real two-way exchange (never newsletters,
        noreply, lists or automated senders), and refresh counts and dates. Addresses
        already tied to a contact (including a hidden "Not a contact") are never re-added."""
        pool = self.messages("inbox") + self.messages("sent")
        own = self._own_addresses(pool)
        per = {}

        def slot(email):
            return per.setdefault(email, {"name": "", "name_at": None, "in": 0, "out": 0,
                                          "first": None, "last": None})
        for m in pool:
            when = m.date or m.fetched_at
            if m.direction == "inbox":
                addr = (m.from_addr or "").lower()
                if addr in own or not contacts_mod.real_person(addr, m.bulk):
                    continue
                people = [(addr, m.from_name or "")]
            else:
                people = []
                for raw in (m.to_json, m.cc_json):
                    for i in json.loads(raw or "[]"):
                        e = (i.get("email") or "").lower()
                        if e and e not in own and contacts_mod.real_person(e):
                            people.append((e, i.get("name") or ""))
            for email, name in people:
                p = slot(email)
                p["in" if m.direction == "inbox" else "out"] += 1
                if name and (p["name_at"] is None or when >= p["name_at"]):
                    p["name"], p["name_at"] = name, when
                p["first"] = when if p["first"] is None else min(p["first"], when)
                p["last"] = when if p["last"] is None else max(p["last"], when)
        have = {e.email: e.contact_id for e in self.db.scalars(
            select(ContactEmail).where(ContactEmail.user_id == self.user.id))}
        now = utcnow()
        for email, p in sorted(per.items()):
            if email in have or not (p["in"] and p["out"]):
                continue
            c = Contact(user_id=self.user.id, name=p["name"], email=email,
                        kind=contacts_mod.guess_kind(p["name"]), created_at=now, updated_at=now)
            self.db.add(c)
            self.db.flush()
            self.db.add(ContactEmail(user_id=self.user.id, contact_id=c.id, email=email))
            have[email] = c.id
        by_contact = {}
        for email, cid in have.items():
            if email in per:
                by_contact.setdefault(cid, []).append(per[email])
        for c in self.db.scalars(select(Contact).where(Contact.user_id == self.user.id,
                                                       Contact.merged_into.is_(None))):
            rows = by_contact.get(c.id)
            if not rows:
                continue
            c.msg_in, c.msg_out = sum(r["in"] for r in rows), sum(r["out"] for r in rows)
            c.first_contact, c.last_contact = (min(r["first"] for r in rows),
                                               max(r["last"] for r in rows))
        try:
            self.db.commit()
        except IntegrityError:               # a parallel request added the same people
            self.db.rollback()

    def _visible_contacts(self):
        return select(Contact).where(Contact.user_id == self.user.id, Contact.hidden.is_(False),
                                     Contact.merged_into.is_(None))

    def nav_counts(self) -> dict:
        """Numbers for the tab bar: visible contacts, and projects that are not closed or archived."""
        contacts = self.db.scalar(select(func.count()).select_from(self._visible_contacts().subquery()))
        projects = sum(self.board_counts().values())      # open cards on ALL your boards, each judged by its own final stage
        return {"contacts": contacts or 0, "projects": projects or 0, "people": self.people_count()}

    def contacts_list(self, q="", kind="", tag="", sort="last"):
        """The visible contacts, filtered and sorted. q matches name, any email, organisation."""
        rows = list(self.db.scalars(self._visible_contacts()))
        emails = {}
        for e in self.db.scalars(select(ContactEmail).where(ContactEmail.user_id == self.user.id)):
            emails.setdefault(e.contact_id, []).append(e.email)
        q = (q or "").strip().lower()
        if q:
            rows = [c for c in rows if q in (c.name or "").lower() or q in (c.org_name or "").lower()
                    or any(q in e for e in emails.get(c.id, []))]
        if kind in contacts_mod.KINDS:
            rows = [c for c in rows if c.kind == kind]
        if tag:
            rows = [c for c in rows if tag.lower() in [t.lower() for t in contacts_mod.tag_list(c.tags)]]
        epoch = datetime(1970, 1, 1, tzinfo=utcnow().tzinfo)
        if sort == "name":
            rows.sort(key=lambda c: ((c.name or c.email).lower(), c.id))
        else:
            rows.sort(key=lambda c: (c.last_contact or epoch, c.id), reverse=True)
        return rows

    def contact_tags(self):
        """Your tags (names) in your order: the CRM filter, the Pipeline filter and the old pages use this."""
        return self.tag_names()

    def contact(self, contact_id: int, hidden_ok=False) -> Contact:
        c = self.db.scalar(select(Contact).where(Contact.id == contact_id,
                                                 Contact.user_id == self.user.id))
        if c is None or c.merged_into is not None or (c.hidden and not hidden_ok):
            raise HTTPException(404, "Not found")
        return c

    def contact_emails(self, contact_id: int):
        return [e.email for e in self.db.scalars(select(ContactEmail).where(
            ContactEmail.user_id == self.user.id, ContactEmail.contact_id == contact_id)
            .order_by(ContactEmail.id))]

    def contact_email_map(self) -> dict:
        """{contact id: [addresses]} for this user's contacts (one query, for the CRM list)."""
        out = {}
        for e in self.db.scalars(select(ContactEmail).where(ContactEmail.user_id == self.user.id)
                                 .order_by(ContactEmail.id)):
            out.setdefault(e.contact_id, []).append(e.email)
        return out

    def address_labels(self, contact_id: int) -> dict:
        """{address: label} for the addresses of one contact that carry a label (the Mac's `email_tags`)."""
        return {e.email: e.label for e in self.db.scalars(select(ContactEmail).where(
            ContactEmail.user_id == self.user.id, ContactEmail.contact_id == contact_id)) if (e.label or "").strip()}

    def known_address_labels(self) -> list:
        """Every label this user has typed, plus the Mac's two to start from (`knownTags`), for the suggestions."""
        seen = {"personal": "personal", "business": "business"}
        for e in self.db.scalars(select(ContactEmail).where(ContactEmail.user_id == self.user.id)):
            t = (e.label or "").strip()
            if t:
                seen[t.lower()] = t
        return sorted(seen.values(), key=str.lower)

    @staticmethod
    def clean_label(text) -> str:
        return " ".join(str(text or "").split())[:40]

    def _clean_labels(self, raw) -> dict:
        """{lower-case address: label} from the JSON the contact card sends; anything else is refused."""
        if raw in (None, ""):
            return {}
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            raise HTTPException(422, "Those address labels could not be read") from None
        if not isinstance(data, dict) or len(data) > 50:
            raise HTTPException(422, "Those address labels could not be read")
        out = {}
        for k, v in data.items():
            lab = self.clean_label(v)
            if lab and isinstance(k, str):
                out[k.strip().lower()[:320]] = lab
        return out

    def status_facts(self, now) -> dict:
        """What the CRM Status column needs beyond the contact itself, in the Mac's meaning (build_app.py:8071-8080).
        The Mac marks what is still waiting on Apply; the web has no Apply, so "waiting" is the last week.
        `edited`: someone changed it by hand (an edit still in the journal, not undone). `dup`: a contact made from a
        form entry that arrived with a match still in the CRM and that was not dismissed ("Not the same person")."""
        week = now - timedelta(days=7)
        edited = {cid for cid in self.db.scalars(select(ContactEdit.contact_id).where(
            ContactEdit.user_id == self.user.id, ContactEdit.undone.is_(False), ContactEdit.created_at >= week))}
        live = {c.id for c in self.db.scalars(self._visible_contacts())}
        dups = set()
        for e in self.db.scalars(select(IntakeEntry).where(
                IntakeEntry.user_id == self.user.id, IntakeEntry.contact_id.is_not(None),
                IntakeEntry.dup_contact_id.is_not(None))):
            saved = e.undo_json or ""
            if e.contact_id in live and e.dup_contact_id in live and '"edit"' not in saved and '"dismissed"' not in saved:
                dups.add(e.contact_id)
        return {"edited": edited, "dups": dups}

    def merged_counts(self) -> dict:
        """{kept contact id: how many contacts were merged into it}, for the CRM Status column."""
        out = {}
        for mid in self.db.scalars(select(Contact.merged_into).where(
                Contact.user_id == self.user.id, Contact.merged_into.is_not(None))):
            out[mid] = out.get(mid, 0) + 1
        return out

    def merged_from(self, contact_id: int, now=None) -> list:
        """Who was merged into this card (the Mac's merged_from): name, day, and, while the 30 seconds of invariant 23
        last, the log id that undoes it. Own rows only; nothing here changes anything."""
        now = now or utcnow()
        out = []
        for o in self.db.scalars(select(Contact).where(Contact.user_id == self.user.id,
                                                       Contact.merged_into == contact_id).order_by(Contact.id)):
            log = self.db.scalar(select(ContactMerge).where(
                ContactMerge.user_id == self.user.id, ContactMerge.kept_id == contact_id,
                ContactMerge.merged_id == o.id, ContactMerge.undone.is_(False)).order_by(ContactMerge.id.desc()))
            left = 0
            if log is not None:
                left = max(0, contacts_mod.MERGE_UNDO_SECONDS - int((now - log.created_at).total_seconds()))
            out.append({"id": o.id, "name": o.name or o.org_name or o.email or "(unnamed contact)",
                        "when": log.created_at.isoformat() if log is not None else "",
                        "merge_id": log.id if log is not None and left else 0, "seconds_left": left})
        return out

    def hidden_contacts(self):
        """"Not a contact" rows (restorable), never merged-away ones."""
        return list(self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id, Contact.hidden.is_(True), Contact.merged_into.is_(None))))

    def contact_ids_by_email(self) -> dict:
        """{address: contact id} for visible contacts: Today and the message view link names to cards."""
        ids = {c.id for c in self.db.scalars(self._visible_contacts())}
        return contacts_mod.AddressMap((e.email, e.contact_id) for e in self.db.scalars(
            select(ContactEmail).where(ContactEmail.user_id == self.user.id)) if e.contact_id in ids)

    def organisations(self):
        return [c for c in self.db.scalars(self._visible_contacts()) if c.kind == "organisation"]

    def _link_org(self, c):
        name = (c.org_name or "").strip().lower()
        c.org_contact_id = None
        if name:
            for o in self.organisations():
                if o.id != c.id and (o.name or "").strip().lower() == name:
                    c.org_contact_id = o.id
                    break

    def update_contact(self, contact_id: int, form: dict, commit: bool = True) -> ContactEdit:
        c = self.contact(contact_id)
        try:
            new = contacts_mod.clean_fields(form, strict=True)       # what was typed is refused, never cut quietly
        except contacts_mod.FieldTooLong as err:
            raise HTTPException(422, str(err)) from None
        cf = self._clean_cf(form)                                    # checked before anything is written
        addrs = self._clean_addresses(c, form["emails"]) if "emails" in form else None
        labels = self._clean_labels(form["email_labels"]) if "email_labels" in form else None
        try:
            if "tags" in new:
                new["tags"] = self.fit_tags(new["tags"], strict=True)
        except ValueError as err:
            raise HTTPException(422, str(err)) from None
        self.db.execute(delete(ContactEdit).where(
            ContactEdit.user_id == self.user.id, ContactEdit.created_at < utcnow() - timedelta(days=1)))
        before = contacts_mod.edit_snapshot(c)
        # Undo is scoped to the fields this edit touched: a later edit of another field is never rolled back with it.
        saved = {k: before[k] for k in new}
        if cf:
            changed = self.apply_field_values(c, cf)
            if changed["before"]:
                saved["_cf"] = changed
        if addrs is not None or labels is not None:
            have, had = self._address_list(c), self.address_labels(c.id)
            want = addrs if addrs is not None else have
            want_labels = {a: l for a, l in (labels if labels is not None else had).items() if a in want}
            if want != have or want_labels != had:
                saved["_emails"] = {"before": have, "after": want, "labels_before": had, "labels_after": want_labels}
                self._set_addresses(c, want, want_labels)
        edit = ContactEdit(user_id=self.user.id, contact_id=c.id, before_json=json.dumps(saved))
        self.db.add(edit)
        for k, v in new.items():
            setattr(c, k, v)
        self._link_org(c)
        c.updated_at = utcnow()
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return edit

    MAX_ADDRESSES = 10

    @staticmethod
    def _split_addresses(raw) -> list:
        return [p.strip() for p in re.split(r"[\n,;]+", raw or "") if p.strip()]

    def _address_list(self, c) -> list:
        """The contact's addresses, the primary first."""
        have = self.contact_emails(c.id)
        return ([c.email] if c.email in have else []) + [a for a in have if a != c.email]

    def _clean_addresses(self, c, raw) -> list:
        """Addresses typed on the contact card (one per line or comma separated, the first is the primary):
        validated, lower case, no repeats, none that belongs to another contact of this user (hidden too)."""
        out = []
        for part in re.split(r"[\n,;]+", raw or ""):
            a = part.strip().lower()[:320]
            if not a:
                continue
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", a):
                raise HTTPException(422, "That does not look like an email address")
            if a not in out:
                out.append(a)
        if len(out) > self.MAX_ADDRESSES:
            raise HTTPException(422, "At most %d addresses per contact" % self.MAX_ADDRESSES)
        for a in out:
            self._address_free(c, a)
        return out

    def _address_free(self, c, addr: str) -> None:
        owner = self.db.scalar(select(ContactEmail.contact_id).where(
            ContactEmail.user_id == self.user.id,
            ContactEmail.email_bidx == crypto.bidx(self.db, self.user.id, "contact_emails.email", addr)))
        if owner is not None and owner != c.id:
            raise HTTPException(409, "That address already belongs to another contact")

    def _set_addresses(self, c, addrs: list, labels: dict | None = None) -> None:
        """Make these the contact's addresses (first = main). `labels` ({address: label}) when given decides every
        row's label; otherwise labels stay as they are."""
        cur = self.contact_emails(c.id)
        for e in self.db.scalars(select(ContactEmail).where(
                ContactEmail.user_id == self.user.id, ContactEmail.contact_id == c.id)):
            if e.email not in addrs:
                self.db.delete(e)
            elif labels is not None:
                e.label = labels.get(e.email, "")
        self.db.flush()
        for a in addrs:
            if a not in cur:
                self.db.add(ContactEmail(user_id=self.user.id, contact_id=c.id, email=a,
                                         label=(labels or {}).get(a, "")))
        c.email = addrs[0] if addrs else ""
        self.db.flush()

    @staticmethod
    def _cf_form(form: dict) -> dict:
        """{field id: text} of the `cf_<id>` entries of a form (the contact panel's custom fields)."""
        out = {}
        for k, v in form.items():
            if isinstance(k, str) and k.startswith("cf_") and k[3:].isdigit() and len(k) < 14:
                out[int(k[3:])] = v
        return out

    def _clean_cf(self, form: dict) -> dict:
        raw = self._cf_form(form)
        if not raw:
            return {}
        try:
            return self.clean_field_values(raw)
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    def create_contact(self, form: dict, email: str = "", source: str = "manual", capped: bool = True,
                       commit: bool = True) -> Contact:
        """A contact the user typed in (the Mac's "+ New contact"). The address is optional; one already
        tied to a contact of this user (also a hidden one) is refused. Undo is discard_contact."""
        try:
            fields = contacts_mod.clean_fields(form, strict=capped)   # typed by hand: refused, never cut quietly
        except contacts_mod.FieldTooLong as err:
            raise HTTPException(422, str(err)) from None
        cf = self._clean_cf(form)
        try:
            if "tags" in fields:
                fields["tags"] = self.fit_tags(fields["tags"], strict=True)
        except ValueError as err:
            raise HTTPException(422, str(err)) from None
        # The Mac's new contact can hold several addresses, each with a label (`emails` lines, first = main).
        typed = [a for a in self._split_addresses(form.get("emails")) if a]
        if (email or "").strip():
            typed.insert(0, email)
        typed = list(dict.fromkeys(a.strip().lower()[:320] for a in typed))
        if len(typed) > self.MAX_ADDRESSES:
            raise HTTPException(422, "At most %d addresses per contact" % self.MAX_ADDRESSES)
        labels = self._clean_labels(form.get("email_labels"))
        for a in typed:
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", a):
                raise HTTPException(422, "That does not look like an email address")
        addr = typed[0] if typed else ""
        if not (fields.get("name") or fields.get("org_name") or addr):
            raise HTTPException(422, "Give the contact a name, a company or an address")
        for a in typed:
            if self.db.scalar(select(ContactEmail.id).where(
                    ContactEmail.user_id == self.user.id,
                    ContactEmail.email_bidx == crypto.bidx(self.db, self.user.id, "contact_emails.email", a))):
                raise HTTPException(409, "That address already belongs to a contact")
        now = utcnow()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if capped and (self.db.scalar(select(func.count(Contact.id)).where(
                Contact.user_id == self.user.id, Contact.source == "manual", Contact.created_at >= day_start)) or 0) >= 50:
            raise HTTPException(429, "That is enough new contacts for today. Try again tomorrow.")
        c = Contact(user_id=self.user.id, email=addr, source=source, created_at=now, updated_at=now)
        for k, v in fields.items():
            setattr(c, k, v)
        if "kind" not in fields:
            c.kind = contacts_mod.guess_kind(c.name)
        self.db.add(c)
        self.db.flush()
        for a in typed:
            self.db.add(ContactEmail(user_id=self.user.id, contact_id=c.id, email=a, label=labels.get(a, "")))
        if cf:
            self.apply_field_values(c, cf)
        self._link_org(c)
        try:
            self.db.commit() if commit else self.db.flush()
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(409, "That address already belongs to a contact")
        return c

    def _drop_made_project(self, project_id, contact_id) -> None:
        """Undo of the project made together with a contact (the phone form): only that project, only untouched
        and young, of this user and this contact. The row goes (nothing else points at a project made seconds ago)."""
        p = self.project(project_id, deleted_ok=True)
        if (p.contact_id != contact_id or p.source != "web" or p.updated_at != p.created_at
                or utcnow() - p.created_at > timedelta(minutes=5)
                or self.db.scalar(select(ProjectThread.id).where(ProjectThread.user_id == self.user.id,
                                                                 ProjectThread.project_id == p.id))):
            raise HTTPException(409, "This opportunity can no longer be taken back")
        self.db.execute(delete(ProjectEdit).where(ProjectEdit.user_id == self.user.id, ProjectEdit.project_id == p.id))
        self.db.execute(delete(Project).where(Project.id == p.id, Project.user_id == self.user.id))

    def discard_contact(self, contact_id: int, project_id=None) -> None:
        """Undo of create_contact: only a hand-made one, and only while nothing points at it. `project_id` is the
        project made with it by the phone form: taken back in the same transaction."""
        c = self.contact(contact_id, hidden_ok=True)
        uid = self.user.id
        if project_id:
            try:
                self._drop_made_project(int(project_id), c.id)
            except HTTPException:
                self.db.rollback()
                raise
        if (c.source not in ("manual", "intake") or c.hidden or c.updated_at != c.created_at
                or utcnow() - c.created_at > timedelta(minutes=5)
                or self.db.scalar(select(Project.id).where(Project.user_id == uid, Project.contact_id == c.id))
                or self.db.scalar(select(ContactMerge.id).where(
                    ContactMerge.user_id == uid, or_(ContactMerge.kept_id == c.id, ContactMerge.merged_id == c.id)))
                or self.db.scalar(select(Contact.id).where(
                    Contact.user_id == uid, or_(Contact.merged_into == c.id, Contact.org_contact_id == c.id)))):
            raise HTTPException(409, "This contact can no longer be taken back")
        self.db.execute(delete(ContactEmail).where(ContactEmail.user_id == self.user.id,
                                                   ContactEmail.contact_id == c.id))
        self.db.execute(delete(ContactFieldValue).where(ContactFieldValue.user_id == self.user.id,
                                                        ContactFieldValue.contact_id == c.id))
        self.db.execute(delete(Contact).where(Contact.id == c.id, Contact.user_id == self.user.id))
        self.db.commit()

    def contact_edit(self, edit_id: int):
        return self.db.scalar(select(ContactEdit).where(
            ContactEdit.id == edit_id, ContactEdit.user_id == self.user.id))

    def undo_contact_edit(self, edit_id: int) -> Contact:
        e = self.contact_edit(edit_id)
        if e is None or e.undone:
            raise HTTPException(404, "Not found")
        c = self.contact(e.contact_id)
        saved = json.loads(e.before_json)
        cf = saved.pop("_cf", None)
        em = saved.pop("_emails", None)
        if cf:
            self.check_values_unchanged(c.id, cf.get("after", {}))     # 409 when a value was changed since
        if em:
            if self._address_list(c) != em["after"]:
                raise HTTPException(409, "The addresses were changed since, so this cannot be undone")
            for a in em["before"]:
                self._address_free(c, a)
        for k, v in saved.items():
            if k == "tags":
                v = self.fit_tags(v, strict=False)          # a restored list never passes the tag limit
            if k in contacts_mod.EDITABLE or k in contacts_mod.FLAGS:
                setattr(c, k, v)
        if cf:
            self.revert_field_values(c.id, cf.get("before", {}))
        if em:
            self._set_addresses(c, em["before"], em.get("labels_before"))
        self._link_org(c)
        e.undone = True
        c.updated_at = utcnow()
        self.db.commit()
        return c

    def set_contact_hidden(self, contact_id: int, hidden: bool) -> Contact:
        """"Not a contact": hide it and stop auto-adding its addresses. Undo shows it again."""
        c = self.contact(contact_id, hidden_ok=True)
        c.hidden = hidden
        self.db.commit()
        return c

    def _merge_must_fit(self, keep, other) -> None:
        """Nothing is cut quietly: when the union of phone numbers, links or notes would not fit on one contact the
        merge is refused (409, nothing changed) and says which one."""
        if keep.phone and other.phone:
            have = [x.strip() for x in keep.phone.split(",") if x.strip()]
            for x in (y.strip() for y in other.phone.split(",")):
                if x and x not in have:
                    have.append(x)
            if len(", ".join(have)) > contacts_mod.LIMITS["phone"]:
                raise HTTPException(409, "Their phone numbers together are longer than %d characters, so they were not merged. "
                                         "Shorten one list first." % contacts_mod.LIMITS["phone"])
        kept, _bad, extra = contacts_mod.split_links(f"{keep.links}\n{other.links}")
        if extra:
            raise HTTPException(409, "Together they would have more than 10 links, so they were not merged. Take some out first.")
        if other.notes and other.notes not in (keep.notes or "") and len("\n\n---\n".join(
                x for x in (keep.notes, other.notes) if x)) > contacts_mod.LIMITS["notes"]:
            raise HTTPException(409, "Their notes together are longer than %d characters, so they were not merged. "
                                     "Shorten one first." % contacts_mod.LIMITS["notes"])

    def merge_contacts(self, keep_id: int, other_id: int, now=None) -> ContactMerge:
        now = now or utcnow()
        if keep_id == other_id:
            raise HTTPException(404, "Not found")
        keep, other = self.contact(keep_id), self.contact(other_id)
        self._merge_must_fit(keep, other)
        before = contacts_mod.snapshot(keep)
        before.update({"email": keep.email, "msg_in": keep.msg_in, "msg_out": keep.msg_out,
                       "first_contact": keep.first_contact.isoformat() if keep.first_contact else None,
                       "last_contact": keep.last_contact.isoformat() if keep.last_contact else None,
                       "org_contact_id": keep.org_contact_id})
        moved = [e for e in self.db.scalars(select(ContactEmail).where(
            ContactEmail.user_id == self.user.id, ContactEmail.contact_id == other.id))]
        relinked = [c for c in self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id, Contact.org_contact_id == other.id,
            Contact.id != keep.id))]
        if keep.org_contact_id == other.id:
            keep.org_contact_id = None
        moved_projects = [p for p in self.db.scalars(select(Project).where(
            Project.user_id == self.user.id, Project.contact_id == other.id))]
        for p in moved_projects:
            p.contact_id = keep.id
        log = ContactMerge(user_id=self.user.id, kept_id=keep.id, merged_id=other.id, created_at=now,
                           kept_before_json=json.dumps(before),
                           moved_emails_json=json.dumps({"emails": [e.id for e in moved],
                                                         "orgs": [c.id for c in relinked],
                                                         "projects": [p.id for p in moved_projects]}))
        self.db.add(log)
        for f in ("name", "org_name", "job_title", "phone", "location", "follow_up"):
            if not getattr(keep, f) and getattr(other, f):
                setattr(keep, f, getattr(other, f))
        if keep.kind == "unknown" and other.kind != "unknown":
            keep.kind = other.kind
        keep.tags = self.fit_tags(f"{keep.tags}, {other.tags}")
        mine = self.field_values(keep.id)
        gained = {}
        for fid, v in self.field_values(other.id).items():          # custom fields: fill what is empty, keep what is there
            if fid not in mine:
                self.db.add(ContactFieldValue(user_id=self.user.id, contact_id=keep.id, field_id=fid, value=v))
                gained[str(fid)] = v
        moved_json = json.loads(log.moved_emails_json)
        moved_json["fields"] = gained
        log.moved_emails_json = json.dumps(moved_json)
        keep.links = contacts_mod.clean_links(f"{keep.links}\n{other.links}")
        if other.notes and other.notes not in (keep.notes or ""):      # the Mac: concatenated with a rule between, never picked
            keep.notes = "\n\n---\n".join(x for x in (keep.notes, other.notes) if x)
        if keep.phone and other.phone:                                   # phone numbers are a list: unioned, not dropped
            have = [x.strip() for x in keep.phone.split(",") if x.strip()]
            for x in (y.strip() for y in other.phone.split(",")):
                if x and x not in have:
                    have.append(x)
            keep.phone = ", ".join(have)[:contacts_mod.LIMITS["phone"]]
        if not keep.email and other.email:
            keep.email = other.email
        keep.msg_in += other.msg_in
        keep.msg_out += other.msg_out
        dates = [d for d in (keep.first_contact, other.first_contact) if d]
        keep.first_contact = min(dates) if dates else None
        dates = [d for d in (keep.last_contact, other.last_contact) if d]
        keep.last_contact = max(dates) if dates else None
        for e in moved:
            e.contact_id = keep.id
        for c in relinked:
            c.org_contact_id = keep.id
        other.hidden, other.merged_into = True, keep.id
        keep.updated_at = now
        self.db.commit()
        return log

    def contact_merge(self, merge_id: int):
        return self.db.scalar(select(ContactMerge).where(
            ContactMerge.id == merge_id, ContactMerge.user_id == self.user.id))

    def undo_merge(self, merge_id: int, now=None) -> Contact:
        """Undo a merge within 30 seconds; anything later is refused (the log stays)."""
        now = now or utcnow()
        log = self.contact_merge(merge_id)
        if log is None:
            raise HTTPException(404, "Not found")
        if log.undone or now - log.created_at > timedelta(seconds=contacts_mod.MERGE_UNDO_SECONDS):
            raise HTTPException(409, "That merge can no longer be undone.")
        keep = self.contact(log.kept_id)
        if self.db.scalar(select(ContactMerge.id).where(
                ContactMerge.user_id == self.user.id, ContactMerge.kept_id == log.kept_id,
                ContactMerge.undone.is_(False), ContactMerge.id > log.id)) is not None:
            raise HTTPException(409, "Undo the newer merge first.")
        other = self.db.scalar(select(Contact).where(Contact.id == log.merged_id,
                                                     Contact.user_id == self.user.id))
        before, moved = json.loads(log.kept_before_json), json.loads(log.moved_emails_json)
        for k, v in before.items():
            if k in ("first_contact", "last_contact"):
                v = datetime.fromisoformat(v) if v else None
            setattr(keep, k, v)
        for e in self.db.scalars(select(ContactEmail).where(
                ContactEmail.user_id == self.user.id, ContactEmail.id.in_(moved["emails"] or [0]))):
            e.contact_id = other.id
        for c in self.db.scalars(select(Contact).where(
                Contact.user_id == self.user.id, Contact.id.in_(moved["orgs"] or [0]))):
            c.org_contact_id = other.id
        for p in self.db.scalars(select(Project).where(
                Project.user_id == self.user.id, Project.id.in_(moved.get("projects") or [0]))):
            p.contact_id = other.id
        for fid, v in (moved.get("fields") or {}).items():            # only what the merge filled in, and only if still as it left it
            for row in self.db.scalars(select(ContactFieldValue).where(
                    ContactFieldValue.user_id == self.user.id, ContactFieldValue.contact_id == keep.id,
                    ContactFieldValue.field_id == int(fid))):
                if row.value == v:
                    self.db.delete(row)
        other.hidden, other.merged_into = False, None
        log.undone = True
        self.db.commit()
        return keep

    def contact_conversations(self, contact_id: int, now=None):
        """(waiting, recent): this person's "waiting on you" conversations and their latest
        messages, headers only (links open the message view)."""
        from . import conversations
        now = now or utcnow()
        addrs = set(self.contact_emails(contact_id))
        pool = self.messages("inbox") + self.messages("sent")
        own = self._own_addresses(pool)
        waiting = [w for w in conversations.waiting_on_you(
            pool, own, now, self.handled_marks(), self.sender_rule_addresses())
            if (w.message.from_addr or "").lower() in addrs]

        def involves(m):
            if m.direction == "inbox":
                return (m.from_addr or "").lower() in addrs
            return any((i.get("email") or "").lower() in addrs
                       for raw in (m.to_json, m.cc_json) for i in json.loads(raw or "[]"))
        recent = sorted((m for m in pool if involves(m)),
                        key=lambda m: (m.date or m.fetched_at, m.id), reverse=True)[:10]
        return waiting, recent

    def contact_book(self) -> list:
        """Every visible contact as plain values, for the export."""
        out = []
        names = self.tag_name_map()
        labels = {f.id: f.label for f in self.contact_fields()}
        vals = {}
        for v in self.db.scalars(select(ContactFieldValue).where(ContactFieldValue.user_id == self.user.id)):
            if v.field_id in labels:
                vals.setdefault(v.contact_id, {})[labels[v.field_id]] = v.value
        everyone = self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id, Contact.merged_into.is_(None))).all()
        for c in sorted(everyone, key=lambda c: ((c.name or c.email).lower(), c.id)):
            out.append({"hidden": c.hidden, "name": c.name, "kind": c.kind, "email": c.email,
                        "other_emails": [e for e in self.contact_emails(c.id) if e != c.email],
                        "organisation": c.org_name, "job_title": c.job_title, "phone": c.phone,
                        "links": c.links.splitlines(), "location": c.location,
                        "tags": self.display_tags(c.tags, names), "notes": c.notes,
                        "fields": vals.get(c.id, {}),
                        "follow_up": c.follow_up, "imported_from": c.imported_from,
                        "first_contact": c.first_contact.isoformat() if c.first_contact else "",
                        "last_contact": c.last_contact.isoformat() if c.last_contact else "",
                        "messages_from_them": c.msg_in, "messages_to_them": c.msg_out})
        return out

    # --- projects (slice 32) ---------------------------------------------------------
    def _projects_q(self, archived=False):
        return select(Project).where(Project.user_id == self.user.id, Project.deleted.is_(False),
                                     Project.archived.is_(archived))

    def project(self, project_id: int, deleted_ok=False) -> Project:
        p = self.db.scalar(select(Project).where(Project.id == project_id,
                                                 Project.user_id == self.user.id))
        if p is None or (p.deleted and not deleted_ok):
            raise HTTPException(404, "Not found")
        return p

    def _snap_project(self, p, fields=None):
        d = {f: getattr(p, f) for f in projects_mod.EDITABLE if fields is None or f in fields}
        if "closed_at" in d:
            d["closed_at"] = p.closed_at.isoformat() if p.closed_at else None
        return d

    def _record_project(self, p, fields=None) -> ProjectEdit:
        """Remember the fields the change about to be made touches (all of them when `fields` is None), so
        undoing it puts back only those and never reverts a later edit of another field.
        Old undo rows, and projects deleted more than a day ago, are cleaned up here."""
        self._prune_projects()
        e = ProjectEdit(user_id=self.user.id, project_id=p.id, before_json=json.dumps(self._snap_project(p, fields)))
        self.db.add(e)
        return e

    def _prune_projects(self):
        cutoff = utcnow() - timedelta(days=projects_mod.UNDO_KEEP_DAYS)
        self.db.execute(delete(ProjectEdit).where(ProjectEdit.user_id == self.user.id,
                                                  ProjectEdit.created_at < cutoff))
        gone = [i for i in self.db.scalars(select(Project.id).where(
            Project.user_id == self.user.id, Project.deleted.is_(True), Project.updated_at < cutoff))]
        if gone:
            self.db.execute(delete(ProjectThread).where(ProjectThread.user_id == self.user.id,
                                                        ProjectThread.project_id.in_(gone)))
            self.db.execute(delete(Project).where(Project.user_id == self.user.id, Project.id.in_(gone)))
        self.db.commit()

    def projects_board(self, archived=False, board_id=None):
        """{stage: [Project]} of one board (the first by default) in rank order, every stage present."""
        self._prune_projects()
        bdef = self.board_def(board_id)
        board = {s["key"]: [] for s in bdef["stages"]}
        first = bdef["stages"][0]["key"]
        for p in self.db.scalars(self._projects_q(archived).where(Project.board_id == bdef["id"])):
            board.setdefault(p.stage if p.stage in board else first, []).append(p)
        for rows in board.values():
            rows.sort(key=lambda p: (p.rank, p.id))
        return board

    def _end_rank(self, stage, board_id=None):
        q = select(func.max(Project.rank)).where(Project.user_id == self.user.id, Project.stage == stage)
        if board_id is not None:
            q = q.where(Project.board_id == board_id)
        return (self.db.scalar(q) or 0.0) + 1.0

    def _valid_contact_id(self, contact_id):
        if contact_id in (None, "", 0):
            return None
        try:
            return self.contact(int(contact_id), hidden_ok=True).id
        except (HTTPException, ValueError):
            raise HTTPException(404, "Not found")

    def default_discipline(self, contact_id) -> str:
        if not contact_id:
            return ""
        c = self.contact(contact_id, hidden_ok=True)
        names = self.tag_name_map()
        for t in tags_mod.split(c.tags):
            if tags_mod.norm(t) in names:
                return names[tags_mod.norm(t)]
        return ""

    DEMO_PROJECTS = 50            # anyone can open a demo, so its board cannot grow without end

    def create_project(self, form: dict, contact_id=None, board_id=None, commit=True) -> Project:
        vals = projects_mod.clean(form)
        if not vals.get("title"):
            raise HTTPException(400, "An opportunity needs a title.")
        if self.user.is_demo and (self.db.scalar(select(func.count(Project.id)).where(
                Project.user_id == self.user.id)) or 0) >= self.DEMO_PROJECTS:
            raise HTTPException(429, "That is enough new opportunities for the demo.")
        self._prune_projects()
        now = utcnow()
        bdef = self.board_def(board_id)
        first = bdef["stages"][0]["key"]
        cid = self._valid_contact_id(contact_id)
        if "discipline" not in vals:                    # slice 56: the contact's first tag that is in your tag list
            vals["discipline"] = self.default_discipline(cid)
        p = Project(user_id=self.user.id, contact_id=cid, board_id=bdef["id"],
                    stage=first, rank=self._end_rank(first, bdef["id"]), created_at=now, updated_at=now, **vals)
        self.db.add(p)
        self.db.commit() if commit else self.db.flush()
        return p

    def update_project(self, project_id: int, form: dict, contact_id="keep") -> ProjectEdit:
        p = self.project(project_id)
        vals = projects_mod.clean(form)
        if "title" in vals and not vals["title"]:
            raise HTTPException(400, "An opportunity needs a title.")
        changed = {k for k, v in vals.items() if getattr(p, k) != v}
        if contact_id != "keep" and p.contact_id != self._valid_contact_id(contact_id):
            changed.add("contact_id")
        e = self._record_project(p, changed)
        for k, v in vals.items():
            setattr(p, k, v)
        if contact_id != "keep":
            p.contact_id = self._valid_contact_id(contact_id)
        p.updated_at = utcnow()
        self.db.commit()
        return e

    def move_project(self, project_id: int, stage: str, outcome=None, before_id=None) -> ProjectEdit:
        """Move to a stage of the project's own board (at the end, or just before another project of that stage)."""
        p = self.project(project_id)
        bdef = self.board_def(p.board_id)
        if stage not in bdef["keys"]:
            raise HTTPException(404, "Not found")
        before = None
        if str(before_id or "").isdecimal():
            before = self.project(int(before_id))
        e = self._record_project(p, {"stage", "outcome", "rank", "closed_at"})
        rows = [x for x in self.projects_board(board_id=bdef["id"]).get(stage, []) if x.id != p.id]
        if before is not None and before not in rows:
            before = None
        if before is None:
            p.rank = (rows[-1].rank + 1.0) if rows else 1.0
        else:
            i = rows.index(before)
            p.rank = (rows[i - 1].rank + before.rank) / 2 if i else before.rank - 1.0
        final = bdef["final"]
        if stage == final and p.stage != final:
            p.closed_at = utcnow()
        elif stage != final:
            p.closed_at = None
        was_final = p.stage == final
        p.stage = stage
        keep = p.outcome if (outcome is None and stage == final and was_final) else (outcome or "")
        p.outcome = self.fix_outcome(bdef, stage, keep)
        p.updated_at = utcnow()
        self.db.commit()
        return e

    def set_project_archived(self, project_id: int, archived: bool) -> ProjectEdit:
        p = self.project(project_id)
        # Back on the board puts the card at the BOTTOM of its stage (the Mac: store.py unarchive, build_app.py:6292);
        # the rank is journalled with the edit, so Undo puts it back where it was.
        e = self._record_project(p, {"archived", "rank"} if not archived else {"archived"})
        if not archived:
            p.rank = self._end_rank(p.stage, p.board_id)
        p.archived, p.updated_at = archived, utcnow()
        self.db.commit()
        return e

    def delete_project(self, project_id: int) -> ProjectEdit:
        p = self.project(project_id)
        e = self._record_project(p, {"deleted"})
        p.deleted, p.updated_at = True, utcnow()
        self.db.commit()
        return e

    def project_edit(self, edit_id: int):
        return self.db.scalar(select(ProjectEdit).where(
            ProjectEdit.id == edit_id, ProjectEdit.user_id == self.user.id))

    def undo_project_edit(self, edit_id: int) -> Project:
        e = self.project_edit(edit_id)
        if e is None or e.undone:
            raise HTTPException(404, "Not found")
        p = self.project(e.project_id, deleted_ok=True)
        before = json.loads(e.before_json)
        if any(k in before for k in ("board_id", "stage", "outcome")):     # never strand a card (slice 45)
            try:
                bdef = self.board_def(before.get("board_id", p.board_id))
            except HTTPException:
                raise HTTPException(409, "That board is gone, so this can't be undone.")
            stage = before.get("stage", p.stage)
            outcome = before.get("outcome", p.outcome)
            if stage not in bdef["keys"] or (outcome and (stage != bdef["final"] or outcome not in
                                                         {o["key"] for o in bdef["outcomes"]})):
                raise HTTPException(409, "That stage is gone, so this can't be undone.")
        for k, v in before.items():
            if k not in projects_mod.EDITABLE:
                continue
            if k == "closed_at":
                v = datetime.fromisoformat(v) if v else None
            setattr(p, k, v)
        e.undone = True
        p.updated_at = utcnow()
        self.db.commit()
        return p

    def link_conversation(self, project_id: int, message_id: int) -> ProjectThread:
        p = self.project(project_id)
        msg = self.message(message_id)
        key = self._thread_key_of(msg)
        row = self.db.scalar(select(ProjectThread).where(
            ProjectThread.project_id == p.id, ProjectThread.user_id == self.user.id,
            ProjectThread.thread_key == key))
        if row is None:
            row = ProjectThread(user_id=self.user.id, project_id=p.id, thread_key=key,
                                message_id=msg.id)
            self.db.add(row)
            self.db.commit()
        return row

    def project_for_message(self, message_id: int):
        """The live (not archived, not deleted) project this message's conversation is already on, or None:
        the card shows "Opp ✓" and opens it instead of making a second one (the Mac's trackOpp)."""
        msg = self.message(message_id)
        if self.db.scalar(select(ProjectThread.id).where(ProjectThread.user_id == self.user.id).limit(1)) is None:
            return None             # b13: nothing is linked yet, so the conversation key is not needed (it reads every message)
        key = self._thread_key_of(msg)
        for link in self.db.scalars(select(ProjectThread).where(
                ProjectThread.user_id == self.user.id, ProjectThread.thread_key == key).order_by(ProjectThread.id)):
            p = self.db.scalar(self._projects_q(False).where(Project.id == link.project_id))
            if p is not None:
                return p
        return None

    def intake_name(self) -> str:
        """The name the user chose for "Let's stay in contact": the sign-off on the reply openings, when set."""
        row = self.db.scalar(select(IntakeSetting).where(IntakeSetting.user_id == self.user.id))
        return (row.display_name or "").strip() if row is not None else ""

    def track_message(self, message_id: int) -> Project:
        """"Track as project": title from the subject, contact from the sender, conversation linked."""
        from . import conversations
        msg = self.message(message_id)
        title = conversations._PREFIX_RE.sub("", msg.subject or "").strip() or "New opportunity"
        addr = (msg.from_addr or "").lower()
        if msg.direction == "sent":
            addr = ""
        self.sync_contacts()
        cid = self.contact_ids_by_email().get(addr)
        p = self.create_project({"title": title}, contact_id=cid)
        self.link_conversation(p.id, message_id)
        return p

    def project_conversations(self, project_id: int):
        """Linked conversations as headers only: the latest message of each and the count."""
        from . import conversations
        p = self.project(project_id)
        links = list(self.db.scalars(select(ProjectThread).where(
            ProjectThread.project_id == p.id, ProjectThread.user_id == self.user.id)))
        if not links:
            return []
        pool = self.messages("inbox") + self.messages("sent")
        keys = conversations.thread_keys(pool, self._own_addresses(pool))
        out = []
        for link in links:
            msgs = [m for m in pool if keys.get(m.id) == link.thread_key]
            if msgs:
                last = max(msgs, key=lambda m: (m.date or m.fetched_at, m.id))
                out.append({"message": last, "count": len(msgs)})
        return out

    def contact_projects(self, contact_id: int, archived=False):
        return list(self.db.scalars(self._projects_q(archived).where(Project.contact_id == contact_id)
                                    .order_by(Project.id.desc())))

    def archived_projects(self):
        """Archived projects, newest change first (the CRM panel and the board's way back)."""
        self._prune_projects()
        return list(self.db.scalars(self._projects_q(True).order_by(Project.updated_at.desc(), Project.id.desc())))

    def project_mail_ids(self) -> dict:
        """{project id: id of a stored message of its newest linked conversation} (only messages still stored)."""
        links = list(self.db.scalars(select(ProjectThread).where(ProjectThread.user_id == self.user.id)
                                     .order_by(ProjectThread.id)))
        have = {i for i in self.db.scalars(select(Message.id).where(
            Message.user_id == self.user.id, Message.id.in_([l.message_id for l in links] or [0])))}
        out = {l.project_id: l.message_id for l in links if l.message_id in have}
        # The Mac's oppMailId: the mail the card was made from, else the last mail you sent that contact.
        need = [p for p in self.db.scalars(select(Project).where(
            Project.user_id == self.user.id, Project.deleted.is_(False), Project.contact_id.is_not(None)))
            if p.id not in out]
        if need:
            last = self.last_sent_to_contacts()
            for p in need:
                if p.contact_id in last:
                    out[p.id] = last[p.contact_id].id
        return out

    def later_reminders(self) -> list:
        """[(Reminder, Message)] for conversations put off with Later (headers only; gone messages skipped)."""
        rems = list(self.db.scalars(select(Reminder).where(Reminder.user_id == self.user.id)
                                    .order_by(Reminder.remind_on, Reminder.id)))
        msgs = {m.id: m for m in self.db.scalars(select(Message).where(
            Message.user_id == self.user.id, Message.id.in_([r.message_id for r in rems] or [0])))}
        return [(r, msgs[r.message_id]) for r in rems if r.message_id in msgs]

    def last_sent_to_contacts(self) -> dict:
        """{contact id: newest Message you sent to any address of that contact} (headers only). One pass over the
        sent mail, for the reminder cards and the Settings list (the Mac's attach_last_sent)."""
        by_email = self.contact_ids_by_email()
        out = {}
        sent = sorted(self.messages("sent"), key=lambda m: (m.date or m.fetched_at, m.id), reverse=True)
        for m in sent:
            for raw in (m.to_json, m.cc_json):
                try:
                    people = json.loads(raw or "[]")
                except ValueError:
                    continue
                for p in people:
                    cid = by_email.get((p.get("email") or "").lower()) if isinstance(p, dict) else None
                    if cid and cid not in out:
                        out[cid] = m
        return out

    def project_contact_names(self) -> dict:
        names = {c.id: (c.name or c.email) for c in self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id))}
        return names

    def next_steps_due(self, now) -> list:
        """Projects whose next step is due today or earlier (not closed, archived or deleted)."""
        today = now.strftime("%Y-%m-%d")
        finals = self.final_keys()
        rows = [p for p in self.db.scalars(self._projects_q())
                if p.stage not in finals and p.due and p.due <= today]
        return sorted(rows, key=lambda p: (p.due, p.id))

    def project_book(self) -> list:
        names = self.project_contact_names()
        defs = self.board_defs()
        stage_names = {s["key"]: s["name"] for d in defs for s in d["stages"]}
        out_names = {o["key"]: o["name"] for d in defs for o in d["outcomes"]}
        board_names = {d["id"]: d["name"] for d in defs}
        out = []
        for p in self.db.scalars(select(Project).where(Project.user_id == self.user.id,
                                                       Project.deleted.is_(False)).order_by(Project.id)):
            out.append({"title": p.title, "contact": names.get(p.contact_id, ""),
                        "organisation": p.org_name, "stage": stage_names.get(p.stage, p.stage),
                        "outcome": out_names.get(p.outcome, ""), "board": board_names.get(p.board_id, ""), "next_step": p.next_step,
                        "due": p.due, "notes": p.notes, "archived": p.archived, "discipline": p.discipline or "",
                        "created": p.created_at.isoformat(),
                        "closed": p.closed_at.isoformat() if p.closed_at else ""})
        return out

    # --- connected apps: personal access tokens (slice 33) ---------------------------
    def tokens(self):
        return list(self.db.scalars(select(ApiToken).where(
            ApiToken.user_id == self.user.id, ApiToken.revoked_at.is_(None)).order_by(ApiToken.id)))

    def create_token(self, name: str):
        """(row, raw token). The raw token is returned once and never stored."""
        from . import tokens as tokens_mod
        if len(self.tokens()) >= tokens_mod.MAX_TOKENS:
            raise TokenLimitReached()
        raw = tokens_mod.make_token()
        row = ApiToken(user_id=self.user.id, name=" ".join((name or "").split())[:100] or "App",
                       token_hash=security.hash_token(raw), scope="sync")
        self.db.add(row)
        self.db.commit()
        n = self.db.scalar(select(func.count()).select_from(ApiToken).where(
            ApiToken.user_id == self.user.id, ApiToken.revoked_at.is_(None), ApiToken.id <= row.id)) or 0
        if n > tokens_mod.MAX_TOKENS:                 # a parallel request got in first
            self.db.delete(row)
            self.db.commit()
            raise TokenLimitReached()
        return row, raw

    def revoke_token(self, token_id: int):
        row = self.db.scalar(select(ApiToken).where(
            ApiToken.id == token_id, ApiToken.user_id == self.user.id, ApiToken.revoked_at.is_(None)))
        if row is None:
            raise HTTPException(404, "Not found")
        row.revoked_at = utcnow()
        self.db.commit()

    # --- your data ---------------------------------------------------------------
    def export_data(self) -> dict:
        """Everything kept about this user, as plain rows (headers only, no text)."""
        from . import conversations
        labels = {m.id: m.label for m in self.mailboxes()}
        pool = self.messages("inbox") + self.messages("sent")
        own = {m.username.lower() for m in self.mailboxes() if "@" in m.username}
        own |= {m.from_addr.lower() for m in pool if m.direction == "sent" and m.from_addr}
        keys = conversations.thread_keys(pool, own)

        def addrs(raw):
            return [i for i in json.loads(raw or "[]") if i.get("email")]

        people = {}
        conv = []
        for m in sorted(pool, key=lambda m: (m.date or m.fetched_at, m.id)):
            when = (m.date or m.fetched_at).isoformat()
            to, cc = addrs(m.to_json), addrs(m.cc_json)
            conv.append({"date": when, "direction": m.direction, "mailbox": labels.get(m.mailbox_id, ""),
                         "from": m.from_addr, "to": ", ".join(i["email"] for i in to),
                         "cc": ", ".join(i["email"] for i in cc), "subject": m.subject or "",
                         "conversation": keys.get(m.id, "")})
            others = ([(m.from_name, m.from_addr)] if m.direction == "inbox"
                      else [(i.get("name", ""), i["email"]) for i in to + cc])
            for name, email in others:
                email = (email or "").lower()
                if not email or email in own:
                    continue
                p = people.setdefault(email, {"name": "", "email": email, "received": 0, "sent": 0, "last": ""})
                p["name"] = p["name"] or name or ""
                p["received" if m.direction == "inbox" else "sent"] += 1
                p["last"] = max(p["last"], when)
        reminders = [{"conversation": r.thread_key, "remind_on": r.remind_on.isoformat(),
                      "created": r.created_at.isoformat()} for r in self.reminders().values()]
        names = {cat_mod.bid(c): c.name for c in self.categories()}
        corrections = [{"address": a, "pile": names.get(p, p), "created": ""} for a, p in self.pile_rules().items()]
        cats = self.categories_json()
        rules = [{"kind": "conversation", "what": k, "created": ""} for k in sorted(self.conversation_rule_keys())]
        rules += [{"kind": "sender", "what": a, "created": ""} for a in sorted(self.sender_rule_addresses())]
        self.sync_contacts()
        return {"contacts": sorted(people.values(), key=lambda c: c["email"]), "reminders": reminders,
                "contact_book": self.contact_book(), "project_book": self.project_book(),
                "boards": [{"name": d["name"], "stages": [s["name"] for s in d["stages"]],
                            "outcomes": [o["name"] for o in d["outcomes"]]} for d in self.board_defs()],
                "corrections": corrections, "rules": rules, "categories": cats, "conversations": conv,
                "intake": self.intake_entries_json(), "welcome": self.welcome_json(),
                "usage": {"days_opened": self.user.active_days or 0, "last_day_counted": self.user.active_last_day or "",
                          "chip_in_note_hidden_until": self.user.donate_hide_until.isoformat() if self.user.donate_hide_until else ""},
                "failed_replies": self.failed_replies_json(), "preferences": self.prefs(), "tags": self.tags_json(), "contact_fields": self.fields_json(),
                "feedback": [{"created": f.created_at.isoformat(), "screen": f.screen, "text": f.text}
                             for f in self.db.scalars(select(Feedback).where(
                                 Feedback.user_id == self.user.id).order_by(Feedback.id))]}

    def change_journal(self):
        """Every change Mailroom made to this user's mailboxes: replies sent
        and the copies filed in Sent. Journal fields only, never the text."""
        labels = {m.id: m.label for m in self.mailboxes()}
        rows = self.db.scalars(select(Outbox).where(Outbox.user_id == self.user.id)
                               .order_by(Outbox.id.desc())).all()
        return [{"id": r.id, "mailbox": labels.get(r.mailbox_id, ""), "status": r.status,
                 "when": r.sent_at or r.cancelled_at or r.created_at, "to_count": r.to_count,
                 "cc_count": r.cc_count, "body_len": r.body_len, "filed": r.filed, "kind": r.kind,
                 "error": r.error_class or r.file_error_class or ""} for r in rows]

    def set_export_monthly(self, enabled: bool):
        self.user.export_monthly = enabled
        self.db.merge(self.user)
        self.db.commit()

    def add_feedback(self, text, screen, shot, shot_type, now):
        """Save one feedback note for this user (at most FEEDBACK_PER_DAY a day)."""
        from datetime import timedelta
        from .beta import FEEDBACK_PER_DAY
        row = Feedback(user_id=self.user.id, created_at=now, screen=screen, text=text,
                       shot=shot or None, shot_type=shot_type if shot else "")
        self.db.add(row)
        self.db.commit()
        # Insert first, then count: parallel requests cannot all slip under the cap.
        n = self.db.scalar(select(func.count()).select_from(Feedback).where(
            Feedback.user_id == self.user.id, Feedback.created_at >= now - timedelta(days=1),
            Feedback.id <= row.id)) or 0
        if n > FEEDBACK_PER_DAY:
            self.db.delete(row)
            self.db.commit()
            return None
        return row

    # --- slice 67: support access (only with the user's yes) and the staff access log ------------
    def support_status(self, now=None) -> dict:
        from . import accesslog
        now = now or utcnow()
        return {"on": accesslog.support_active(self.user, now), "until": self.user.support_until}

    def set_support_access(self, on: bool, now=None):
        """On: Mailroom support may look at this account for 24 hours, then it ends by itself. Logged both ways."""
        from . import accesslog
        now = now or utcnow()
        was = accesslog.support_active(self.user, now)
        self.db.execute(update(User).where(User.id == self.user.id).values(
            support_until=accesslog.support_until(now) if on else None))
        if on or was:
            accesslog.record(self.db, "support_on" if on else "support_off", "user", user_id=self.user.id, now=now)
        self.db.commit()
        self.db.refresh(self.user)

    def access_log(self) -> list:
        from . import accesslog
        return [{"at": r.at, "staff": r.actor in accesslog.STAFF, "words": accesslog.WORDS.get(r.action, r.action)}
                for r in accesslog.rows_for(self.db, self.user.id)]

    def delete_everything(self):
        """Really delete every row of this user, then the user."""
        uid = self.user.id
        for model in (AiSort, AiKey, WelcomeLog, WelcomeSetting, IntakeEntry, IntakeSetting, PackRun, UserPref, BoardEdit, BoardOutcome, BoardStage, Board, TagEdit, ContactFieldValue, ContactField, Tag, CategoryEdit, CategoryRule, Category, ImportDraft, ImportRun, ContactAccount, SyncConflict, ApiToken, ProjectEdit, ProjectThread, Project, ContactMerge, ContactEdit, ContactEmail, Contact, Feedback, UserDay, Outbox, OAuthState, Reminder, PileRule, ConversationRule, SenderRule,
                      Message, Mailbox, Session, AccessLog, UserKey):
            self.db.execute(delete(model).where(model.user_id == uid))     # the data key last: any copy left is unreadable
        self.db.execute(delete(LoginToken).where(LoginToken.email == self.user.email))
        self.db.execute(delete(InviteTicket).where(InviteTicket.email == self.user.email))
        # Accounting: the order number, amount and status stay; the email address goes.
        self.db.execute(update(Payment).where((Payment.email == self.user.email.lower()) | (Payment.user_ref == uid)).values(email=""))
        self.db.execute(update(InviteCode).where(InviteCode.used_by_user_id == uid).values(used_by_user_id=None, invited_email_hash=None))
        self.db.execute(delete(User).where(User.id == uid))
        self.db.commit()

    # --- measures (counted per user; no mail content) -------------------------------
    def record_open(self, now, has_data: bool):
        """Called when Today is shown: remember the day, and the first time it
        showed real data (minutes from sign-up to that moment is a measure)."""
        from sqlalchemy.exc import IntegrityError
        day = now.strftime("%Y-%m-%d")
        have = self.db.scalar(select(UserDay.id).where(UserDay.user_id == self.user.id,
                                                       UserDay.day == day))
        if have is None:
            try:
                self.db.add(UserDay(user_id=self.user.id, day=day))
                self.db.commit()
            except IntegrityError:
                self.db.rollback()
        if has_data and self.user.first_today_at is None:
            self.db.execute(update(User).where(User.id == self.user.id, User.first_today_at.is_(None))
                            .values(first_today_at=now))
            self.db.commit()
            self.db.refresh(self.user)
