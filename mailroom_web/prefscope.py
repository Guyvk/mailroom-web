"""Tenant-scoped access to the user's preferences (slice 46). Every query filters by user_id.
No mailbox code is imported and nothing is logged."""

import json

from sqlalchemy import select

from . import prefs as prefs_mod
from .models import Mailbox, UserPref, utcnow


class PrefMixin:
    def prefs(self) -> dict:
        row = self.db.scalar(select(UserPref).where(UserPref.user_id == self.user.id))
        try:
            return prefs_mod.clean(json.loads(row.data)) if row else prefs_mod.clean({})
        except (ValueError, TypeError):
            return prefs_mod.clean({})

    def set_prefs(self, changes: dict) -> dict:
        """Merge `changes` into the stored prefs after validating the result; refuses unknown keys."""
        merged = {**self.prefs(), **changes}
        if "needs_mailboxes" in changes:
            mine = set(self.db.scalars(select(Mailbox.id).where(Mailbox.user_id == self.user.id)))
            if not set(merged["needs_mailboxes"]) <= mine:
                raise prefs_mod.PrefError("That mailbox isn't yours.")   # someone else's mailbox looks like no mailbox
        merged = prefs_mod.clean(merged)
        row = self.db.scalar(select(UserPref).where(UserPref.user_id == self.user.id))
        if row is None:
            row = UserPref(user_id=self.user.id, data="{}")
            self.db.add(row)
        row.data, row.updated_at = json.dumps(merged, sort_keys=True), utcnow()
        self.db.commit()
        return merged

    def reset_prefs(self):
        # Back to the standard: an empty row (same as no row), so no delete call is needed.
        # The Getting started state is not a preference of the user's: it stays.
        keep = {k: v for k, v in self.prefs().items() if k in ("start", "google_addresses")}
        row = self.db.scalar(select(UserPref).where(UserPref.user_id == self.user.id))
        if row is not None:                       # (an ORM write: the column is sealed, a Core UPDATE refuses plain text)
            row.data, row.updated_at = (json.dumps(keep, sort_keys=True) if keep else "{}"), utcnow()
            self.db.commit()
