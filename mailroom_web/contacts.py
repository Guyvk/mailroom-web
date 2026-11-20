"""Contacts (slice 31): rules for who becomes a contact, and the editable fields.

A person becomes a contact after a real two-way exchange: they wrote to you (a
person, not no-reply, bulk or list mail) and you wrote to them, or the reverse.
Pure helpers only; the database work is in tenant.py (TenantScope).
"""

import re

from . import classify

KINDS = ("person", "organisation", "unknown")
# Fields the user may edit on a card (also what an edit undo restores).
EDITABLE = ("name", "kind", "org_name", "job_title", "phone", "links", "location",
            "tags", "notes", "follow_up")
FLAGS = ("confirmed",)       # yes/no fields the user may set; edited and undone with the text fields
LIMITS = {"name": 320, "org_name": 320, "job_title": 200, "phone": 100, "links": 2000,
          "location": 200, "tags": 500, "notes": 10000, "follow_up": 2000}
MERGE_UNDO_SECONDS = 30

_COMPANY_RE = re.compile(r"\b(b\.?v\.?|inc|llc|ltd|gmbh|ag|sarl|sa|co|company|studio|agency|"
                         r"group|team|support|sales|office|service)\b", re.I)


def real_person(addr, bulk=False):
    """Could this address be a person you correspond with (not automated)?"""
    return bool(addr) and not bulk and not classify.is_noreply(addr)


def guess_kind(name):
    words = (name or "").split()
    if len(words) >= 2 and not _COMPANY_RE.search(name) and not re.search(r"\d", name):
        return "person"
    return "unknown"


def clean_tags(text):
    seen, out = set(), []
    for t in re.split(r"[,;\n]", text or ""):
        t = " ".join(t.split())[:40]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return ", ".join(out)


def tag_list(text):
    return [t.strip() for t in (text or "").split(",") if t.strip()]


def clean_links(text):
    """One http(s) link per line; anything else is dropped (no javascript: links)."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip()
        if re.match(r"^https?://\S+$", line, re.I) and line not in out:
            out.append(line[:300])
    return "\n".join(out[:10])


def clean_fields(form):
    """Validated values for the editable fields present in `form` (a dict of strings)."""
    out = {}
    for f in EDITABLE:
        if f not in form:
            continue
        v = (form[f] or "").replace("\r\n", "\n").strip()
        if f in ("notes", "follow_up", "links"):
            pass
        else:
            v = " ".join(v.split())
        if f == "kind" and v not in KINDS:
            v = "unknown"
        if f == "tags":
            v = clean_tags(v)
        if f == "links":
            v = clean_links(v)
        # tags are never cut mid-name here: the tag list (TenantScope.fit_tags) refuses or drops whole names
        out[f] = v if f == "tags" and len(v) < 20000 else v[:LIMITS.get(f, 100)]
    for f in FLAGS:
        if f in form:
            out[f] = str(form[f]).strip().lower() in ("1", "yes", "true", "on")
    return out


def snapshot(contact):
    return {f: getattr(contact, f) for f in EDITABLE}


def edit_snapshot(contact):
    """What an edit can change, for its undo: the text fields and the yes/no flags."""
    return {f: getattr(contact, f) for f in EDITABLE + FLAGS}
