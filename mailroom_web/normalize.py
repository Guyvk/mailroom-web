"""Turn one raw RFC 822 message into the small record Mailroom stores.

Adapted from the single-user Mailroom. Only the text body is kept: HTML and
raw bodies are parsed and thrown away.
"""

import re
from datetime import timezone
from email.header import decode_header, make_header
from email.utils import getaddresses, parsedate_to_datetime

# --- headers ---------------------------------------------------------------

def decode_hdr(value):
    """Decode RFC 2047 encoded-words (=?UTF-8?B?...?=) into plain text."""
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:
        return str(value).strip()


def addr_list(value):
    """Parse an address header into [{name, email}], decoding display names."""
    if not value:
        return []
    out = []
    for name, email_addr in getaddresses([value]):
        if not name and not email_addr:
            continue
        out.append({"name": decode_hdr(name), "email": email_addr.lower()})
    return out


def to_iso_utc(value):
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except Exception:
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def raw_message_id(value):
    """The Message-ID exactly as the sender wrote it, minus the angle brackets.

    Message-IDs are case-sensitive: RFC 5322 defines the left half as a
    dot-atom, and mail clients compare them byte for byte. clean_message_id
    lowercases for deduplication, which is the right call for a key we only
    ever compare against itself — but a lowercased id handed back to Mail.app
    matches nothing, and the message:// link fails with an error that looks
    like the message is missing when it is sitting right there.

    So: lowercase to deduplicate, original to address the outside world.
    """
    if not value:
        return None
    value = value.strip()
    match = re.search(r"<([^>]+)>", value)
    if match:
        value = match.group(1)
    return value.strip().strip("<>") or None


def clean_message_id(value):
    """Normalise a Message-ID for cross-account deduplication.

    Lowercased on purpose — see raw_message_id for why that is safe here and
    not safe for a link.
    """
    if not value:
        return None
    value = value.strip()
    match = re.search(r"<([^>]+)>", value)
    if match:
        value = match.group(1)
    return value.strip().strip("<>").lower() or None


def thread_root(message_id, in_reply_to, references):
    """Best-effort conversation key: the oldest id we can see in the thread."""
    refs = [clean_message_id(r) for r in (references or "").split()]
    refs = [r for r in refs if r]
    if refs:
        return refs[0]
    return clean_message_id(in_reply_to) or message_id


# --- bodies ----------------------------------------------------------------

_TAG_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.S | re.I)
_BR_RE = re.compile(r"<(br|/p|/div|/tr|/li)\s*/?>", re.I)
_ANY_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]+")
_BLANKS_RE = re.compile(r"\n{3,}")

_ENTITIES = {
    "&nbsp;": " ", "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"',
    "&#39;": "'", "&apos;": "'", "&zwnj;": "", "&#8203;": "",
}


_BQ_SPLIT = re.compile(r"(?i)(<blockquote[^>]*>|</blockquote\s*>)")


def _mark_blockquotes(html):
    """Prefix every line inside <blockquote> with "> ", as plain-text mail does,
    so quoted history can be told from the new message."""
    out, depth = [], 0
    for piece in _BQ_SPLIT.split(html):
        low = piece[:12].lower()
        if low.startswith("<blockquote"):
            depth += 1
            out.append("\n")
        elif low.startswith("</blockquote"):
            depth = max(0, depth - 1)
            out.append("\n")
        elif depth:
            text = _BR_RE.sub("\n", _TAG_RE.sub("\n", piece))
            out.append("\n".join("> " + ln for ln in text.split("\n") if ln.strip()))
        else:
            out.append(piece)
    return "".join(out)


def html_to_text(html):
    if not html:
        return ""
    text = _TAG_RE.sub(" ", _mark_blockquotes(html))
    text = _BR_RE.sub("\n", text)
    text = _ANY_TAG_RE.sub(" ", text)
    for entity, char in _ENTITIES.items():
        text = text.replace(entity, char)
    text = re.sub(r"&#x?[0-9a-fA-F]+;", " ", text)
    text = _WS_RE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.splitlines())
    return _BLANKS_RE.sub("\n\n", text).strip()


def _part_text(part):
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, "replace")
    except LookupError:
        return payload.decode("utf-8", "replace")


def extract_bodies(msg):
    """Walk a MIME tree, returning (text_plain, text_html).

    Attachments are skipped; only inline text parts count.
    """
    plain, html = [], []
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        disposition = (part.get("Content-Disposition") or "").lower()
        if "attachment" in disposition:
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            plain.append(_part_text(part))
        elif ctype == "text/html":
            html.append(_part_text(part))
    return "\n".join(plain).strip(), "\n".join(html).strip()


