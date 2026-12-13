"""The intake form, "Let's stay in contact" (slice 57; invariant 29).

A public page a user shows on their phone or as a QR code: a new acquaintance types their own details and they
land in `intake_entries` (see `intakescope.py`). This module holds the pure parts: cleaning, the country list, the
catch-up dates, the rate limiter and the one system-level lookup (link token -> its user). Nothing here logs."""

import re
import unicodedata
from datetime import date, datetime, timedelta

from sqlalchemy import delete, select

from .models import IntakeEntry, IntakeSetting, User
from .security import hash_token

PATH = "/hi/"
POST_RE = re.compile(r"/hi/[A-Za-z0-9_-]{22,64}")   # the one route whose POST needs no CSRF token
MAX_BODY = 16 * 1024            # a form is a few hundred bytes; refuse anything bigger before it is read
FLOOD_WINDOW = timedelta(minutes=10)
FLOOD_MAX = 30                  # entries per user per window
UNCOLLECTED_MAX = 500           # entries waiting per user
AUTO_ADD_DAILY = 50             # people added straight away per user per UTC day (slice 58); beyond it they wait for a press
DISMISSED_KEEP_DAYS = 30        # a dismissed entry is deleted this long after it was dismissed
KEEP_DAYS = 90                  # an entry nobody collected is deleted after this long (slice 58)
IP_MAX = 10                     # posts per IP per window
IP_BAD_MAX = 30                 # unknown links tried per IP per window
LIMITS = {"name": 100, "email": 254, "company": 100, "role": 100, "note": 1000, "intro": 200, "display": 60,
          "location": 120, "project_title": 160, "project_org": 120, "project_discipline": 40,
          "project_next_step": 200, "project_notes": 1000}
CHIPS = {"week": 7, "month": 30, "quarter": 91}
CHIP_LABELS = [("week", "Next week"), ("month", "In a month"), ("quarter", "In 3 months")]

# Netherlands first, then alphabetical. (ISO code, name, dial code)
COUNTRIES = [("NL", "Netherlands", "31")] + sorted([
    ("AT", "Austria", "43"), ("AU", "Australia", "61"), ("BE", "Belgium", "32"), ("BR", "Brazil", "55"),
    ("CA", "Canada", "1"), ("CH", "Switzerland", "41"), ("CN", "China", "86"), ("CZ", "Czechia", "420"),
    ("DE", "Germany", "49"), ("DK", "Denmark", "45"), ("ES", "Spain", "34"), ("FI", "Finland", "358"),
    ("FR", "France", "33"), ("GB", "United Kingdom", "44"), ("GR", "Greece", "30"), ("HU", "Hungary", "36"),
    ("IE", "Ireland", "353"), ("IL", "Israel", "972"), ("IN", "India", "91"), ("IT", "Italy", "39"),
    ("JP", "Japan", "81"), ("KR", "South Korea", "82"), ("LU", "Luxembourg", "352"), ("MA", "Morocco", "212"),
    ("MX", "Mexico", "52"), ("NO", "Norway", "47"), ("NZ", "New Zealand", "64"), ("PL", "Poland", "48"),
    ("PT", "Portugal", "351"), ("RO", "Romania", "40"), ("SE", "Sweden", "46"), ("SG", "Singapore", "65"),
    ("SR", "Suriname", "597"), ("TR", "Turkey", "90"), ("UA", "Ukraine", "380"), ("US", "United States", "1"),
    ("ZA", "South Africa", "27"),
], key=lambda c: c[1])
DIAL = {c: d for c, _n, d in COUNTRIES}
KEEP_ZERO = {"IT"}              # Italian numbers keep their leading 0 when written with the country code


class IntakeError(ValueError):
    """A message the guest may see; never contains what they typed."""


def _text(value, limit, multiline=False):
    s = unicodedata.normalize("NFC", str(value or ""))
    keep = "\n" if multiline else ""
    s = "".join(ch if (ch in keep or unicodedata.category(ch)[0] != "C") else " " for ch in s.replace("\r\n", "\n").replace("\r", "\n"))
    s = re.sub(r"[ \t]+", " ", s)
    if multiline:
        s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()[:limit]


def clean_line(value, kind):
    return _text(value, LIMITS[kind])


def clean_note(value):
    return _text(value, LIMITS["note"], multiline=True)


