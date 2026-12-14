"""Turn an event mail into a calendar item you can check before you keep it (the Mac's mailroom/calendar_event.py,
rules part and build_ics, copied). Nothing here writes to a calendar or a mailbox and nothing leaves the server: it
reads the stored subject and 200-character preview with rules, shows every guess for editing, and builds a .ics file the
user saves (the Mac's own "Save a file instead" path). The Mac's background Claude pass is NOT ported (a third-party
call). The text goes through redact.py first, as on the Mac, because a calendar item syncs elsewhere.
"""

import re
import unicodedata
from datetime import date, datetime, timedelta

from . import redact

# Which buckets get the button. classify.py's "events" is the invitation
# and event-platform pile, which is where ticket confirmations land too.
CALENDAR_BUCKETS = ("events",)

# How much of the message goes into the notes. Enough for the door policy,
# the prices and the address; not so much that the calendar entry becomes
# a copy of the archive.
NOTES_LIMIT = 4000

MONTHS = {}
for _n, _names in enumerate(
        [("jan", "january"), ("feb", "february"), ("mar", "march"),
         ("apr", "april"), ("may",), ("jun", "june"), ("jul", "july"),
         ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"),
         ("nov", "november"), ("dec", "december")], start=1):
    for _name in _names:
        MONTHS[_name] = _n

_MONTH_RE = "|".join(sorted(MONTHS, key=len, reverse=True))

# Order matters: the unambiguous forms first, so "2026-09-12" is not read
# as a day and a month by the pattern below it.
DATE_PATTERNS = [
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"),
     lambda m: (int(m.group(1)), int(m.group(2)), int(m.group(3)))),
    (re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_RE})\.?"
                rf"(?:\s+(\d{{4}}))?\b", re.I),
     lambda m: (int(m.group(3)) if m.group(3) else None,
                MONTHS[m.group(2).lower()], int(m.group(1)))),
    (re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?"
                rf"(?:,?\s+(\d{{4}}))?\b", re.I),
     lambda m: (int(m.group(3)) if m.group(3) else None,
                MONTHS[m.group(1).lower()], int(m.group(2)))),
    # Day first. The mail in this archive is Dutch, Portuguese and British,
    # where 12/09 is September; an American sender writing 9/12 will be
    # read wrong, which is one reason the date is shown for checking.
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"),
     lambda m: (int(m.group(3)), int(m.group(2)), int(m.group(1)))),
]

TIME_RANGE_RE = re.compile(
    r"\b(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|h|u|uur)?\s*"
    r"(?:-|–|—|until|till|til|to|tot)\s*"
    r"(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|h|u|uur)?\b", re.I)

SINGLE_TIME_RE = re.compile(
    r"\b(?:(\d{1,2})[:.](\d{2})\s*(am|pm)?|(\d{1,2})\s*(am|pm))\b", re.I)

LOCATION_LABEL_RE = re.compile(
    r"^\s*(?:location|venue|where|address|adres|locatie|plaats)\s*[:\-]\s*"
    r"(.+)$", re.I | re.M)

# Many invitations emphasise the venue: "at our beloved *Fábrica Braço de
# Prata*". Cheap to look for and right more often than a bare "at X".
EMPHASISED_AFTER_AT_RE = re.compile(r"\bat\b[^\n*]{0,40}\*([^*\n]{3,80})\*")

URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")


def _clean(text):
    """Trim, collapse whitespace, drop the decoration that titles collect."""
    text = unicodedata.normalize("NFC", text or "")
    text = "".join(ch for ch in text
                   if unicodedata.category(ch)[0] != "C" or ch in "\n\t")
    text = re.sub(r"[*_~]+", "", text)
    return re.sub(r"[ \t]+", " ", text).strip(" \t-–—~:")


def _strip_emoji(text):
    return "".join(ch for ch in text or ""
                   if unicodedata.category(ch) not in ("So", "Sk", "Cn"))


def title_from(message):
    """The subject, minus the emoji and the padding around it."""
    subject = _clean(_strip_emoji(message.get("subject") or ""))
    subject = re.sub(r"^(re|fwd?|fw)\s*:\s*", "", subject, flags=re.I)
    return subject or "Event"


