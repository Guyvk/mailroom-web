"""Strip secrets from text before it leaves for an AI service.

Written fresh for this app. It removes what must never be sent: passwords,
one-time and verification codes, IBANs and account numbers, card numbers,
personal ID numbers, API keys, tokens and private keys, and links that carry a
secret. It returns the cleaned text and a count per kind so the user can be
told, in plain words, what was removed.

It errs on the side of removing too much: a missing word in a draft costs
little, a leaked password costs a lot. Redact the WHOLE text first, cut it to
length afterwards. Never log the input or the output.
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

MAX_INPUT = 200_000

_PW_WORDS = (r"passwords?|passwd|passcodes?|passphrases?|pwd|pw|wachtwoord(?:en)?|passwort|kennwort|"
             r"contrase(?:ñ|n)a|mot\s+de\s+passe|mdp|senha|pin(?:\s?code)?|pincode")
_CODE_WORDS = (r"(?!(?:post|zip|area|dress|bar|qr|promo|discount|country)code)"
               r"(?:\w{0,12}code|pin|otp|tan|cvv|cvc|csc|2fa|mfa|verif\w*|bevestig\w*|"
               r"one[- ]?time|security\s+key)")
_KEY_WORDS = (r"api[_ -]?key|secret(?:[_ -]?key)?|client[_-]?secret|access[_-]?key|"
              r"secret[_ -]?access[_ -]?key|token|private[_ -]?key|credentials?|auth(?:orization)?")
_FILLER = r"(?:\s+[^\s:=]{1,25}){0,4}?"
_IS = (r"(?:is|are|was|will\s+be|ist|lautet|est|es|set\s+to|changed\s+to|reset\s+to|"
       r"updated\s+to|equals?)")

# The value after "password:": up to the end of the line, or to where a new
# sentence or a plain connecting word starts, so the rest of the mail survives.
_REST = (r"([^\n]{1,100}?[.!?]*)(?=[ \t]+(?i:and|en|und|et|but|please|thanks|thank|can|could|graag|bedankt)\b"
         r"|[ \t]+(?-i:[A-Z][a-z]+)[ \t]|[ \t]*$)")

_PW_LABEL = re.compile(r"(?im)\b(?:" + _PW_WORDS + r")\b(?:[ \t]+[^\s:=\n]{1,20}){0,3}?[ \t]*[:=\-–—][ \t]*(?=\S)(?!\[removed:)" + _REST)
_PW_NEXTLINE = re.compile(
    r"(?im)\b(?:" + _PW_WORDS + r"|" + _CODE_WORDS + r")\b[ \t]*:?[ \t]*\n\s*(?=\S)(?!\[removed:)" + _REST)
_PW_IS = re.compile(
    r"(?i)\b(?:" + _PW_WORDS + r")\b" + _FILLER + r"\s+" + _IS + r"\s+(?=\S)(?!\[removed:)(\"[^\"\n]{1,80}\"|'[^'\n]{1,80}'|[^\s,;\"']{2,80})")
_PW_AS = re.compile(
    r"(?i)(?<![\w])([^\s,;:\"']{3,80})\s+(?:as|is)\s+(?:your|je|uw|the|my|a|de|het)\s+"
    r"(?:temporary\s+|new\s+|tijdelijk(?:e)?\s+|nieuwe\s+)?(?:" + _PW_WORDS + r")\b")
_LOGIN_PAIR = re.compile(r"(?i)\b(?:login|user(?:name)?|gebruiker(?:snaam)?)\b[ \t]*[:=]?[ \t]*\S+[ \t]*[/|,][ \t]*(?=\S)(?!\[removed:)(\S{2,80})")

_CODE_LABEL = re.compile(
    r"(?i)\b" + _CODE_WORDS + r"\b[^\n\d\[.;!?]{0,25}?(?<![\w#-])((?:[A-Za-z]{1,2}-?)?\d{3,12}(?:[- ]\d{2,6})*)(?![\w])")
_CODE_LABEL_ALNUM = re.compile(
    r"(?i)\b" + _CODE_WORDS + r"\b[ \t]*(?:is|:|=|es|ist|est)[ \t]*(?=\S)(?!\[removed:)((?=[A-Za-z0-9\-]*\d)[A-Za-z0-9]{2,}(?:-[A-Za-z0-9]{2,})*)(?![\w])")
_CODE_USE = re.compile(
    r"(?i)(?<![\w.-])(\d{4,10})(?![\w.-])(?=[ \t]+(?:to|om|zum|pour)[ \t]+(?:sign|log|verif|confirm|continue|reset|activate|bevestig|inloggen|aanmelden|login))")
_CODE_IS_YOUR = re.compile(r"(?i)\b(\d{4,10})\b(?=[^\n]{0,20}\b(?:is|zijn)\b[^\n]{0,15}\b(?:your|je|uw)\b[^\n]{0,30}\bcode\b)")
_CODE_LIST = re.compile(r"(?i)\b(?:recovery|backup|reserve)\s+codes?\b[^\n]*")

_LABELLED_IBAN = re.compile(
    r"(?i)\b(?:iban|bic|rekening(?:nummer)?|account(?:\s+(?:number|no\.?))?|bank\s+account|konto|"
    r"sort\s+code|routing(?:\s+number)?|swift)\b[^\n\d\[A-Za-z]{0,20}((?:[A-Za-z]{2}\d{2}(?:[ \-.]?[A-Za-z0-9]{2,4}){2,8}|\d[\d \-./]{4,28}\d))")
_IBAN = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ \-.]?[A-Za-z0-9]{3,4}){2,8}(?:[ \-.]?[A-Za-z0-9]{1,4})?\b")
_CARD = re.compile(r"(?<![\d.])(?:\d[ \-.]?){13,19}(?!\d)")
_LABELLED_CARD = re.compile(
    r"(?i)\b(?:card|credit\s?card|creditcard|debit|visa|mastercard|amex|maestro|kaart|kreditkarte|cc)\b"
    r"[^\n\d]{0,25}((?:\d[ \-.]?){12,19}\d)")
_ID = re.compile(
    r"(?i)\b(?:ssn|social\s+security|bsn|nif|niss|nie|dni|cpf|aadhaar|sofi(?:nummer)?|tax\s+(?:id|number)|tin|"
    r"passport|passnummer|paspoort(?:nummer)?|burgerservicenummer|national\s+(?:id|insurance)|id\s+number|"
    r"rijksregister\w*|belastingnummer|steuer\w*)\b[^\n\d]{0,25}([A-Za-z]?\d[\dA-Za-z\-. ]{5,22})")

_PEM = re.compile(r"-----BEGIN [A-Z ]*(?:PRIVATE KEY|CERTIFICATE)[A-Z ]*-----.*?(?:-----END [A-Z ]*-----|\Z)", re.S)
_KEY_PREFIX = re.compile(
    r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{10,}|\b(?:xox[abp]|ghp|gho|ghs|github_pat|AKIA|ASIA|AIza)[A-Za-z0-9_\-]{12,}|\beyJ[A-Za-z0-9_\-]{8,}(?:\.[A-Za-z0-9_\-]+)*")
_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._\-+/=]{6,}")
_KEY_LABEL = re.compile(
    r"(?i)\b(?:" + _KEY_WORDS + r")\b[ \t]*[:=][ \t]*(?=\S)(?!\[removed:)(\"[^\"\n]{1,200}\"|'[^'\n]{1,200}'|[^\s,;]{3,200})")
_KEY_AWS = re.compile(r"(?i)\b(?:" + _KEY_WORDS + r")\b[ \t]+(?=\S)(?!\[removed:)([A-Za-z0-9/+=_\-]{16,200})(?![\w/+=-])")
_HEX = re.compile(r"\b[0-9a-fA-F]{20,}\b")
_LONG_TOKEN = re.compile(r"(?<![\w/])[A-Za-z0-9_\-]{28,}(?![\w])")

_URL = re.compile(
    r"(?i)(?:https?://|www\.)[^\s<>\")\]]+|\b[a-z0-9][a-z0-9.-]*\.[a-z]{2,}/[^\s<>\")\]]*")
_QUERY_SECRET = re.compile(r"[?&;#][^=&#\s]{1,40}=[^&#\s]{6,}|#[^\s=]{0,40}=[^\s]{4,}")
_USERINFO = re.compile(r"(?i)^(?:https?://)?[^/\s@]+:[^/\s@]+@")
_PATH_TOKEN = re.compile(r"/[A-Za-z0-9_\-]{12,}(?=[/?#]|$)")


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
    s = re.sub(r"[\s.\-]", "", raw).upper()
    if not (15 <= len(s) <= 34) or not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]+", s):
        return False
    num = "".join(str(int(c, 36)) for c in s[4:] + s[:4])
    return int(num) % 97 == 1


def _mixed(s: str) -> bool:
    return bool(re.search(r"\d", s)) and bool(re.search(r"[A-Za-z]", s))


def redact(text: str):
    """Return (clean_text, {kind: count})."""
    counts = {}
    if not text:
        return "", counts
    text = text[:MAX_INPUT].replace(" ", " ").replace(" ", " ").replace(" ", " ")

    def tag(kind):
        return f"[removed: {KINDS[kind][0]}]"

    def apply(kind, rx, group=0, check=None):
        nonlocal text

        def sub(m):
            span = m.group(group)
            if span is None or (check and not check(span)):
                return m.group(0)
            counts[kind] = counts.get(kind, 0) + 1
            if group == 0:
                return tag(kind)
            start = m.start(group) - m.start(0)
            return m.group(0)[:start] + tag(kind) + m.group(0)[start + len(span):]
        text = rx.sub(sub, text)

    # Links first: a secret inside a URL must go whole.
    def link_ok(url):
        u = url.rstrip(".,;:!?")
        return bool(_QUERY_SECRET.search(u) or _USERINFO.search(u)
                    or any(_mixed(p.group(0)) for p in _PATH_TOKEN.finditer(u)))
    apply("link", _URL, check=link_ok)

    apply("key", _PEM)
    apply("key", _BEARER)
    apply("key", _KEY_PREFIX)
    apply("key", _KEY_LABEL, 1)
    apply("key", _KEY_AWS, 1, check=lambda s: _mixed(s) or len(s) >= 24)
    apply("iban", _LABELLED_IBAN, 1, check=lambda s: re.search(r"\d", s) is not None)
    apply("iban", _IBAN, check=_iban_ok)
    apply("card", _LABELLED_CARD, 1)
    apply("card", _CARD, check=lambda s: 13 <= len(re.sub(r"\D", "", s)) <= 19
          and _luhn(re.sub(r"\D", "", s)))
    apply("id", _ID, 1)
    apply("password", _PW_LABEL, 1)
    apply("password", _PW_NEXTLINE, 1)
    apply("password", _PW_IS, 1)
    apply("password", _PW_AS, 1)
    apply("password", _LOGIN_PAIR, 1)
    apply("code", _CODE_LIST)
    apply("code", _CODE_USE, 1)
    apply("code", _CODE_IS_YOUR, 1)
    apply("code", _CODE_LABEL_ALNUM, 1)
    apply("code", _CODE_LABEL, 1)
    apply("key", _HEX, check=_mixed)
    apply("key", _LONG_TOKEN, check=_mixed)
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
