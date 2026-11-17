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
             r"contrase(?:ñ|n)a|mot\s+de\s+passe|mdp|senha|pin\s?code|pincode")
_CODE_WORDS = (r"(?<!discount )(?<!zip )(?<!area )(?<!promo )(?<!post )(?<!country )(?<!bar )"
               r"(?!(?:post|zip|area|dress|bar|qr|promo|discount|country)code)"
               r"(?:\w{0,12}code|otp|cvv|cvc|csc|2fa|mfa|c[oó]digo|kode|codice|pin(?=[ \t]*[:=#\d]|[ \t]+(?:is|number|nummer)\b))")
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
    r"(?i)\b" + _CODE_WORDS + r"\b(?:[ \t]*(?:is|are|es|ist|est|é|=|:|-|#|no\.?|number|nummer|nr\.?)){0,2}[ \t]*(?<![\w#-])((?:[A-Za-z]{1,2}-?)?\d{3,12}(?:[- ]\d{2,6})*)(?![\w])")
_CODE_LABEL_ALNUM = re.compile(
    r"(?i)\b" + _CODE_WORDS + r"\b[ \t]*(?:is|:|=|es|ist|est)[ \t]*(?=\S)(?!\[removed:)((?=[A-Za-z0-9\-]*\d)[A-Za-z0-9]{2,}(?:-[A-Za-z0-9]{2,})*)(?![\w])")
_CODE_USE = re.compile(
    r"(?i)(?<![\w.-])(\d{4,10})(?![\w.-])(?=[ \t]+(?:to|om|zum|pour)[ \t]+(?:sign|log|verif|confirm|continue|reset|activate|bevestig|inloggen|aanmelden|login))")
_CODE_IS_YOUR = re.compile(r"(?i)\b(\d{4,10})\b(?=[^\n]{0,20}\b(?:is|zijn)\b[^\n]{0,15}\b(?:your|je|uw)\b[^\n]{0,30}\bcode\b)")
_CODE_LINE = re.compile(r"(?m)^[ \t]*((?:\d[ \-]?){3,9}\d)[ \t]*$")
_CODE_ENTER = re.compile(
    r"(?i)\b(?:enter|use|type|voer|gebruik|geef|geben|usa|ingresa|utilisez|entrez|insira|insert)[ \t]+(\d[\d ]{2,9}\d)\b(?![.,]\d)")
_CODE_LIST = re.compile(r"(?i)\b(?:recovery|backup|reserve)\s+codes?\b[^\n]*")

_LABELLED_IBAN = re.compile(
    r"(?i)\b(?:iban|bic|rekening(?:nummer)?|account(?:\s+(?:number|no\.?))?|acct|bank\s+account|"
    r"konto(?:nummer|nr\.?)?|blz|bankleitzahl|sort\s+code|routing(?:\s+number)?|swift|nib|rib|bsb|clabe|"
    r"num[eé]ro\s+de\s+compte|n[uú]mero\s+de\s+cuenta|n[uú]mero\s+de\s+conta|cuenta|conta)\b[^\n\d\[A-Za-z]{0,20}((?:[A-Za-z]{2}\d{2}(?:[ \-.]?[A-Za-z0-9]{2,4}){2,8}|\d[\d \-./]{4,28}\d))")
_IBAN = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ \-.]?[A-Za-z0-9]{3,4}){2,8}(?:[ \-.]?[A-Za-z0-9]{1,4})?\b")
_CARD = re.compile(r"(?<![\d.])(?:\d[ \-.]?){13,19}(?!\d)")
_LABELLED_CARD = re.compile(
    r"(?i)\b(?:card|credit\s?card|creditcard|debit|visa|mastercard|amex|maestro|kaart|kreditkarte|cc)\b"
    r"[^\n\d]{0,25}((?:\d[ \-.]?){12,19}\d)")
_ID = re.compile(
    r"(?i)\b(?:ssn|social\s+security|bsn|nif|niss|nie|dni|cpf|aadhaar|sofi(?:nummer)?|tax\s+(?:id|number)|tin|"
    r"passport|passnummer|paspoort(?:nummer)?|burgerservicenummer|national\s+(?:id|insurance)|id\s+number|"
    r"rijksregister\w*|belastingnummer|steuer\w*|personalausweis\w*|ausweis\w*|sozialversicherung\w*|"
    r"num[eé]ro\s+de\s+s[eé]curit[eé]\s+sociale|n[uú]mero\s+de\s+pasaporte|num[eé]ro\s+de\s+passeport|"
    r"driver'?s?\s+licen[cs]e|rijbewijs\w*|my\s+social)\b[^\n\d]{0,25}([A-Za-z]?\d[\dA-Za-z\-. ]{5,22})")

_PEM = re.compile(r"-----BEGIN [A-Z ]*(?:PRIVATE KEY|CERTIFICATE)[A-Z ]*-----.*?(?:-----END [A-Z ]*-----|\Z)", re.S)
_KEY_PREFIX = re.compile(
    r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{10,}|\b(?:xox[abp]|ghp|gho|ghs|github_pat|AKIA|ASIA|AIza)[A-Za-z0-9_\-]{12,}|\b(?:glpat|dop_v1|npm|shpat|sq0csp|rk_live|sk_live)[-_][A-Za-z0-9_\-]{10,}|\bSG\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}|\beyJ[A-Za-z0-9_\-]{8,}(?:\.[A-Za-z0-9_\-]+)*")
_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._\-+/=]{6,}")
_KEY_LABEL = re.compile(
    r"(?i)\b(?:" + _KEY_WORDS + r")\b[ \t]*[:=][ \t]*(?=\S)(?!\[removed:)(\"[^\"\n]{1,200}\"|'[^'\n]{1,200}'|[^\s,;]{3,200})")
