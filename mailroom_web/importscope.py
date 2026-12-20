"""Import (slice 37): the database side, as part of TenantScope. Every query carries the
user's id. Nothing from a file is logged: counts only.

Rules (CLAUDE.md invariant 26): matching is by email only; a name-only match is never merged
on its own; existing values are never overwritten unless the user ticks "replace" for that
field; every imported contact carries its source; the whole import can be undone for 30 days.
"""

import json
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update

from . import crypto
from . import contacts as contacts_mod, importer, projects as projects_mod, security
from .models import (Contact, ContactAccount, ContactEdit, ContactEmail, ContactMerge, ImportDraft,
                     ImportRun, Project, ProjectEdit, ProjectThread, User, utcnow)

DRAFT_HOURS = 1
MAX_DRAFTS = 5
FILL_FIELDS = ("name", "org_name", "job_title", "phone", "links", "location", "tags", "notes")
MAX_ACCOUNTS = 5


def _note(entry, field, old, new):
    """Remember the value from before the import (the first one, if two rows fill the same field)."""
    if field in entry["fields"]:
        entry["fields"][field][1] = new
    else:
        entry["fields"][field] = [old, new]


class ImportLimitReached(Exception):
    pass


class ImportMixin:
    # --- drafts: rows waiting for the preview ---------------------------------------------
    def _prune_drafts(self):
        self.db.execute(delete(ImportDraft).where(
            ImportDraft.user_id == self.user.id,
            ImportDraft.created_at < utcnow() - timedelta(hours=DRAFT_HOURS)))
        rows = list(self.db.scalars(select(ImportDraft).where(ImportDraft.user_id == self.user.id)
                                    .order_by(ImportDraft.id.desc())))
        for old in rows[MAX_DRAFTS - 1:]:
            self.db.execute(delete(ImportDraft).where(ImportDraft.id == old.id,
                                                      ImportDraft.user_id == self.user.id))

    def create_draft(self, *, kind, label, stage="preview", headers=None, rows=None, mapping=None,
                     records=None, no_replace=False, combined=0):
        """Returns the raw token that names the draft (only its hash is stored)."""
        self._prune_drafts()
        raw = security.new_token()
        self.db.add(ImportDraft(
            user_id=self.user.id, token_hash=security.hash_token(raw), kind=kind,
            source_label=(label or "")[:200], stage=stage, headers_json=json.dumps(headers or []),
            rows_json=json.dumps(rows or ([{"combined": combined}] if combined else [])), mapping_json=json.dumps(mapping or []),
            records_json=json.dumps(records or []), no_replace=no_replace))
        self.db.commit()
        return raw

    def draft(self, token) -> ImportDraft:
        d = self.db.scalar(select(ImportDraft).where(
            ImportDraft.token_hash == security.hash_token(token or ""),
            ImportDraft.user_id == self.user.id))
        if d is None or d.created_at < utcnow() - timedelta(hours=DRAFT_HOURS):
            raise HTTPException(404, "Not found")
        return d

    def delete_draft(self, token):
        d = self.draft(token)
        self.db.execute(delete(ImportDraft).where(ImportDraft.id == d.id, ImportDraft.user_id == self.user.id))
        self.db.commit()

    def draft_to_preview(self, d, records, combined=0):
        d.records_json = json.dumps(records)
        d.rows_json = json.dumps([{"combined": combined}]) if combined else "[]"
        d.stage = "preview"
        self.db.commit()

    # --- matching -------------------------------------------------------------------------
    def _email_owners(self):
        return {e.email: e.contact_id for e in self.db.scalars(
            select(ContactEmail).where(ContactEmail.user_id == self.user.id))}

    def import_plan(self, records, kind="contacts"):
        """One entry per record: {"idx", "status", "reason", "contact_id", "candidates", "fills"}.
        status: new | match | maybe | skip."""
        if kind == "projects":
            return self._project_plan(records)
        owners = self._email_owners()
        people = {c.id: c for c in self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id, Contact.merged_into.is_(None)))}
        by_name = {}
        for c in people.values():
            if not c.hidden and c.name:
                by_name.setdefault(importer.norm(c.name), []).append(c.id)
        own_emails = {}
        for e, cid in owners.items():
            own_emails.setdefault(cid, set()).add(e)
        plan, seen = [], set()
        for i, rec in enumerate(records):
            item = {"idx": i, "status": "new", "reason": "", "contact_id": None, "candidates": [],
                    "fills": []}
            why = importer.skip_reason(rec)
            hit = [owners[e] for e in rec["emails"] if e in owners and owners[e] in people]
            if why:
                item.update(status="skip", reason=why)
            elif rec["emails"] and all(e in seen for e in rec["emails"]):
                item.update(status="skip", reason="repeats an address earlier in the file")
            elif hit:
                c = people[hit[0]]
                if c.hidden:
                    item.update(status="skip", reason="you removed this person from your contacts")
                else:
                    item.update(status="match", contact_id=c.id, fills=self._would_fill(c, rec))
            else:
                key = importer.norm(rec["name"])
                cands = [cid for cid in by_name.get(key, []) if key
                         and not (own_emails.get(cid, set()) & set(rec["emails"]))]
                if cands:
                    item.update(status="maybe", candidates=cands[:3])
            seen.update(rec["emails"])
            plan.append(item)
        return plan

    def _project_plan(self, records):
        plan = []
        for i, rec in enumerate(records):
            why = importer.project_skip_reason(rec)
            plan.append({"idx": i, "status": "skip" if why else "new", "reason": why,
                         "contact_id": None, "candidates": [], "fills": []})
        return plan

    def _would_fill(self, c, rec):
        out = []
        for f in FILL_FIELDS:
            new, cur = rec.get(f, ""), getattr(c, f)
            if new and new != cur:
                out.append((f, bool(cur)))                 # (field, would replace something)
        return out

    def contacts_by_id(self, ids):
        if not ids:
            return {}
        return {c.id: c for c in self.db.scalars(select(Contact).where(
            Contact.user_id == self.user.id, Contact.id.in_(list(ids))))}

    # --- applying --------------------------------------------------------------------------
    def _count_runs_today(self, upto_id):
        return self.db.scalar(select(func.count()).select_from(ImportRun).where(
            ImportRun.user_id == self.user.id, ImportRun.created_at >= utcnow() - timedelta(days=1),
            ImportRun.id <= upto_id)) or 0

    def _fill_contact(self, c, rec, replace, entry, owners, now):
        changed = False
        for f in FILL_FIELDS:
            new, cur = rec.get(f, ""), getattr(c, f)
            if not new or new == cur:
                continue
            if f == "tags":
                new = self.fit_tags(new)                   # spelt as your tag list spells it; surplus names over the limit are dropped
                if not new or new == cur:
                    continue
            if not cur or f in replace:
                _note(entry, f, cur, new)
                setattr(c, f, new)
                changed = True
        for e in rec.get("emails", []):
            if e not in owners:
                self.db.add(ContactEmail(user_id=self.user.id, contact_id=c.id, email=e))
                owners[e] = c.id
                entry["emails"].append(e)
                changed = True
        if not c.email and rec.get("emails"):
            _note(entry, "email", c.email, rec["emails"][0])
            c.email = rec["emails"][0]
            changed = True
        if changed:
            if c.kind == "unknown" and c.name:
                guess = contacts_mod.guess_kind(c.name)
                if guess != "unknown":
                    _note(entry, "kind", "unknown", guess)
                    c.kind = guess
            self._link_org(c)
            c.updated_at = now
        return changed

    def apply_import(self, d: ImportDraft, keep, decisions=None, replace=()):
        """Save the chosen rows. `keep`: record indexes to bring in; `decisions`: {idx: merge|keep|skip}
        for "might be the same person" rows; `replace`: field names whose existing value the file's
        value may replace. Returns the ImportRun."""
        records = json.loads(d.records_json)
        decisions = decisions or {}
        replace = set(replace) & set(FILL_FIELDS) if not d.no_replace else set()
        now = utcnow()
        # Take this user's row lock first, so parallel confirms are counted one after the other.
        self.db.execute(update(User).where(User.id == self.user.id).values(id=self.user.id))
        run = ImportRun(user_id=self.user.id, source_label=d.source_label, kind=d.kind, created_at=now)
        self.db.add(run)
        self.db.flush()
        if self._count_runs_today(run.id) > importer.MAX_PER_DAY:
            self.db.rollback()
            raise ImportLimitReached()
        plan = self.import_plan(records, d.kind)
        label = f"Imported from {d.source_label or 'a list'}, {now.date().isoformat()}"
        owners = self._email_owners()
        made_c, made_p, fills = [], [], {}
        n_new = n_fill = n_skip = 0
        if d.kind == "projects":
            names = {}
            for item in plan:
                rec = records[item["idx"]]
                if item["idx"] not in keep or item["status"] == "skip":
                    n_skip += 1
                    continue
                cid = self._project_contact(rec, owners, names, made_c, label, now)
                bdef = self.board_def()
                skey, sout = self.fit_stage(bdef, rec["stage"], rec.get("outcome", ""))
                p = Project(user_id=self.user.id, title=rec["title"], contact_id=cid, board_id=bdef["id"],
                            org_name=rec.get("org_name", ""), notes=rec.get("notes", ""),
                            next_step=rec.get("next_step", ""), due=rec.get("due", ""),
                            stage=skey, outcome=sout, source="import",
                            rank=self._end_rank(skey, bdef["id"]), created_at=now, updated_at=now,
                            closed_at=now if skey == bdef["final"] else None)
                self.db.add(p)
                self.db.flush()
                made_p.append(p.id)
                n_new += 1
        else:
            by_id = {}
            for item in plan:
                i, rec = item["idx"], records[item["idx"]]
                status = item["status"]
                if i not in keep or status == "skip":
                    n_skip += 1
                    continue
                target = item["contact_id"] if status == "match" else None
                if status == "maybe":
                    choice = decisions.get(i, "keep")
                    if choice == "skip":
                        n_skip += 1
                        continue
                    if choice == "merge" and item["candidates"]:
                        target = item["candidates"][0]
                live = [owners[e] for e in rec["emails"] if e in owners]
                if target is None and live:                 # an address saved earlier in this very run
                    target = live[0]
                if target is not None:
                    c = by_id.get(target) or self.contacts_by_id([target]).get(target)
                    if c is None or c.hidden:
                        n_skip += 1
                        continue
                    by_id[target] = c
                    entry = fills.setdefault(str(c.id), {"fields": {}, "emails": []})
                    if self._fill_contact(c, rec, replace, entry, owners, now):
                        n_fill += 1
                    else:
                        n_skip += 1
                    continue
                c = self._new_contact(rec, label, now, owners)
                made_c.append(c.id)
                n_new += 1
        run.created_contacts_json = json.dumps(made_c)
        run.created_projects_json = json.dumps(made_p)
        run.fills_json = json.dumps({k: v for k, v in fills.items() if v["fields"] or v["emails"]})
        run.n_new, run.n_filled, run.n_skipped = n_new, n_fill, n_skip
        self.db.execute(delete(ImportDraft).where(ImportDraft.id == d.id, ImportDraft.user_id == self.user.id))
        self.db.commit()
        return run

    def _new_contact(self, rec, label, now, owners):
        emails = [e for e in rec.get("emails", []) if e not in owners]
        c = Contact(user_id=self.user.id, name=rec.get("name", ""), email=emails[0] if emails else "",
                    kind=contacts_mod.guess_kind(rec.get("name", "")), source="import",
                    imported_from=label[:300], created_at=now, updated_at=now,
                    **{f: (self.fit_tags(rec.get(f, "")) if f == "tags" else rec.get(f, "")) for f in FILL_FIELDS if f != "name"})
        self.db.add(c)
        self.db.flush()
        for e in emails:
            self.db.add(ContactEmail(user_id=self.user.id, contact_id=c.id, email=e))
            owners[e] = c.id
        self._link_org(c)
        return c

    def _project_contact(self, rec, owners, names, made_c, label, now):
        email, name = rec.get("contact_email", ""), rec.get("contact_name", "")
        if email and email in owners:
            return owners[email]
        key = (email or name).lower()
        if not key:
            return None
        if key in names:
            return names[key]
        c = self._new_contact({"name": name, "emails": [email] if email else [],
                               "org_name": rec.get("org_name", "")}, label, now, owners)
        made_c.append(c.id)
        names[key] = c.id
        return c.id

    # --- history and undo -------------------------------------------------------------------
    def import_runs(self):
        return list(self.db.scalars(select(ImportRun).where(
            ImportRun.user_id == self.user.id,
            ImportRun.created_at >= utcnow() - timedelta(days=importer.UNDO_DAYS))
            .order_by(ImportRun.id.desc())))

    def import_run(self, run_id) -> ImportRun:
        r = self.db.scalar(select(ImportRun).where(ImportRun.id == run_id,
                                                   ImportRun.user_id == self.user.id))
        if r is None:
            raise HTTPException(404, "Not found")
        return r

    def undo_import(self, run_id) -> ImportRun:
        """Remove exactly what the import created and put back what it filled. Anything edited
        since is left alone and listed in run.kept_json."""
        run = self.import_run(run_id)
        if run.undone_at is not None or run.created_at < utcnow() - timedelta(days=importer.UNDO_DAYS):
            raise HTTPException(404, "Not found")
        kept = {"contacts": [], "projects": [], "fields": []}
        for pid in json.loads(run.created_projects_json):
            p = self.db.scalar(select(Project).where(Project.id == pid, Project.user_id == self.user.id))
            if p is None:
                continue
            if p.deleted or p.updated_at > run.created_at or p.archived:
                kept["projects"].append(p.id)
                continue
            self.db.execute(delete(ProjectThread).where(ProjectThread.user_id == self.user.id,
                                                        ProjectThread.project_id == p.id))
            self.db.execute(delete(ProjectEdit).where(ProjectEdit.user_id == self.user.id,
                                                      ProjectEdit.project_id == p.id))
            self.db.execute(delete(Project).where(Project.id == p.id, Project.user_id == self.user.id))
        self.db.flush()
        for cid in json.loads(run.created_contacts_json):
            c = self.db.scalar(select(Contact).where(Contact.id == cid, Contact.user_id == self.user.id))
            if c is None:
                continue
            used = self.db.scalar(select(func.count()).select_from(Project).where(
                Project.user_id == self.user.id, Project.contact_id == c.id)) or 0
            merged = self.db.scalar(select(func.count()).select_from(ContactMerge).where(
                ContactMerge.user_id == self.user.id,
                (ContactMerge.kept_id == c.id) | (ContactMerge.merged_id == c.id))) or 0
            if c.updated_at > run.created_at or c.hidden or c.merged_into is not None or used or merged:
                kept["contacts"].append(c.id)
                continue
            for model in (ContactEmail, ContactEdit):
                col = model.contact_id
                self.db.execute(delete(model).where(model.user_id == self.user.id, col == c.id))
            self.db.execute(delete(Contact).where(Contact.id == c.id, Contact.user_id == self.user.id))
        for cid, entry in json.loads(run.fills_json).items():
            c = self.db.scalar(select(Contact).where(Contact.id == int(cid), Contact.user_id == self.user.id))
            if c is None:
                continue
            for f, (old, new) in entry["fields"].items():
                if getattr(c, f) == new:
                    setattr(c, f, self.fit_tags(old) if f == "tags" else old)
                else:
                    kept["fields"].append([c.id, f])
            for e in entry["emails"]:
                self.db.execute(delete(ContactEmail).where(
                    ContactEmail.user_id == self.user.id, ContactEmail.contact_id == c.id,
                    ContactEmail.email_bidx == crypto.bidx(self.db, self.user.id, "contact_emails.email", e)))
            self._link_org(c)
        run.undone_at = utcnow()
        run.kept_json = json.dumps(kept)
        self.db.commit()
        return run

    # --- contacts accounts over CardDAV (read-only) -----------------------------------------
    def contact_accounts(self):
        return list(self.db.scalars(select(ContactAccount).where(
            ContactAccount.user_id == self.user.id).order_by(ContactAccount.id)))

    def contact_account(self, account_id) -> ContactAccount:
        a = self.db.scalar(select(ContactAccount).where(
            ContactAccount.id == account_id, ContactAccount.user_id == self.user.id))
        if a is None:
            raise HTTPException(404, "Not found")
        return a

    def save_contact_account(self, *, label, url, username, password, account_id=None):
        """An empty password on edit means keep it."""
        if account_id is None:
            if len(self.contact_accounts()) >= MAX_ACCOUNTS:
                raise HTTPException(400, f"You can connect up to {MAX_ACCOUNTS} contact accounts.")
            a = ContactAccount(user_id=self.user.id, label=label[:100], url=url[:300],
                               username=username[:320], password_enc=self.box.encrypt(password, self.user.id),
                               password_len=len(password))
            self.db.add(a)
        else:
            a = self.contact_account(account_id)
            a.label, a.url, a.username = label[:100], url[:300], username[:320]
            if password:
                a.password_enc = self.box.encrypt(password, self.user.id)
                a.password_len = len(password)
        self.db.commit()
        return a

    def contact_account_password(self, a: ContactAccount) -> str:
        return self.box.decrypt(a.password_enc, self.user.id)

    def delete_contact_account(self, account_id):
        a = self.contact_account(account_id)
        self.db.execute(delete(ContactAccount).where(ContactAccount.id == a.id,
                                                     ContactAccount.user_id == self.user.id))
        self.db.commit()

    def note_account_result(self, a: ContactAccount, error=None):
        a.last_error = (error or None) and str(error)[:300]
        if not error:
            a.last_import_at = utcnow()
        self.db.commit()
