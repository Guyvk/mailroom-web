"""Projects (slice 32): stages, outcomes and field cleaning. Pure helpers; the database
work is in tenant.py (TenantScope)."""

import re
import secrets
from datetime import datetime

STAGES = (("open", "Open"), ("talking", "Talking"), ("waiting", "Waiting on them"),
          ("active", "Active"), ("closed", "Closed"))
STAGE_KEYS = tuple(k for k, _ in STAGES)
STAGE_NAMES = dict(STAGES)
OUTCOMES = (("won", "Won"), ("lost", "Lost"), ("not_now", "Not now"))
OUTCOME_NAMES = dict(OUTCOMES)
EDITABLE = ("title", "contact_id", "org_name", "notes", "next_step", "due", "stage", "outcome",
            "rank", "archived", "deleted", "closed_at", "board_id", "discipline")
UNDO_KEEP_DAYS = 1


def new_key(prefix):
    """A stage ('s…', 9 characters) or outcome ('o…', 7 characters) key. The five fixed stages keep their old keys."""
    return prefix + secrets.token_hex(4 if prefix == "s" else 3)


def clean_due(text):
    text = (text or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        try:
            datetime.strptime(text, "%Y-%m-%d")
            return text
        except ValueError:
            pass
    return ""


def clean(form):
    """Validated values for the text fields present in `form`."""
    out = {}
    limits = {"title": 300, "org_name": 320, "next_step": 500, "notes": 10000}
    for f, n in limits.items():
        if f in form:
            v = (form[f] or "").replace("\r\n", "\n").strip()
            out[f] = (v if f == "notes" else " ".join(v.split()))[:n]
    if "due" in form:
        out["due"] = clean_due(form["due"])
    if "discipline" in form:
        out["discipline"] = " ".join((form["discipline"] or "").split())[:40]
    return out


def fix_outcome(stage, outcome):
    """An outcome only exists on a closed project."""
    if stage != "closed":
        return ""
    return outcome if outcome in OUTCOME_NAMES else ""
