"""JSON behind the carbon-copy views (/m/). Reads through TenantScope only; no content is logged."""

from . import classify, conversations

# Colours for the bucket dots and headings (the Mac page's palette), and its bucket notes.
NEEDS = {"id": "needsyou", "name": "Needs you", "color": "#7cc4ff",
         "note": "A person wrote last and you have not answered. Longest wait first."}
PILE_STYLE = {
    "people": ("#9bd6a3", "Mail from people that does not wait on a reply."),
    "money": ("#f0c36d", "Invoices, receipts, payments and bank mail."),
    "security": ("#ff8f8f", "Sign-in alerts and security notices."),
    "events": ("#c3a6ff", "Invitations, bookings and events."),
    "newsletters": ("#9aa4b2", "Lists and newsletters. Nothing here needs a reply."),
    "other": ("#b8b8bd", "Everything else."),
}
INITIALS_MAX = 2


def initials(name):
    parts = [p for p in (name or "").replace("@", " ").replace(".", " ").split() if p]
    return "".join(p[0] for p in parts[:INITIALS_MAX]).upper() or "?"


def digest_json(scope, data, boxes):
    """`data` is today.build_today(...) (or the empty shape when there are no mailboxes)."""
    pool = scope.messages("inbox") + scope.messages("sent") if boxes else []
    own = {m.username.lower() for m in boxes if "@" in m.username}
    own |= {m.from_addr.lower() for m in pool if m.direction == "sent" and m.from_addr}
    keys = conversations.thread_keys(pool, own) if pool else {}
    cids = scope.contact_ids_by_email() if boxes and not scope.user.is_demo else {}

    def row(r, back=False):
        name = r.from_name or r.from_addr
        return {"id": r.message_id, "thread": keys.get(r.message_id, f"msg{r.message_id}"),
                "from": name, "initials": initials(name), "mailbox": r.mailbox_label,
                "subject": r.subject, "preview": r.preview, "unread": bool(r.unread),
                "waiting": r.waiting, "back": back,
                "contact_id": cids.get((r.from_addr or "").lower()),
                "date": r.date.isoformat() if r.date else ""}

    need = [row(r) for r in data["waiting"]] + [row(r, True) for r in data["back"]]
    buckets = [dict(NEEDS, items=need)]
    for key, name in classify.PILES.items():
        color, note = PILE_STYLE[key]
        buckets.append({"id": key, "name": name, "color": color, "note": note,
                        "items": [row(r) for r in data.get("pile_rows", {}).get(key, [])]})
    return {"demo": bool(scope.user.is_demo), "mailboxes": len(boxes), "later": data["later"], "summary": data["summary"],
            "buckets": buckets,
            "waiting": [b for b in need if not b["back"]],
            "back": [b for b in need if b["back"]],
            "piles": [{"key": b["id"], "name": b["name"], "count": len(b["items"])} for b in buckets[1:]]}
