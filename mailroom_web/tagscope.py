"""Tags and contact fields for TenantScope (slice 44). Every query carries user_id, existence checks included;
someone else's row is a 404. Nothing here reads or writes a mailbox, and nothing is logged. Every change records
what it touched (and what it left behind) so it can be undone field by field, and an undo is refused with a 409
when a newer change exists, a name is taken, or a limit would be passed (undo is no way round a limit)."""

import json
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from . import crypto
from . import tags as tg
from .models import CategoryRule, Contact, ContactField, ContactFieldValue, Project, Tag, TagEdit, utcnow


class TagMixin:
    # --- reading: tags ------------------------------------------------------------
    def _tag_rows(self) -> list:
        return list(self.db.scalars(select(Tag).where(Tag.user_id == self.user.id).order_by(Tag.position, Tag.id)))

    def tags(self) -> list:
        """This user's tags in order. A name that sits on a contact (typed on a card, imported, pushed by an app, put
        back by an undo) but has no row yet is registered here, up to the limit, so the list is always whole."""
        rows = self._tag_rows()
        known = {t.name_key for t in rows}
        missing = {}
        for text in [c.tags for c in self.db.scalars(select(Contact).where(Contact.user_id == self.user.id, Contact.tags != ""))]:
            for name in tg.split(text):
                key = tg.norm(name)
                if key and key not in known and key not in missing and len(name) <= tg.TAG_MAX and len(key) <= tg.KEY_MAX:
                    missing[key] = name
        if missing and len(rows) < tg.MAX_TAGS:
            nxt = max([t.position for t in rows] + [0]) + 1
            for key in sorted(missing)[: tg.MAX_TAGS - len(rows)]:
                self._add_tag_row(missing[key], None, nxt)
                nxt += 1
            self._commit_tags()
            rows = self._tag_rows()
        return rows

    def _commit_tags(self):
        try:
            self.db.commit()
        except IntegrityError:               # a parallel request registered the same name first
            self.db.rollback()

    def _add_tag_row(self, name, color, position) -> Tag:
        t = Tag(user_id=self.user.id, name=name, name_key=tg.norm(name),
                color=color or tg.default_color(name), position=position)
        self.db.add(t)
        return t

    def tag(self, tag_id: int) -> Tag:
        t = self.db.scalar(select(Tag).where(Tag.id == tag_id, Tag.user_id == self.user.id))
        if t is None:
            raise HTTPException(404, "Not found")
        return t

    def tag_names(self) -> list:
        return [t.name for t in self.tags()]

    def tag_colors(self) -> dict:
        """{lower-cased name: colour} for the pages."""
        return {t.name_key: t.color for t in self.tags()}

    def tag_counts(self) -> dict:
        counts = {}
        for text in [c.tags for c in self.db.scalars(select(Contact).where(
                Contact.user_id == self.user.id, Contact.hidden.is_(False), Contact.merged_into.is_(None),
                Contact.tags != ""))]:
            for name in {tg.norm(n) for n in tg.split(text)}:
                counts[name] = counts.get(name, 0) + 1
        return counts

    def tags_json(self) -> list:
        counts = self.tag_counts()
        return [{"id": t.id, "name": t.name, "color": t.color, "count": counts.get(t.name_key, 0)} for t in self.tags()]

    def tag_name_map(self) -> dict:
        return {t.name_key: t.name for t in self.tags()}

    def display_tags(self, text, by_key=None) -> list:
        """The names on a contact as the managed list spells them (a name with no row keeps its own spelling)."""
        by_key = self.tag_name_map() if by_key is None else by_key
        out, seen = [], set()
        for name in tg.split(text):
            key = tg.norm(name)
            if key not in seen:
                seen.add(key)
                out.append(by_key.get(key, name))
        return out

    def fit_tags(self, text, strict=False) -> str:
        """The comma-separated tag text to store on a contact: names spelt as the managed list spells them, new
        names registered while there is room. Over the limit a new name is refused (strict: the person typing it
        is told) or dropped (an import or an app pushing contacts: counts only, nothing is lost but the surplus)."""
        rows = self._tag_rows()
        by_key = {t.name_key: t.name for t in rows}
        nxt = max([t.position for t in rows] + [0]) + 1
        out, seen = [], set()
        for raw in (text or "").replace(";", ",").replace("\n", ",").split(","):
            if len(raw) > 400:
                if strict:
                    raise ValueError("A tag name can be at most 40 characters.")
                continue
            name = " ".join(raw.split())
            if not name:
                continue
            if len(name) > tg.TAG_MAX:
                if strict:
                    raise ValueError("A tag name can be at most 40 characters.")
                name = name[: tg.TAG_MAX].strip()
            key = tg.norm(name)
            if key in seen:
                continue
            if len(key) > tg.KEY_MAX:
                if strict:
                    raise ValueError("That name uses unusual characters that expand too much; use plainer ones.")
                continue
            if key not in by_key:
                if len(by_key) >= tg.MAX_TAGS:
                    if strict:
                        raise ValueError(f"You can have at most {tg.MAX_TAGS} tags.")
                    continue
                self._add_tag_row(name, None, nxt)
                nxt += 1
                by_key[key] = name
            seen.add(key)
            out.append(by_key[key])
        joined = ", ".join(out)
        while len(joined) > 500 and out:        # the column holds 500 characters
            if strict:
                raise ValueError("That is more tags than one contact can hold.")
            out.pop()
            joined = ", ".join(out)
        return joined

    # --- the undo journal ---------------------------------------------------------
    def _tag_edit(self, action, target_id, before) -> TagEdit:
        cutoff = utcnow() - timedelta(days=tg.UNDO_KEEP_DAYS)
        self.db.execute(delete(TagEdit).where(TagEdit.user_id == self.user.id, TagEdit.created_at < cutoff))
        e = TagEdit(user_id=self.user.id, action=action, target_id=target_id, before_json=json.dumps(before))
        self.db.add(e)
        return e

    def tag_edit(self, edit_id: int) -> TagEdit:
        e = self.db.scalar(select(TagEdit).where(TagEdit.id == edit_id, TagEdit.user_id == self.user.id))
        if e is None:
            raise HTTPException(404, "Not found")
        return e

    # --- tags: create, rename, recolour, move, merge, delete ----------------------
    def _tag_name_taken(self, name, except_id=None) -> bool:
        key = tg.norm(name)
        return self.db.scalar(select(Tag.id).where(Tag.user_id == self.user.id,
                                                   Tag.name_key == crypto.bidx(self.db, self.user.id, "tags.name_key", key),
                                                   Tag.id != (except_id or 0))) is not None

    def _tag_count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(Tag).where(Tag.user_id == self.user.id)) or 0

    def create_tag(self, name, color=None) -> tuple:
        name = tg.clean_tag_name(name)
        color = tg.clean_color(color) if color else tg.default_color(name)
        self.tags()
        if self._tag_count() >= tg.MAX_TAGS:
            raise ValueError(f"You can have at most {tg.MAX_TAGS} tags.")
        if self._tag_name_taken(name):
            raise ValueError("You already have a tag with that name.")
        pos = max([t.position for t in self._tag_rows()] + [0]) + 1
        t = self._add_tag_row(name, color, pos)
        self.db.flush()
        e = self._tag_edit("create", t.id, {"name": t.name})
        self.db.commit()
        return t, e

    def _contacts_with(self, key) -> list:
        """This user's contacts (any, hidden too) whose tag text holds the name."""
        return [c for c in self.db.scalars(select(Contact).where(Contact.user_id == self.user.id, Contact.tags != ""))
                if key in {tg.norm(n) for n in tg.split(c.tags)}]

    def _rename_in_text(self, text, old_key, new_name):
        out, seen = [], set()
        for n in tg.split(text):
            key = tg.norm(n)
            n = new_name if key == old_key else n
            k2 = tg.norm(n)
            if k2 not in seen:
                seen.add(k2)
                out.append(n)
        return ", ".join(out)

    def _plan_texts(self, pairs) -> list:
        """[(contact, new text)] for the contacts whose text changes. All or nothing: when any result does not fit the
        500-character column the whole operation is refused (409, a count only), never cut mid-name."""
        plan = [(c, t) for c, t in pairs if t != c.tags]
        bad = sum(1 for _, t in plan if len(t) > 500)
        if bad:
            raise HTTPException(409, f"That would make the tags too long on {bad} "
                                     f"{'contact' if bad == 1 else 'contacts'}, so nothing was changed.")
        return plan

    def _apply_texts(self, plan) -> dict:
        """Write a plan; returns {"orig": {id: old text}, "new": {id: new text}} for the journal. Each contact counts
        as edited on the web (updated_at), so a later app sync meets a conflict instead of undoing it."""
        orig, new, now = {}, {}, utcnow()
        for c, t in plan:
            orig[str(c.id)], new[str(c.id)] = c.tags, t
            c.tags = t
            c.updated_at = now
        return {"orig": orig, "new": new}

    def _undo_texts(self, j, ids, name_level):
        """Undo for contacts: exactly the text that was there before when the contact still holds what the change left,
        else the same change by name. All or nothing."""
        orig, new = j.get("orig", {}), j.get("new", {})
        pairs = []
        for c in ids:
            k = str(c.id)
            pairs.append((c, orig[k] if k in orig and c.tags == new.get(k) else name_level(c)))
        self._apply_texts(self._plan_texts(pairs))

    def _opps_with(self, key) -> list:
        """Opportunities (live or archived) whose discipline is this tag (slice 56)."""
        return [o for o in self.db.scalars(select(Project).where(Project.user_id == self.user.id, Project.discipline != ""))
                if tg.norm(o.discipline) == key]

    def _rule_rows_for_tag(self, key) -> list:
        return [r for r in self.db.scalars(select(CategoryRule).where(
            CategoryRule.user_id == self.user.id, CategoryRule.field == "contact_tag")) if tg.norm(r.value) == key]

    def update_tag(self, tag_id, fields: dict) -> tuple:
        t = self.tag(tag_id)
        before, after = {}, {}
        if "color" in fields:
            color = tg.clean_color(fields["color"])
            if color != t.color:
                before["color"], after["color"] = t.color, color
        new_name = None
        if "name" in fields:
            new_name = tg.clean_tag_name(fields["name"])
            if self._tag_name_taken(new_name, t.id):
                raise ValueError("You already have a tag with that name.")
            if new_name == t.name:
                new_name = None
        if new_name is not None:
            old_key = t.name_key
            contacts = self._contacts_with(old_key)
            rules = self._rule_rows_for_tag(old_key)
            plan = self._plan_texts([(c, self._rename_in_text(c.tags, old_key, new_name)) for c in contacts])
            before.update({"name": t.name, "contacts": [c.id for c in contacts], "rules": [r.id for r in rules]})
            before.update(self._apply_texts(plan))
            after["name"] = new_name
            for r in rules:
                r.value = new_name
            opps = self._opps_with(old_key)
            before["opps"] = [o.id for o in opps]
            for o in opps:
                o.discipline = new_name
            t.name, t.name_key = new_name, tg.norm(new_name)
        if "color" in after:
            t.color = after["color"]
        e = self._tag_edit("update", t.id, {"before": before, "after": after, "tag": t.name})
        self.db.commit()
        return t, e

    def move_tag(self, tag_id, direction) -> TagEdit:
        t = self.tag(tag_id)
        if direction not in ("up", "down"):
            raise HTTPException(400, "Choose up or down.")
        rows = self.tags()
        before = {str(r.id): r.position for r in rows}
        i = next(k for k, r in enumerate(rows) if r.id == t.id)
        j = i - 1 if direction == "up" else i + 1
        if 0 <= j < len(rows):
            rows[i], rows[j] = rows[j], rows[i]
        after = {}
        for pos, r in enumerate(rows, 1):
            r.position = pos
            after[str(r.id)] = pos
        e = self._tag_edit("move", t.id, {"before": before, "after": after})
        self.db.commit()
        return e

    def delete_tag(self, tag_id) -> TagEdit:
        """Delete the tag and take its name off every contact. Category rules that name it are left as they are
        (they simply match nothing until the tag is back)."""
        t = self.tag(tag_id)
        contacts = self._contacts_with(t.name_key)
        plan = self._plan_texts([(c, ", ".join(n for n in tg.split(c.tags) if tg.norm(n) != t.name_key))
                                 for c in contacts])
        j = {"id": t.id, "name": t.name, "color": t.color, "position": t.position, "contacts": [c.id for c in contacts]}
        j.update(self._apply_texts(plan))
        e = self._tag_edit("delete", t.id, j)
        self.db.execute(delete(Tag).where(Tag.id == t.id, Tag.user_id == self.user.id))
        self.db.commit()
        return e

    def merge_tags(self, tag_id, into_id) -> TagEdit:
        """Every contact with the first tag gets the second instead; the first tag goes."""
        a, b = self.tag(tag_id), self.tag(into_id)         # 404 for anything that is not yours, before anything else
        if a.id == b.id:
            raise ValueError("Pick a different tag to merge into.")
        had = self._contacts_with(a.name_key)
        added = [c.id for c in had if b.name_key not in {tg.norm(n) for n in tg.split(c.tags)}]
        rules = self._rule_rows_for_tag(a.name_key)
        plan = self._plan_texts([(c, self._rename_in_text(c.tags, a.name_key, b.name)) for c in had])
        j = {"id": a.id, "name": a.name, "color": a.color, "position": a.position,
             "into": b.id, "into_name": b.name, "had": [c.id for c in had],
             "added": added, "rules": [r.id for r in rules]}
        j.update(self._apply_texts(plan))
        e = self._tag_edit("merge", a.id, j)
        for r in rules:
            r.value = b.name
        self.db.execute(delete(Tag).where(Tag.id == a.id, Tag.user_id == self.user.id))
        self.db.commit()
        return e

    # --- tags: undo ---------------------------------------------------------------
    def undo_tag_edit(self, edit_id) -> None:
        e = self.tag_edit(edit_id)
        if e.undone:
            raise HTTPException(409, "Already undone.")
        j = tg.loads(e.before_json)
        uid = self.user.id
        handler = {"create": self._undo_tag_create, "update": self._undo_tag_update, "move": self._undo_tag_move,
                   "delete": self._undo_tag_delete, "merge": self._undo_tag_merge,
                   "field_create": self._undo_field_create, "field_update": self._undo_field_update,
                   "field_move": self._undo_field_move, "field_delete": self._undo_field_delete,
                   "values": self._undo_values}.get(e.action)
        if handler is None:
            raise HTTPException(404, "Not found")
        handler(e, j, uid)
        e.undone = True
        self.db.commit()

    def _undo_tag_create(self, e, j, uid):
        t = self.db.scalar(select(Tag).where(Tag.id == e.target_id, Tag.user_id == uid))
        if t is None:
            return
        if "name" in j and t.name != j["name"]:
            raise HTTPException(409, "This tag is not the one that was made, so this cannot be undone.")
        if self._contacts_with(t.name_key):
            raise HTTPException(409, "Contacts use this tag now, so it cannot be taken back.")
        self.db.execute(delete(Tag).where(Tag.id == t.id, Tag.user_id == uid))

    def _undo_tag_update(self, e, j, uid):
        t = self.tag(e.target_id)
        before, after = j.get("before", {}), j.get("after", {})
        if "tag" in j and t.name != j["tag"]:
            raise HTTPException(409, "This tag has changed since, so this change cannot be undone.")
        if "name" in after and t.name != after["name"]:
            raise HTTPException(409, "This tag was renamed again since, so this change cannot be undone.")
        if "color" in after and t.color != after["color"]:
            raise HTTPException(409, "This tag was recoloured again since, so this change cannot be undone.")
        if "name" in before and self._tag_name_taken(before["name"], t.id):
            raise HTTPException(409, "Another tag now has that name; rename one of them first.")
        if "name" in before:
            old_key = t.name_key
            seen = {c.id: c for c in self._contacts_by_ids(before.get("contacts", []))}
            seen.update({c.id: c for c in self._contacts_with(old_key)})      # tagged with the new name since: too
            self._undo_texts(before, list(seen.values()),
                             lambda c: self._rename_in_text(c.tags, old_key, before["name"]))
            rids = [i for i in before.get("rules", []) if isinstance(i, int)]
            for r in self.db.scalars(select(CategoryRule).where(
                    CategoryRule.user_id == uid, CategoryRule.id.in_(rids or [0]), CategoryRule.field == "contact_tag")):
                if tg.norm(r.value) == old_key:
                    r.value = before["name"]
            oids = {i for i in before.get("opps", []) if isinstance(i, int)}
            for o in self._opps_with(old_key):            # cards given the new name since are carried back too
                oids.add(o.id)
            for o in self.db.scalars(select(Project).where(Project.user_id == uid, Project.id.in_(list(oids) or [0]))):
                if tg.norm(o.discipline) == old_key:
                    o.discipline = before["name"]
            t.name, t.name_key = before["name"], tg.norm(before["name"])
        if "color" in before:
            t.color = before["color"]

    def _undo_tag_move(self, e, j, uid):
        rows = self.tags()
        now = {str(r.id): r.position for r in rows}
        if any(k in now and now[k] != v for k, v in j.get("after", {}).items()):
            raise HTTPException(409, "The order changed again since, so this move cannot be undone.")
        for r in rows:
            if str(r.id) in j.get("before", {}):
                r.position = j["before"][str(r.id)]
        for pos, r in enumerate(sorted(rows, key=lambda r: (r.position, r.id)), 1):
            r.position = pos

    def _insert_keep_id(self, make, wanted_id):
        """Insert a restored row under its old id when that is free; if the id belongs to another row (any user's), take
        a fresh one. Done with a savepoint instead of looking at other people's rows."""
        row = make()
        row.id = wanted_id
        try:
            with self.db.begin_nested():
                self.db.add(row)
                self.db.flush()
        except IntegrityError:
            row = make()
            self.db.add(row)
            self.db.flush()
        return row

    def _restore_tag(self, j, uid) -> Tag:
        """Put a deleted/merged tag back: checks the limit and the name first (undo is no way round either)."""
        self.tags()
        if self._tag_count() >= tg.MAX_TAGS:
            raise HTTPException(409, f"You are at the limit of {tg.MAX_TAGS} tags; remove one first.")
        if self._tag_name_taken(j["name"]):
            raise HTTPException(409, "A tag with that name exists again; rename one of them first.")
        t = self._insert_keep_id(lambda: Tag(user_id=uid, name=j["name"], name_key=tg.norm(j["name"]),
                                             color=j["color"], position=j["position"]), j["id"])
        rows = sorted(self._tag_rows(), key=lambda r: (r.position, r.id))
        for pos, r in enumerate(rows, 1):
            r.position = pos
        return t

    def _with_name(self, text, name) -> str:
        """The tag text with the name added if it is not there (the caller checks the length)."""
        if tg.norm(name) in {tg.norm(n) for n in tg.split(text)}:
            return text
        return ", ".join(tg.split(text) + [name])

    def _contacts_by_ids(self, ids):
        ids = [i for i in ids if isinstance(i, int)][:20000]
        out = []
        for i in range(0, len(ids), 500):
            out += list(self.db.scalars(select(Contact).where(Contact.user_id == self.user.id,
                                                              Contact.id.in_(ids[i:i + 500]))))
        return out

    def _undo_tag_delete(self, e, j, uid):
        cs = self._contacts_by_ids(j.get("contacts", []))
        self._plan_texts([(c, self._with_name(c.tags, j["name"])) for c in cs])      # refuse before restoring anything
        t = self._restore_tag(j, uid)
        self._undo_texts(j, cs, lambda c: self._with_name(c.tags, t.name))

    def _undo_tag_merge(self, e, j, uid):
        b = self.db.scalar(select(Tag).where(Tag.id == j["into"], Tag.user_id == uid))
        if b is None or b.name != j["into_name"]:
            raise HTTPException(409, "The tag these were merged into has changed since, so the merge cannot be undone.")
        added = set(j.get("added", []))

        def back(c, name):
            names = tg.split(c.tags)
            if c.id in added:                      # it only got the target because of the merge: take it off again
                names = [n for n in names if tg.norm(n) != b.name_key]
            return self._with_name(", ".join(names), name)
        cs = self._contacts_by_ids(j.get("had", []))
        self._plan_texts([(c, back(c, j["name"])) for c in cs])
        t = self._restore_tag(j, uid)
        self._undo_texts(j, cs, lambda c: back(c, t.name))
        rids = [i for i in j.get("rules", []) if isinstance(i, int)]
        for r in self.db.scalars(select(CategoryRule).where(
                CategoryRule.user_id == uid, CategoryRule.id.in_(rids or [0]), CategoryRule.field == "contact_tag")):
            if tg.norm(r.value) == b.name_key:
                r.value = t.name

    # --- contact fields -----------------------------------------------------------
    def contact_fields(self) -> list:
        return list(self.db.scalars(select(ContactField).where(ContactField.user_id == self.user.id)
                                    .order_by(ContactField.position, ContactField.id)))

    def contact_field(self, field_id: int) -> ContactField:
        f = self.db.scalar(select(ContactField).where(ContactField.id == field_id, ContactField.user_id == self.user.id))
        if f is None:
            raise HTTPException(404, "Not found")
        return f

    def fields_json(self) -> list:
        return [{"id": f.id, "label": f.label, "type": f.type, "choices": tg.loads(f.choices_json) or [],
                 "column": bool(f.show_column)} for f in self.contact_fields()]

    def _label_taken(self, label, except_id=None) -> bool:
        return self.db.scalar(select(ContactField.id).where(
            ContactField.user_id == self.user.id, ContactField.label_key == tg.norm(label),
            ContactField.id != (except_id or 0))) is not None

    def _field_count(self) -> int:
        return self.db.scalar(select(func.count()).select_from(ContactField).where(ContactField.user_id == self.user.id)) or 0

    def create_field(self, label, ftype, choices=None) -> tuple:
        label, ftype = tg.clean_label(label), tg.clean_type(ftype)
        ch = tg.clean_choices(choices or "") if ftype == "choice" else []
        if self._field_count() >= tg.MAX_FIELDS:
            raise ValueError(f"You can have at most {tg.MAX_FIELDS} fields.")
        if self._label_taken(label):
            raise ValueError("You already have a field with that label.")
        pos = max([f.position for f in self.contact_fields()] + [0]) + 1
        f = ContactField(user_id=self.user.id, label=label, label_key=tg.norm(label), type=ftype,
                         choices_json=json.dumps(ch), position=pos)
        self.db.add(f)
        self.db.flush()
        e = self._tag_edit("field_create", f.id, {"label": f.label})
        self.db.commit()
        return f, e

    def update_field(self, field_id, fields: dict) -> tuple:
        f = self.contact_field(field_id)
        before, after = {}, {}
        if "label" in fields:
            label = tg.clean_label(fields["label"])
            if self._label_taken(label, f.id):
                raise ValueError("You already have a field with that label.")
            if label != f.label:
                before["label"], after["label"] = f.label, label
        if "choices" in fields:
            if f.type != "choice":
                raise ValueError("Only a choice field has choices.")
            ch = tg.clean_choices(fields["choices"])
            if ch != tg.loads(f.choices_json):
                before["choices"], after["choices"] = tg.loads(f.choices_json), ch
        if "column" in fields:
            on = bool(fields["column"])
            if on != bool(f.show_column):
                before["column"], after["column"] = bool(f.show_column), on
        if "label" in after:
            f.label, f.label_key = after["label"], tg.norm(after["label"])
        if "choices" in after:
            f.choices_json = json.dumps(after["choices"])
        if "column" in after:
            f.show_column = after["column"]
        e = self._tag_edit("field_update", f.id, {"before": before, "after": after, "field": f.label})
        self.db.commit()
        return f, e

    def move_field(self, field_id, direction) -> TagEdit:
        f = self.contact_field(field_id)
        if direction not in ("up", "down"):
            raise HTTPException(400, "Choose up or down.")
        rows = self.contact_fields()
        before = {str(r.id): r.position for r in rows}
        i = next(k for k, r in enumerate(rows) if r.id == f.id)
        j = i - 1 if direction == "up" else i + 1
        if 0 <= j < len(rows):
            rows[i], rows[j] = rows[j], rows[i]
        after = {}
        for pos, r in enumerate(rows, 1):
            r.position = pos
            after[str(r.id)] = pos
        e = self._tag_edit("field_move", f.id, {"before": before, "after": after})
        self.db.commit()
        return e

    def delete_field(self, field_id) -> TagEdit:
        f = self.contact_field(field_id)
        vals = [[v.contact_id, v.value] for v in self.db.scalars(select(ContactFieldValue).where(
            ContactFieldValue.user_id == self.user.id, ContactFieldValue.field_id == f.id))]
        e = self._tag_edit("field_delete", f.id, {"id": f.id, "label": f.label, "type": f.type,
                                                  "choices": tg.loads(f.choices_json), "position": f.position,
                                                  "column": bool(f.show_column), "values": vals})
        self.db.execute(delete(ContactFieldValue).where(ContactFieldValue.user_id == self.user.id,
                                                        ContactFieldValue.field_id == f.id))
        self.db.execute(delete(ContactField).where(ContactField.id == f.id, ContactField.user_id == self.user.id))
        self.db.commit()
        return e

    def _undo_field_create(self, e, j, uid):
        f = self.db.scalar(select(ContactField).where(ContactField.id == e.target_id, ContactField.user_id == uid))
        if f is None:
            return
        if "label" in j and f.label != j["label"]:
            raise HTTPException(409, "This field is not the one that was made, so this cannot be undone.")
        if self.db.scalar(select(ContactFieldValue.id).where(ContactFieldValue.user_id == uid,
                                                             ContactFieldValue.field_id == f.id)):
            raise HTTPException(409, "Contacts have a value in this field now, so it cannot be taken back.")
        self.db.execute(delete(ContactField).where(ContactField.id == f.id, ContactField.user_id == uid))

    def _undo_field_update(self, e, j, uid):
        f = self.contact_field(e.target_id)
        before, after = j.get("before", {}), j.get("after", {})
        if "field" in j and f.label != j["field"]:
            raise HTTPException(409, "This field has changed since, so this change cannot be undone.")
        cur = {"label": f.label, "choices": tg.loads(f.choices_json), "column": bool(f.show_column)}
        if any(cur[k] != v for k, v in after.items()):
            raise HTTPException(409, "This field was changed again since, so this change cannot be undone.")
        if "label" in before and self._label_taken(before["label"], f.id):
            raise HTTPException(409, "Another field now has that label; rename one of them first.")
        if "label" in before:
            f.label, f.label_key = before["label"], tg.norm(before["label"])
        if "choices" in before:
            f.choices_json = json.dumps(before["choices"])
        if "column" in before:
            f.show_column = before["column"]

    def _undo_field_move(self, e, j, uid):
        rows = self.contact_fields()
        now = {str(r.id): r.position for r in rows}
        if any(k in now and now[k] != v for k, v in j.get("after", {}).items()):
            raise HTTPException(409, "The order changed again since, so this move cannot be undone.")
        for r in rows:
            if str(r.id) in j.get("before", {}):
                r.position = j["before"][str(r.id)]
        for pos, r in enumerate(sorted(rows, key=lambda r: (r.position, r.id)), 1):
            r.position = pos

    def _undo_field_delete(self, e, j, uid):
        if self._field_count() >= tg.MAX_FIELDS:
            raise HTTPException(409, f"You are at the limit of {tg.MAX_FIELDS} fields; remove one first.")
        if self._label_taken(j["label"]):
            raise HTTPException(409, "A field with that label exists again; rename one of them first.")
        f = self._insert_keep_id(lambda: ContactField(
            user_id=uid, label=j["label"], label_key=tg.norm(j["label"]), type=j["type"],
            choices_json=json.dumps(j["choices"]), position=j["position"], show_column=j["column"]), j["id"])
        pairs = [(cid, v) for cid, v in j.get("values", []) if isinstance(cid, int) and isinstance(v, str)]
        live = {c.id for c in self._contacts_by_ids([cid for cid, _ in pairs])}
        for cid, v in pairs:
            if cid in live:
                self.db.add(ContactFieldValue(user_id=uid, contact_id=cid, field_id=f.id, value=v[: tg.VALUE_MAX]))
        for pos, r in enumerate(self.contact_fields(), 1):
            r.position = pos

    # --- contact field values -------------------------------------------------------
    def field_values(self, contact_id) -> dict:
        """{field id: value} of one contact (the contact must be this user's: scope.contact checks that first)."""
        return {v.field_id: v.value for v in self.db.scalars(select(ContactFieldValue).where(
            ContactFieldValue.user_id == self.user.id, ContactFieldValue.contact_id == contact_id))}

    def column_values(self) -> dict:
        """{contact id: {field id: value}} for the fields shown as CRM columns (one query)."""
        ids = [f.id for f in self.contact_fields() if f.show_column]
        out = {}
        if ids:
            for v in self.db.scalars(select(ContactFieldValue).where(
                    ContactFieldValue.user_id == self.user.id, ContactFieldValue.field_id.in_(ids))):
                out.setdefault(v.contact_id, {})[v.field_id] = v.value
        return out

    def clean_field_values(self, raw: dict) -> dict:
        """{field id: stored value} for the entries of `raw` ({field id: text}); an unknown id is a 404, a bad value a
        ValueError. No more entries than there can be fields."""
        if len(raw) > tg.MAX_FIELDS:
            raise HTTPException(404, "Not found")
        fields = {f.id: f for f in self.contact_fields()}
        out = {}
        for fid, text in raw.items():
            f = fields.get(fid)
            if f is None:
                raise HTTPException(404, "Not found")
            try:
                out[fid] = tg.clean_value(f.type, tg.loads(f.choices_json) or [], text)
            except ValueError as err:
                raise ValueError(f"{f.label}: {err}") from None
        return out

    def apply_field_values(self, contact: Contact, values: dict) -> dict:
        """Set (or, for '', clear) values on one contact; returns {"before": {fid: old|None}, "after": {...}} of
        what changed. No commit: the caller records the undo and commits."""
        cur = self.field_values(contact.id)
        before, after = {}, {}
        for fid, v in values.items():
            old = cur.get(fid)
            if (old or "") == v:
                continue
            before[str(fid)], after[str(fid)] = old, (v or None)
            if v == "":
                self.db.execute(delete(ContactFieldValue).where(
                    ContactFieldValue.user_id == self.user.id, ContactFieldValue.contact_id == contact.id,
                    ContactFieldValue.field_id == fid))
            elif old is None:
                self.db.add(ContactFieldValue(user_id=self.user.id, contact_id=contact.id, field_id=fid, value=v))
            else:
                for row in self.db.scalars(select(ContactFieldValue).where(
                        ContactFieldValue.user_id == self.user.id, ContactFieldValue.contact_id == contact.id,
                        ContactFieldValue.field_id == fid)):
                    row.value = v
        return {"before": before, "after": after}

    def check_values_unchanged(self, contact_id, after: dict):
        """409 when a value this change set has been changed since (a newer change exists)."""
        cur = self.field_values(contact_id)
        mine = {f.id for f in self.contact_fields()}
        for k, v in after.items():
            if int(k) in mine and cur.get(int(k)) != v:      # a deleted field has nothing left to be changed
                raise HTTPException(409, "This was changed again since, so it cannot be undone.")

    def revert_field_values(self, contact_id, before: dict):
        """Put back only the fields the change touched; a field that no longer exists is skipped."""
        mine = {f.id for f in self.contact_fields()}
        vals = {}
        for k, v in before.items():
            if int(k) in mine:
                vals[int(k)] = v or ""
        c = self.db.scalar(select(Contact).where(Contact.id == contact_id, Contact.user_id == self.user.id))
        if c is not None:
            self.apply_field_values(c, vals)

    def _undo_values(self, e, j, uid):
        c = self.contact(e.target_id, hidden_ok=True)
        if "contact" in j and c.created_at.isoformat() != j["contact"]:
            raise HTTPException(409, "This is not the contact that was changed, so this cannot be undone.")
        self.check_values_unchanged(e.target_id, j.get("after", {}))
        self.revert_field_values(e.target_id, j.get("before", {}))

    def set_field_values(self, contact_id, raw: dict) -> TagEdit | None:
        c = self.contact(contact_id)
        vals = self.clean_field_values(raw)
        changed = self.apply_field_values(c, vals)
        if not changed["before"]:
            return None
        changed["contact"] = c.created_at.isoformat()
        e = self._tag_edit("values", c.id, changed)
        c.updated_at = utcnow()
        self.db.commit()
        return e
