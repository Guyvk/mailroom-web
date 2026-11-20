"""The welcome mail (slice 59; invariants 1, 5 and 29): the pure parts. Cleaning, the {first_name} fill-in, the
address hash. Nothing here sends, imports mail code or logs; the one sending path is the outbox module."""

import hashlib
import hmac
import re
import unicodedata

SUBJECT_MAX = 150
BODY_MAX = 3000
NAME_MAX = 40
DAILY_CAP = 30                  # welcome mails per user per UTC day
SAMPLE_NAME = "Alex"            # the preview
_ADDR_RE = re.compile(r"^[^@\s,;<>\"()\[\]\\]+@[^@\s,;<>\"()\[\]\\]+\.[^@\s,;<>\"()\[\]\\]+$")
_FIRST = "{first_name}"


class WelcomeError(ValueError):
    """A reason the user may read; never contains what a guest typed."""


def _plain(value, limit, multiline=False):
    """Control characters out (CR and LF included unless multiline, where they become plain newlines)."""
    s = unicodedata.normalize("NFC", str(value or ""))
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    keep = "\n" if multiline else ""
    s = "".join(ch if (ch in keep or unicodedata.category(ch)[0] not in "CZ" or ch == " ") else " " for ch in s)
    s = "\n".join(re.sub(r"[ \t]+", " ", ln).rstrip() for ln in s.split("\n")) if multiline else re.sub(r" +", " ", s)
    return s.strip()[:limit]


def clean_subject(value) -> str:
    return _plain(value, SUBJECT_MAX)


def clean_body(value) -> str:
    return re.sub(r"\n{3,}", "\n\n", _plain(value, BODY_MAX, multiline=True))


def first_name(full_name) -> str:
    """The guest's first word, as plain text (a guest's name is untrusted: no control characters, no line breaks)."""
    words = _plain(full_name, 100).split()
    word = words[0][:NAME_MAX] if words else ""
    # only a name-like word is filled in (letters, marks, hyphen, apostrophes); no dots, slashes, colons, @ or
    # digits, so a guest cannot put a link or an address into the mail. Anything else reads as "there".
    return word if word and all(unicodedata.category(ch)[0] in "LM" or ch in "-'\u2019" for ch in word) else ""


def render(subject, body, full_name) -> tuple:
    """(subject, body) with {first_name} filled in by plain text insertion, in one pass (a name that itself reads
    {first_name} is not filled again). The subject is one line whatever the name holds."""
    name = first_name(full_name) or "there"
    return clean_subject(subject.replace(_FIRST, name)), body.replace(_FIRST, name).strip()


def clean_address(address) -> str:
    """The address in the one form that is hashed and mailed: NFKC, trimmed, lower case. '' if it cannot be one."""
    a = unicodedata.normalize("NFKC", str(address or "")).strip().lower()
    return a if len(a) <= 254 and _ADDR_RE.match(a) else ""


def hash_form(address) -> str:
    """The address as compared for "once ever": the cleaned form with a +tag dropped from the local part and a
    trailing dot dropped from the domain (mail is still delivered to the address as typed)."""
    a = clean_address(address)
    if not a:
        return ""
    local, _, domain = a.rpartition("@")
    return local.split("+", 1)[0] + "@" + domain.rstrip(".")


def address_hash(secret_key, user_id, address) -> str:
    """HMAC-SHA256 of the comparison form, keyed from MAILROOM_SECRET_KEY and the user id: stable per user and
    address, different between users, and not reversible by guessing addresses without the key."""
    key = hmac.new(secret_key.encode("utf-8"), b"welcome-log:" + str(int(user_id)).encode(), hashlib.sha256).digest()
    return hmac.new(key, hash_form(address).encode("utf-8"), hashlib.sha256).hexdigest()


def text_hash(text) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def can_send(mailbox) -> bool:
    return bool(mailbox is not None and mailbox.smtp_host and _ADDR_RE.match((mailbox.username or "").strip()))


CANNOT_SEND = ("That mailbox has no outgoing (SMTP) server set up, so it cannot send. "
               "Add one under Mailboxes, or pick another mailbox.")
