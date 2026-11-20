"""Tenant-scoped starter packs (slice 47). Applying a pack is one undoable step (a PackRun that lists exactly
what it created). It only adds categories, tags, boards and words through the same scope methods the
Settings pages use; it imports no mail-server code and logs nothing."""

import json

from fastapi import HTTPException
from sqlalchemy import select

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
        for p in chosen:
            out.append({
                "id": p["id"], "name": p["name"],
                "categories": [c["name"] for c in p["categories"] if cat_mod.norm(c["name"]) not in cats],
                "tags": [t for t in p["tags"] if cat_mod.norm(t) not in tagnames],
                "boards": [b["name"] for b in p["boards"] if cat_mod.norm(b["name"]) not in boards],
                "words": {k: v for k, v in p["words"].items() if k not in words},
                "existing": [c["name"] for c in p["categories"] if cat_mod.norm(c["name"]) in cats]})
        return out

    def pack_apply(self, ids) -> PackRun:
        chosen = self._chosen(ids)
        made = {"categories": [], "tags": [], "boards": [], "words": {}}
        existing_cats = {cat_mod.norm(c.name) for c in self.categories()}
        for p in chosen:
            for c in p["categories"]:
                if cat_mod.norm(c["name"]) in existing_cats:
                    continue
                try:
                    row, _ = self.create_category(c["name"], c["color"], c["note"])
                except ValueError:
                    continue                      # limit reached: the rest is skipped, never half-hidden
                existing_cats.add(cat_mod.norm(c["name"]))
                made["categories"].append(row.id)
                for w in c["subject_contains"]:
                    try:
                        self.add_rule(row.id, "subject_contains", w)
                    except ValueError:
                        break
            for t in p["tags"]:
                try:
                    row, _ = self.create_tag(t)
                    made["tags"].append(row.id)
                except ValueError:
                    pass
            for b in p["boards"]:
                try:
                    row, _ = self.create_board(b["name"], b["stages"], b["outcomes"])
                    made["boards"].append(row.id)
                except HTTPException:
                    pass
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
        for cid in j["categories"]:
            try:
                self.delete_category(cid)
            except HTTPException:
                pass                               # already gone
            except ValueError:
                kept.append("category")
        counts = self.tag_counts()
        for tid in j["tags"]:
            try:
                t = self.tag(tid)
                if counts.get(t.name_key, 0):
                    kept.append("tag")                 # already on a contact: it stays
                    continue
                self.delete_tag(tid)
            except HTTPException:
                pass
        for bid in j["boards"]:
            try:
                self.delete_board(bid)
            except HTTPException:
                kept.append("board")
        words = self.prefs()["words"]
        left = {k: v for k, v in words.items() if j["words"].get(k) != v}
        if left != words:
            self.set_prefs({"words": left})
        run.undone_at = utcnow()
        self.db.commit()
        return {"kept": kept}
