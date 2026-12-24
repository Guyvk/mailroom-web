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
         r"|[ \t]+(?-i:[A-Z][a-z]+)[ \t]|[ \t]{0,5}$)")

_PW_LABEL = re.compile(r"(?im)\b(?:" + _PW_WORDS + r")\b(?:[ \t]+[^\s:=\n]{1,20}){0,3}?[ \t]{0,5}[:=\-–—][ \t]{0,10}(?=\S)(?!\[removed:)" + _REST)
_PW_NEXTLINE = re.compile(
    r"(?im)\b(?:" + _PW_WORDS + r"|" + _CODE_WORDS + r")\b[ \t]{0,3}:?[ \t]{0,3}\n\s{0,10}(?=\S)(?!\[removed:)" + _REST)
_PW_IS = re.compile(
    r"(?i)\b(?:" + _PW_WORDS + r")\b" + _FILLER + r"\s+" + _IS + r"\s+(?=\S)(?!\[removed:)(\"[^\"\n]{1,80}\"|'[^'\n]{1,80}'|[^\s,;\"']{2,80})")
_PW_AS = re.compile(
    r"(?i)(?<![\w])([^\s,;:\"']{3,80})\s+(?:as|is)\s+(?:your|je|uw|the|my|a|de|het)\s+"
    r"(?:temporary\s+|new\s+|tijdelijk(?:e)?\s+|nieuwe\s+)?(?:" + _PW_WORDS + r")\b")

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
    r"num[eé]ro\s+de\s+compte|n[uú]mero\s+de\s+cuenta|n[uú]mero\s+de\s+conta|cuenta|conta|aba)\b"
    r"(?:[ \t]*(?:is|are|:|=|#|nr\.?|no\.?|number|nummer|ist|est|es|op|naar)){0,3}[^\n\d\[A-Za-z]{0,20}((?:[A-Za-z]{2}\d{2}(?:[ \-.]?[A-Za-z0-9]{2,4}){2,8}|\d[\d \-./]{4,28}\d))")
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
    r"driver'?s?\s+licen[cs]e|rijbewijs\w*|my\s+social|reisepass|pasaporte|codice\s+fiscale|ni\s+number|nhs\s+number|personnummer|pesel|cpr(?:-nr\.?)?|"
    r"id\s+card(?:\s+no\.?)?|identiteitskaart)\b[^\n\d]{0,60}?([A-Za-z]?\d[\dA-Za-z\-. ]{5,22})")

_PEM = re.compile(r"-----BEGIN [A-Z ]{0,40}?(?:PRIVATE KEY|CERTIFICATE)[A-Z ]{0,40}-----.*?(?:-----END [A-Z ]{0,60}-----|\Z)", re.S)
_KEY_PREFIX = re.compile(
    r"\b(?:sk|pk|rk)[-_][A-Za-z0-9_\-]{10,}|\b(?:xox[abp]|ghp|gho|ghs|github_pat|AKIA|ASIA|AIza)[A-Za-z0-9_\-]{12,}|\b(?:glpat|dop_v1|npm|shpat|sq0csp|rk_live|sk_live)[-_][A-Za-z0-9_\-]{10,}|\bSG\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}|\beyJ[A-Za-z0-9_\-]{8,}(?:\.[A-Za-z0-9_\-]+)*")
_BEARER = re.compile(r"\b(?:Bearer|bearer|BEARER|Basic|BASIC)\s+[A-Za-z0-9._\-+/=]{6,}")
_KEY_LABEL = re.compile(
    r"(?i)\b(?:" + _KEY_WORDS + r")\b[ \t]*[:=][ \t]*(?=\S)(?!\[removed:)(\"[^\"\n]{1,200}\"|'[^'\n]{1,200}'|[^\s,;]{3,200})")
_KEY_AWS = re.compile(r"(?i)\b(?:" + _KEY_WORDS + r")\b[ \t]+(?=\S)(?!\[removed:)([A-Za-z0-9/+=_\-]{16,200})(?![\w/+=-])")
_HEX = re.compile(r"\b[0-9a-fA-F]{20,}\b")
_LONG_TOKEN = re.compile(r"(?<![\w/])[A-Za-z0-9_\-]{28,}(?![\w])")
_LONG_B64 = re.compile(r"(?<![\w/+=])[A-Za-z0-9+/=_\-]{30,}(?![\w/+=])")

