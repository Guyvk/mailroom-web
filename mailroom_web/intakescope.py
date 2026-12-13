"""Tenant-scoped access to the "Let's stay in contact" form and what people typed into it (slice 57).
Every query filters by user_id. No mailbox code is imported and nothing is logged."""

import json
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete as sql_delete, func, select, update as sql_update

from . import crypto
from . import contacts as contacts_mod, intake as intake_mod, tags as tags_mod
from .security import DecryptError
from .models import Contact, ContactEmail, IntakeEntry, IntakeSetting, utcnow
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
                "waiting": waiting, "auto_add": bool(row and row.auto_add)}

    def _put_token(self, row):
        token = intake_mod.new_link_token()
        row.token_hash, row.token_enc = hash_token(token), self.box.encrypt(token, self.user.id)

    def set_intake(self, enabled: bool, display_name: str, intro: str, auto_add: bool = False):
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
        row.auto_add = bool(auto_add)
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
        self._arrived(row.id, now)
        try:                                          # slice 59: queues the welcome mail when the user switched it on
            self._welcome_after_entry(row.id, now)
        except Exception:                             # the entry is stored; a welcome problem never loses it
            self.db.rollback()
        return "ok"

    def intake_entries_json(self):
        rows = self.db.scalars(select(IntakeEntry).where(IntakeEntry.user_id == self.user.id).order_by(IntakeEntry.id))
        return [{"created": r.created_at.isoformat(), "name": r.name, "email": r.email, "phone": r.phone,
                 "company": r.company, "role": r.role, "note": r.note, "catch_up_on": r.catch_up_on,
                 "location": r.location, "project_title": r.project_title, "project_org": r.project_org,
                 "project_discipline": r.project_discipline, "project_next_step": r.project_next_step,
                 "project_due": r.project_due, "project_notes": r.project_notes,
                 "collected": r.collected_at.isoformat() if r.collected_at else "", "welcome": r.welcome} for r in rows]

    # --- slice 58: new people in the CRM (invariants 23 and 29) -------------------------------------------
    def _waiting_q(self):
        return select(IntakeEntry).where(IntakeEntry.user_id == self.user.id, IntakeEntry.collected_at.is_(None))

    def people_count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(self._waiting_q().subquery())) or 0

    def _arrived(self, entry_id: int, now):
        """Once, when an entry arrives: work out who it might already be, and add it straight away when the
        user switched that on and there is no doubt (a possible duplicate always waits for a press)."""
        e = self._intake_entry(entry_id)
        dup = self._find_dup(e)
        e.dup_contact_id = dup.id if dup else None
        self.db.commit()
        row = self._intake_row()
        if dup is None and row is not None and row.auto_add:
            try:
                self.add_person(entry_id, now, auto=True)
            except HTTPException:
                self.db.rollback()               # it simply waits for the user

    def _find_dup(self, e):
        """The visible contact that is the same email (any address), the same phone (last 9 digits) or the same
        full name (2+ words), in that order. Own rows only."""
        rows = list(self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id, Contact.hidden.is_(False), Contact.merged_into.is_(None)).order_by(Contact.id)))
        if not rows:
            return None
        if e.email:
            # the Mac's matching (crm_lookup.normalise): +tag and Gmail dots do not make a different address
            addr = contacts_mod.normalise_address(e.email)
            ids = {x.contact_id for x in self.db.scalars(select(ContactEmail).where(
                ContactEmail.user_id == self.user.id)) if contacts_mod.normalise_address(x.email) == addr}
            for c in rows:
                if c.id in ids or contacts_mod.normalise_address(c.email) == addr:
                    return c
        pk = intake_mod.phone_key(e.phone)
        if pk:
            for c in rows:
                if intake_mod.phone_key(c.phone) == pk:
                    return c
        nk = intake_mod.name_key(e.name)
        if nk:
            for c in rows:
                if intake_mod.name_key(c.name) == nk:
                    return c
        return None

    def _intake_entry(self, entry_id: int, waiting=False) -> IntakeEntry:
        e = self.db.scalar(select(IntakeEntry).where(IntakeEntry.id == entry_id, IntakeEntry.user_id == self.user.id))
        if e is None:
            raise HTTPException(404, "Not found")
        if waiting and e.collected_at is not None:
            raise HTTPException(409, "That person was already taken care of.")
        return e

    def _visible_dup(self, e):
        if e.dup_contact_id is None:
            return None
        return self.db.scalar(select(Contact).where(
            Contact.id == e.dup_contact_id, Contact.user_id == self.user.id,
            Contact.hidden.is_(False), Contact.merged_into.is_(None)))

    def _dup_why(self, e, d) -> str:
        """Why this contact looks like the same person, in the order _find_dup checks: same email, phone, name.
        Worked out on read from what is stored, so nothing new is kept."""
        if e.email:
            addr = contacts_mod.normalise_address(e.email)
            if contacts_mod.normalise_address(d.email) == addr or any(
                    contacts_mod.normalise_address(a) == addr for a in self.contact_emails(d.id)):
                return "same email"
        pk = intake_mod.phone_key(e.phone)
        if pk and intake_mod.phone_key(d.phone) == pk:
            return "same phone"
        nk = intake_mod.name_key(e.name)
        if nk and intake_mod.name_key(d.name) == nk:
            return "same name"
        return ""

    def new_people(self) -> list:
        out = []
        for e in self.db.scalars(self._waiting_q().order_by(IntakeEntry.id)):
            d = self._visible_dup(e)
            out.append({"id": e.id, "name": e.name, "email": e.email, "phone": e.phone, "company": e.company,
                        "role": e.role, "note": e.note, "catch_up_on": e.catch_up_on, "when": e.created_at.isoformat(),
                        "location": e.location, "project_title": e.project_title,
                        "welcome": e.welcome,
                        "dup": {"id": d.id, "name": d.name or "", "email": d.email or "", "company": d.org_name or "", "phone": d.phone or "",
                                "why": self._dup_why(e, d)} if d else None})
        return out

    def _claim(self, entry_id: int, now):
        res = self.db.execute(sql_update(IntakeEntry).where(
            IntakeEntry.id == entry_id, IntakeEntry.user_id == self.user.id, IntakeEntry.collected_at.is_(None))
            .values(collected_at=now))
        if not res.rowcount:
            self.db.rollback()
            raise HTTPException(409, "That person was already taken care of.")

    def _fit_links(self, existing: str, new: list):
        """(links text, links that did not fit). Nothing the guest typed is lost: what does not fit stays in the note."""
        have = [ln for ln in (existing or "").splitlines() if ln.strip()]
        kept = contacts_mod.clean_links("\n".join(have + [u for u in new if u not in have])).splitlines()
        while kept and len("\n".join(kept)) > contacts_mod.LIMITS["links"]:
            kept.pop()
        return "\n".join(kept), [u for u in new if u not in kept]

    def _auto_added_today(self, now) -> int:
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return self.db.scalar(select(func.count()).select_from(IntakeEntry).where(
            IntakeEntry.user_id == self.user.id, IntakeEntry.collected_at >= day,
            IntakeEntry.undo_json.like('%"auto"%'))) or 0

    def _email_owner(self, addr):
        """The contact of this user (any state) the address belongs to, or None."""
        if not addr:
            return None
        cid = self.db.scalar(select(ContactEmail.contact_id).where(
            ContactEmail.user_id == self.user.id,
            ContactEmail.email_bidx == crypto.bidx(self.db, self.user.id, "contact_emails.email", addr)))
        if cid is None:
            cid = self.db.scalar(select(Contact.id).where(
                Contact.user_id == self.user.id, Contact.email_bidx == crypto.bidx(self.db, self.user.id, "contacts.email", addr)))
        return self.db.scalar(select(Contact).where(Contact.id == cid, Contact.user_id == self.user.id)) if cid else None

    def project_discipline_for(self, word: str) -> str:
        """The typed discipline as the user's own tag spells it when it matches one; otherwise the word as typed
        (the Mac keeps it too). '' leaves it to the contact's first tag (create_project)."""
        word = " ".join((word or "").split())[:40]
        return self.tag_name_map().get(tags_mod.norm(word), word) if word else ""

    def make_project_for(self, contact, proj: dict, commit=False):
        """A project talked about on the phone form becomes a Project of this user, linked to the contact, on the
        first board's first stage. `proj` has title, org, discipline, next_step, due, notes. None without a title."""
        if not (proj.get("title") or "").strip():
            return None
        form = {"title": proj["title"], "org_name": proj.get("org") or "", "next_step": proj.get("next_step") or "",
                "due": proj.get("due") or "", "notes": proj.get("notes") or ""}
        disc = self.project_discipline_for(proj.get("discipline"))
        if disc:
            form["discipline"] = disc
        return self.create_project(form, contact.id, commit=commit)

    def add_typed_person(self, entry: dict, where=None):
        """The owner typed someone in on the phone (/m/add): a contact (and the project talked about, if any) saved
        straight into the CRM in one transaction. Same fields as a guest's entry, no entry row. (Contact, Project|None)."""
        form = {"name": entry["name"], "org_name": entry["company"], "job_title": entry["role"],
                "phone": entry["phone"], "location": entry["location"], "notes": entry["note"],
                "follow_up": entry["catch_up_on"]}
        if where:                     # "Where we met" (the Mac's to_contact): a note line + an Apple Maps pin in Links
            line, link = intake_mod.where_we_met(where, utcnow().date().isoformat())
            form["notes"] = line + ("\n\n" + form["notes"] if form["notes"] else "")
            form["links"] = link
        try:
            c = self.create_contact(form, entry["email"], commit=False)
            proj = self.make_project_for(c, {"title": entry["project_title"], "org": entry["project_org"],
                                             "discipline": entry["project_discipline"],
                                             "next_step": entry["project_next_step"], "due": entry["project_due"],
                                             "notes": entry["project_notes"]})
            self.db.commit()
        except HTTPException:
            self.db.rollback()
            raise
        return c, proj

    def add_person(self, entry_id: int, now=None, auto=False) -> Contact:
        """Add: the entry becomes a contact, the catch-up day its follow-up (a reminder), the note says where it
        came from, web addresses in their note become links. One transaction. Never a dead end: an address that
        already belongs to a contact is left off (and kept in the note) unless that contact is visible and is
        who the entry might be, then it is refused (409) and Merge is offered. Undo: undo_add_person."""
        now = now or utcnow()
        e = self._intake_entry(entry_id, waiting=True)
        addr = (e.email or "").lower()
        owner = self._email_owner(addr)
        if owner is not None and not owner.hidden and owner.merged_into is None and e.not_same_of is None:
            if e.dup_contact_id != owner.id:                     # it appeared after arrival: offer Merge now
                e.dup_contact_id = owner.id
                self.db.commit()
            raise HTTPException(409, "That address already belongs to a contact in your CRM. Merge into them instead.")
        if auto and owner is not None:                           # never by itself: the address is someone's already
            raise HTTPException(409, "That address already belongs to a contact.")
        if auto and self._auto_added_today(now) >= intake_mod.AUTO_ADD_DAILY:
            raise HTTPException(409, "Enough added automatically today.")
        text, links = intake_mod.split_links(e.note)
        kept, overflow = self._fit_links("", links)
        lines = [intake_mod.origin_line(now.date())]
        if owner is not None:
            lines.append(f"Email: {e.email} (already on another contact, so not added here).")
        note = "\n".join(lines) + ("\n\n" + text if text else "") + ("\n" + "\n".join(overflow) if overflow else "")
        form = {"name": e.name, "org_name": e.company, "job_title": e.role, "phone": e.phone, "links": kept,
                "notes": note, "follow_up": e.catch_up_on, "location": e.location}
        self._claim(entry_id, now)
        try:
            c = self.create_contact(form, "" if owner is not None else e.email, source="intake", capped=False,
                                    commit=False)
            proj = self.make_project_for(c, self._entry_project(e))
            e = self._intake_entry(entry_id)
            e.contact_id = c.id
            saved = {"auto": True} if auto else {}
            if proj is not None:
                saved["project"] = proj.id
            e.undo_json = json.dumps(saved) if saved else ""
            self.db.commit()
        except HTTPException:
            self.db.rollback()
            raise
        return c

    @staticmethod
    def _entry_project(e) -> dict:
        return {"title": e.project_title, "org": e.project_org, "discipline": e.project_discipline,
                "next_step": e.project_next_step, "due": e.project_due, "notes": e.project_notes}

    def undo_add_person(self, entry_id: int) -> None:
        e = self._intake_entry(entry_id)
        saved = json.loads(e.undo_json or "{}")
        if e.collected_at is None or e.contact_id is None or "edit" in saved:
            raise HTTPException(404, "Not found")
        self.discard_contact(e.contact_id, saved.get("project"))   # 409 when it was changed or is too old
        e.collected_at, e.contact_id, e.undo_json = None, None, ""
        self.db.commit()

    def merge_person(self, entry_id: int, now=None):
        """Merge into them: fill what is empty on the existing contact, add the address and the note, in one
        transaction and one journalled contact edit (undoable for 30 seconds). Refused (409, entry untouched)
        when what they typed would not fit the contact's limits."""
        now = now or utcnow()
        e = self._intake_entry(entry_id, waiting=True)
        c = self._visible_dup(e)
        if c is None:
            raise HTTPException(409, "That contact is no longer there.")
        text, links = intake_mod.split_links(e.note)
        line = intake_mod.origin_line(now.date())
        if e.phone and c.phone and intake_mod.phone_key(e.phone) != intake_mod.phone_key(c.phone):
            line += f" Phone: {e.phone}."
        added = f"{line}\n\n{text}".strip() if text else line
        notes = f"{c.notes}\n\n{added}".strip()
        joined, overflow = self._fit_links(c.links, links)
        if len(notes) > contacts_mod.LIMITS["notes"] or overflow:
            raise HTTPException(409, "Their details do not fit on that contact (its notes or links are full). "
                                     "Press Not the same person to add them separately, or Dismiss.")
        form = {"notes": notes, "links": joined}
        for field, val in (("name", e.name), ("org_name", e.company), ("job_title", e.role),
                           ("phone", e.phone), ("follow_up", e.catch_up_on), ("location", e.location)):
            if val and not (getattr(c, field) or "").strip():
                form[field] = val
        self._claim(entry_id, now)
        try:
            edit = self.update_contact(c.id, form, commit=False)
            email_id, set_primary = None, False
            addr = (e.email or "").lower()
            if addr and not self._email_owner(addr):
                row = ContactEmail(user_id=self.user.id, contact_id=c.id, email=addr)
                self.db.add(row)
                self.db.flush()
                email_id = row.id
                if not c.email:
                    c.email, set_primary = addr, True
            proj = self.make_project_for(c, self._entry_project(self._intake_entry(entry_id)))
            e = self._intake_entry(entry_id)
            e.contact_id = c.id
            e.undo_json = json.dumps({"edit": edit.id, "email": email_id, "set_primary": set_primary,
                                      **({"project": proj.id} if proj is not None else {})})
            self.db.commit()
        except HTTPException:
            self.db.rollback()
            raise
        return c

    def undo_merge_person(self, entry_id: int, now=None) -> None:
        now = now or utcnow()
        e = self._intake_entry(entry_id)
        saved = json.loads(e.undo_json or "{}")
        if e.collected_at is None or "edit" not in saved:
            raise HTTPException(404, "Not found")
        if now - e.collected_at > timedelta(seconds=contacts_mod.MERGE_UNDO_SECONDS):
            raise HTTPException(409, "That can no longer be undone.")
        c = self.contact(e.contact_id)
        if saved.get("project"):                                  # the project made with the merge goes with it
            self._drop_made_project(saved["project"], c.id)
        self.undo_contact_edit(saved["edit"])
        if saved.get("email"):
            row = self.db.scalar(select(ContactEmail).where(
                ContactEmail.id == saved["email"], ContactEmail.user_id == self.user.id))
            if row is not None:
                if c.email == row.email and saved.get("set_primary"):
                    c.email = ""
                self.db.execute(sql_delete(ContactEmail).where(
                    ContactEmail.id == row.id, ContactEmail.user_id == self.user.id))
        e.collected_at, e.contact_id, e.undo_json = None, None, ""
        self.db.commit()

    def dismiss_person(self, entry_id: int, now=None) -> None:
        """Clear an entry without a contact (spam, a mistake). Undoable for 30 seconds."""
        now = now or utcnow()
        self._intake_entry(entry_id, waiting=True)
        self._claim(entry_id, now)
        self._intake_entry(entry_id).undo_json = json.dumps({"dismissed": True})
        self.db.commit()

    def undo_dismiss_person(self, entry_id: int, now=None) -> None:
        now = now or utcnow()
        e = self._intake_entry(entry_id)
        if e.collected_at is None or "dismissed" not in json.loads(e.undo_json or "{}"):
            raise HTTPException(404, "Not found")
        if now - e.collected_at > timedelta(seconds=contacts_mod.MERGE_UNDO_SECONDS):
            raise HTTPException(409, "That can no longer be undone.")
        e.collected_at, e.undo_json = None, ""
        self.db.commit()

    def not_same_person(self, entry_id: int) -> None:
        e = self._intake_entry(entry_id, waiting=True)
        if e.dup_contact_id is None:
            raise HTTPException(409, "There is nothing to dismiss.")
        e.not_same_of, e.dup_contact_id = e.dup_contact_id, None
        self.db.commit()

    def undo_not_same_person(self, entry_id: int) -> None:
        e = self._intake_entry(entry_id, waiting=True)
        if e.not_same_of is None:
            raise HTTPException(404, "Not found")
        e.dup_contact_id, e.not_same_of = e.not_same_of, None
        self.db.commit()