def clean_phone(typed, country):
    """Phone as '+' and digits. A typed '+' (also full-width) or '00' wins over the picked country; a '(0)' after a
    country code and a national leading 0 are dropped (Italy keeps its 0). Only ASCII digits count: other scripts'
    digits are refused rather than silently dropped. '' for an empty box; IntakeError for what cannot be a number."""
    raw = unicodedata.normalize("NFKC", str(typed or "")).strip()[:40]
    if any(ch.isdigit() and not "0" <= ch <= "9" for ch in raw):
        raise IntakeError("Please type the phone number with the digits 0 to 9.")
    if not re.search(r"[0-9]", raw):
        if raw:
            raise IntakeError("That phone number does not look right.")
        return ""
    compact = re.sub(r"[\s().\u2010-\u2015-]", "", re.sub(r"\(\s*0\s*\)", "", raw)) \
        if re.match(r"\s*(\+|00)", raw) else re.sub(r"[\s().\u2010-\u2015-]", "", raw)
    digits = re.sub(r"[^0-9]", "", compact)
    if compact.startswith("+"):
        number = digits
    elif compact.startswith("00"):
        number = digits[2:]
    else:
        code = DIAL.get(str(country or "").upper())
        if code is None:
            raise IntakeError("Pick the country of the phone number.")
        number = code + (digits if country.upper() in KEEP_ZERO else digits.lstrip("0"))
    if not 8 <= len(number) <= 15 or number[0] == "0":
        raise IntakeError("That phone number does not look right.")
    return "+" + number


def nearest_monday(d: date) -> date:
    back = d.weekday()                       # Monday = 0
    return d - timedelta(days=back) if back <= 3 else d + timedelta(days=7 - back)


def chip_date(chip: str, today: date) -> date:
    """Next week / In a month / In 3 months: the nearest Monday to that day, and never today or earlier."""
    target = nearest_monday(today + timedelta(days=CHIPS[chip]))
    return target if target > today else target + timedelta(days=7)


def max_date(today: date) -> date:
    try:
        return today.replace(year=today.year + 3)
    except ValueError:                       # 29 February
        return today.replace(year=today.year + 3, day=28)


def catch_up(chip, picked, today: date) -> str:
    """The chosen day as YYYY-MM-DD, or '' when neither a chip nor a date was given. A typed date wins."""
    picked = str(picked or "").strip()
    if picked:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", picked):
            raise IntakeError("Pick a day from today to three years ahead.")
        try:
            d = date.fromisoformat(picked)
        except ValueError:
            raise IntakeError("Pick a day from today to three years ahead.")
        if not today <= d <= max_date(today):
            raise IntakeError("Pick a day from today to three years ahead.")
        return d.isoformat()
    chip = str(chip or "")
    if chip in CHIPS:
        return chip_date(chip, today).isoformat()
    if chip:
        raise IntakeError("Pick one of the choices or a date.")
    return ""


def clean_entry(form, today: date) -> dict:
    """Validate a submitted form. Name is needed, and an email address or a phone number to reach them."""
    from .auth import clean_email
    name = clean_line(form.get("name"), "name")
    if not name:
        raise IntakeError("Please fill in your name.")
    typed_email = clean_line(form.get("email"), "email")
    email = clean_email(typed_email) if typed_email else ""
    if typed_email and email is None:
        raise IntakeError("That email address does not look right.")
    phone = clean_phone(form.get("phone"), form.get("country"))
    if not email and not phone:
        raise IntakeError("Please leave an email or a phone number.")
    # The Mac's form names: job_title / follow_up; the older posts' role / when_date still read.
    role = form.get("job_title") or form.get("role")
    picked = form.get("follow_up") if form.get("follow_up") else form.get("when_date")
    out = {"name": name, "email": email or "", "phone": phone, "company": clean_line(form.get("company"), "company"),
           "role": clean_line(role, "role"), "location": clean_line(form.get("location"), "location"),
           "note": clean_note(form.get("note")), "catch_up_on": catch_up(form.get("when"), picked, today)}
    # A project talked about: whatever was typed counts, the switch only folds the fields away. A title is needed.
    proj = {"project_title": clean_line(form.get("project_title"), "project_title"),
            "project_org": clean_line(form.get("project_organisation", form.get("project_org")), "project_org"),
            "project_discipline": clean_line(form.get("project_discipline"), "project_discipline"),
            "project_next_step": clean_line(form.get("project_next_step"), "project_next_step"),
            "project_notes": _text(form.get("project_notes"), LIMITS["project_notes"], multiline=True)}
    try:
        proj["project_due"] = catch_up("", form.get("project_due"), today)
    except IntakeError:
        raise IntakeError("Pick a project date from today up to three years ahead.") from None
    if any(proj.values()) and not proj["project_title"]:
        raise IntakeError("Give the project a title: what it is, in one line.")
    out.update(proj)
    return out


def new_link_token() -> str:
    import secrets
    return secrets.token_urlsafe(24)         # 32 characters


