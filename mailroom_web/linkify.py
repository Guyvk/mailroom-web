"""Web addresses in a message made tappable. Pure text: no database, no logging.

Only http:// and https:// addresses become links; everything else (javascript:, data:, mailto:, bare words) stays
plain text. The text is escaped first, so mail can never put markup on the page. Links open in a new tab with
rel="noopener noreferrer". Mirrored in static/m/digest.js (`linkify`)."""
import re
from urllib.parse import urlsplit

from markupsafe import Markup, escape

URL_RE = re.compile(r"https?://[^\s<>\"'`]+", re.I)
_TRAIL = ".,;:!?)]}>\u2019\u201d"


def _split(url):
    """(address, trailing punctuation that belongs to the sentence)."""
    tail = ""
    while url and url[-1] in _TRAIL:
        if url[-1] == ")" and url.count("(") >= url.count(")"):
            break
        tail = url[-1] + tail
        url = url[:-1]
    return url, tail


def safe_http(url):
    try:
        p = urlsplit(url)
    except ValueError:
        return False
    return p.scheme in ("http", "https") and bool(p.netloc) and len(url) <= 2000


def linkify(text):
    """Markup: the escaped text with each http(s) address wrapped in a link."""
    text = text or ""
    out, pos = [], 0
    for m in URL_RE.finditer(text):
        url, tail = _split(m.group(0))
        if not safe_http(url):
            continue
        out.append(escape(text[pos:m.start()]))
        out.append(Markup('<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>').format(url, url))
        out.append(escape(tail))
        pos = m.end()
    out.append(escape(text[pos:]))
    return Markup("").join(out)
