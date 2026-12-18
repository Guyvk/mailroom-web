"""Tenant-scoped starter packs (slice 47). Applying a pack is one undoable step (a PackRun that lists exactly
what it created). It only adds categories, tags, boards and words through the same scope methods the
Settings pages use; it imports no mail-server code and logs nothing."""

import json

from fastapi import HTTPException
from sqlalchemy import func, select

from . import categories as cat_mod, packs as packs_mod, prefs as prefs_mod
from .models import PackRun, utcnow


class PackMixin:
    def pack_list(self) -> list:
        return list(packs_mod.load_all().values())

    def _chosen(self, ids):
        allp = packs_mod.load_all()
        ids = list(dict.fromkeys(ids))
        if not ids or len(ids) > packs_mod.MAX_PACKS_PER_APPLY or any(i not in allp for i in ids):
            raise ValueError("Pick one to four starter packs from the list.")
        return [allp[i] for i in ids]

    def pack_preview(self, ids) -> list:
        """What applying would add and what is already there; nothing is saved."""
        chosen = self._chosen(ids)
        cats = {cat_mod.norm(c.name) for c in self.categories()}
        tagnames = {cat_mod.norm(n) for n in self.tag_names()}
        boards = {cat_mod.norm(b.name) for b in self.boards()}
        words = self.prefs()["words"]
        out = []
        seen_tags, seen_words = set(), set()
        for p in chosen:
            new_tags = [t for t in p["tags"] if cat_mod.norm(t) not in tagnames and cat_mod.norm(t) not in seen_tags]
            new_words = {k: v for k, v in p["words"].items() if k not in words and k not in seen_words}
            seen_tags |= {cat_mod.norm(t) for t in new_tags}
            seen_words |= set(new_words)
            out.append({
                "id": p["id"], "name": p["name"],
                "categories": [c["name"] for c in p.get("smart", []) + p["categories"] if cat_mod.norm(c["name"]) not in cats],
                "tags": new_tags,
                "boards": [b["name"] for b in p["boards"] if cat_mod.norm(b["name"]) not in boards],
                "words": new_words,
                "existing": [c["name"] for c in p.get("smart", []) + p["categories"] if cat_mod.norm(c["name"]) in cats]})
        return out

    def pack_apply(self, ids) -> PackRun:
        chosen = self._chosen(ids)
        made = {"categories": [], "tags": [], "boards": [], "words": {}}
        self.skipped = 0
        existing_cats = {cat_mod.norm(c.name) for c in self.categories()}
        used_rules = sum(len(v) for v in self.category_rules().values())
        for p in chosen:
            for c in p.get("smart", []):               # e.g. Music industry, only with the Music & creative set (a15)
                if cat_mod.norm(c["name"]) in existing_cats or used_rules + 1 > cat_mod.MAX_RULES:
                    continue
                try:
                    row, _ = self.create_category(c["name"], c["color"], c["note"])
                    rid = self.add_rule(row.id, "smart", c["smart"])[0].id
                except ValueError:
                    self.skipped += 1
                    continue
                existing_cats.add(cat_mod.norm(c["name"]))
                used_rules += 1
                made["categories"].append({"id": row.id, "name": row.name, "rules": [rid]})
            for c in p["categories"]:
                if cat_mod.norm(c["name"]) in existing_cats:
                    continue
                if used_rules + len(c["subject_contains"]) > cat_mod.MAX_RULES:
                    self.skipped += 1                 # no room for all its rules: skipped whole, never left empty
                    continue
                try:
                    row, _ = self.create_category(c["name"], c["color"], c["note"])
                except ValueError:
                    self.skipped += 1
                    continue
                existing_cats.add(cat_mod.norm(c["name"]))
                rule_ids = []
                for w in c["subject_contains"]:
                    try:
                        rule_ids.append(self.add_rule(row.id, "subject_contains", w)[0].id)
                    except ValueError:
                        break
                used_rules += len(rule_ids)
                made["categories"].append({"id": row.id, "name": row.name, "rules": rule_ids})
            for t in p["tags"]:
                try:
                    row, _ = self.create_tag(t)
                    made["tags"].append(row.id)
                except ValueError as e:
                    if "at most" in str(e):
                        self.skipped += 1
            for b in p["boards"]:
                try:
                    row, _ = self.create_board(b["name"], b["stages"], b["outcomes"])
                    made["boards"].append({"id": row.id, "name": row.name,
                                           "stages": [x["name"] for x in self.board_def(row.id)["stages"]]})
                except HTTPException:
                    self.skipped += 1
            have = self.prefs()["words"]
            new = {k: v for k, v in p["words"].items() if k not in have and k not in made["words"]}
            if new:
                self.set_prefs({"words": {**have, **new}})
                made["words"].update(new)
        run = PackRun(user_id=self.user.id, pack_ids=",".join(p["id"] for p in chosen), journal=json.dumps(made),
                      created_at=utcnow())
        self.db.add(run)
        self.db.commit()
        return run

    def pack_runs(self) -> list:
        return list(self.db.scalars(select(PackRun).where(PackRun.user_id == self.user.id)
                                    .order_by(PackRun.id.desc()).limit(20)))

    def pack_undo(self, run_id) -> dict:
        """Remove exactly what the run created. A board that now holds cards stays (and is reported)."""
        run = self.db.scalar(select(PackRun).where(PackRun.id == run_id, PackRun.user_id == self.user.id))
        if run is None:
            raise HTTPException(404, "Not found")
        if run.undone_at is not None:
            raise HTTPException(409, "Already undone.")
        j = json.loads(run.journal)
        kept = []
        extras = self.setup_undo_extras(j) if run.pack_ids == "setup" else []
        rules = self.category_rules()
        from .models import PileRule
        for c in j["categories"]:
            try:
                cat = self.category(c["id"])
            except HTTPException:
                continue                              # already gone
            fixes = self.db.scalar(select(func.count()).select_from(PileRule).where(
                PileRule.user_id == self.user.id, PileRule.pile == cat_mod.bid(cat)))
            if cat.name != c["name"] or [r.id for r in rules.get(cat.id, [])] != c["rules"] or fixes:
                kept.append("category")               # the user has made it their own
                continue
            self.delete_category(cat.id)
        counts = self.tag_counts()
        rules = self.category_rules()               # after the categories above are gone
        used_in_rules = {cat_mod.norm(r.value) for rs in rules.values() for r in rs if r.field == "contact_tag"}
        for tid in j["tags"]:
            try:
                t = self.tag(tid)
            except HTTPException:
                continue
            if counts.get(t.name_key, 0) or t.name_key in used_in_rules or any(
                    t.name_key == cat_mod.norm(x) for rr in self.pack_runs() if rr.id != run.id and rr.undone_at is None
                    for pid in rr.pack_ids.split(",") for x in packs_mod.load_all().get(pid, {}).get("tags", [])):
                kept.append("tag")
                continue
            self.delete_tag(tid)
        for b in j["boards"]:
            try:
                bd = self.board_def(b["id"])
            except HTTPException:
                continue
            if bd["name"] != b["name"] or [x["name"] for x in bd["stages"]] != b["stages"]:
                kept.append("board")
                continue
            try:
                self.delete_board(b["id"])
            except HTTPException:
                kept.append("board")
        words = self.prefs()["words"]
        left = {k: v for k, v in words.items() if j["words"].get(k) != v}
        if left != words:
            self.set_prefs({"words": left})
        run.undone_at = utcnow()
        self.db.commit()
        return {"kept": kept + extras}
