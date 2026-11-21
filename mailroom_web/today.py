"""The Today screen: who is waiting on you, what came back, and one quiet line
for everything else. Pure functions over the tenant scope; no content is logged.
"""

from datetime import datetime, timedelta, timezone

from . import classify, conversations, digest


def later_dates(now: datetime, tz_name: str = "UTC"):
    """The quick choices for "Later": tomorrow and next week (Monday), by the calendar day in the user's own
    zone, stored as that date at 00:00 UTC (a plain calendar day, as the date box gives)."""
    from .datefmt import zone
    local = now.astimezone(zone(tz_name)).date()
    today = datetime(local.year, local.month, local.day, tzinfo=timezone.utc)
    tomorrow = today + timedelta(days=1)
    next_week = today + timedelta(days=7 - today.weekday())
    return {"tomorrow": tomorrow, "nextweek": next_week}


def parse_later(choice: str, date_text: str, now: datetime, tz_name: str = "UTC"):
    """Return the day to come back on, or None if the choice is not valid."""
    quick = later_dates(now, tz_name)
    if choice in quick:
        return quick[choice]
    if choice == "date":
        try:
            d = datetime.strptime((date_text or "").strip(), "%Y-%m-%d")
        except ValueError:
            return None
        d = d.replace(tzinfo=timezone.utc)
        if d < quick["tomorrow"] or d > now + timedelta(days=366):
            return None
        return d
    return None


def pile_of_row(row, sorter):
    """The bucket id (category) of a row: corrections, then the user's categories in order, then the catch-all."""
    return sorter.bucket_for(row)


def summary_text(counts, names=None):
    """"46 newsletters, 9 about money" from {pile: n}. Empty if nothing."""
    words = {
        "people": lambda n: f"{n} from people",
        "money": lambda n: f"{n} about money",
        "security": lambda n: f"{n} security alert{'' if n == 1 else 's'}",
        "events": lambda n: f"{n} about events",
        "newsletters": lambda n: f"{n} newsletter{'' if n == 1 else 's'}",
        "other": lambda n: f"{n} other",
    }
    order = ["newsletters", "money", "people", "security", "events", "other"]
    parts = [words[p](counts[p]) for p in order if counts.get(p)]
    if names:                      # the user's own categories: "3 in Clients"
        parts += [f"{counts[b]} in {n}" for b, n in names.items() if b not in words and counts.get(b)]
    return ", ".join(parts)


def _refile(r, sorter, piles):
    """True (and the row goes to its pile) when a correction files a returned reminder elsewhere."""
    b = sorter.correction_for(r)
    if b and b != "needsyou" and b in sorter.bids:
        r.pile = b
        piles.setdefault(b, []).append(r)
        return True
    return False


def build_today(scope, now: datetime, tz_name: str = ""):
    from .datefmt import zone
    local_today = now.astimezone(zone(tz_name or scope.user.timezone)).date()   # Later wakes at the start of its calendar day
    reminders = scope.reminders()
    # A conversation set to Later must not age out of view while it sleeps.
    data = digest.build_digest(scope, now, keep_keys=frozenset(reminders))
    prefs = scope.prefs()
    waiting_days, vip = prefs["waiting_days"] or scope.settings.waiting_days, set(prefs["vip"])
    sorter = scope.sorter()
    names = scope.bucket_names()
    waiting, back, later, later_rows = [], [], 0, []
    for r in data["waiting"]:
        rem = reminders.get(r.key)
        if rem is not None and rem.message_id == r.message_id:
            if rem.remind_on.date() > local_today:
                r.reminder_id = rem.id
                later += 1
                later_rows.append(r)
                continue
            r.reminder_id = rem.id
            back.append(r)
            continue
        if r.days > waiting_days and (r.from_addr or '').lower() not in vip:
            continue                    # too old, and not a postponed one
        waiting.append(r)
    piles = {}
    # Handled and Remind me work on every row, not only Needs you (parity fix 6): a conversation marked
    # handled leaves the piles, and a reminded one waits out of sight and comes back in its own pile.
    rules_conv = scope.conversation_rule_keys()
    pile_keys = scope.thread_keys_all() if (reminders or rules_conv) and data["recent"] else {}
    for r in data["recent"]:
        key = pile_keys.get(r.message_id, "")
        if key and key in rules_conv:
            continue
        rem = reminders.get(key) if key else None
        if rem is not None and rem.message_id == r.message_id:
            if rem.remind_on.date() > local_today:
                r.reminder_id = rem.id
                later += 1
                later_rows.append(r)
                continue
            r.reminder_id = rem.id
        r.pile = pile_of_row(r, sorter)
        piles.setdefault(r.pile, []).append(r)
    # A correction is a fact stated by the user and it outranks the waiting-on-you logic, as on the Mac: mail
    # filed somewhere else leaves Needs you, and mail filed in Needs you joins it.
    stay = []
    for r in waiting:
        b = sorter.correction_for(r)
        if b and b != "needsyou" and b in sorter.bids:
            r.pile = b
            piles.setdefault(b, []).append(r)
        else:
            stay.append(r)
    waiting = stay
    back = [r for r in back if not _refile(r, sorter, piles)]
    for b, rows in list(piles.items()):
        if b == "needsyou":                     # filed in Needs you by hand
            for r in rows:
                r.days = max(0, (now - r.date).days) if r.date else 0
                r.waiting = conversations.waiting_text(r.days)
                waiting.append(r)
            del piles[b]
    counts = {p: len(v) for p, v in piles.items()}
    return {"next_due": scope.next_steps_due(now), "waiting": waiting, "back": back, "later": later, "later_rows": later_rows,
            "pile_rows": piles,
            "counts": counts, "summary": summary_text({b: n for b, n in counts.items() if b in names}, names)}
