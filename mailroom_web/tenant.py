"""The only door to customer data.

Every read and write of a customer table goes through TenantScope, which
cannot be built without a user and puts `user_id == scope.user.id` on every
query. A row that belongs to someone else is indistinguishable from a row
that does not exist: 404. Routes must not query models directly (a test
checks this).
"""

import json
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update

from .config import Settings
from . import sender
from . import ai as ai_mod, classify, msauth
from .models import (Feedback, InviteCode, LoginToken, Payment, UserDay, ConversationRule, Mailbox, Message, OAuthState, Outbox, PileRule,
                     Reminder,
                     SenderRule, Session, User, utcnow)
from .redact import describe
from .security import SecretBox


class MailboxLimitReached(Exception):
    pass


class TenantScope:
    def __init__(self, db, user: User, settings: Settings, secretbox: SecretBox):
        if user is None or user.id is None:
            raise ValueError("TenantScope requires a user")
        self.db, self.user, self.settings, self.box = db, user, settings, secretbox
        self.ms = None                 # the Microsoft OAuth client, set by the app

    # --- mailboxes ---------------------------------------------------------
    def mailboxes(self):
        return list(self.db.scalars(
            select(Mailbox).where(Mailbox.user_id == self.user.id).order_by(Mailbox.id)))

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
        if mb.auth_type == "microsoft":
            # Signed in with Microsoft: only the name can be edited here.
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
        if mb.auth_type == "microsoft":
            raise HTTPException(404, "Not found")      # holds a token, not a password
        return self.box.decrypt(mb.password_enc, self.user.id)

    # --- messages ----------------------------------------------------------
    def message_count(self, mailbox_id=None) -> int:
        q = select(func.count()).select_from(Message).where(Message.user_id == self.user.id)
        if mailbox_id is not None:
            q = q.where(Message.mailbox_id == mailbox_id)
        return self.db.scalar(q) or 0

    def messages(self, direction: str, since: datetime | None = None):
        q = select(Message).where(Message.user_id == self.user.id,
                                  Message.direction == direction)
        if since is not None:
            q = q.where(func.coalesce(Message.date, Message.fetched_at) >= since)
        return list(self.db.scalars(q))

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
                                      self.box, self.ms, save)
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
        ctx["body"] = sender.clean_body(body)
        ctx["cc"] = sender.validate_cc(ctx["cc_options"], cc_wanted)
        return ctx

    def queue_reply(self, message_id, body, cc_wanted, now=None) -> Outbox:
        now = now or utcnow()
        ctx = self.check_reply(message_id, body, cc_wanted)
        digest = sender.body_hash(ctx["body"])
        # Double-press / retry guard: the same reply to the same message is
        # refused while one is in flight or was sent in the last 10 minutes.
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
        return row

    def outbox_item(self, outbox_id: int) -> Outbox:
        row = self.db.scalar(select(Outbox).where(
            Outbox.id == outbox_id, Outbox.user_id == self.user.id))
        if row is None:
            raise HTTPException(404, "Not found")
        return row

    def cancel_outbox(self, outbox_id: int, now=None) -> bool:
        """Undo. Only a still-queued row can be cancelled (guarded UPDATE)."""
        self.outbox_item(outbox_id)
        res = self.db.execute(update(Outbox).where(
            Outbox.id == outbox_id, Outbox.user_id == self.user.id,
            Outbox.status == "queued").values(
                status="cancelled", cancelled_at=now or utcnow(), body_text="",
                to_json="[]", cc_json="[]", subject="", in_reply_to="", references=""))
        self.db.commit()
        return res.rowcount == 1

    # --- "needs no reply" rules (remembered, undoable) ----------------------
    def conversation_rule_keys(self) -> set:
        return set(self.db.scalars(select(ConversationRule.thread_key).where(
            ConversationRule.user_id == self.user.id)))

    def sender_rule_addresses(self) -> set:
        return set(self.db.scalars(select(SenderRule.address).where(
            SenderRule.user_id == self.user.id)))

    def _thread_key_of(self, msg):
        from . import conversations
        pool = self.messages("inbox") + self.messages("sent")
        own = {m.username.lower() for m in self.mailboxes() if "@" in m.username}
        own |= {m.from_addr.lower() for m in pool
                if m.direction == "sent" and m.from_addr}
        return conversations.thread_keys(pool, own).get(msg.id, msg.thread_id or f"msg{msg.id}")

    def no_reply_conversation(self, message_id: int) -> ConversationRule:
        """Mark the conversation of this message as needing no reply."""
        msg = self.message(message_id)
        key = self._thread_key_of(msg)
        rule = self.db.scalar(select(ConversationRule).where(
            ConversationRule.user_id == self.user.id, ConversationRule.thread_key == key))
        if rule is None:
            rule = ConversationRule(user_id=self.user.id, thread_key=key)
            self.db.add(rule)
            self.db.commit()
        return rule

    def never_reply_sender(self, message_id: int) -> SenderRule:
        """Mail from this message's sender never needs a reply."""
        msg = self.message(message_id)
        addr = (msg.from_addr or "").lower()
        if not addr:
            raise HTTPException(404, "Not found")
        rule = self.db.scalar(select(SenderRule).where(
            SenderRule.user_id == self.user.id, SenderRule.address == addr))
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
        msg = self.message(message_id)
        addr = (msg.from_addr or "").lower()
        if msg.direction != "inbox" or not addr or pile not in classify.PILES:
            raise HTTPException(404, "Not found")
        row = self.db.scalar(select(PileRule).where(
            PileRule.user_id == self.user.id, PileRule.address == addr))
        if row is None:
            row = PileRule(user_id=self.user.id, address=addr, pile=pile)
            self.db.add(row)
        else:
            row.pile = pile
        self.db.commit()
        return row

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
        if mailbox_id is not None:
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

    def finish_oauth(self, state: str):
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
        if row.expires_at < utcnow():
            return None
        return self.box.decrypt(row.verifier_enc, self.user.id), row.mailbox_id

    def save_microsoft_mailbox(self, email: str, refresh_token: str,
                               mailbox_id: int | None = None) -> Mailbox:
        """Add the Microsoft mailbox, or refresh the sign-in of an existing one
        (which must be the same account)."""
        enc = self.box.encrypt(refresh_token, self.user.id)
        if mailbox_id is not None:
            mb = self.mailbox(mailbox_id)
            if mb.auth_type != "microsoft" or mb.username.lower() != email.lower():
                raise ValueError("different account")
            mb.password_enc, mb.sync_requested, mb.last_error = enc, True, None
            self.db.commit()
            return mb
        if self.mailbox_count() >= self.settings.mailbox_limit:
            raise MailboxLimitReached()
        mb = Mailbox(user_id=self.user.id, label=email, imap_host=msauth.IMAP_HOST,
                     imap_port=msauth.IMAP_PORT, username=email, password_enc=enc,
                     password_len=0, smtp_host=msauth.SMTP_HOST,
                     smtp_port=msauth.SMTP_PORT, auth_type="microsoft",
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

    def ai_draft(self, message_id: int, connect, ai, now=None) -> dict:
        """A first draft for a reply, from the live message text. 404 for someone
        else's message. Raises ai_mod.AiError (safe to show)."""
        now = now or utcnow()
        self.reply_context(message_id)                    # 404 unless an inbox message of ours
        if ai is None:
            raise ai_mod.AiError("AI drafts are not available yet.")
        if not self.user.ai_enabled:
            raise ai_mod.AiError("AI drafts are switched off. Turn them on under Settings.")
        if not self._reserve_draft(now):
            raise ai_mod.AiError(f"You have used all {self.settings.ai_monthly_limit} AI "
                                 "drafts for this month.")
        try:
            full = self.read_full_message(message_id, connect)
            subject, text, counts = ai_mod.build_request(full["message"].subject, full["text"])
            body = ai.draft(subject, text)
        except Exception as e:
            self._refund_draft()
            if isinstance(e, (ai_mod.AiError, HTTPException)):
                raise
            raise ai_mod.AiError("Could not read the message to draft a reply. Try again "
                                 "in a moment.")
        return {"body": body, "removed": describe(counts)}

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
        corrections = [{"address": a, "pile": p, "created": ""} for a, p in self.pile_rules().items()]
        rules = [{"kind": "conversation", "what": k, "created": ""} for k in sorted(self.conversation_rule_keys())]
        rules += [{"kind": "sender", "what": a, "created": ""} for a in sorted(self.sender_rule_addresses())]
        return {"contacts": sorted(people.values(), key=lambda c: c["email"]), "reminders": reminders,
                "corrections": corrections, "rules": rules, "conversations": conv,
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
                 "cc_count": r.cc_count, "body_len": r.body_len, "filed": r.filed,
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

    def delete_everything(self):
        """Really delete every row of this user, then the user."""
        uid = self.user.id
        for model in (Feedback, UserDay, Outbox, OAuthState, Reminder, PileRule, ConversationRule, SenderRule,
                      Message, Mailbox, Session):
            self.db.execute(delete(model).where(model.user_id == uid))
        self.db.execute(delete(LoginToken).where(LoginToken.email == self.user.email))
        # Accounting: the order number, amount and status stay; the email address goes.
        self.db.execute(update(Payment).where(Payment.email == self.user.email.lower()).values(email=""))
        self.db.execute(update(InviteCode).where(InviteCode.used_by_user_id == uid).values(used_by_user_id=None))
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
