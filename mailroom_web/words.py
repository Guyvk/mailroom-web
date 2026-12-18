"""Your own words everywhere (slice 64). Pure text functions: no database, no logging, no mailbox.

A user's words (Settings > Words, tabs and rhythm: contact/contacts, project/projects) replace the default words
in every piece of fixed interface text: templates, the page scripts and the plain error lines. One function
(`Rewriter.text`) does it for all three, so no screen has its own copy of the rule.

User data (names, subjects, notes) is never passed through it: templates rewrite only their own fixed text (not
`{{ values }}`), scripts only their string literals (never what the server sends them).
"""

import re

# Words that mean "a contact" / "a project" in the interface. The Mac page calls a project an "opportunity" and the
# board "Pipeline"; both follow the user's project words.
_WORD = re.compile(
    r"(?P<art>\b[Aa]n?\s+)?(?<![\w\-/.#@=])(?<!stay in )(?P<w>contacts?|opportunit(?:y|ies)|projects?|pipeline|crm)(?![\w\-@]|\.\w)",
    re.IGNORECASE)
# "the CRM" names a place; the user's own plural word takes no article there: "in the CRM" -> "in People".
_THE_CRM = re.compile(r"\b[Tt]he\s+(?=CRM(?![\w\-@]|\.\w))")
_QUOTES = "\"'"
_VOWELS = "aeiouAEIOU"


def _lead(text: str, like: str) -> str:
    """Give `text` the first-letter case of the matched word (Contact -> Person, contact -> person)."""
    if not text:
        return text
    if like[:1].isupper():
        return text[:1].upper() + text[1:]
    if text[1:2].isupper() or text.isupper():        # an acronym or a word with its own capitals stays as typed
        return text
    return text[:1].lower() + text[1:]


def _is_code_value(inner: str) -> bool:
    """One lower-case token (an id, a key, a path, a class name) is code, never wording."""
    return " " not in inner and "<" not in inner and not inner[:1].isupper()