_KEY_AWS = re.compile(r"(?i)\b(?:" + _KEY_WORDS + r")\b[ \t]+(?=\S)(?!\[removed:)([A-Za-z0-9/+=_\-]{16,200})(?![\w/+=-])")
_HEX = re.compile(r"\b[0-9a-fA-F]{20,}\b")
_LONG_TOKEN = re.compile(r"(?<![\w/])[A-Za-z0-9_\-]{28,}(?![\w])")
_LONG_B64 = re.compile(r"(?<![\w/+=])[A-Za-z0-9+/=_\-]{30,200}(?![\w/+=])")

_URL = re.compile(
    r"(?i)\b[a-z][a-z0-9+.\-]{1,20}://[^\s<>\")\]]+|\bwww\.[^\s<>\")\]]+|"
    r"\b[a-z0-9][a-z0-9-]{0,62}(?:\.[a-z0-9-]{1,63}){1,5}/[^\s<>\")\]]*")
_QUERY_SECRET = re.compile(r"[?&;#][^&#\s]{1,40}=|[?#][^\s=/]{6,}")
_USERINFO = re.compile(r"(?i)^(?:[a-z][a-z0-9+.\-]*://)?[^/\s@]+:[^/\s@]+@")
_PATH_TOKEN = re.compile(r"/[A-Za-z0-9_\-]{8,}(?=[/?#]|$)")
_PATH_SHARE = re.compile(
    r"(?i)/(?:s|u|j|d|i|r|t|p|invite|reset|verify|confirm|confirmation|unsubscribe|activate|"
    r"accept|share|shared|view|download|files?|login|auth|magic|redeem|claim|pay|invoice)/[^/?#\s]{4,}")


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


_INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad\u202a-\u202e]")


def _normalize(text: str) -> str:
    """Same text a person reads: CRLF as newlines, no invisible characters, plain
    spaces, and a size cap (so no pattern can be made slow)."""
    text = (text or "")[:MAX_INPUT]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _INVISIBLE.sub("", text)
    return text.replace("\u00a0", " ").replace("\u202f", " ").replace("\u2007", " ")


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
                    or _PATH_SHARE.search(u)
                    or any(_mixed(p.group(0)) or len(p.group(0)) > 20
                           for p in _PATH_TOKEN.finditer(u)))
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
    apply("code", _CODE_LINE, 1)
    apply("code", _CODE_ENTER, 1)
    apply("code", _CODE_USE, 1)
    apply("code", _CODE_IS_YOUR, 1)
    apply("code", _CODE_LABEL_ALNUM, 1)
    apply("code", _CODE_LABEL, 1)
    apply("key", _HEX, check=_mixed)
    apply("key", _LONG_TOKEN, check=_mixed)
    apply("key", _LONG_B64, check=lambda t: _mixed(t) and re.search(r"[A-Z]", t) is not None
          and re.search(r"[a-z]", t) is not None)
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


# --- fail closed -----------------------------------------------------------------
# Patterns cannot know every way a secret is written. A message that talks about
# passwords, codes, PINs, tokens or keys is not sent to an AI at all.
_GATE = re.compile(r"""(?ix)
  (?<![\w])(?:
    pass(?:words?|wd|code|codes|phrases?|wort|wörter)
    | pwd | pw | p/w
    | wachtwoord(?:en)? | kennwort | zugangsdaten | inloggegevens | identifiants | login[ ]details
    | contrase(?:ñ|n)as? | clave | senha | palavra[ -]passe | mot[ ]de[ ]passe | mdp
    | pin[ ]?code | pincode | pin(?=[ \t]*[:=\#\d]|[ \t]+(?:is|number|nummer|code)\b)
    | otp | 2fa | mfa | cvv | cvc | csc
    | seed[ ]phrase | recovery[ ]phrase | secret[ ]phrase | private[ ]key | secret(?:[ _-]?key)?
    | (?:api|access)[ _-]?keys?
    | tokens? | credentials?
    | (?:verification|verificatie|verificaci[oó]n|verifica[cç][aã]o|v[eé]rification|security|confirmation|
         bevestigings|best[aä]tigungs|sicherheits|login|sign[ -]?in|access|one[ -]?time|reset|recovery|backup|
         activation|authentication|auth|inlog|toegangs|authenticatie|2[ -]?step|two[ -]?factor)
      [ -]?(?:codes?|kode|c[oó]digo|codice)
    | c[oó]digo | code[ ]de[ ]\w+ | codigo
    | (?:your|my|je|uw|tu|su|seu|votre|ihr|jouw|mijn)[ ]+(?:[\w-]+[ ]+)?(?:code|key)
    | (?:license|licence|product|serial|activation|licentie)[ -]?(?:key|number|code)
    | pass(?=[ \t]*[:=])
    | key(?=[ \t]*[:=]|[ \t]+is\b)
  )(?![\w])""")


_CODE_CONTEXT = re.compile(
    r"(?is)\b(?:code|codes|kode)\b[^.!?\n]{0,60}?\b(?:sign[ -]?in|log[ -]?in|login|expires?|"
    r"do not share|don't share|inloggen|aanmelden|valid for|geldig)\b|"
    r"\b(?:sign[ -]?in|log[ -]?in|inloggen|expires?)\b[^.!?\n]{0,60}?\b(?:code|codes|kode)\b")


def looks_private(text: str) -> bool:
    """True when the text mentions passwords, codes, PINs, tokens, keys or the like."""
    t = _normalize(text)
    return _GATE.search(t) is not None or _CODE_CONTEXT.search(t) is not None
