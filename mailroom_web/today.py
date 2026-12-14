"""The Today screen: who is waiting on you, what came back, and one quiet line
for everything else. Pure functions over the tenant scope; no content is logged.
"""

from datetime import datetime, timedelta, timezone

from . import classify, conversations, digest


RETURN_HOUR = 7          # the Mac's REMIND_HOUR: a reminder comes back at 07:00, before the day's first fetch


def is_back(remind_on: datetime, now: datetime, tz_name: str = "UTC") -> bool:
    """True once the chosen day has reached 07:00 in the user's own time zone."""
    from .datefmt import zone
    zi = zone(tz_name)
    d = remind_on.date()
    return now.astimezone(zi) >= datetime(d.year, d.month, d.day, RETURN_HOUR, tzinfo=zi)


def later_dates(now: datetime, tz_name: str = "UTC"):
    """The quick choices for "Later": tomorrow and next week (Monday), by the calendar day in the user's own
    zone, stored as that date at 00:00 UTC (a plain calendar day, as the date box gives)."""
    from .datefmt import zone
    local = now.astimezone(zone(tz_name)).date()
    today = datetime(local.year, local.month, local.day, tzinfo=timezone.utc)
    tomorrow = today + timedelta(days=1)
    next_week = today + timedelta(days=7 - today.weekday())
    return {"tomorrow": tomorrow, "nextweek": next_week}


def when_words(iso: str, today_iso: str) -> str:
    """The Mac's whenText: today, tomorrow, 1 day overdue, N days overdue, in N days (plain calendar days)."""
    try:
        n = (datetime.strptime(iso[:10], "%Y-%m-%d") - datetime.strptime(today_iso[:10], "%Y-%m-%d")).days
    except ValueError:
        return ""
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    if n == -1:
        return "1 day overdue"
    return f"{-n} days overdue" if n < 0 else f"in {n} days"


def reminder_lists(scope, now: datetime, tz_name: str = "UTC") -> dict:
    """What Settings > Reminders lists, the Mac's way: dates put on people, mail put off and still waiting, and mail
    that has already come back. Plain values only (headers, no mail text)."""
    from .datefmt import DAYS, MONTHS, zone
    zi = zone(tz_name)
    local = now.astimezone(zi).date()
    today_iso = local.isoformat()
    waiting, landed = [], []
    for rem, m in scope.later_reminders():
        day = rem.remind_on.date().isoformat()
        row = {"id": rem.id, "mid": m.id, "subject": m.subject or "(no subject)", "sender": m.from_addr or "", "date": day,
               "at": rem.created_at.astimezone(zi).date().isoformat(), "words": when_words(day, today_iso)}
        (landed if is_back(rem.remind_on, now, tz_name) else waiting).append(row)
    landed.reverse()                                   # the most recent to land, first
    sent = scope.last_sent_to_contacts()
    people = []
    for c in scope.follow_up_contacts():
        day = (c.follow_up or "").split(" ", 1)[0]
        m = sent.get(c.id)
        title = "Nothing in the archive was ever sent to this address"
        if m is not None:
            when = (m.date or m.fetched_at).astimezone(zi)
            title = (f"Open the last mail you sent them \u2014 {DAYS[when.weekday()]} {when.day} {MONTHS[when.month - 1]}, "
                     f"{when:%H:%M}" + (f", {m.subject}" if m.subject else ""))
        people.append({"id": c.id, "name": c.name or c.email or c.org_name or "(unnamed contact)", "company": c.org_name or "",
                       "date": day, "words": when_words(day, today_iso), "due": bool(day) and day <= today_iso,
                       "sent_id": m.id if m is not None else 0, "title": title})
    return {"waiting": waiting, "landed": landed, "people": people, "badge": f"{len(people) + len(waiting)} waiting"}


def parse_later(choice: str, date_text: str, now: datetime, tz_name: str = "UTC", restore: bool = False):
    """Return the day to come back on, or None if the choice is not valid. `restore` (Undo of a cleared reminder)
    also accepts a day that has already come, up to a year back, so the reminder returns exactly as it was."""
    quick = later_dates(now, tz_name)
    if choice in quick:
        return quick[choice]
    if choice == "date":
        try:
            d = datetime.strptime((date_text or "").strip(), "%Y-%m-%d")
        except ValueError:
            return None
        d = d.replace(tzinfo=timezone.utc)
        # Today can still be picked before 07:00, as on the Mac (remindGone).
        floor = now - timedelta(days=400) if restore else (
            quick["tomorrow"] - timedelta(days=1) if not is_back(d, now, tz_name) else quick["tomorrow"])
        if d < floor or d > now + timedelta(days=366):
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
            if not is_back(rem.remind_on, now, tz_name or scope.user.timezone):
                r.reminder_id, r.remind_date, r.remind_at = rem.id, rem.remind_on.date().isoformat(), rem.created_at.date().isoformat()
                later += 1
                later_rows.append(r)
                continue
            r.reminder_id, r.remind_date, r.remind_at = rem.id, rem.remind_on.date().isoformat(), rem.created_at.date().isoformat()
            back.append(r)
            continue
        if r.days > waiting_days and (r.from_addr or '').lower() not in vip:
            continue                    # too old, and not a postponed one
        waiting.append(r)
    piles = {}
    # Handled and Remind me work on every row, not only Needs you (parity fix 6): a conversation marked
    # handled leaves the piles, and a reminded one waits out of sight and comes back in its own pile.
    rules_conv = scope.handled_marks()
    pile_keys = scope.thread_keys_all() if (reminders or rules_conv) and data["recent"] else {}
    handled_rows = []
    msgs = {m.id: m for m in scope.messages("inbox")} if rules_conv else {}
    corr = scope.correspondents() if rules_conv else {}
    for r in data["recent"]:
        key = pile_keys.get(r.message_id, "")
        if key and key in rules_conv and conversations.handled(rules_conv, key, msgs[r.message_id]):
            # Handled: out of every count, but kept to be found by search and shown struck through (the Mac's rows).
            r.done = True
            a = (r.from_addr or "").lower()
            mine = not r.bulk and classify.is_correspondent(a, corr.get(a, 0))
            r.pile = "needsyou" if mine else pile_of_row(r, sorter)
            handled_rows.append(r)
            continue
        rem = reminders.get(key) if key else None
        if rem is not None and rem.message_id == r.message_id:
            if not is_back(rem.remind_on, now, tz_name or scope.user.timezone):
                r.reminder_id, r.remind_date, r.remind_at = rem.id, rem.remind_on.date().isoformat(), rem.created_at.date().isoformat()
                later += 1
                later_rows.append(r)
                continue
            r.reminder_id, r.remind_date, r.remind_at = rem.id, rem.remind_on.date().isoformat(), rem.created_at.date().isoformat()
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
            "pile_rows": piles, "handled_rows": handled_rows,
            "counts": counts, "summary": summary_text({b: n for b, n in counts.items() if b in names}, names)}
