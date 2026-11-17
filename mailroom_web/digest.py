"""The digest: who you owe a reply to, then everything else recent.

"Waiting on you" = an inbound message from a person you have sent mail to
before, with no later mail from you to that address or in that thread.
Everything is computed from stored messages across all of the user's
mailboxes.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import classify


@dataclass
class Row:
    message_id: int
    mailbox_label: str
    from_name: str
    from_addr: str
    subject: str
    date: datetime
    unread: bool
    bucket: str
    bucket_label: str
    reason: str


def _when(m):
    return m.date or m.fetched_at


def _addrs(*json_lists):
    out = set()
    for raw in json_lists:
        for item in json.loads(raw or "[]"):
            if item.get("email"):
                out.add(item["email"].lower())
    return out


def _row(m, labels, bucket, reason):
    return Row(m.id, labels.get(m.mailbox_id, ""), m.from_name, m.from_addr,
               m.subject or "(no subject)", _when(m), m.unread, bucket,
               classify.BUCKETS.get(bucket, bucket), reason)


def build_digest(scope, now: datetime):
    """Return {"waiting": [Row], "recent": [Row]} for the scope's user."""
    s = scope.settings
    mailboxes = scope.mailboxes()
    labels = {mb.id: mb.label for mb in mailboxes}
    sent = scope.messages("sent")
    inbound = scope.messages("inbox", since=now - timedelta(days=max(s.waiting_days, s.digest_days)))

    # Addresses that are the user themselves (any of their mailboxes).
    own = {mb.username.lower() for mb in mailboxes if "@" in mb.username}
    own |= {m.from_addr.lower() for m in sent if m.from_addr}

    sends_by_addr, sends_by_thread = {}, {}
    for m in sent:
        when = _when(m)
        for addr in _addrs(m.to_json, m.cc_json):
            sends_by_addr.setdefault(addr, []).append(when)
        if m.thread_id:
            sends_by_thread.setdefault(m.thread_id, []).append(when)

    waiting, waiting_ids = {}, set()
    for m in inbound:
        addr = (m.from_addr or "").lower()
        when = _when(m)
        if (not addr or addr in own or m.bulk or classify.is_noreply(addr)
                or when < now - timedelta(days=s.waiting_days)):
            continue
        sends = sends_by_addr.get(addr, [])
        if not classify.is_correspondent(addr, len([t for t in sends if t <= when])):
            continue
        if any(t > when for t in sends):
            continue                                   # you wrote to them since
        if m.thread_id and any(t > when for t in sends_by_thread.get(m.thread_id, [])):
            continue                                   # you replied in the thread
        key = m.thread_id or f"msg{m.id}"
        if key not in waiting or _when(waiting[key]) < when:
            waiting[key] = m
    waiting_rows = []
    for m in sorted(waiting.values(), key=_when, reverse=True):
        waiting_ids.add(m.id)
        waiting_rows.append(_row(m, labels, "waiting",
                                 "you have written to this address and have not replied"))

    cutoff = now - timedelta(days=s.digest_days)
    recent_rows = []
    for m in sorted(inbound, key=_when, reverse=True):
        if m.id in waiting_ids or _when(m) < cutoff:
            continue
        bucket, reason = classify.classify(m.from_addr, m.subject, m.body_text, m.bulk)
        recent_rows.append(_row(m, labels, bucket, reason))
    for r in waiting_rows:
        r.bucket_label = "Waiting on you"
    return {"waiting": waiting_rows, "recent": recent_rows}