class Rewriter:
    """Built once per request from the user's stored words; `text()` is the only entry point."""

    def __init__(self, words: dict | None = None):
        words = {k: v for k, v in (words or {}).items() if v}
        c1, cn, p1, pn = (words.get(k) for k in ("contact", "contacts", "project", "projects"))
        self.active = bool(words)
        if not self.active:
            return
        self.c1 = c1 or "contact"
        self.cn = cn or (c1 + "s" if c1 else "contacts")
        self.p1 = p1 or "opportunity"
        self.pn = pn or (p1 + "s" if p1 else "opportunities")
        # Only a word the user changed replaces its default; "CRM" and "Pipeline" follow the plural words.
        self.map = {}
        if c1 or cn:
            self.map.update({"contact": self.c1, "contacts": self.cn, "crm": self.cn})
        if p1 or pn:
            self.map.update({"project": self.p1, "opportunity": self.p1, "projects": self.pn,
                             "opportunities": self.pn, "pipeline": self.pn})

    def _sub(self, m: re.Match) -> str:
        key = m.group("w").lower()
        target = self.map.get(key)
        if target is None:
            return m.group(0)
        raw = m.group("w")
        s, e = m.span("w")
        src = m.string
        # a lone lower-case word between quotes is a code value (a key, a kind, a tab id), never wording
        if raw.islower() and s > 0 and e < len(src) and src[s - 1] in _QUOTES and src[e] == src[s - 1]:
            return m.group(0)
        if key == "crm" and raw.isupper():
            new = target[:1].upper() + target[1:]
        elif len(raw) > 1 and raw.isupper():
            new = target.upper() if not any(ch.isupper() for ch in target[1:]) else target
        else:
            new = _lead(target, raw)
        art = m.group("art")
        if art:
            an = new[:1] in _VOWELS
            first = art.strip()[0]
            art = (first + ("n" if an else "") + art[len(art.rstrip()):]) if first in "aA" else art
        return (art or "") + new

    def text(self, s: str) -> str:
        if not self.active or not s:
            return s
        if "crm" in self.map:
            s = _THE_CRM.sub("", s)
        return _WORD.sub(self._sub, s)

    def js(self, source: str) -> str:
        """Rewrite the string literals of a script (and nothing else: code, comments, regexes stay)."""
        if not self.active:
            return source
        out, i, n = [], 0, len(source)
        prev = ""                                   # last significant character, to tell a regex from a division
        while i < n:
            ch = source[i]
            two = source[i:i + 2]
            if two == "//":
                j = source.find("\n", i)
                j = n if j < 0 else j
                out.append(source[i:j]); i = j
            elif two == "/*":
                j = source.find("*/", i + 2)
                j = n if j < 0 else j + 2
                out.append(source[i:j]); i = j
            elif ch in _QUOTES:
                j = i + 1
                while j < n and source[j] != ch and source[j] != "\n":
                    j += 2 if source[j] == "\\" else 1
                inner = source[i + 1:j]
                if source.startswith("/*w*/", j + 1):       # marked in the source: a lone word that IS wording
                    inner = self._wording(inner)
                else:
                    inner = self._literal(inner, ch)
                out.append(ch + inner + (source[j] if j < n else ""))
                i, prev = j + 1, ch
            elif ch == "/" and prev in ("", "(", ",", "=", ":", "[", "!", "&", "|", "?", "{", "}", ";", "+", "-"):
                j, cls = i + 1, False
                while j < n and source[j] != "\n":
                    if source[j] == "\\":
                        j += 2; continue
                    if source[j] == "[":
                        cls = True
                    elif source[j] == "]":
                        cls = False
                    elif source[j] == "/" and not cls:
                        break
                    j += 1
                out.append(source[i:j + 1]); i, prev = j + 1, ")"
            else:
                out.append(ch)
                if not ch.isspace():
                    prev = ch
                i += 1
        return "".join(out)

    def _wording(self, inner: str) -> str:
        """A lone word the source marks with /*w*/: wording, not a key (plural(n, "contact"/*w*/, ...))."""
        target = self.map.get(inner.lower())
        return _lead(target, inner) if target else inner

    def lit(self, inner: str) -> str:
        return inner if _is_code_value(inner) else self.text(inner)

    def _literal(self, inner: str, quote: str) -> str:
        if _is_code_value(inner):
            return inner                            # one lower-case token: an id, a key, a path, a class name
        return self.text(inner)                     # words cannot hold quotes or backslashes (prefs._word)


# ---- Jinja: rewrite only the fixed text of a template, never a `{{ value }}` ----

from jinja2 import nodes  # noqa: E402
from jinja2.ext import Extension  # noqa: E402
from jinja2.lexer import Token  # noqa: E402

EXEMPT_PREFIXES = ("legal/", "admin", "checkin_stop", "unsubscribe", "demo", "login", "join", "link_sent",
                   "verify", "invite_only", "unlock", "deleted")


class WordsExtension(Extension):
    """Turns each piece of static template text that holds a default word into `{{ W("text") }}` at compile time.
    `W` is a template global that reads the request's Rewriter from the context (identity when none)."""

    def filter_stream(self, stream):
        name = stream.name or ""
        if name.startswith(EXEMPT_PREFIXES):
            yield from stream
            return
        in_block = False
        for tok in stream:
            if tok.type == "block_begin":
                in_block = True
            elif tok.type == "block_end":
                in_block = False
            if in_block and tok.type == "string" and not _is_code_value(tok.value) and _WORD.search(tok.value):
                ln = tok.lineno                     # fixed text inside a {% set %} or {% if %}: same rule, as a call
                yield Token(ln, "name", "L")
                yield Token(ln, "lparen", "(")
                yield tok
                yield Token(ln, "rparen", ")")
                continue
            if tok.type == "data" and _WORD.search(tok.value):
                ln = tok.lineno
                yield Token(ln, "variable_begin", "{{")
                yield Token(ln, "name", "W")
                yield Token(ln, "lparen", "(")
                yield Token(ln, "string", tok.value)
                yield Token(ln, "rparen", ")")
                yield Token(ln, "variable_end", "}}")
            else:
                yield tok