def lookup(db, token: str):
    """The one system-level lookup: link token -> (IntakeSetting, User) when the form is switched on, else None.
    Everything after this goes through TenantScope."""
    if not (isinstance(token, str) and token.isascii() and 22 <= len(token) <= 64
            and re.fullmatch(r"[A-Za-z0-9_-]+", token)):
        return None
    row = db.scalar(select(IntakeSetting).where(IntakeSetting.token_hash == hash_token(token),
                                                IntakeSetting.enabled.is_(True)))
    if row is None:
        return None
    user = db.get(User, row.user_id)
    return (row, user) if user is not None and not user.is_demo else None


class Limiter:
    """Hits per key inside a window, kept in memory (one server process). Small and self-pruning."""

    def __init__(self, window=FLOOD_WINDOW, cap=5000):
        self.window, self.cap, self.hits = window, cap, {}

    def allow(self, key, limit, now: datetime, count=True) -> bool:
        recent = [t for t in self.hits.get(key, []) if now - t < self.window]
        if len(recent) >= limit:
            self.hits[key] = recent
            return False
        if count:
            recent.append(now)
        self.hits[key] = recent
        if len(self.hits) > self.cap:
            for k in [k for k, v in self.hits.items() if not v or now - v[-1] >= self.window]:
                del self.hits[k]
        return True


def qr_svg(url: str) -> str:
    """The link as an inline SVG QR code, made here (nothing is sent to a QR service). No style attribute."""
    import segno
    return segno.make(url, error="m", micro=False).svg_inline(
        scale=1, border=2, dark="#000000", light="#ffffff", omitsize=True, svgclass="qr", lineclass=None, title=None)


# --- slice 58: new people in the CRM -----------------------------------------------------------------------
_URL_RE = re.compile(r"(?<![A-Za-z0-9/.@:_-])(?:https://|www\.)[^\s<>\"']+", re.I)     # https only; http stays in the note


def phone_key(phone) -> str:
    """The last 9 digits of a phone number as typed anywhere ('' when there are fewer than 8 digits)."""
    digits = re.sub(r"[^0-9]", "", unicodedata.normalize("NFKC", str(phone or "")))
    return digits[-9:] if len(digits) >= 8 else ""


def name_key(name) -> str:
    """A full name (two words or more) in a form that compares equal across case and spacing; '' for one word."""
    words = unicodedata.normalize("NFKC", str(name or "")).casefold().split()
    return " ".join(words) if len(words) >= 2 else ""


def split_links(note: str):
    """(note without https/www addresses, [https links]); an http:// address stays in the note. A bare www. address gets https://."""
    links = []
    for m in _URL_RE.finditer(note or ""):
        url = m.group(0).rstrip(".,;:!?)]}")
        if url.lower().startswith("www."):
            url = "https://" + url
        if url not in links:
            links.append(url)
    rest = _URL_RE.sub(" ", note or "")
    rest = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in rest.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", rest).strip(), links


def origin_line(on: date) -> str:
    return f"Added themselves through Let's stay in contact on {on.isoformat()}."


def purge_uncollected(db, now: datetime) -> int:
    """Worker job (a system-level one, like the other purges): entries nobody collected for 90 days are deleted.
    Returns how many. Counts only; nothing of the entries is read or logged."""
    res = db.execute(delete(IntakeEntry).where(IntakeEntry.collected_at.is_(None),
                                               IntakeEntry.created_at < now - timedelta(days=KEEP_DAYS)))
    # dismissed entries hold a third party's details and no contact: gone 30 days after the press
    gone = db.execute(delete(IntakeEntry).where(IntakeEntry.collected_at < now - timedelta(days=DISMISSED_KEEP_DAYS),
                                                IntakeEntry.undo_json.like('%"dismissed"%')))
    return (res.rowcount or 0) + (gone.rowcount or 0)


# --- "Where we met" (the Mac's intake.py, 2026-09-25): only on the owner's own /m/add, never the guest form ---------
MAX_ACCURACY_M = 100_000             # a fix vaguer than this is not a place


def clean_location(lat, lon, acc):
    """(latitude, longitude, accuracy in metres) or None. All three or nothing: half a position is not somewhere."""
    try:
        lat, lon, acc = float(lat), float(lon), float(acc)
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180 and 0 <= acc <= MAX_ACCURACY_M):
        return None
    return round(lat, 5), round(lon, 5), round(acc)


def maps_link(lat, lon):
    """An Apple Maps pin. Opens in Maps on the Mac and on the phone alike."""
    return f"https://maps.apple.com/?ll={lat:.5f},{lon:.5f}&q=Where%20we%20met"


def distance_text(metres):
    return f"{metres} m" if metres < 1000 else f"{metres / 1000:.1f} km".replace(".0 km", " km")


def where_we_met(where, day):
    """The Mac's note line and its Maps link for a contact added on the phone at a known spot."""
    lat, lon, acc = where
    return (f"Added on {day}, at {lat:.5f}, {lon:.5f} (to within {distance_text(acc)}).", maps_link(lat, lon))
