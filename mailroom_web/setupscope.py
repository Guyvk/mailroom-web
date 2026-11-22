"""One account's own setup from a JSON file (slice 55): categories (name, colour, note, kind, order, plain rules)
and tags/disciplines (name, colour, order).
Invariant 32 (what a user made is theirs): this ONLY ADDS. A category or tag whose name (case-insensitive) is
already there is left exactly as the user has it: no rename, recolour, new note, extra rules or reordering, and
the file's own item is skipped (listed as "existing" in the plan). New items go after what the user has. It is one
undoable step: a PackRun whose journal lists what was created. (Journals written before this rule may also list
changes; undoing such a run still puts those back, because undo is the user's own action.)
It only sorts and labels: no mail-server code, nothing logged."""

import json

from fastapi import HTTPException

from . import categories as cat_mod, tags as tg
from .models import PackRun, utcnow

MAX_FILE_ITEMS = 40


def validate(data) -> dict:
    """Clean the file; raises ValueError with a plain sentence."""
    try:
        return _validate(data)
    except (AttributeError, TypeError, KeyError):
        raise ValueError("The setup file is not in the expected shape.") from None


def _validate(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("The setup file must be a JSON object.")
    cats, tags = data.get("categories", []), data.get("tags", [])
    if not isinstance(cats, list) or not isinstance(tags, list) or len(cats) > MAX_FILE_ITEMS or len(tags) > MAX_FILE_ITEMS:
        raise ValueError("The setup file has too many categories or tags.")
    out = {"categories": [], "tags": []}
    seen = set()
    for c in cats:
        kind = c.get("kind", "normal")
        if kind not in cat_mod.KINDS:
            raise ValueError("Unknown category kind.")
        rules = []
        for r in c.get("rules", []):
            rules.append(cat_mod.clean_rule(r["field"], r["value"]))
        item = {"name": cat_mod.clean_name(c["name"]), "color": cat_mod.clean_color(c["color"]),
                "note": cat_mod.clean_note(c.get("note", "")), "kind": kind, "rules": rules}
        if cat_mod.norm(item["name"]) in seen:
            raise ValueError("A category name appears twice.")
        seen.add(cat_mod.norm(item["name"]))
        out["categories"].append(item)
    if sum(1 for c in out["categories"] if c["kind"] == "needs_you") > 1 or \
            sum(1 for c in out["categories"] if c["kind"] == "catch_all") > 1:
        raise ValueError("Only one Needs you and one catch-all.")
    seen = set()
    for t in tags:
        item = {"name": tg.clean_tag_name(t["name"]), "color": tg.clean_color(t["color"])}
        if tg.norm(item["name"]) in seen:
            raise ValueError("A tag name appears twice.")
        seen.add(tg.norm(item["name"]))
        out["tags"].append(item)
    return out


class SetupMixin:
    def _setup_match(self, item, cats):
        if item["kind"] != "normal":
            return next((c for c in cats if c.kind == item["kind"]), None)
        return next((c for c in cats if cat_mod.norm(c.name) == cat_mod.norm(item["name"])), None)

    def setup_plan(self, data) -> dict:
        """What applying would do, without saving anything."""
        data = validate(data)
        cats = self.categories()
        tagkeys = {t.name_key: t for t in self.tags()}
        plan = {"categories_new": [], "categories_updated": [], "rules_added": [], "reordered": [],
                "tags_new": [], "tags_updated": [], "existing": [], "data": data}
        n_new = sum(1 for i in data["categories"] if self._setup_match(i, cats) is None)
        if len(cats) + n_new > cat_mod.MAX_CATEGORIES:
            raise ValueError(f"You can have at most {cat_mod.MAX_CATEGORIES} categories.")
        if len(self.tags()) + sum(1 for i in data["tags"] if tg.norm(i["name"]) not in tagkeys) > tg.MAX_TAGS:
            raise ValueError(f"You can have at most {tg.MAX_TAGS} tags.")
        for item in data["categories"]:
            c = self._setup_match(item, cats)
            if c is None:
                plan["categories_new"].append(item["name"])
                plan["rules_added"] += [item["name"]] * len(item["rules"])
            else:
                plan["existing"].append(c.name)       # theirs: left exactly as it is
        for item in data["tags"]:
            if tg.norm(item["name"]) in tagkeys:
                plan["existing"].append(item["name"])
            else:
                plan["tags_new"].append(item["name"])
        return plan

    def setup_apply(self, data):
        """One undoable step. A failure midway still records a run for what was already saved, so it can be undone.
        A file that changes nothing records nothing (returns None)."""
        self.setup_plan(data)                      # validates the raw file; refuses a file that would pass a limit, before anything is saved
        data = validate(data)
        made = {"categories": [], "tags": [], "boards": [], "words": {}, "updated_categories": [], "added_rules": [],
                "updated_tags": [], "positions": {}, "tag_positions": {}}
        try:
            self._setup_body(data, made)
        except HTTPException:
            self.db.rollback()
            self._setup_record(made)
            raise ValueError("The setup could not be finished; what was saved can be undone.") from None
        except Exception:
            self.db.rollback()
            self._setup_record(made)
            raise
        return self._setup_record(made)

    def _setup_record(self, made):
        if not made["categories"] and not made["tags"]:
            return None
        run = PackRun(user_id=self.user.id, pack_ids="setup", journal=json.dumps(made), created_at=utcnow())
        self.db.add(run)
        self.db.commit()
        return run

    def _setup_body(self, data, made):
        """Adds what is missing and touches nothing else (invariant 32)."""
        existing = {t.name_key for t in self.tags()}
        for item in data["tags"]:
            if tg.norm(item["name"]) in existing:
                continue
            t, _ = self.create_tag(item["name"], item["color"])
            made["tags"].append(t.id)
        self.db.commit()
        cats = self.categories()
        for item in data["categories"]:
            if self._setup_match(item, cats) is not None:
                continue
            c, _ = self.create_category(item["name"], item["color"], item["note"])
            created = {"id": c.id, "name": c.name, "rules": []}
            made["categories"].append(created)
            for field, value in item["rules"]:
                if c.kind != "normal":
                    continue
                try:
                    r, _ = self.add_rule(c.id, field, value)
                except ValueError:
                    continue
                created["rules"].append(r.id)
            cats = self.categories()
        # new ones go AFTER the user's own (create_category puts a new one on top, where its rules would take
        # mail from theirs): theirs keep their relative order and so keep winning
        new_ids = {x["id"] for x in made["categories"]}
        normals = [c for c in cats if c.kind == "normal"]
        ordered = [c for c in normals if c.id not in new_ids] + \
                  [c for i in [x["id"] for x in made["categories"]] for c in normals if c.id == i]
        for pos, c in enumerate(ordered, 1):
            c.position = pos
        self.db.commit()

    def setup_undo_extras(self, j) -> list:
        """Put back what a setup run changed (only when untouched since); the created ones are removed by pack_undo."""
        from .models import Category, CategoryRule, Tag
        from sqlalchemy import delete, select
        kept = []
        for u in j.get("updated_categories", []):
            c = self.db.scalar(select(Category).where(Category.id == u["id"], Category.user_id == self.user.id))
            if c is None:
                continue
            if {"name": c.name, "color": c.color, "note": c.note} != u["after"]:
                kept.append("category")
                continue
            if any(o.id != c.id and cat_mod.norm(o.name) == cat_mod.norm(u["before"]["name"]) for o in self.categories()):
                kept.append("category")             # the old name is taken now: keep the new one
                continue
            c.name, c.color, c.note = u["before"]["name"], u["before"]["color"], u["before"]["note"]
        for rid in j.get("added_rules", []):
            self.db.execute(delete(CategoryRule).where(CategoryRule.id == rid, CategoryRule.user_id == self.user.id))
        for u in j.get("updated_tags", []):
            t = self.db.scalar(select(Tag).where(Tag.id == u["id"], Tag.user_id == self.user.id))
            if t is None:
                continue
            if t.color != u["after"]:
                kept.append("tag")
                continue
            t.color = u["before"]
        moved = j.get("positions_after") is not None and {
            str(c.id): c.position for c in self.categories()} != j["positions_after"]
        for k, pos in ({} if moved else j.get("positions", {})).items():
            c = self.db.scalar(select(Category).where(Category.id == int(k), Category.user_id == self.user.id))
            if c is not None:
                c.position = pos
        tag_moved = j.get("tag_positions_after") is not None and {
            str(t.id): t.position for t in self._tag_rows()} != j["tag_positions_after"]
        for k, pos in ({} if tag_moved else j.get("tag_positions", {})).items():
            t = self.db.scalar(select(Tag).where(Tag.id == int(k), Tag.user_id == self.user.id))
            if t is not None:
                t.position = pos
        self.db.commit()
        return kept