def _year_for(month, day, near):
    """The next occurrence of this day/month at or after the mail's date.

    An invitation in August naming "12 September" means the September a
    few weeks away, and one in December naming "3 January" means next
    year. Picking the mail's own year unconditionally gets the second case
    wrong every time.
    """
    for year in (near.year, near.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= near - timedelta(days=1):
            return candidate
    return None


def find_date(text, near):
    """The first date the patterns agree on, or None."""
    for pattern, unpack in DATE_PATTERNS:
        for match in pattern.finditer(text or ""):
            try:
                year, month, day = unpack(match)
            except (KeyError, ValueError):
                continue
            if not 1 <= month <= 12 or not 1 <= day <= 31:
                continue
            if year is None:
                found = _year_for(month, day, near)
                if found:
                    return found
                continue
            try:
                return date(year, month, day)
            except ValueError:
                continue
    return None


def _hour24(hour, meridiem):
    hour = int(hour)
    mark = (meridiem or "").lower()
    if mark == "pm" and hour < 12:
        hour += 12
    elif mark == "am" and hour == 12:
        hour = 0
    if not 0 <= hour <= 23:
        return None
    return hour


def find_times(text):
    """(start, end) as "HH:MM", either may be None.

    A range wins over a single time: "10pm - 5am" is the whole answer,
    while the first bare number in a party invitation is as likely to be a
    price or a house number.
    """
    for match in TIME_RANGE_RE.finditer(text or ""):
        start_mark = match.group(3) or match.group(6)
        end_mark = match.group(6) or match.group(3)
        start_h = _hour24(match.group(1), start_mark)
        end_h = _hour24(match.group(4), end_mark)
        if start_h is None or end_h is None:
            continue
        start_m = int(match.group(2) or 0)
        end_m = int(match.group(5) or 0)
        if start_m > 59 or end_m > 59:
            continue
        return f"{start_h:02d}:{start_m:02d}", f"{end_h:02d}:{end_m:02d}"

    match = SINGLE_TIME_RE.search(text or "")
    if match:
        if match.group(1):
            hour = _hour24(match.group(1), match.group(3))
            minute = int(match.group(2))
        else:
            hour = _hour24(match.group(4), match.group(5))
            minute = 0
        if hour is not None and minute <= 59:
            return f"{hour:02d}:{minute:02d}", None
    return None, None


def find_location(text):
    match = LOCATION_LABEL_RE.search(text or "")
    if match:
        return _clean(match.group(1))[:120]
    match = EMPHASISED_AFTER_AT_RE.search(text or "")
    if match:
        return _clean(match.group(1))[:120]
    return ""


def sender_of(message):
    people = message.get("from") or []
    if not people:
        return ""
    person = people[0]
    name, address = person.get("name") or "", person.get("email") or ""
    return f"{name} <{address}>".strip() if name else address


def build_notes(message, body):
    """Everything worth keeping, with the addresses it mentions.

    The whole message rather than a summary: the parsing above takes the
    date and the place, and what is left — the door policy, the prices,
    what to bring — is exactly the part a rule cannot pick out and you
    will want at the door.
    """
    lines = []
    sender = sender_of(message)
    if sender:
        lines.append(f"From: {sender}")
    subject = _clean(_strip_emoji(message.get("subject") or ""))
    if subject:
        lines.append(f"Subject: {subject}")
    when = (message.get("date") or "")[:16].replace("T", " ")
    if when:
        lines.append(f"Received: {when}")

    trimmed = (body or "").strip()
    if len(trimmed) > NOTES_LIMIT:
        trimmed = trimmed[:NOTES_LIMIT].rstrip() + "\n[…trimmed]"
    if trimmed:
        lines += ["", trimmed]

    urls = []
    for url in URL_RE.findall(body or ""):
        if url not in urls:
            urls.append(url)
    if urls:
        lines += ["", "Links:"] + [f"- {url}" for url in urls[:12]]

    lines += ["", "Added from Mailroom. Details are read from the mail by "
                  "rules, so check the date and time."]
    return "\n".join(lines)


def extract(message):
    """Proposed calendar fields for one stored message: a dict with subject, snippet (the 200-character preview),
    date (ISO), from_name, from_addr, message_id. Redacted first (redact.redact), so what goes into a calendar that
    syncs elsewhere has had the same pass as the AI routes."""
    subject, counts1 = redact.redact(message.get("subject") or "")
    body, counts2 = redact.redact(message.get("snippet") or "")
    counts = dict(counts1)
    for k, v in counts2.items():
        counts[k] = counts.get(k, 0) + v
    clean = {"subject": subject, "from": [{"name": message.get("from_name") or "", "email": message.get("from_addr") or ""}],
             "date": message.get("date") or ""}
    # Date, times and place are read from the stored text as it is (the web's redact.py is stricter than the Mac's and
    # would blank "20:00-23:30"); every guess is shown for editing, and the notes and title carry the redacted text.
    raw_body = message.get("snippet") or ""
    haystack = f"{message.get('subject') or ''}\n{raw_body}"
    try:
        near = datetime.fromisoformat((message.get("date") or "").replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        near = date.today()
    when = find_date(haystack, near)
    start, end = find_times(haystack)
    return {
        "title": title_from(clean),
        "date": when.isoformat() if when else "",
        "start": start or "",
        "end": end or "",
        "location": find_location(raw_body),
        "notes": build_notes(clean, body),
        "redacted": counts,
        "message_id": str(message.get("message_id") or ""),
    }


def _esc(text):
    """RFC 5545 text escaping. Order matters: backslash first."""
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n")
            .replace("\n", "\\n").replace("\r", "\\n"))


def _fold(line):
    """Fold to 75 octets, continuing with a leading space.

    Counted in bytes, not characters: a venue with a ç in it is two octets
    and a naive character count writes a line some parsers reject.
    """
    out, current = [], ""
    for char in line:
        if len((current + char).encode("utf-8")) > 73:
            out.append(current)
            current = " " + char
        else:
            current += char
    out.append(current)
    return out


def build_ics(fields, now=None):
    """One VEVENT, from fields a person has had the chance to correct.

    The UID is the message id, so pressing the button twice updates the
    same entry instead of leaving two. An event with no time is a whole-day
    entry rather than a guess at one, and an end before its start is read
    as running past midnight — which is what "10pm - 5am" means.
    """
    when = str(fields.get("date") or "").strip()
    if not when:
        raise ValueError("a date is required")
    try:
        day = date.fromisoformat(when)
    except ValueError:
        raise ValueError(f"{when!r} is not a date of the form YYYY-MM-DD")

    stamp = (now or datetime.utcnow()).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0",
             "PRODID:-//Mailroom//Calendar//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "BEGIN:VEVENT",
             f"UID:{_esc(fields.get('message_id') or stamp)}@mailroom",
             f"DTSTAMP:{stamp}"]

    start = str(fields.get("start") or "").strip()
    end = str(fields.get("end") or "").strip()
    if start:
        start_at = datetime.combine(day, _as_time(start))
        if end:
            end_at = datetime.combine(day, _as_time(end))
            if end_at <= start_at:
                end_at += timedelta(days=1)     # past midnight
        else:
            end_at = start_at + timedelta(hours=2)
        lines.append(f"DTSTART:{start_at.strftime('%Y%m%dT%H%M%S')}")
        lines.append(f"DTEND:{end_at.strftime('%Y%m%dT%H%M%S')}")
    else:
        lines.append(f"DTSTART;VALUE=DATE:{day.strftime('%Y%m%d')}")
        lines.append(
            f"DTEND;VALUE=DATE:{(day + timedelta(days=1)).strftime('%Y%m%d')}")

    lines.append(f"SUMMARY:{_esc(fields.get('title') or 'Event')}")
    if fields.get("location"):
        lines.append(f"LOCATION:{_esc(fields['location'])}")
    if fields.get("notes"):
        lines.append(f"DESCRIPTION:{_esc(fields['notes'])}")
    lines += ["END:VEVENT", "END:VCALENDAR"]

    folded = []
    for line in lines:
        folded.extend(_fold(line))
    return "\r\n".join(folded) + "\r\n"


def _as_time(text):
    hour, _, minute = str(text).partition(":")
    return datetime.strptime(f"{int(hour):02d}:{int(minute or 0):02d}", "%H:%M").time()