_URL = re.compile(
    r"(?i)\b[a-z][a-z0-9+.\-]{1,20}://[^\s<>\")\]]+|\bwww\.[^\s<>\")\]]+|"
    r"\b[a-z0-9][a-z0-9-]{0,62}+(?:\.[a-z0-9-]{1,63}+){1,5}+/[^\s<>\")\]]*")
_QUERY_SECRET = re.compile(r"[?&;#][^&#\s]{1,40}=|[?#][^\s=/]{6,}")
_USERINFO = re.compile(r"(?i)^(?:[a-z][a-z0-9+.\-]*://)?[^/\s@:]+:[^/\s@]+@")
_PATH_TOKEN = re.compile(r"/[A-Za-z0-9_\-]{8,}(?=[/?#]|$)")
_PATH_SHARE = re.compile(
    r"(?i)/(?:s|u|j|d|i|r|t|p|invite|reset|verify|confirm|confirmation|unsubscribe|activate|"
    r"accept|share|shared|view|download|files?|login|auth|magic|redeem|claim|pay|invoice)/[^/?#\s]{4,}")


def _random_segment(url: str) -> bool:
    """A path piece that looks like an id: CamelCase noise or a meeting-room code."""
    path = re.sub(r"(?i)^[a-z][a-z0-9+.\-]*://[^/]*", "", url).split("?")[0].split("#")[0]
    for seg in path.split("/"):
        if re.fullmatch(r"[a-z]{3,4}-[a-z]{3,4}-[a-z]{3,4}", seg):
            return True
        if len(seg) >= 8 and sum(c.isupper() for c in seg) >= 2 and sum(c.islower() for c in seg) >= 2:
            return True
    return False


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
    return bool(re.search(r"\d", s)) and bool(re.search(r"[^\W\d_]", s))


_SPACES = re.compile("[\u00a0\u1680\u2000-\u200a\u202f\u205f\u3000]")
_DASHES = re.compile("[\u2010-\u2015\u2212\ufe58\ufe63\uff0d]")
_INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad\u202a-\u202e]")
# A very long run of spaces or tabs is cut to 40: the password patterns look past the blanks again from every place a
# value might end, so 100,000 blanks cost seconds. 40 is more than any pattern counts (the largest is 10).
_LONG_BLANKS = re.compile(r"([ \t]{40})[ \t]+")


def _normalize(text: str) -> str:
    """Same text a person reads: CRLF as newlines, no invisible characters, plain
    spaces, and a size cap (so no pattern can be made slow)."""
    text = (text or "")[:MAX_INPUT]
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _INVISIBLE.sub("", text)
    return _LONG_BLANKS.sub(r"\1", _DASHES.sub("-", _SPACES.sub(" ", text)))


def redact(text: str):
    """Return (clean_text, {kind: count})."""
    counts = {}
    if not text:
        return "", counts
    text = text[:MAX_INPUT].replace(" ", " ").replace(" ", " ").replace(" ", " ")
    text = _LONG_BLANKS.sub(r"\1", text)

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
        """A link survives only as a bare web address (no path, query or login)."""
        u = url.rstrip(".,;:!?)>\"'*")
        bare = re.fullmatch(r"(?i)(?:[a-z][a-z0-9+.\-]*://)?(?:www\.)?[a-z0-9.-]+\.[a-z]{2,}/?", u)
        return bare is None
    apply("link", _URL, check=link_ok)

    apply("key", _PEM)
    apply("key", _BEARER, check=lambda t: (lambda v: re.search(r"[\d.+/=]", v) is not None or len(v) >= 20)(t.split(None, 1)[1]))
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
    apply("code", _CODE_LIST)
    apply("code", _CODE_USE, 1)
    apply("code", _CODE_IS_YOUR, 1)
    apply("code", _CODE_LABEL_ALNUM, 1)
    apply("code", _CODE_LABEL, 1)
    apply("key", _HEX, check=_mixed)
    apply("key", _LONG_B64, check=lambda t: _mixed(t) and re.search(r"[A-Z]", t) is not None
          and re.search(r"[a-z]", t) is not None)
    text = _general_scrub(text, counts)
    return text, counts


