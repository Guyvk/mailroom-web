"""JSON behind the carbon-copy views (/m/). Reads through TenantScope only; no content is logged."""

from . import categories as cat_mod, conversations, digest, providers

# Buckets are the user's own categories (slice 43). The starter set carries the Mac page's names, colours and notes;
# the ids of the starter ones stay the app's old pile ids (money, people, ...), custom ones are c<id>.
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
    cids = scope.contact_ids_by_email() if boxes else {}
    by_id = {m.id: m for m in pool}
    fctx, filed_memo = (scope.filed_context(data) if pool and not scope.user.is_demo else None), {}

    def filed(mid):             # b13: "filed here because ...", worked out once per message with the rows
        if fctx is None or mid not in by_id:
            return None
        if mid not in filed_memo:
            filed_memo[mid] = scope.filed_for(by_id[mid], fctx)
        return filed_memo[mid]

    def row(r, back=False, needs=False):
        name = r.from_name or r.from_addr
        return {"id": r.message_id, "thread": keys.get(r.message_id, f"msg{r.message_id}"),
                "from": name, "initials": initials(name), "mailbox": r.mailbox_label,
                "subject": r.subject, "preview": r.preview, "unread": bool(r.unread),
                "waiting": r.waiting, "back": back, "needs": needs,
                "reminder_id": getattr(r, "reminder_id", 0), "remind_date": getattr(r, "remind_date", ""),
                "remind_at": getattr(r, "remind_at", ""), "email": r.from_addr or "",
                "contact_id": cids.get((r.from_addr or "").lower()),
                "date": r.date.isoformat() if r.date else "",
                "day": _stamp(r.date)[0], "time": _stamp(r.date)[1],
                "bulk": bool(getattr(r, "bulk", False)), "done": bool(getattr(r, "done", False)),
                "filed": filed(r.message_id)}

    def newest(rows):
        return sorted(rows, key=lambda x: x["date"], reverse=True)       # the Mac lists newest first

    marks = scope.handled_marks()
    need_rows = [(r, False) for r in data["waiting"]] + [(r, True) for r in data["back"]]
    need = [row(r, back, True) for r, back in need_rows]
    # A thread folds on the Mac: bring the other stored messages of each waiting conversation along.
    have = {r["id"] for r in need}
    labels = {m.id: m.label for m in boxes}
    inbox_by_key = {}                  # b12: one pass over the stored mail instead of one per waiting conversation
    for m in pool:
        if m.direction == "inbox" and keys.get(m.id):
            inbox_by_key.setdefault(keys[m.id], []).append(m)
    for r, back in need_rows:
        key = keys.get(r.message_id)
        for m in (inbox_by_key.get(key, ()) if key else ()):
            if m.id not in have and not conversations.handled(marks, key, m):
                have.add(m.id)
                need.append(row(digest._row(m, labels, "people", ""), back, True))
    handled_rows = data.get("handled_rows", [])
    need = newest(need + [row(r) for r in handled_rows if r.pile == "needsyou"])
    cats = scope.categories()
    first = next(c for c in cats if c.kind == "needs_you")
    buckets = [{"id": "needsyou", "name": first.name, "color": first.color, "note": cat_mod.shown_note(first.kind, first.note),
                "short": first.name.split(" & ")[0], "items": need}]
    hidden = 0
    for c in cats:
        if c.kind == "needs_you":
            continue
        b = cat_mod.bid(c)
        items = newest([row(r, back=bool(getattr(r, "reminder_id", 0))) for r in data.get("pile_rows", {}).get(b, []) if r.message_id not in have] + [row(r) for r in handled_rows if r.pile == b])
        if c.hidden:
            hidden += len([i for i in items if not i["done"]])
            continue
        buckets.append({"id": b, "name": c.name, "short": c.name.split(" & ")[0], "color": c.color,
                        "note": c.note, "items": items, "kind": c.kind})
    every = [r for b in buckets for r in b["items"]]
    return {"demo": bool(scope.user.is_demo), "mailboxes": len(boxes), "later": data["later"], "later_items": newest([row(r) for r in data.get("later_rows", [])]), "summary": data["summary"],
            "total": len(every), "accounts": len(boxes), "human": len([r for r in every if not r["bulk"]]),
            "buckets": buckets, "hidden_count": hidden, "calendar_skips": scope.prefs()["calendar_skips"],
            "checking": len([b for b in boxes if b.sync_requested]),     # a count only: mailboxes the worker has yet to read
            "stamp": scope.sync_stamp(),

            "next_due": [{"id": p.id, "title": p.title, "next_step": p.next_step, "due": p.due}
                         for p in data.get("next_due", [])],
            "problems": [{"id": b.id, "label": b.label, "error": providers.plain_sync_error(b.last_error, b.imap_host)} for b in boxes if b.last_error],
            "waiting": [b for b in need if not b["back"] and not b["done"]],
            "back": [b for b in need if b["back"] and not b["done"]],
            "piles": [{"key": b["id"], "name": b["name"], "count": len(b["items"])} for b in buckets[1:]]}
