"""Your own tags and contact fields (slice 44): limits, cleaning and validation. Pure helpers.

Tags (the Mac "disciplines") are a managed list per user: name, colour, order. Contacts keep the names in
`Contact.tags` as before. Contact fields are up to ten extra fields (text, date, link, phone, choice) with a
value per contact. Nothing here touches a mailbox, sends or schedules anything, or logs a value.
Every length is checked BEFORE any pattern is run on the text, and no pattern here can backtrack badly.
"""

import json
import re
import unicodedata
from datetime import date

MAX_TAGS = 100
MAX_FIELDS = 10
MAX_CHOICES = 20
MAX_REQUEST_BYTES = 64 * 1024
TAG_MAX = 40
LABEL_MAX = 40
CHOICE_MAX = 40
VALUE_MAX = 500
LINK_MAX = 300
KEY_MAX = 160                  # the stored comparison key (NFKC + casefold) of a name or label
UNDO_KEEP_DAYS = 30
TYPES = ("text", "date", "link", "phone", "choice")
TYPE_WORDS = {"text": "Text", "date": "Date", "link": "Link", "phone": "Phone", "choice": "Choice"}
PALETTE = ("#00e599", "#f5c563", "#a78bfa", "#6366f1", "#94a3b8", "#86efac", "#6b7280",
           "#f87171", "#38bdf8", "#fb923c", "#f472b6", "#2dd4bf")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_LINK = re.compile(r"^https://[^\s]+$", re.I)
_PHONE = re.compile(r"^[0-9+()./ -]+$")


def norm(text):
    return unicodedata.normalize("NFKC", text or "").strip().casefold()


def _tidy(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").split())


# The Mac's default list (build_app.py DISCIPLINES): given to brand-new accounts, offered to existing ones (invariant 32).
MAC_DISCIPLINES = ("music", "pr", "pr_co", "web3", "regen")


def clean_tag_name(text):
    if len(text or "") > 400:
        raise ValueError("A tag name can be at most 40 characters.")
    t = _tidy(text)
    if not t or len(t) > TAG_MAX:
        raise ValueError("Give the tag a name of 1 to 40 characters.")
    if any(ch in t for ch in ",;"):
        raise ValueError("A tag name cannot contain a comma or a semicolon.")
    if len(norm(t)) > KEY_MAX:
        raise ValueError("That name uses unusual characters that expand too much; use plainer ones.")
    return t


def clean_color(text):
    t = (text or "").strip().lower()
    if len(t) != 7 or not _COLOR.match(t):
        raise ValueError("Pick a colour.")
    return t


def js_hue(name):
    """The hue the Pipeline always gave a discipline (a hash of its name, over UTF-16 code units like the page's
    JavaScript), so a tag that was never coloured by hand keeps the colour it had."""
    h = 0
    data = (name or "").encode("utf-16-le")
    for i in range(0, len(data), 2):
        h = (h * 31 + int.from_bytes(data[i:i + 2], "little")) % 360
    return h


def default_color(name):
    """hsl(hue 55% 55%) as #rrggbb."""
    h, s, l = js_hue(name) / 360.0, 0.55, 0.55
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    def chan(t):
        t %= 1.0
        if t < 1 / 6:
            v = p + (q - p) * 6 * t
        elif t < 1 / 2:
            v = q
        elif t < 2 / 3:
            v = p + (q - p) * (2 / 3 - t) * 6
        else:
            v = p
        return round(v * 255)
    return "#%02x%02x%02x" % (chan(h + 1 / 3), chan(h), chan(h - 1 / 3))


def clean_label(text):
    if len(text or "") > 400:
        raise ValueError("A label can be at most 40 characters.")
    t = _tidy(text)
    if not t or len(t) > LABEL_MAX:
        raise ValueError("Give the field a label of 1 to 40 characters.")
    if len(norm(t)) > KEY_MAX:
        raise ValueError("That label uses unusual characters that expand too much; use plainer ones.")
    return t


def clean_choices(raw):
    """A list (or one comma/line separated string) of 1..20 distinct choices of up to 40 characters."""
    if isinstance(raw, str):
        if len(raw) > 4000:
            raise ValueError("That is too many choices.")
        raw = re.split(r"[,\n]", raw)
    if len(raw) > 200:
        raise ValueError("That is too many choices.")
    out, seen = [], set()
    for c in raw:
        if not isinstance(c, str) or len(c) > 400:
            raise ValueError("A choice can be at most 40 characters.")
        t = _tidy(c)
        if not t:
            continue
        if len(t) > CHOICE_MAX:
            raise ValueError("A choice can be at most 40 characters.")
        if norm(t) not in seen:
            seen.add(norm(t))
            out.append(t)
    if not out:
        raise ValueError("Give at least one choice.")
    if len(out) > MAX_CHOICES:
        raise ValueError(f"A field can have at most {MAX_CHOICES} choices.")
    return out


def clean_type(text):
    if text not in TYPES:
        raise ValueError("That kind of field does not exist.")
    return text


def clean_value(ftype, choices, text):
    """The stored form of a value for a field of this type; '' means no value. ValueError with words for the user."""
    if len(text or "") > 2000:
        raise ValueError("That is too long.")
    v = _tidy(text)
    if not v:
        return ""
    if len(v) > VALUE_MAX:
        raise ValueError("That is too long.")
    if ftype == "date":
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ValueError
            date.fromisoformat(v)
        except ValueError:
            raise ValueError("Type a date like 2026-11-21.") from None
        return v
    if ftype == "link":
        if len(v) > LINK_MAX or not _LINK.match(v):
            raise ValueError("Type a web address that starts with https://.")
        return v
    if ftype == "phone":
        if len(v) > 40 or not _PHONE.match(v):
            raise ValueError("Type a phone number: digits, spaces and + ( ) - only.")
        return v
    if ftype == "choice":
        for c in choices:
            if norm(c) == norm(v):
                return c
        raise ValueError("Pick one of the choices.")
    return v


def loads(raw):
    try:
        v = json.loads(raw or "{}")
    except ValueError:
        return {}
    return v if isinstance(v, (dict, list)) else {}


def split(text):
    return [t.strip() for t in (text or "").split(",") if t.strip()]
