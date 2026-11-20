"""One account's own setup from a JSON file (slice 55): categories (name, colour, note, kind, order, plain rules)
and tags/disciplines (name, colour, order). Same names (case-insensitive) are updated, never doubled; everything
else is left alone. It is one undoable step: a PackRun whose journal lists what was created and what was changed.
It only sorts and labels: no mail-server code, nothing logged."""

import json

from fastapi import HTTPException

from . import categories as cat_mod, tags as tg
from .models import PackRun, utcnow

MAX_FILE_ITEMS = 40


def validate(data) -> dict:
    """Clean the file; raises ValueError with a plain sentence."""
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
        plan = {"categories_new": [], "categories_updated": [], "tags_new": [], "tags_updated": [], "data": data}
        for item in data["categories"]:
            c = self._setup_match(item, cats)
            if c is None:
                plan["categories_new"].append(item["name"])
            elif (c.name, c.color, c.note) != (item["name"], item["color"], item["note"] or c.note):
                plan["categories_updated"].append(item["name"])
        for item in data["tags"]:
            t = tagkeys.get(tg.norm(item["name"]))
            if t is None:
                plan["tags_new"].append(item["name"])
            elif t.color != item["color"]:
                plan["tags_updated"].append(item["name"])
        return plan

    def setup_apply(self, data) -> PackRun:
        data = validate(data)
        made = {"categories": [], "tags": [], "boards": [], "words": {}, "updated_categories": [],
                "updated_tags": [], "positions": {}, "tag_positions": {}}
        # tags first: a rule can name one of them
        existing = {t.name_key: t for t in self.tags()}
        before_tag_pos = {str(t.id): t.position for t in existing.values()}
        ordered_tags = []
        for item in data["tags"]:
            t = existing.get(tg.norm(item["name"]))
            if t is None:
                t, _ = self.create_tag(item["name"], item["color"])
                made["tags"].append(t.id)
            elif t.color != item["color"]:
                made["updated_tags"].append({"id": t.id, "before": t.color, "after": item["color"]})
                t.color = item["color"]
            ordered_tags.append(t)
        rest = [t for t in self._tag_rows() if t.id not in {x.id for x in ordered_tags}]
        for pos, t in enumerate(ordered_tags + rest, 1):
            t.position = pos
        made["tag_positions"] = before_tag_pos
        self.db.commit()

        cats = self.categories()
        before_pos = {str(c.id): c.position for c in cats}
        ordered = []
        for item in data["categories"]:
            c = self._setup_match(item, cats)
            if c is None:
                c, _ = self.create_category(item["name"], item["color"], item["note"])
                made["categories"].append({"id": c.id, "name": c.name, "rules": []})
                created = made["categories"][-1]
            else:
                created = None
                before = {"name": c.name, "color": c.color, "note": c.note}
                after = {"name": item["name"], "color": item["color"], "note": item["note"] or c.note}
                taken = any(o.id != c.id and cat_mod.norm(o.name) == cat_mod.norm(after["name"]) for o in cats)
                if taken:
                    after["name"] = c.name
                if before != after:
                    made["updated_categories"].append({"id": c.id, "before": before, "after": after})
                    c.name, c.color, c.note = after["name"], after["color"], after["note"]
                    self.db.commit()
            have = {(r.field, r.value) for r in self.category_rules().get(c.id, [])}
            for field, value in item["rules"]:
                if c.kind != "normal" or (field, value) in have and field != "contact_tag":
                    continue
                if field == "contact_tag" and any(r.field == field and cat_mod.norm(r.value) == cat_mod.norm(value)
                                                  for r in self.category_rules().get(c.id, [])):
                    continue
                try:
                    r, _ = self.add_rule(c.id, field, value)
                except ValueError:
                    continue
                if created is not None:
                    created["rules"].append(r.id)
                else:
                    made.setdefault("added_rules", []).append(r.id)
            ordered.append(c)
            cats = self.categories()
        normals = [c for c in self.categories() if c.kind == "normal"]
        first = [c for c in ordered if c.kind == "normal"]
        for pos, c in enumerate(first + [c for c in normals if c.id not in {x.id for x in first}], 1):
            c.position = pos
        made["positions"] = before_pos
        run = PackRun(user_id=self.user.id, pack_ids="setup", journal=json.dumps(made), created_at=utcnow())
        self.db.add(run)
        self.db.commit()
        return run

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
        for k, pos in j.get("positions", {}).items():
            c = self.db.scalar(select(Category).where(Category.id == int(k), Category.user_id == self.user.id))
            if c is not None:
                c.position = pos
        for k, pos in j.get("tag_positions", {}).items():
            t = self.db.scalar(select(Tag).where(Tag.id == int(k), Tag.user_id == self.user.id))
            if t is not None:
                t.position = pos
        self.db.commit()
        return kept
