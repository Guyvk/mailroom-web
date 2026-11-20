"""Tenant-scoped access to the "Let's stay in contact" form and what people typed into it (slice 57).
Every query filters by user_id. No mailbox code is imported and nothing is logged."""

from sqlalchemy import delete as sql_delete, func, select

from . import intake as intake_mod
from .security import DecryptError
from .models import IntakeEntry, IntakeSetting, utcnow
from .security import hash_token


class IntakeMixin:
    def _intake_row(self):
        return self.db.scalar(select(IntakeSetting).where(IntakeSetting.user_id == self.user.id))

    def intake_link(self, row=None):
        row = row or self._intake_row()
        if row is None or not row.token_enc:
            return ""
        try:
            token = self.box.decrypt(row.token_enc, self.user.id)
        except DecryptError:                  # e.g. after a key change: Settings offers "Make a new link" instead
            return ""
        return f"{self.settings.base_url.rstrip('/')}{intake_mod.PATH}{token}"

    def intake_state(self) -> dict:
        row = self._intake_row()
        waiting = self.db.scalar(select(func.count()).select_from(IntakeEntry).where(
            IntakeEntry.user_id == self.user.id, IntakeEntry.collected_at.is_(None))) or 0
        return {"enabled": bool(row and row.enabled), "display_name": row.display_name if row else "",
                "intro": row.intro if row else "", "link": self.intake_link(row) if row and row.enabled else "",
                "waiting": waiting}

    def _put_token(self, row):
        token = intake_mod.new_link_token()
        row.token_hash, row.token_enc = hash_token(token), self.box.encrypt(token, self.user.id)

    def set_intake(self, enabled: bool, display_name: str, intro: str):
        name = intake_mod.clean_line(display_name, "display")
        intro = intake_mod.clean_line(intro, "intro")
        if enabled and not name:
            raise intake_mod.IntakeError("Type the name people will see before you switch the form on.")
        row = self._intake_row()
        if row is None:
            row = IntakeSetting(user_id=self.user.id, token_hash="", token_enc="")
            self._put_token(row)
            self.db.add(row)
        if enabled and not row.enabled:       # off, then on again: a fresh link (the old one stays dead)
            self._put_token(row)
        row.enabled, row.display_name, row.intro, row.updated_at = enabled, name, intro, utcnow()
        self.db.commit()

    def regenerate_intake(self):
        """A new link; the old one stops working at once."""
        row = self._intake_row()
        if row is None:
            raise intake_mod.IntakeError("Switch the form on first.")
        self._put_token(row)
        row.updated_at = utcnow()
        self.db.commit()

    def add_intake_entry(self, entry: dict, now=None) -> str:
        """Save one entry: 'ok', 'flood' (30 in 10 minutes) or 'full' (500 uncollected). The row goes in first and
        is counted after, so parallel requests cannot all slip under a cap."""
        now = now or utcnow()
        row = IntakeEntry(user_id=self.user.id, created_at=now, **entry)
        self.db.add(row)
        self.db.commit()
        mine = IntakeEntry.user_id == self.user.id
        recent = self.db.scalar(select(func.count()).select_from(IntakeEntry).where(
            mine, IntakeEntry.created_at >= now - intake_mod.FLOOD_WINDOW, IntakeEntry.id <= row.id)) or 0
        waiting = self.db.scalar(select(func.count()).select_from(IntakeEntry).where(
            mine, IntakeEntry.collected_at.is_(None), IntakeEntry.id <= row.id)) or 0
        bad = "flood" if recent > intake_mod.FLOOD_MAX else "full" if waiting > intake_mod.UNCOLLECTED_MAX else ""
        if bad:
            self.db.execute(sql_delete(IntakeEntry).where(IntakeEntry.id == row.id, IntakeEntry.user_id == self.user.id))
            self.db.commit()
            return bad
        return "ok"

    def intake_entries_json(self):
        rows = self.db.scalars(select(IntakeEntry).where(IntakeEntry.user_id == self.user.id).order_by(IntakeEntry.id))
        return [{"created": r.created_at.isoformat(), "name": r.name, "email": r.email, "phone": r.phone,
                 "company": r.company, "role": r.role, "note": r.note, "catch_up_on": r.catch_up_on,
                 "collected": r.collected_at.isoformat() if r.collected_at else ""} for r in rows]
