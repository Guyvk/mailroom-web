"""Tenant-scoped welcome mail (slice 59). Every query filters by user_id. Imports no mail code and logs nothing:
it only writes an outbox row, which the one sending module hands over at most once."""

import json
from datetime import timedelta

from sqlalchemy import delete as sql_delete, func, select, update as sql_update
from sqlalchemy.exc import IntegrityError

from . import sender, welcome as welcome_mod
from .models import IntakeEntry, Mailbox, Outbox, WelcomeLog, WelcomeSetting, utcnow


class WelcomeMixin:
    def _welcome_row(self):
        return self.db.scalar(select(WelcomeSetting).where(WelcomeSetting.user_id == self.user.id))

    def _welcome_mailbox(self, row=None):
        row = row or self._welcome_row()
        if row is None or row.mailbox_id is None:
            return None
        return self.db.scalar(select(Mailbox).where(Mailbox.id == row.mailbox_id, Mailbox.user_id == self.user.id))

    def welcome_state(self) -> dict:
        row = self._welcome_row()
        mb = self._welcome_mailbox(row)
        subject, body = (row.subject, row.body) if row else ("", "")
        links = self._links_of(row)
        pre_s, pre_b = welcome_mod.render(subject, body, welcome_mod.SAMPLE_NAME, links)
        sent = self.db.scalar(select(func.count()).select_from(WelcomeLog).where(WelcomeLog.user_id == self.user.id)) or 0
        return {"enabled": bool(row and row.enabled), "mailbox_id": mb.id if mb else None, "subject": subject,
                "body": body, "links": links, "preview_subject": pre_s, "preview_body": pre_b,
                "preview_html": sender.render_html(pre_b), "welcomed": sent,
                "mailboxes": [{"id": m.id, "label": m.label, "username": m.username, "can_send": welcome_mod.can_send(m)}
                              for m in self.mailboxes()],
                "problem": "" if (mb is None or welcome_mod.can_send(mb)) else welcome_mod.CANNOT_SEND,
                "subject_max": welcome_mod.SUBJECT_MAX, "body_max": welcome_mod.BODY_MAX}

    @staticmethod
    def _links_of(row) -> list:
        try:
            raw = json.loads(row.links_json) if row is not None and row.links_json else []
        except ValueError:
            return []
        return [{"label": str(l.get("label", "")), "url": str(l.get("url", ""))} for l in raw if isinstance(l, dict)]

    def preview_welcome(self, enabled, mailbox_id, subject, body, labels, urls) -> dict:
        """The state as typed (not saved), for a page that shows a refused save with what was typed still in it."""
        state = self.welcome_state()
        links = [{"label": a, "url": b} for a, b in zip(labels or [], urls or []) if (a or b)]
        mid = str(mailbox_id or "").strip()
        state.update(enabled=bool(enabled), mailbox_id=int(mid) if mid.isdigit() and len(mid) <= 9 else None,
                     subject=str(subject or ""), body=str(body or ""), links=links)
        pre_s, pre_b = welcome_mod.render(state["subject"], state["body"], welcome_mod.SAMPLE_NAME,
                                          [l for l in links if l["url"]])
        state.update(preview_subject=pre_s, preview_body=pre_b, preview_html=sender.render_html(pre_b))
        return state

    def set_welcome(self, enabled: bool, mailbox_id, subject: str, body: str, labels=(), urls=()):
        subject, body = welcome_mod.clean_subject(subject), welcome_mod.clean_body(body)
        links = welcome_mod.clean_links(labels, urls)
        mb = None
        mid = str(mailbox_id or "").strip()
        if mid and not (mid.isascii() and mid.isdigit() and len(mid) <= 9):
            raise welcome_mod.WelcomeError("Pick the mailbox from the list.")
        if mid:
            mb = self.db.scalar(select(Mailbox).where(Mailbox.id == int(mailbox_id), Mailbox.user_id == self.user.id))
        if enabled:
            if mb is None:
                raise welcome_mod.WelcomeError("Pick the mailbox the welcome mail is sent from.")
            if not welcome_mod.can_send(mb):
                raise welcome_mod.WelcomeError(welcome_mod.CANNOT_SEND)
            if not subject or not body:
                raise welcome_mod.WelcomeError("Write a subject and a message before you switch it on.")
        row = self._welcome_row()
        if row is None:
            row = WelcomeSetting(user_id=self.user.id)
            self.db.add(row)
        row.enabled, row.mailbox_id, row.subject, row.body, row.updated_at = (
            enabled, mb.id if mb else None, subject, body, utcnow())
        row.links_json = json.dumps(links) if links else ""
        self.db.commit()

    def send_welcome_test(self, mailbox_id, subject: str, body: str, labels=(), urls=(), now=None) -> str:
        """"Send me a test": the template as typed (nothing is saved) to the sending mailbox's OWN address and to
        nobody else. Not a welcome: no log row, no entry, not counted in the daily cap. At most 10 an hour.
        Returns the address it goes to."""
        now = now or utcnow()
        subject, body = welcome_mod.clean_subject(subject), welcome_mod.clean_body(body)
        links = welcome_mod.clean_links(labels, urls)
        mid = str(mailbox_id or "").strip()
        mb = self.db.scalar(select(Mailbox).where(Mailbox.id == int(mid), Mailbox.user_id == self.user.id)) \
            if mid.isascii() and mid.isdigit() and len(mid) <= 9 else None
        if mb is None:
            raise welcome_mod.WelcomeError("Pick the mailbox the welcome mail is sent from.")
        if not welcome_mod.can_send(mb):
            raise welcome_mod.WelcomeError(welcome_mod.CANNOT_SEND)
        if not subject or not body:
            raise welcome_mod.WelcomeError("Write a subject and a message first.")
        recent = self.db.scalar(select(func.count()).select_from(Outbox).where(
            Outbox.user_id == self.user.id, Outbox.kind == "welcome", Outbox.entry_id.is_(None),
            Outbox.created_at >= now - timedelta(hours=1))) or 0
        if recent >= 10:
            raise welcome_mod.WelcomeError("That is enough test mails for now. Try again in an hour.")
        to = welcome_mod.clean_address(mb.username)
        if not to:
            raise welcome_mod.WelcomeError(welcome_mod.CANNOT_SEND)
        subj, text = welcome_mod.render(subject, body, welcome_mod.SAMPLE_NAME, links)
        self.db.add(Outbox(user_id=self.user.id, mailbox_id=mb.id, kind="welcome", entry_id=None, status="queued",
                           created_at=now, send_after=now, body_hash=welcome_mod.text_hash(text), body_len=len(text),
                           to_count=1, cc_count=0, body_text=text, to_json=json.dumps([to]), cc_json="[]", subject=subj))
        self.db.commit()
        return to

    def welcome_names(self, rows) -> dict:
        """entry id -> the name the guest typed, for the Sent journal line. Own entries only."""
        ids = {r.entry_id for r in rows if r.kind == "welcome" and r.entry_id}
        if not ids:
            return {}
        return {e.id: e.name for e in self.db.scalars(select(IntakeEntry).where(
            IntakeEntry.user_id == self.user.id, IntakeEntry.id.in_(ids)))}

    def welcome_log_count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(WelcomeLog).where(WelcomeLog.user_id == self.user.id)) or 0

    def welcome_json(self) -> dict:
        """For the export: the user's own template, and only the number of addresses welcomed (hashes stay)."""
        s = self.welcome_state()
        return {"enabled": s["enabled"], "subject": s["subject"], "body": s["body"], "links": s["links"],
                "welcomed": s["welcomed"]}

    def _welcome_mark(self, entry_id, value):
        self.db.execute(sql_update(IntakeEntry).where(
            IntakeEntry.id == entry_id, IntakeEntry.user_id == self.user.id).values(welcome=value))

    def _welcome_after_entry(self, entry_id: int, now):
        """Called once, after an entry is stored. Queues ONE welcome mail to the address on the form, or does
        nothing: off, demo, no usable mailbox, no address, already welcomed once (ever), or the daily cap."""
        if self.user.is_demo:
            return
        row = self._welcome_row()
        e = self.db.scalar(select(IntakeEntry).where(IntakeEntry.id == entry_id, IntakeEntry.user_id == self.user.id))
        mb = self._welcome_mailbox(row)
        if row is None or not row.enabled or e is None or not welcome_mod.can_send(mb):
            return
        addr = welcome_mod.clean_address(e.email)
        if not addr or not row.subject or not row.body:
            return
        # The log row goes in first (unique per user and address, so only one caller can win), then the cap is counted.
        log_row = WelcomeLog(user_id=self.user.id, addr_hash=welcome_mod.address_hash(self.settings.secret_key, self.user.id, addr), created_at=now)
        self.db.add(log_row)
        try:
            self.db.commit()
        except IntegrityError:
            self.db.rollback()
            self._welcome_mark(entry_id, "skipped")
            self.db.commit()
            return
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        today = self.db.scalar(select(func.count()).select_from(WelcomeLog).where(
            WelcomeLog.user_id == self.user.id, WelcomeLog.created_at >= day)) or 0
        if today > welcome_mod.DAILY_CAP:
            self.db.execute(sql_delete(WelcomeLog).where(WelcomeLog.id == log_row.id, WelcomeLog.user_id == self.user.id))
            self._welcome_mark(entry_id, "skipped")
            self.db.commit()
            return
        subject, body = welcome_mod.render(row.subject, row.body, e.name, self._links_of(row))
        out = Outbox(user_id=self.user.id, mailbox_id=mb.id, kind="welcome", entry_id=entry_id, status="queued",
                     created_at=now, send_after=now, body_hash=welcome_mod.text_hash(body), body_len=len(body),
                     to_count=1, cc_count=0, body_text=body, to_json=json.dumps([addr]), cc_json="[]", subject=subject)
        try:
            self.db.add(out)
            self.db.flush()
            log_row.outbox_id = out.id
            self._welcome_mark(entry_id, "queued")
            self.db.commit()
        except Exception:
            # nothing was queued: free the address and mark the entry, then let the caller carry on (never silent)
            self.db.rollback()
            self.db.execute(sql_delete(WelcomeLog).where(WelcomeLog.id == log_row.id, WelcomeLog.user_id == self.user.id))
            self._welcome_mark(entry_id, "failed")
            self.db.commit()