_TAG_RE = re.compile(r"\[removed: [a-zA-Z ]{1,30}\]")
_NUMBER_RUN = re.compile(r"(?<![^\W_])\d(?:[\d ./,\-]{2,}\d)(?![^\W_])|(?<![^\W_])\d{4,}(?![^\W_])")
_MIXED_RUN = re.compile(r"(?<![^\W_])[^\W_]{5,}(?![^\W_])")
_GROUPS = re.compile(r"(?<![^\W_])(?:[^\W_]{3,5}[ -]){2,5}[^\W_]{3,5}(?![^\W_])")
_LABEL_VALUE = re.compile(r"(?m)[:=][ \t]{0,3}([^\W_]{3,12})(?=[ \t]{0,3}(?:[.,;]|$))")
_CAMEL_NOISE = re.compile(r"(?<![^\W_])(?=[A-Za-z]*[a-z])(?=[A-Za-z]*[A-Z])[A-Za-z0-9]{24,}(?![^\W_])")
_SYMBOL_TOKEN = re.compile(r"(?<!\S)[^\s@]{6,60}(?!\S)")


def _general_scrub(text, counts):
    """Whatever the wording: long numbers, letter+digit tokens and random-looking
    strings are removed. Secrets rarely look like prose; prose rarely looks like
    a secret. Dates, prices and phone numbers go too, a small price for safety."""
    def bump(kind):
        counts[kind] = counts.get(kind, 0) + 1

    def number(m):
        if len(re.sub(r"\D", "", m.group(0))) < 4:
            return m.group(0)
        bump("code")
        return f"[removed: {KINDS['code'][0]}]"

    def mixed(m):
        t = m.group(0)
        if not _mixed(t):
            return t
        bump("code")
        return f"[removed: {KINDS['code'][0]}]"

    def symbols(m):
        t = m.group(0)
        if (_TAG_RE.search(t) or "://" in t or "." in t and "/" not in t and t.count(".") >= 1
                and re.fullmatch(r"[\w.\-]+", t)):
            return t
        if (re.search(r"\d", t) and re.search(r"[A-Za-z]", t) and re.search(r"[!-/:-@\[-`{-~]", t)
                and not re.fullmatch(r"[\d:.,/\-+]+", t)):
            bump("code")
            return f"[removed: {KINDS['code'][0]}]"
        return t

    def groups(m):
        return mixed_whole(m.group(0))

    def mixed_whole(t):
        if _mixed(re.sub(r"[ -]", "", t)):
            bump("code")
            return f"[removed: {KINDS['code'][0]}]"
        return t

    def label_value(m):
        v = m.group(1)
        if not _mixed(v):
            return m.group(0)
        bump("code")
        return m.group(0).replace(v, f"[removed: {KINDS['code'][0]}]")

    def camel(m):
        t = m.group(0)
        transitions = sum(1 for a, b in zip(t, t[1:]) if a.islower() and b.isupper())
        if transitions < 5:
            return t
        bump("key")
        return f"[removed: {KINDS['key'][0]}]"

    parts = _TAG_RE.split(text)
    tags = _TAG_RE.findall(text)
    out = []
    for i, part in enumerate(parts):
        part = _NUMBER_RUN.sub(number, part)
        part = _GROUPS.sub(groups, part)
        part = _LABEL_VALUE.sub(label_value, part)
        part = _CAMEL_NOISE.sub(camel, part)
        part = _MIXED_RUN.sub(mixed, part)
        part = _SYMBOL_TOKEN.sub(symbols, part)
        out.append(part)
        if i < len(tags):
            out.append(tags[i])
    return "".join(out)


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
  (?<![^\W_])(?:
    pass(?:words?|wd|code|codes|phrases?|wort|wörter|woord)
    | pwd | pw | ww | p/w | paswoord | passord | lösenord | hasło | haslo | geheimzahl
    | wachtwoord(?:en)? | kennwort | zugangsdaten | inloggegevens | identifiants | login\s+details
    | contrase(?:ñ|n)as? | senha | palavra[\s-]passe | mot\s+de\s+passe | mdp
    | pin\s?code | pincode | pin(?=[ \t]*[:=\#]|[ \t]*\d{3})
    | otp | 2fa | mtan | tan(?=\s*[:=]|\s+(?:lautet|is|ist)\b) | mfa(?=\s*[:=]|\s+code)
    | cvv | cvc | csc | security\s+(?:number|code)
    | seed\s+phrase | recovery\s+phrase | secret\s+phrase | private\s+key
    | secret[\s_-]?key | secret(?=\s*[:=]) | client[\s_-]?secret
    | (?:api|access)[\s_-]?keys? | api-schl\w+
    | (?:access|api|auth|bearer|csrf|reset|refresh|session|login)[\s_-]?tokens? | token(?=\s*[:=])
    | token\s+is\s+\S*\d
    | (?:login|account|your|my|jouw|je|uw)\s+credentials | credentials\s*(?:are|is|[:=])
    | (?:verification|verificatie|verificaci[oó]n|verifica[cç][aã]o|v[eé]rification|security|confirmation|
         bevestigings|best[aä]tigungs|sicherheits|login|sign[\s-]?in|access|one[\s-]?time|reset|recovery|backup|
         activation|authentication|auth|inlog|toegangs|authenticatie|2[\s-]?step|two[\s-]?factor|zugangs)
      [\s-]?(?:codes?|kode|c[oó]digo|codice)
    | c[oó]digo\s+de\s+(?:verific|segur|acceso|acesso)\w* | c[oó]digo(?=\s*[:=]|\s+(?:es|é)\b)
    | clave(?=\s*[:=]|\s+(?:es|de\s+acceso)\b) | code\s+de\s+(?:v[eé]rification|s[eé]curit[eé]|confirmation|connexion|acc[eè]s)
    | (?:your|my|je|uw|tu|su|seu|votre|ihr|jouw|mijn|dein|din|twój|il\s+tuo)\s+(?!(?:zip|postal|post|area|country|dress|promo|discount|bar)\b)(?:[\w-]+\s+)?(?:code|kode|codice|kod)
    | (?:license|licence|product|activation|licentie)[\s-]?(?:key|code)
    | pass(?=[ \t]*[:=]) | key(?=[ \t]*[:=]) | key\s+is\s+\S*\d
    | wi-?fi(?=\s*[:=]) | wpa2?(?=\s*[:=]) | log\s?in\s+with | kod(?=\s*[:=]) | codice(?=\s+(?:è|e)\b)
  )(?![^\W_])""")

_GATE_MORE = re.compile(r"""(?ix)
    (?<![^\W_])(?:cv[vc]2?|cvn|kartenpr\wfnummer|cryptogramme|codice\s+di\s+sicurezza|sec(?:urity)?\s*(?:code|no\.?)|sec\s+\d{3}\b|
      (?:three|3)\s+digits?\s+(?:on|at)|mnemonic|wallet\s+(?:backup|recovery|seed)|backup\s+phrase|keyphrase|
      recovery\s+words|seed\s+words|\d{1,2}\s+words\s*(?:are|is|:)|
      пароль|парол\w*|salasana|şifre|sifre|jelszó|jelszo|heslo|密码|密碼|パスワード|비밀번호|كلمة\s+(?:السر|المرور)|κωδικ\w+|
      clave\s+\w+\s*[:=])
    | [a-z](?-i:Password|Passwd|Pwd|Secret|Token|ApiKey|Key)\s*[:=]
    | (?:user\s?name|gebruikersnaam|benutzername|nom\s+d'utilisateur|usuario|utilisateur)(?=\s*[:=\n])
    | log\s+in\s+as | sign\s+in\s+with | inlog\w*(?=\s*[:=]) | login(?=\s*[:=/]) | ssid | wlan(?=\s*[:=])
    | wi-?fi[\s-]*(?:password|key|sleutel|wachtwoord|code|[:=])| netzwerkschl\w+ | network\s+key | wifi-sleutel | wi-?fi\s+(?:here\s+)?is | -u\s+\S+:\S+ | on\s+the\s+back
    | achterkant | au\s+dos | prüf(?:ziffer|nummer) | controlegetal | back\s+of\s+the\s+card
    | combination | combinatie | toegang(?=\s*[:=]) | toegangs?\s?code | alarm(?=\s*[:=])
    | (?m:^[ \t]*(?:secret|token|key|password|wachtwoord|passwort|code|pin)[ \t]*$)
    | (?:code|pin|pass)\b[^.!?\n]{0,40}?(?:\bis\b|lautet|\best\b|\bes\b|\bé\b|\bär\b|:|=)\s*\W{0,2}(?-i:[A-Z0-9][A-Z0-9-]{2,}|\d)
  """)


_CODE_CONTEXT = re.compile(
    r"(?is)\b(?:code|codes|kode)\b[^.!?\n]{0,60}?\b(?:sign[ -]?in|log[ -]?in|login|expires?|"
    r"do not share|don't share|inloggen|aanmelden|valid for|geldig)\b|"
    r"\b(?:sign[ -]?in|log[ -]?in|inloggen|expires?)\b[^.!?\n]{0,60}?\b(?:code|codes|kode)\b")


def looks_private(text: str) -> bool:
    """True when the text mentions passwords, codes, PINs, tokens, keys or the like."""
    t = _normalize(text)
    return (_GATE.search(t) is not None or _GATE_MORE.search(t) is not None
            or _CODE_CONTEXT.search(t) is not None)
