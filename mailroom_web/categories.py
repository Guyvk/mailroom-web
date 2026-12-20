"""Your own categories (slice 43): the starter set, rule validation and the sorter.

Categories only SORT mail on the Digest. A rule can match on the sender, the domain, which of your
addresses it came to, which mailbox, words in the subject or the stored 200-character preview, list mail,
a contact tag, or one of the built-in detectors. Plain case-insensitive matching after Unicode NFKC;
there is no user regex (so nothing can be slow). Nothing here touches a mailbox or logs mail content.
"""

import json
import re
import unicodedata

from . import classify

MAX_CATEGORIES = 30
MAX_RULES = 300
MAX_REQUEST_BYTES = 64 * 1024
NAME_MAX, NOTE_MAX, VALUE_MAX = 60, 200, 100
KINDS = ("needs_you", "normal", "catch_all")
FIELDS = ("from_address", "from_domain", "to_address", "mailbox", "subject_contains",
          "preview_contains", "list_mail", "contact_tag", "smart")
SMART = ("money", "security", "events", "newsletters", "automated", "people", "music", "product")
FIELD_WORDS = {
    "from_address": "Sender is", "from_domain": "Sender's domain is", "to_address": "Sent to my address",
    "mailbox": "Arrived in mailbox", "subject_contains": "Subject contains",
    "preview_contains": "Preview contains", "list_mail": "Is list mail", "contact_tag": "Sender has contact tag",
    "smart": "Looks like",
}
SMART_WORDS = {"money": "money & bills", "security": "security alerts", "events": "invitations & events",
               "newsletters": "newsletters", "automated": "automated mail", "people": "mail from people", "music": "music industry mail", "product": "product & service mail"}
# The Mac palette (same colours as the starter set) plus any #rrggbb.
PALETTE = ("#00e599", "#f5c563", "#a78bfa", "#6366f1", "#94a3b8", "#86efac", "#6b7280",
           "#f87171", "#38bdf8", "#fb923c", "#f472b6", "#2dd4bf")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
UNDO_KEEP_DAYS = 30

OLD_NEEDS_NOTE = "Not list mail, and from an address you have written to before — or a thread you named by hand."
NEEDS_NOTE = "A person wrote last and nobody on your side has answered yet — or a thread you named by hand."


def shown_note(kind, note):
    """The words shown for a category note. The built-in Needs you note as it was seeded before 20 Dec 2026 is
    shown with today's meaning; the stored text is never changed (invariant 32), and a note the user edited is left."""
    return NEEDS_NOTE if kind == "needs_you" and note == OLD_NEEDS_NOTE else note
# (key, name, colour, note, kind, [(field, value)]) in the Mac's order. The six piles of the app before
# slice 43: each starter category holds one built-in detector that is exactly what classify() decided,
# so a user who never opens Settings sees the same sorting as before. Music and Product are the Mac's two other piles: they are
# in the set a NEW account is seeded with, and never added to an existing one (invariant 32).
STARTER = (
    ("needsyou", "Needs you", "#00e599", NEEDS_NOTE, "needs_you", ()),
    ("money", "Money & admin", "#f5c563", "The subject or body mentions a payment, an invoice, or a tax or benefits body.", "normal", (("smart", "money"),)),
    ("security", "Security & account alerts", "#a78bfa", "Logins, two-factor changes and account alerts, matched ahead of money so a card warning lands here rather than there.", "normal", (("smart", "security"),)),
    ("events", "Events & invitations", "#6366f1", "An invitation, or mail from an event platform — everything here has a date that expires.", "normal", (("smart", "events"),)),
    ("music", "Music industry", "#22d3ee", "A known music domain, or a subject about labels, releases, promos or venues.", "normal", (("smart", "music"),)),
    ("product", "Product & service mail", "#94a3b8", "Matched on the sending domain: a service you use, or one that wants you to.", "normal", (("smart", "product"),)),
    ("people", "People", "#94a3b8", "Mail from people that does not wait on a reply.", "normal", (("smart", "people"),)),
    ("newsletters", "Newsletters & reading", "#86efac", "A subscribed newsletter, or list mail the sender declared with no better home to go to.", "normal", (("smart", "newsletters"),)),
    ("other", "Not classified", "#6b7280", "No rule matched and the sender declared nothing, listed so the gap is visible rather than hidden in a wrong pile.", "catch_all", ()),
)
# Simple start a15: an account made after that change gets the set WITHOUT Music industry (ordinary mail with words
# like "release" or "label" landed there). Music industry comes with the Music & creative starter set instead.
# An account made before it keeps the full set above (invariant 32); `categoryscope._seed_starter` decides by the
# account's "new" mark.
STARTER_NEW = tuple(c for c in STARTER if c[0] != "music")
LEGACY_KEYS = ("music", "product", "people", "money", "security", "events", "newsletters", "other")


