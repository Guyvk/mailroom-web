"""AI sorting (slice 62): what is asked, and how the answer is read. Pure functions, no database, no mailbox,
no logging. Only mail that would land in the catch-all is ever asked about; what leaves is the sender address,
the subject and the stored preview (at most 200 characters), each cleaned by redact.py first, plus the names and
notes of the user's own categories. The answer must be one of those names or "none": anything else is none."""

from . import categories as cat_mod
from .ai import SORT_SYSTEM
from .redact import _normalize, looks_private, redact

BATCH = 20            # messages asked about per sync
DAILY_CAP = 100       # per user per UTC day, whichever AI
PAUSE_MINUTES = 30    # after a provider failure: no new questions for this long (no retry storm)
SUBJECT_MAX, PREVIEW_MAX = 300, 200
SORT_TIMEOUT = 10     # seconds for one provider call while sorting (the worker loop must never stall)
SWEEP_BUDGET = 60     # seconds of AI sorting per worker sweep, all users together
BREAKER_FAILS = 3     # consecutive provider failures (any users) that pause all AI sorting ...
BREAKER_MINUTES = 10  # ... for this long


class Breaker:
    """Process-wide: after BREAKER_FAILS failures in a row, across users, nobody is asked for BREAKER_MINUTES."""

    def __init__(self):
        self.fails, self.until = 0, None

    def open(self, now):
        return self.until is not None and now < self.until

    def ok(self):
        self.fails = 0

    def failed(self, now):
        from datetime import timedelta
        self.fails += 1
        if self.fails >= BREAKER_FAILS:
            self.until, self.fails = now + timedelta(minutes=BREAKER_MINUTES), 0


BREAKER = Breaker()


def _clean(text):
    """Redacted text, or None when it must not be sent at all (fails closed)."""
    t = _normalize(text or "")
    if looks_private(t):
        return None
    out, counts = redact(t)
    if counts.get("card"):
        return None
    return out.strip()


def not_offered(categories):
    """(left out, offered without their note): category names only, for Settings. Redaction can change a name or
    a note (digits, codes, private-looking words); such a name is never sent, such a note is sent as nothing."""
    offered = {c.id: note for c, _, note in options(categories)}
    shown = [c for c in categories if c.kind == "normal" and not c.hidden]
    return ([c.name for c in shown if c.id not in offered],
            [c.name for c in shown if c.id in offered and (c.note or "").strip() and not offered[c.id]])


def options(categories):
    """[(category, name_sent, note_sent)] for the categories the AI may choose: normal, shown, and whose name
    and note survive redaction untouched (a private-looking name is left out rather than sent)."""
    out, seen = [], set()
    for c in categories:
        if c.kind != "normal" or c.hidden:
            continue
        name = _clean(c.name)
        key = cat_mod.norm(name or "")
        if not name or name != c.name.strip() or key in seen or key == "none":
            continue
        note = _clean(c.note) or ""
        if note != (c.note or "").strip():
            note = ""
        seen.add(key)
        out.append((c, name, note))
    return out


def build_request(addr, subject, preview, opts):
    """(system, user_text), or None when the message looks private (never sent)."""
    a, s, p = _clean(addr), _clean(subject), _clean(preview)
    if a is None or s is None or p is None or looks_private(f"{subject or ''}\n{preview or ''}"):
        return None
    lines = ["Categories:"]
    for _, name, note in opts:
        lines.append(f"- {name}" + (f": {note}" if note else ""))
    lines += ["", "Email:", f"From: {a[:320]}", f"Subject: {s[:SUBJECT_MAX]}", f"Text: {p[:PREVIEW_MAX]}", "",
              "Answer with one category name from the list, or none."]
    return SORT_SYSTEM, "\n".join(lines)


def parse_answer(answer, opts):
    """The category the answer names, or None. Strict: the whole answer (spaces trimmed, any case) must be a name."""
    if not isinstance(answer, str) or not answer.strip() or len(answer) > 200:
        return None
    key = cat_mod.norm(answer)
    for c, name, _ in opts:
        if cat_mod.norm(name) == key:
            return c
    return None
