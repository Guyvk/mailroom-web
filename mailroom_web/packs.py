"""Starter packs (slice 47): data files in mailroom_web/packs/*.json, reviewed in the repo and never fetched
from the internet. A pack only adds categories (with plain subject-word rules), tags, boards and words."""

import json
from pathlib import Path

from . import categories as cat_mod, prefs as prefs_mod, tags as tag_mod

DIR = Path(__file__).resolve().parent / "packs"
MAX_PACKS_PER_APPLY = 4


def _check(d):
    assert isinstance(d["id"], str) and d["id"].isalnum() and d["name"] and d["description"]
    for c in d["categories"]:
        cat_mod.clean_name(c["name"]), cat_mod.clean_color(c["color"]), cat_mod.clean_note(c["note"])
        assert 1 <= len(c["subject_contains"]) <= 40
        for w in c["subject_contains"]:
            cat_mod.clean_rule("subject_contains", w)
    for c in d.get("smart", []):               # a category made of one built-in detector (no word list)
        cat_mod.clean_name(c["name"]), cat_mod.clean_color(c["color"]), cat_mod.clean_note(c["note"])
        cat_mod.clean_rule("smart", c["smart"])
    for t in d["tags"]:
        tag_mod.clean_tag_name(t)
    for b in d["boards"]:
        assert 2 <= len(b["stages"]) <= 12 and 1 <= len(b["outcomes"]) <= 6 and b["name"]
    assert set(d["words"]) <= set(prefs_mod.WORD_KEYS)
    prefs_mod.clean({"words": d["words"]})
    return d


def load_all() -> dict:
    out = {}
    for f in sorted(DIR.glob("*.json")):
        d = _check(json.loads(f.read_text(encoding="utf-8")))
        out[d["id"]] = d
    return out
