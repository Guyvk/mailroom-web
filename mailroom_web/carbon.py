"""JSON behind the carbon-copy views (/m/). Reads through TenantScope only; no content is logged."""

from . import classify, conversations, digest

# Bucket names, colours and notes are the Mac page's (same words); the ids stay this app's piles.
NEEDS = {"id": "needsyou", "name": "Needs you", "color": "#00e599",
         "note": "Not list mail, and from an address you have written to before \u2014 or a thread you named by hand."}
PILE_STYLE = {
    "money": ("Money & admin", "#f5c563", "The subject or body mentions a payment, an invoice, or a tax or benefits body."),
    "security": ("Security & account alerts", "#a78bfa", "Logins, two-factor changes and account alerts, matched ahead of money so a card warning lands here rather than there."),
    "events": ("Events & invitations", "#6366f1", "An invitation, or mail from an event platform \u2014 everything here has a date that expires."),
    "people": ("People", "#94a3b8", "Mail from people that does not wait on a reply."),
    "newsletters": ("Newsletters & reading", "#86efac", "A subscribed newsletter, or list mail the sender declared with no better home to go to."),
    "other": ("Not classified", "#6b7280", "No rule matched and the sender declared nothing, listed so the gap is visible rather than hidden in a wrong pile."),
}
# The Mac page also has "Music industry" and "Product & service mail". They are rules written for the Mac
# owner's own mail (record labels, one product's service mail); this app has no classifier for them, so there
# is no pile to put mail in and they are left out rather than shown empty. Mac "Not classified" is this app's
# "other" pile; mail the Mac sorts into those two buckets lands in People, Newsletters or Not classified here.
PILE_ORDER = ("money", "security", "events", "people", "newsletters", "other")
INITIALS_MAX = 2


def initials(name):
    parts = [p for p in (name or "").replace("@", " ").replace(".", " ").split() if p]
    return "".join(p[0] for p in parts[:INITIALS_MAX]).upper() or "?"


def _stamp(d):
    return (d.strftime("%Y-%m-%d"), d.strftime("%H:%M")) if d else ("", "")


def digest_json(scope, data, boxes):
    """`data` is today.build_today(...) (or the empty shape when there are no mailboxes)."""
    pool = scope.messages("inbox") + scope.messages("sent") if boxes else []
    own = {m.username.lower() for m in boxes if "@" in m.username}
    own |= {m.from_addr.lower() for m in pool if m.direction == "sent" and m.from_addr}
    keys = conversations.thread_keys(pool, own) if pool else {}
    cids = scope.contact_ids_by_email() if boxes and not scope.user.is_demo else {}

    def row(r, back=False, needs=False):
        name = r.from_name or r.from_addr
        return {"id": r.message_id, "thread": keys.get(r.message_id, f"msg{r.message_id}"),
                "from": name, "initials": initials(name), "mailbox": r.mailbox_label,
                "subject": r.subject, "preview": r.preview, "unread": bool(r.unread),
                "waiting": r.waiting, "back": back, "needs": needs,
                "contact_id": cids.get((r.from_addr or "").lower()),
                "date": r.date.isoformat() if r.date else "",
                "day": _stamp(r.date)[0], "time": _stamp(r.date)[1],
                "bulk": bool(getattr(r, "bulk", False))}

    def newest(rows):
        return sorted(rows, key=lambda x: x["date"], reverse=True)       # the Mac lists newest first

    need_rows = [(r, False) for r in data["waiting"]] + [(r, True) for r in data["back"]]
    need = [row(r, back, True) for r, back in need_rows]
    # A thread folds on the Mac: bring the other stored messages of each waiting conversation along.
    have = {r["id"] for r in need}
    labels = {m.id: m.label for m in boxes}
    for r, back in need_rows:
        key = keys.get(r.message_id)
        for m in pool:
            if m.direction == "inbox" and m.id not in have and keys.get(m.id) == key and key:
                have.add(m.id)
                need.append(row(digest._row(m, labels, "people", ""), back, True))
    need = newest(need)
    buckets = [dict(NEEDS, items=need)]
    for key in PILE_ORDER:
        name, color, note = PILE_STYLE[key]
        buckets.append({"id": key, "name": name, "short": name.split(" & ")[0], "color": color, "note": note,
                        "items": newest([row(r) for r in data.get("pile_rows", {}).get(key, []) if r.message_id not in have])})
    buckets[0]["short"] = "Needs you"
    every = [r for b in buckets for r in b["items"]]
    return {"demo": bool(scope.user.is_demo), "mailboxes": len(boxes), "later": data["later"], "summary": data["summary"],
            "total": len(every), "accounts": len(boxes), "human": len([r for r in every if not r["bulk"]]),
            "buckets": buckets,
            "next_due": [{"id": p.id, "title": p.title, "next_step": p.next_step, "due": p.due}
                         for p in data.get("next_due", [])],
            "problems": [{"id": b.id, "label": b.label, "error": b.last_error} for b in boxes if b.last_error],
            "waiting": [b for b in need if not b["back"]],
            "back": [b for b in need if b["back"]],
            "piles": [{"key": b["id"], "name": b["name"], "count": len(b["items"])} for b in buckets[1:]]}