# --- quote / signature stripping -------------------------------------------

# Only patterns confident enough to cut on. Anything ambiguous is left alone;
# body_raw always keeps the untouched text.
_QUOTE_MARKERS = [
    re.compile(r"^\s*On .{5,120}\bwrote:\s*$", re.I),
    re.compile(r"^\s*Op .{5,120}\bschreef\b.*:\s*$", re.I),
    re.compile(r"^\s*-{2,}\s*Original Message\s*-{2,}\s*$", re.I),
    re.compile(r"^\s*-{2,}\s*Forwarded message\s*-{2,}\s*$", re.I),
    re.compile(r"^\s*Begin doorgestuurd bericht:\s*$", re.I),
    re.compile(r"^\s*_{10,}\s*$"),
    re.compile(r"^\s*From:\s.+@.+$", re.I),
    re.compile(r"^\s*Van:\s.+@.+$", re.I),
]

_SIGNATURE_MARKERS = [
    re.compile(r"^--\s*$"),
    re.compile(r"^\s*Sent from my \w+", re.I),
    re.compile(r"^\s*Verstuurd vanaf mijn \w+", re.I),
    re.compile(r"^\s*Sent from Mail for Windows", re.I),
]


def strip_quotes(text):
    """Return the message's own prose, dropping quoted chains and signatures."""
    if not text:
        return ""
    lines = text.splitlines()
    cut = len(lines)

    for i, line in enumerate(lines):
        if any(p.match(line) for p in _QUOTE_MARKERS):
            cut = i
            break

    kept = lines[:cut]

    # Trailing block of ">" quoting that no marker introduced.
    while kept and (kept[-1].lstrip().startswith(">") or not kept[-1].strip()):
        kept.pop()

    for i, line in enumerate(kept):
        if any(p.match(line) for p in _SIGNATURE_MARKERS):
            kept = kept[:i]
            break

    result = _BLANKS_RE.sub("\n\n", "\n".join(kept)).strip()
    # A cut that eats everything is a bad cut; keep the original instead.
    return result if result else text.strip()


MAX_BODY_CHARS = 20000
PREVIEW_CHARS = 200


def make_preview(text):
    """One short line of the start of a message: all that is ever stored."""
    flat = re.sub(r"\s+", " ", text or "").strip()
    return flat[:PREVIEW_CHARS]


def parse_message(raw_bytes, uid):
    """Raw bytes -> the dict stored for one message (text body only)."""
    import email
    msg = email.message_from_bytes(raw_bytes)
    headers = {k.lower(): v for k, v in msg.items()}
    plain, html = extract_bodies(msg)
    whole = plain or html_to_text(html)
    body = strip_quotes(whole)[:MAX_BODY_CHARS]
    mid_clean = clean_message_id(headers.get("message-id"))
    own_id = mid_clean or f"uid:{uid}"
    from_list = addr_list(headers.get("from"))
    sender = from_list[0] if from_list else {"name": "", "email": ""}
    return {
        "uid": int(uid),
        "message_id_raw": raw_message_id(headers.get("message-id")),
        "in_reply_to": (headers.get("in-reply-to") or "").strip() or None,
        "references": (headers.get("references") or "").strip() or None,
        "thread_id": thread_root(own_id, headers.get("in-reply-to"),
                                 headers.get("references")),
        "from_addr": sender["email"],
        "from_name": sender["name"],
        "to": addr_list(headers.get("to")),
        "cc": addr_list(headers.get("cc")),
        "reply_to": addr_list(headers.get("reply-to")),
        "subject": decode_hdr(headers.get("subject")),
        "date": to_iso_utc(headers.get("date")),
        "body_text": body,          # in memory only: sync stores just the preview
        "full_text": whole[:200000],  # for the live message page only
        "preview": make_preview(body),
        "bulk": is_bulk(headers),
    }


# Bulk mail announces itself (RFC 2369 List-Unsubscribe, RFC 2919 List-Id,
# Precedence, RFC 3834 Auto-Submitted): a machine sent it, not a person.
BULK_PRECEDENCE = {"bulk", "list", "junk", "auto_reply"}


def is_bulk(headers):
    if headers.get("list-unsubscribe") or headers.get("list-id"):
        return True
    if (headers.get("precedence") or "").strip().lower() in BULK_PRECEDENCE:
        return True
    # RFC 3834: anything auto-generated says so here.
    auto = (headers.get("auto-submitted") or "").strip().lower()
    return bool(auto and auto != "no")
