"""Categories for TenantScope (slice 43). Every query carries user_id; someone else's row is a 404.
Categories and rules only sort mail on the Digest: nothing here reads or writes a mailbox, and
nothing is logged. Every change records what it touched so it can be undone field by field."""

import json
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from . import crypto
from . import categories as cat_mod, contacts as contacts_mod
from .models import AiSort, Category, CategoryEdit, CategoryRule, ContactEmail, Contact, Message, PileRule, utcnow

EDITABLE = ("name", "color", "note", "hidden")


class CategoryMixin:
    # --- reading ------------------------------------------------------------------
    def _pile_rule_for(self, addr):
        """This user's correction for a sender address (looked up by its blind index, slice 67), or None."""
        if not addr:
            return None
        return self.db.scalar(select(PileRule).where(
            PileRule.user_id == self.user.id,
            PileRule.address_bidx == crypto.bidx(self.db, self.user.id, "pile_rules.address", addr)))

    def categories(self) -> list:
        """This user's categories in display order: Needs you, the normal ones, the catch-all.
        A user who has none yet (a new account) gets the starter set here."""
        rows = list(self.db.scalars(select(Category).where(Category.user_id == self.user.id)))
        if not rows:
            rows = self._seed_starter()
        rank = {"needs_you": 0, "normal": 1, "catch_all": 2}
        return sorted(rows, key=lambda c: (rank.get(c.kind, 1), c.position, c.id))

    def _seed_starter(self) -> list:
        try:
            for pos, (key, name, color, note, kind, rules) in enumerate(cat_mod.STARTER_NEW if self.start_is_new() else cat_mod.STARTER):
                c = Category(user_id=self.user.id, key=key, name=name, color=color, position=pos, note=note, kind=kind)
                self.db.add(c)
                self.db.flush()
                for i, (field, value) in enumerate(rules):
                    self.db.add(CategoryRule(user_id=self.user.id, category_id=c.id, position=i, field=field, value=value))
            self.db.commit()
        except IntegrityError:                  # a parallel request seeded first
            self.db.rollback()
        return list(self.db.scalars(select(Category).where(Category.user_id == self.user.id)))

    def category_rules(self) -> dict:
        out = {}
        for r in self.db.scalars(select(CategoryRule).where(CategoryRule.user_id == self.user.id)
                                 .order_by(CategoryRule.position, CategoryRule.id)):
            out.setdefault(r.category_id, []).append(r)
        return out

    def category(self, category_id: int) -> Category:
        self.categories()
        c = self.db.scalar(select(Category).where(Category.id == category_id, Category.user_id == self.user.id))
        if c is None:
            raise HTTPException(404, "Not found")
        return c

    def category_by_bid(self, b: str) -> Category:
        for c in self.categories():
            if cat_mod.bid(c) == b:
                return c
        raise HTTPException(404, "Not found")

    def bucket_names(self) -> dict:
        """{bucket id: name} of the categories you see as piles, in order (not Needs you, not hidden)."""
        return {cat_mod.bid(c): c.name for c in self.categories() if c.kind != "needs_you" and not c.hidden}

    def all_bucket_ids(self) -> set:
        return {cat_mod.bid(c) for c in self.categories()}

    def sorter(self):
        cats = self.categories()
        rules = [r for rs in self.category_rules().values() for r in rs]
        tags_of = {}
        if any(r.field == "contact_tag" for r in rules):
            visible = {c.id: {cat_mod.norm(t) for t in contacts_mod.tag_list(c.tags)} for c in
                       self.db.scalars(self._visible_contacts())}
            for e in self.db.scalars(select(ContactEmail).where(ContactEmail.user_id == self.user.id)):
                if visible.get(e.contact_id):
                    tags_of.setdefault(e.email.lower(), set()).update(visible[e.contact_id])
        return cat_mod.Sorter(cats, rules, self.pile_rules(), tags_of, ai=self.ai_sort_map())

    def categories_json(self) -> list:
        labels = {m.id: m.label for m in self.mailboxes()}
        rules = self.category_rules()
        return [{"id": c.id, "bid": cat_mod.bid(c), "name": c.name, "color": c.color, "note": cat_mod.shown_note(c.kind, c.note),
                 "hidden": bool(c.hidden), "kind": c.kind,
                 "rules": [{"id": r.id, "field": r.field, "value": r.value,
                            "text": cat_mod.describe_rule(r.field, r.value, labels)} for r in rules.get(c.id, [])]}
                for c in self.categories()]

    def correction_rows(self) -> list:
        """[(PileRule, category name)] newest first: Settings > Category corrections."""
        names = {cat_mod.bid(c): c.name for c in self.categories()}
        return [(r, names.get(r.pile, "a bucket that is gone")) for r in self.pile_rule_rows()]

    def _drop(self, row):
        self.db.execute(delete(type(row)).where(type(row).id == row.id, type(row).user_id == self.user.id))

    # --- the undo journal ---------------------------------------------------------
    def _edit(self, action, target_id, before) -> CategoryEdit:
        cutoff = utcnow() - timedelta(days=cat_mod.UNDO_KEEP_DAYS)
        self.db.execute(delete(CategoryEdit).where(CategoryEdit.user_id == self.user.id, CategoryEdit.created_at < cutoff))
        e = CategoryEdit(user_id=self.user.id, action=action, target_id=target_id, before_json=json.dumps(before))
        self.db.add(e)
        return e

    def category_edit(self, edit_id: int) -> CategoryEdit:
        e = self.db.scalar(select(CategoryEdit).where(CategoryEdit.id == edit_id, CategoryEdit.user_id == self.user.id))
        if e is None:
            raise HTTPException(404, "Not found")
        return e

    # --- categories ---------------------------------------------------------------
    def _name_taken(self, name, except_id=None) -> bool:
        key = cat_mod.norm(name)
        return any(cat_mod.norm(c.name) == key and c.id != except_id for c in self.categories())

    def create_category(self, name, color, note="") -> tuple:
        name, color, note = cat_mod.clean_name(name), cat_mod.clean_color(color), cat_mod.clean_note(note)
        cats = self.categories()
        if len(cats) >= cat_mod.MAX_CATEGORIES:
            raise ValueError(f"You can have at most {cat_mod.MAX_CATEGORIES} buckets.")
        if self._name_taken(name):
            raise ValueError("You already have a bucket with that name.")
        for n in cats:                          # a new category goes to the top: your own rules beat the built-in ones
            if n.kind == "normal":
                n.position += 1
        c = Category(user_id=self.user.id, key=None, name=name, color=color, note=note, position=1, kind="normal")
        self.db.add(c)
        self.db.flush()
        e = self._edit("create", c.id, {})
        self.db.commit()
        return c, e

    def update_category(self, category_id, fields: dict) -> tuple:
        c = self.category(category_id)
        clean = {}
        if "name" in fields:
            clean["name"] = cat_mod.clean_name(fields["name"])
            if self._name_taken(clean["name"], c.id):
                raise ValueError("You already have a bucket with that name.")
        if "color" in fields:
            clean["color"] = cat_mod.clean_color(fields["color"])
        if "note" in fields:
            clean["note"] = cat_mod.clean_note(fields["note"])
        if "hidden" in fields:
            clean["hidden"] = bool(fields["hidden"])
            if c.kind == "needs_you" and clean["hidden"]:
                raise ValueError("Needs you is always shown.")
        changed = {k: v for k, v in clean.items() if getattr(c, k) != v}
        e = self._edit("update", c.id, {k: getattr(c, k) for k in changed})
        for k, v in changed.items():
            setattr(c, k, v)
        self.db.commit()
        return c, e

    def _normals(self):
        return [c for c in self.categories() if c.kind == "normal"]

    def move_category(self, category_id, direction) -> CategoryEdit:
        c = self.category(category_id)
        if c.kind != "normal" or direction not in ("up", "down"):
            raise HTTPException(400, "Only your own buckets can be moved.")
        normals = self._normals()
        before = {str(n.id): n.position for n in normals}
        i = next(k for k, n in enumerate(normals) if n.id == c.id)
        j = i - 1 if direction == "up" else i + 1
        if 0 <= j < len(normals):
            normals[i], normals[j] = normals[j], normals[i]
        for pos, n in enumerate(normals, 1):
            n.position = pos
        e = self._edit("move", c.id, {"positions": before})
        self.db.commit()
        return e

    def _snapshot_rule(self, r):
        return {"category_id": r.category_id, "position": r.position, "field": r.field, "value": r.value}

    def delete_category(self, category_id) -> CategoryEdit:
        c = self.category(category_id)
        if c.kind != "normal":
            raise HTTPException(400, "Needs you and the catch-all stay; you can rename or recolour them.")
        b = cat_mod.bid(c)
        rules = self.category_rules().get(c.id, [])
        fixes = list(self.db.scalars(select(PileRule).where(PileRule.user_id == self.user.id, PileRule.pile == b)))
        before = {"id": c.id, "key": c.key, "name": c.name, "color": c.color, "note": c.note, "position": c.position,
                  "hidden": bool(c.hidden), "rules": [self._snapshot_rule(r) for r in rules],
                  "corrections": [r.address for r in fixes]}
        e = self._edit("delete", c.id, before)
        for r in fixes:
            self._drop(r)
        self._forget_ai_picks(b)
        self.db.execute(delete(CategoryRule).where(CategoryRule.user_id == self.user.id, CategoryRule.category_id == c.id))
        self._drop(c)
        self.db.commit()
        return e

    # --- rules --------------------------------------------------------------------
    def _rule(self, rule_id) -> CategoryRule:
        r = self.db.scalar(select(CategoryRule).where(CategoryRule.id == rule_id, CategoryRule.user_id == self.user.id))
        if r is None:
            raise HTTPException(404, "Not found")
        return r

    def add_rule(self, category_id, field, value) -> tuple:
        c = self.category(category_id)
        if c.kind != "normal":
            raise ValueError("Needs you and the catch-all have no rules of their own.")
        field, value = cat_mod.clean_rule(field, value)
        if field == "mailbox":
            self.mailbox(int(value))                    # 404 unless it is this user's mailbox
        if field == "contact_tag":                      # one of your own tags (slice 44), spelt as your list spells it
            match = {t.name_key: t.name for t in self.tags()}.get(cat_mod.norm(value))
            if match is None:
                raise ValueError("Pick one of your tags. You make tags in Settings > Disciplines and tags.")
            value = match
        total = self.db.scalar(select(func.count()).select_from(CategoryRule).where(CategoryRule.user_id == self.user.id)) or 0
        if total >= cat_mod.MAX_RULES:
            raise ValueError(f"You can have at most {cat_mod.MAX_RULES} rules.")
        mine = self.category_rules().get(c.id, [])
        if any(r.field == field and r.value == value for r in mine):
            raise ValueError("That rule is already there.")
        r = CategoryRule(user_id=self.user.id, category_id=c.id, field=field, value=value,
                         position=max([x.position for x in mine] + [-1]) + 1)
        self.db.add(r)
        self.db.flush()
        e = self._edit("rule_add", r.id, {})
        self.db.commit()
        return r, e

    def delete_rule(self, rule_id) -> CategoryEdit:
        r = self._rule(rule_id)
        e = self._edit("rule_delete", r.id, self._snapshot_rule(r))
        self._drop(r)
        self.db.commit()
        return e

    # --- "wrong category": learn a correction for this sender ------------------------
    def set_category(self, message_id: int, b: str, scope: str = "sender") -> tuple:
        """File mail in bucket `b` (a bucket id; Needs you included, as on the Mac). `scope` is how far the
        correction reaches: `message` (this one), `sender` (the address) or `domain`. Returns (row, edit)."""
        msg = self.message(message_id)
        addr = (msg.from_addr or "").lower()
        c = self.category_by_bid(b)
        if msg.direction != "inbox":
            raise HTTPException(404, "Not found")
        if scope == "message":
            key = cat_mod.msg_key(msg.id)
        elif scope == "domain":
            key = cat_mod.domain_key(addr)
        elif scope == "sender":
            key = addr
        else:
            raise HTTPException(400, "Unknown scope")
        if not key:
            raise HTTPException(404, "Not found")
        row = self._pile_rule_for(key)
        e = self._edit("correction", row.id if row else 0, {"address": key, "was": row.pile if row else None,
                                                          "now": cat_mod.bid(c)})
        if row is None:
            row = PileRule(user_id=self.user.id, address=key, pile=cat_mod.bid(c))
            self.db.add(row)
        else:
            row.pile = cat_mod.bid(c)
        self.db.flush()
        e.target_id = row.id
        self.db.commit()
        return row, e

    # --- undo ---------------------------------------------------------------------
    def undo_category_edit(self, edit_id: int) -> None:
        e = self.category_edit(edit_id)
        if e.undone:
            raise HTTPException(409, "Already undone.")
        before = cat_mod.loads(e.before_json)
        uid = self.user.id
        if e.action == "create":
            c = self.db.scalar(select(Category).where(Category.id == e.target_id, Category.user_id == uid))
            if c is not None:
                b = cat_mod.bid(c)
                self.db.execute(delete(PileRule).where(PileRule.user_id == uid, PileRule.pile == b))
                self._forget_ai_picks(b)
                self.db.execute(delete(CategoryRule).where(CategoryRule.user_id == uid, CategoryRule.category_id == c.id))
                self._drop(c)
        elif e.action == "update":
            c = self.category(e.target_id)
            if "name" in before and self._name_taken(before["name"], c.id):
                raise HTTPException(409, "Another bucket now has that name; rename one of them first.")
            for k, v in before.items():
                if k in EDITABLE:
                    setattr(c, k, v)
        elif e.action == "move":
            for n in self._normals():
                if str(n.id) in before.get("positions", {}):
                    n.position = before["positions"][str(n.id)]
            for pos, n in enumerate(sorted(self._normals(), key=lambda n: (n.position, n.id)), 1):
                n.position = pos
        elif e.action == "delete":
            self._restore_category(before)
        elif e.action == "rule_add":
            r = self.db.scalar(select(CategoryRule).where(CategoryRule.id == e.target_id, CategoryRule.user_id == uid))
            if r is not None:
                self._drop(r)
        elif e.action == "rule_delete":
            self.category(before["category_id"])             # 404 if the category is gone
            self._check_rules_room(1)
            if any(r.field == before["field"] and r.value == before["value"]
                   for r in self.category_rules().get(before["category_id"], [])):
                raise HTTPException(409, "That rule is already there.")
            self.db.add(CategoryRule(user_id=uid, category_id=before["category_id"], position=before["position"],
                                     field=before["field"], value=before["value"]))
        elif e.action == "correction":
            row = self._pile_rule_for(before.get("address"))
            if row is not None and "now" in before and row.pile != before["now"]:
                raise HTTPException(409, "A newer correction exists for this sender, so this one cannot be undone.")
            if before.get("was") is None:
                if row is not None:
                    self._drop(row)
            elif row is None:
                self.db.add(PileRule(user_id=uid, address=before["address"], pile=before["was"]))
            else:
                row.pile = before["was"]
        else:
            raise HTTPException(404, "Not found")
        e.undone = True
        self.db.commit()

    def _forget_ai_picks(self, b):
        """Slice 62: the AI's picks for a category that goes away are dropped, so that mail is asked about again."""
        self.db.execute(delete(AiSort).where(AiSort.user_id == self.user.id, AiSort.pile == b))

    def _check_rules_room(self, extra):
        total = self.db.scalar(select(func.count()).select_from(CategoryRule).where(CategoryRule.user_id == self.user.id)) or 0
        if total + extra > cat_mod.MAX_RULES:
            raise HTTPException(409, f"You are at the limit of {cat_mod.MAX_RULES} rules; remove one first.")

    def _restore_category(self, b):
        uid = self.user.id
        if len(self.categories()) >= cat_mod.MAX_CATEGORIES:
            raise HTTPException(409, "You are at the limit of buckets; remove one first.")
        self._check_rules_room(len(b["rules"]))
        taken_id = self.db.scalar(select(Category.id).where(Category.id == b["id"], Category.user_id == uid))
        c = Category(user_id=uid, key=b.get("key"), name=b["name"], color=b["color"], note=b["note"],
                     position=b["position"], hidden=b["hidden"], kind="normal")
        if taken_id is None:
            c.id = b["id"]
        try:
            with self.db.begin_nested():       # the id may belong to someone else's row: then take a fresh one
                self.db.add(c)
                self.db.flush()
        except IntegrityError:
            c = Category(user_id=uid, key=b.get("key"), name=b["name"], color=b["color"], note=b["note"],
                         position=b["position"], hidden=b["hidden"], kind="normal")
            self.db.add(c)
            self.db.flush()
        for r in b["rules"]:
            self.db.add(CategoryRule(user_id=uid, category_id=c.id, position=r["position"], field=r["field"], value=r["value"]))
        new_bid = cat_mod.bid(c)
        self._forget_ai_picks(new_bid)
        for addr in b["corrections"]:
            row = self._pile_rule_for(addr)
            if row is None:                    # a correction made since stays as it is
                self.db.add(PileRule(user_id=uid, address=addr, pile=new_bid))
        self.db.flush()
        for pos, n in enumerate(sorted(self._normals(), key=lambda n: (n.position, n.id)), 1):
            n.position = pos
