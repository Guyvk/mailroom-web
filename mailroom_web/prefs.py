"""Your own words, tabs and rhythm (slice 46). Pure validation and defaults; no database, no logging.
Everything here only changes labels, order and timing in the user's own account: nothing touches a mailbox."""

import re

TABS = ("today", "crm", "pipeline", "settings")
TAB_DEFAULT_NAMES = {"today": "Digest", "crm": "CRM", "pipeline": "Pipeline", "settings": "Settings"}
WORD_KEYS = ("contacts", "contact", "projects", "project")
WORD_DEFAULTS = {"contacts": "Contacts", "contact": "Contact", "projects": "Projects", "project": "Project"}
LIMITS = {"word": 30, "vip": 50, "addr": 254}
KEYS = ("words", "tab_order", "tab_hidden", "start_tab", "waiting_days", "morning_days", "vip", "needs_mailboxes", "calendar_skips", "start", "second_language", "google_addresses")
START_STEPS = ("connect", "morning", "sets", "password")      # the Getting started list (a1), in this order
DEFAULTS = {"words": {}, "tab_order": list(TABS), "tab_hidden": [], "start_tab": "today",
            "waiting_days": None, "morning_days": [0, 1, 2, 3, 4], "vip": [], "needs_mailboxes": [], "calendar_skips": [], "second_language": ""}
_ADDR = re.compile(r"^[^@\s<>\"',;]+@[^@\s<>\"',;]+\.[^@\s<>\"',;]+$")


class PrefError(ValueError):
    pass


def _word(text):
    t = " ".join((text or "").split())
    if len(t) > LIMITS["word"]:
        raise PrefError("A word is at most 30 characters.")
    if any(c in t for c in "<>&\"'`\\") or any(ord(c) < 32 for c in t):
        raise PrefError("Words can't hold < > & or quote marks.")
    return t


def clean(data: dict) -> dict:
    """Validate a prefs dict; unknown keys are refused. Returns the normalised dict (defaults filled in)."""
    if not isinstance(data, dict):
        raise PrefError("bad preferences")
    unknown = set(data) - set(KEYS)
    if unknown:
        raise PrefError("unknown setting")
    out = {k: (list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v))
           for k, v in DEFAULTS.items()}
    if "words" in data:
        if not isinstance(data["words"], dict) or set(data["words"]) - set(WORD_KEYS):
            raise PrefError("unknown word")
        out["words"] = {k: w for k, v in data["words"].items() if (w := _word(v)) and w != WORD_DEFAULTS[k]}
    if "tab_order" in data:
        order = data["tab_order"]
        if not isinstance(order, list) or set(order) != set(TABS) or len(order) != len(TABS):
            raise PrefError("The tab order must list every tab once.")
        out["tab_order"] = order
    if "tab_hidden" in data:
        hidden = data["tab_hidden"]
        if not isinstance(hidden, list) or not set(hidden) <= set(TABS) or len(set(hidden)) != len(hidden):
            raise PrefError("unknown tab")
        if "settings" in hidden or "today" in hidden:
            raise PrefError("The Digest and Settings tabs always stay.")
        out["tab_hidden"] = hidden
    if "start_tab" in data:
        if data["start_tab"] not in TABS or data["start_tab"] in out["tab_hidden"] or data["start_tab"] == "settings":
            raise PrefError("Pick a visible tab to start on.")
        out["start_tab"] = data["start_tab"]
    if "waiting_days" in data:
        d = data["waiting_days"]
        if d is not None and (not isinstance(d, int) or isinstance(d, bool) or not 1 <= d <= 90):
            raise PrefError("Waiting days is a number from 1 to 90.")
        out["waiting_days"] = d
    if "morning_days" in data:
        md = data["morning_days"]
        if (not isinstance(md, list) or not all(isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 6 for x in md)
                or len(set(md)) != len(md)):
            raise PrefError("bad days")
        out["morning_days"] = sorted(md)
    if "vip" in data:
        v = data["vip"]
        if not isinstance(v, list) or len(v) > LIMITS["vip"]:
            raise PrefError("At most 50 VIP addresses.")
        seen = []
        for a in v:
            a = (a or "").strip().lower() if isinstance(a, str) else ""
            if len(a) > LIMITS["addr"] or not _ADDR.match(a):
                raise PrefError("That doesn't look like an email address.")
            if a not in seen:
                seen.append(a)
        out["vip"] = seen
    if "needs_mailboxes" in data:
        nm = data["needs_mailboxes"]
        if not isinstance(nm, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in nm):
            raise PrefError("bad mailboxes")
        out["needs_mailboxes"] = sorted(set(nm))
    if "calendar_skips" in data:      # "This is not an invitation" (the Mac's calendar_skips): "from:address", "domain:x.com", "message:12"
        cs = data["calendar_skips"]
        if (not isinstance(cs, list) or len(cs) > 500 or not all(isinstance(x, str) and len(x) <= 300
                                                                and x.partition(":")[0] in ("from", "domain", "message") and x.partition(":")[2] for x in cs)):
            raise PrefError("bad calendar skips")
        out["calendar_skips"] = list(dict.fromkeys(cs))
    if "start" in data:     # Getting started state (a1/a14/a15): only NEW accounts carry it, so an old account's prefs are unchanged
        st = data["start"]
        if not isinstance(st, dict) or set(st) - {"new", "closed", "skipped", "morning", "lean"}:
            raise PrefError("bad start state")
        out["start"] = {
            "new": bool(st.get("new")), "lean": bool(st.get("lean")), "closed": bool(st.get("closed")),
            "skipped": [x for x in START_STEPS if x in (st.get("skipped") or [])],
            "morning": st.get("morning") if st.get("morning") in ("yes", "no") else ""}
    if "google_addresses" in data:    # Gmail addresses the user confirmed at Google (googlemail.py)
        ga = data["google_addresses"]
        if not isinstance(ga, list) or len(ga) > 10 or not all(isinstance(a, str) and len(a) <= LIMITS["addr"] for a in ga):
            raise PrefError("bad addresses")
        out["google_addresses"] = [a for a in ga if _ADDR.match(a)]
    if "second_language" in data:    # simple start b7: the reply box's language switch (and Dutch openings) for a lean account
        if data["second_language"] not in ("", "nl"):
            raise PrefError("unknown language")
        out["second_language"] = data["second_language"]
    return out


def word(prefs: dict, key: str) -> str:
    return prefs.get("words", {}).get(key) or WORD_DEFAULTS[key]


def tabs(prefs: dict, is_demo=False):
    """[(key, label)] visible tabs in the user's order."""
    out = []
    for k in prefs["tab_order"]:
        if k in prefs["tab_hidden"]:
            continue
        label = {"crm": word(prefs, "contacts"), "pipeline": word(prefs, "projects")}.get(k) or TAB_DEFAULT_NAMES[k]
        if k == "crm" and word(prefs, "contacts") == "Contacts":
            label = TAB_DEFAULT_NAMES["crm"]
        if k == "pipeline" and word(prefs, "projects") == "Projects":
            label = TAB_DEFAULT_NAMES["pipeline"]
        out.append((k, label))
    return out