def norm(text):
    return unicodedata.normalize("NFKC", text or "").strip().casefold()


def bid(cat):
    """The id the pages use for a category: the legacy key of a starter one, else c<id>."""
    return cat.key or f"c{cat.id}"


def msg_key(message_id):
    """How a one-message correction is stored in the corrections list (next to `address` and `@domain` keys)."""
    return f"#{int(message_id)}"


def domain_key(address):
    d = (address or "").lower().rpartition("@")[2].strip()
    return "@" + d if d and "." in d else ""


def clean_name(text):
    t = " ".join(unicodedata.normalize("NFKC", text or "").split())
    if not t or len(t) > NAME_MAX:
        raise ValueError("Give it a name of 1 to 60 characters.")
    return t


def clean_note(text):
    t = " ".join(unicodedata.normalize("NFKC", text or "").split())
    if len(t) > NOTE_MAX:
        raise ValueError("The note can be at most 200 characters.")
    return t


def clean_color(text):
    t = (text or "").strip().lower()
    if not COLOR_RE.match(t):
        raise ValueError("Pick a colour.")
    return t


_EMAIL = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;.]+(\.[^@\s<>\"',;.]+)+$")   # no '.' in two classes: linear
_DOMAIN = re.compile(r"^[a-z0-9¡-￿]([a-z0-9¡-￿.-]*[a-z0-9¡-￿])?$")


def clean_rule(field, value):
    """(field, value) as stored, or ValueError with words for the user. `mailbox` is checked by the scope."""
    if field not in FIELDS:
        raise ValueError("That kind of rule does not exist.")
    if len(value or "") > 400:               # before any normalising or matching
        raise ValueError("That is too long.")
    v = unicodedata.normalize("NFKC", value or "").strip()
    if len(v) > 320:
        raise ValueError("That is too long.")
    if field in ("from_address", "to_address"):
        v = v.lower()
        if not _EMAIL.match(v):
            raise ValueError("Type a full email address.")
        return field, v
    if field == "from_domain":
        v = v.lower().lstrip("@")
        if v.startswith("*."):
            v = v[2:]
        if not v or "." not in v or len(v) > 200 or not _DOMAIN.match(v):
            raise ValueError("Type a domain like example.com.")
        return field, v
    if field in ("subject_contains", "preview_contains"):
        v = " ".join(v.split())
        if len(v) < 2 or len(v) > VALUE_MAX:
            raise ValueError("Type 2 to 100 characters.")
        return field, v
    if field == "list_mail":
        if v.lower() not in ("yes", "no"):
            raise ValueError("Choose yes or no.")
        return field, v.lower()
    if field == "contact_tag":
        v = " ".join(v.split())
        if not v or len(v) > 60 or "," in v:
            raise ValueError("Type one tag.")
        return field, v
    if field == "smart":
        if v not in SMART:
            raise ValueError("Pick one of the built-in kinds.")
        return field, v
    if field == "mailbox":
        if not v.isascii() or not v.isdecimal() or len(v) > 9:
            raise ValueError("Pick a mailbox.")
        return field, v
    raise ValueError("That kind of rule does not exist.")



def describe_rule(field, value, mailbox_labels=None):
    if field == "mailbox":
        value = (mailbox_labels or {}).get(int(value), "a mailbox that is gone")
    elif field == "smart":
        value = SMART_WORDS.get(value, value)
    elif field == "list_mail":
        return "Is list mail" if value == "yes" else "Is not list mail"
    return f"{FIELD_WORDS.get(field, field)} {value}"


class Sorter:
    """Decides, at read time, which category a row belongs to. `cats` are Category rows (any order),
    `rules` CategoryRule rows, `corrections` {address: bucket id}, `tags_of` {address: set of lowercase tags}.
    Order: corrections, then categories by position (first matching rule wins), then the AI's pick (slice 62, if
    the user switched it on), then the catch-all.
    A needs_you category never gets rules; its mail is decided by the waiting-on-you logic upstream."""

    def __init__(self, cats, rules, corrections=None, tags_of=None, ai=None):
        rank = {"needs_you": 0, "normal": 1, "catch_all": 2}
        ordered = sorted(cats, key=lambda c: (rank.get(c.kind, 1), c.position, c.id))
        self.bids = [bid(c) for c in ordered]
        self.catch_all = next((bid(c) for c in ordered if c.kind == "catch_all"), "other")
        by_cat = {}
        for r in sorted(rules, key=lambda r: (r.position, r.id)):
            by_cat.setdefault(r.category_id, []).append(r)
        self.plan = []
        for c in ordered:
            if c.kind != "normal":
                continue
            compiled = []
            for r in by_cat.get(c.id, []):
                v = r.value
                if r.field in ("subject_contains", "preview_contains"):
                    v = norm(v)
                elif r.field in ("from_address", "to_address", "from_domain"):
                    v = v.lower()
                compiled.append((r.field, v))
            if compiled:
                self.plan.append((bid(c), compiled))
        known = set(self.bids)
        self.corrections = {a: b for a, b in (corrections or {}).items() if b in known}
        self.tags_of = tags_of or {}
        # Slice 62: {message id: category id} the AI picked for mail nothing else caught. A plain assignment:
        # it ranks below corrections and rules, above the catch-all, and only to a normal shown category.
        allowed = {bid(c) for c in ordered if c.kind == "normal" and not c.hidden}
        self.ai = {m: b for m, b in (ai or {}).items() if b in allowed}

    def correction_for(self, row):
        """The bucket the user filed this mail in, or None. Narrowest first, as on the Mac: this one message
        (key `#<id>`), then the sender's address, then the sender's domain (key `@domain`)."""
        addr = (row.from_addr or "").lower()
        mid = getattr(row, "message_id", None)
        if mid is not None:
            hit = self.corrections.get(msg_key(mid))
            if hit:
                return hit
        hit = self.corrections.get(addr)
        if hit:
            return hit
        domain = addr.rpartition("@")[2]
        return self.corrections.get("@" + domain) if domain else None

    def bucket_for(self, row):
        addr = (row.from_addr or "").lower()
        hit = self.correction_for(row)
        if hit:
            return hit
        subject = preview = None
        domain = addr.rpartition("@")[2]
        for b, rules in self.plan:
            for field, v in rules:
                if field == "from_address":
                    ok = addr == v
                elif field == "from_domain":
                    ok = domain == v or domain.endswith("." + v)
                elif field == "to_address":
                    ok = v in getattr(row, "to_addrs", ())
                elif field == "mailbox":
                    ok = str(getattr(row, "mailbox_id", "")) == v
                elif field == "subject_contains":
                    if subject is None:
                        subject = norm(row.subject)
                    ok = v in subject
                elif field == "preview_contains":
                    if preview is None:
                        preview = norm(row.preview)
                    ok = v in preview
                elif field == "list_mail":
                    ok = bool(row.bulk) == (v == "yes")
                elif field == "contact_tag":
                    ok = norm(v) in self.tags_of.get(addr, ())
                elif field == "smart":
                    if v == "music":
                        ok = classify.is_music(row.bucket, row.from_addr, row.subject, row.preview)
                    elif v == "product":
                        ok = classify.is_product(row.bucket, row.from_addr, row.subject, row.preview)
                    else:
                        ok = row.bucket == v
                else:
                    ok = False
                if ok:
                    return b
        return self.ai.get(getattr(row, "message_id", None), self.catch_all)


def loads(raw):
    try:
        v = json.loads(raw or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}
