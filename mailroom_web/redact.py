"""Strip secrets from text before it leaves for an AI service.

Written fresh for this app. It removes what must never be sent: passwords,
one-time and verification codes, IBANs, card numbers, personal ID numbers,
API keys and tokens, and secret-bearing links. It returns the cleaned text and
a count per kind so the user can be told, in plain words, what was removed.
It errs on the side of removing too much. Never log the input or the output.
"""

import re

KINDS = {
    "password": ("password", "passwords"),
    "code": ("code", "codes"),
    "iban": ("bank account number", "bank account numbers"),
    "card": ("card number", "card numbers"),
    "id": ("ID number", "ID numbers"),
    "key": ("key or token", "keys or tokens"),
    "link": ("private link", "private links"),
}

_GAP = r"[ \t]*[:=\-]?[ \t]*"
_PASSWORD_RE = re.compile(
    r"(?i)\b(pass(?:word|code|phrase)?|pwd|wachtwoord|passwort|contrase(?:ñ|n)a|"
    r"mot de passe|pin)\b(" + _GAP + r"(?:is|es|ist|est)?" + _GAP + r")"
    r"(?!\[)(\"[^\"\n]{1,80}\"|'[^'\n]{1,80}'|[^\s,;\"']{3,80})")
_CODE_RE = re.compile(
    r"(?i)\b(code|otp|token|tan|verification|verificatie|bevestiging|security code|"
    r"one[- ]time)\b[^\n\d]{0,40}?\b(\d{4,8}|\d{3}[- ]\d{3})\b")
_CODE_AFTER_RE = re.compile(
    r"(?i)\b(\d{4,8})\b(?=[^\n]{0,20}\b(?:is your|is je|is uw)\b[^\n]{0,30}\bcode\b)")
_IBAN_RE = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ ]?[A-Za-z0-9]{3,4}){2,8}[ ]?[A-Za-z0-9]{1,4}\b")
_CARD_RE = re.compile(r"(?<![\d.])(?:\d[ -]?){13,19}(?!\d)")
_ID_RE = re.compile(
    r"(?i)\b(ssn|social security|bsn|nif|niss|nie|tax id|tin|passport|passnummer|"
    r"burgerservicenummer|national id|id number)\b[^\n\d]{0,25}\b([A-Za-z]?\d[\dA-Za-z\- .]{5,18})")
_KEY_RE = re.compile(
    r"(?i)\b(?:sk|pk|rk|xox[abp]|ghp|gho|ghs|github_pat|AKIA|AIza|eyJ)[A-Za-z0-9_\-\.]{12,}")
_LONG_TOKEN_RE = re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{28,}\b")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._\-+/=]{12,}")
_URL_RE = re.compile(r"https?://[^\s<>\")]+")
_SECRET_QUERY_RE = re.compile(
    r"(?i)[?&;](token|key|secret|sig|signature|code|auth|session|sid|password|pwd|"
    r"access_token|api_key|apikey|reset|magic|otp|jwt)=")
_LONG_PATH_RE = re.compile(r"/[A-Za-z0-9_\-]{24,}(?:[/?#]|$)")


def _luhn(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def _iban_ok(raw: str) -> bool:
    s = re.sub(r"\s", "", raw).upper()
    if not (15 <= len(s) <= 34) or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", s):
        return False
    moved = s[4:] + s[:4]
    num = "".join(str(int(c, 36)) for c in moved)
    return int(num) % 97 == 1


def redact(text: str):
    """Return (clean_text, {kind: count})."""
    counts = {}
    if not text:
        return "", counts

    def bump(kind):
        counts[kind] = counts.get(kind, 0) + 1

    def tag(kind):
        return f"[removed: {KINDS[kind][0]}]"

    # Links first: a secret inside a URL must go whole.
    def url_sub(m):
        url = m.group(0)
        trail = ""
        while url and url[-1] in ".,;:!?":
            trail, url = url[-1] + trail, url[:-1]
        if _SECRET_QUERY_RE.search(url) or _LONG_PATH_RE.search(url):
            bump("link")
            return tag("link") + trail
        return m.group(0)
    text = _URL_RE.sub(url_sub, text)

    def simple(kind, rx, group=None, check=None):
        nonlocal text

        def sub(m):
            span = m.group(0) if group is None else m.group(group)
            if check and not check(span):
                return m.group(0)
            bump(kind)
            if group is None:
                return tag(kind)
            return m.group(0).replace(span, tag(kind), 1)
        text = rx.sub(sub, text)

    simple("key", _BEARER_RE)
    simple("key", _KEY_RE)
    simple("iban", _IBAN_RE, check=_iban_ok)
    simple("card", _CARD_RE, check=lambda s: 13 <= len(re.sub(r"\D", "", s)) <= 19
           and _luhn(re.sub(r"\D", "", s)))
    simple("id", _ID_RE, group=2)

    def pw(m):
        bump("password")
        return f"{m.group(1)}{m.group(2)}{tag('password')}"
    text = _PASSWORD_RE.sub(pw, text)
    simple("code", _CODE_RE, group=2)
    simple("code", _CODE_AFTER_RE, group=1)
    simple("key", _LONG_TOKEN_RE)
    return text, counts


def describe(counts) -> str:
    """"1 card number and 2 passwords" in plain words; "" when nothing was removed."""
    parts = []
    for kind, (one, many) in KINDS.items():
        n = counts.get(kind, 0)
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    if not parts:
        return ""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
