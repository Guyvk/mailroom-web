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


# Providers that ignore dots in the local part (the Mac's crm_lookup.DOT_INSENSITIVE_DOMAINS): at every other
# domain `a.jansen@` and `ajansen@` are two colleagues, so dots are never folded there.
DOT_INSENSITIVE_DOMAINS = frozenset({"gmail.com", "googlemail.com"})


def normalise_address(email):
    """The Mac's `crm_lookup.normalise`: lower case, 'Name <a@b.c>' unwrapped, a +tag stripped from the local
    part, dots stripped from the local part only at Gmail. A result that would be empty keeps the unstripped form."""
    if not email:
        return ""
    text = str(email).strip()
    if "<" in text and ">" in text:
        text = text[text.rfind("<") + 1:text.rfind(">")]
    text = text.strip().strip("<>").strip().lower()
    if text.count("@") != 1:
        return text
    local, domain = text.split("@")
    if "+" in local:
        head = local.split("+", 1)[0]
        if head:
            local = head
    if domain in DOT_INSENSITIVE_DOMAINS:
        undotted = local.replace(".", "")
        if undotted:
            local = undotted
    return f"{local}@{domain}" if local else text


class AddressMap(dict):
    """{address: id} that answers for any spelling of an address the Mac's matching treats as the same mailbox
    (+tag, Gmail dots). The exact address always wins; the folded form is only a fall-back."""

    def __init__(self, items=()):
        super().__init__(items)
        self._folded = {}
        for k, v in sorted(super().items(), key=lambda kv: kv[1]):
            self._folded.setdefault(normalise_address(k), v)

    def _key(self, k):
        k = (k or "").strip().lower() if isinstance(k, str) else k
        if k in super().keys() or not isinstance(k, str):
            return None
        return self._folded.get(normalise_address(k))

    def get(self, k, default=None):
        if isinstance(k, str):
            k = k.strip().lower()
        if isinstance(k, str) and dict.__contains__(self, k):
            return dict.__getitem__(self, k)
        hit = self._key(k)
        return default if hit is None else hit

    def __contains__(self, k):
        return dict.__contains__(self, k) or (isinstance(k, str) and self._key(k) is not None)

    def __getitem__(self, k):
        v = self.get(k)
        if v is None:
            raise KeyError(k)
        return v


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


class FieldTooLong(ValueError):
    """What the user typed would not fit; the words are fixed and hold none of it."""


LABELS = {"name": "Name", "org_name": "Company", "job_title": "Job title", "phone": "Phone", "links": "Links",
          "location": "Location", "tags": "Tags", "notes": "Notes", "follow_up": "Reminder"}


def as_link(line):
    """One typed web address as it is stored: https:// or http:// kept, a bare www. address gets https://."""
    line = (line or "").strip()
    if re.match(r"^www\.\S+$", line, re.I):
        line = "https://" + line
    return line if re.match(r"^https?://\S+$", line, re.I) else ""


def split_links(text):
    """(links kept, lines that are not a web address, links past the limit): nothing is dropped without being named."""
    kept, bad = [], []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        link = as_link(line)
        if not link:
            bad.append(line)
        elif link[:300] not in kept:
            kept.append(link[:300])
    return kept[:10], bad, kept[10:]


def clean_links(text):
    """One http(s) link per line (a bare www. address gets https://); anything else is dropped (no javascript:
    links). Typed input goes through `clean_fields(strict=True)`, which refuses instead of dropping."""
    return "\n".join(split_links(text)[0])


def clean_fields(form, strict=False):
    """Validated values for the editable fields present in `form` (a dict of strings). `strict` (what a person
    typed on a card): a value that is too long, a link line that is not a web address or more than 10 links
    raises FieldTooLong with fixed words instead of being cut or dropped; the rest of the app (imports, the
    sync API) keeps cutting to the limit."""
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
            kept, bad, extra = split_links(v)
            if strict and (bad or extra):
                if bad:
                    shown = "; ".join(b[:40] for b in bad[:3]) + ("..." if len(bad) > 3 else "")
                    raise FieldTooLong("Links: these are not web addresses, so nothing was saved: " + shown +
                                       ". Start them with https:// or www.")
                raise FieldTooLong("Links: at most 10 web addresses fit on a contact, so nothing was saved. "
                                   "Take %d out." % len(extra))
            v = "\n".join(kept)
        limit = LIMITS.get(f, 100)
        if strict and f != "tags" and len(v) > limit:
            raise FieldTooLong("%s is too long (%d of at most %d characters), so nothing was saved. Shorten it."
                               % (LABELS.get(f, f), len(v), limit))
        # tags are never cut mid-name here: the tag list (TenantScope.fit_tags) refuses or drops whole names
        out[f] = v if f == "tags" and len(v) < 20000 else v[:limit]
    for f in FLAGS:
        if f in form:
            out[f] = str(form[f]).strip().lower() in ("1", "yes", "true", "on")
    return out


def snapshot(contact):
    return {f: getattr(contact, f) for f in EDITABLE}


def edit_snapshot(contact):
    """What an edit can change, for its undo: the text fields and the yes/no flags."""
    return {f: getattr(contact, f) for f in EDITABLE + FLAGS}
