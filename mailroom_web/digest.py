"""The digest: who you owe a reply to, then everything else recent.

"Waiting on you" is decided in conversations.py, per conversation, from
stored messages across all of the user's mailboxes.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import classify, conversations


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
    days: int = 0
    waiting: str = ""
    key: str = ""          # conversation key (waiting rows)
    pile: str = ""         # one of classify.PILES (filled in by today.py)
    reminder_id: int = 0
    done: bool = False      # Handled (kept so a search can find it; never counted)
    preview: str = ""      # the stored preview (at most 200 characters)
    bulk: bool = False     # list mail (declared by the sender)
    mailbox_id: int = 0
    to_addrs: tuple = ()   # which of the user's addresses it came to (for category rules)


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
               classify.BUCKETS.get(bucket, bucket), reason, preview=m.preview or "", bulk=bool(m.bulk),
               mailbox_id=m.mailbox_id, to_addrs=tuple(sorted(_addrs(m.to_json, m.cc_json))))


def build_digest(scope, now: datetime, keep_keys=frozenset()):
    """Return {"waiting": [Row], "recent": [Row]} for the scope's user."""
    s = scope.settings
    prefs = scope.prefs()
    waiting_days = prefs["waiting_days"] or s.waiting_days
    vip, only_boxes = frozenset(prefs["vip"]), set(prefs["needs_mailboxes"])
    mailboxes = scope.mailboxes()
    only_boxes &= {mb.id for mb in mailboxes}       # a mailbox since deleted no longer filters anything
    labels = {mb.id: mb.label for mb in mailboxes}
    sent = scope.messages("sent")
    inbound = scope.messages("inbox", since=now - timedelta(days=max(waiting_days, s.digest_days)))

    # Addresses that are the user themselves (any of their mailboxes).
    own = {mb.username.lower() for mb in mailboxes if "@" in mb.username}
    own |= {m.from_addr.lower() for m in sent if m.from_addr}

    waiting_rows, waiting_ids = [], set()
    for w in conversations.waiting_on_you(
            scope.messages("inbox") + sent, own, now,
            rules_conv=scope.handled_marks(),
            rules_sender=scope.sender_rule_addresses(),
            max_age_days=waiting_days, keep_keys=keep_keys, vip=vip, correspondents=scope.correspondents()):
        if only_boxes and w.message.mailbox_id not in only_boxes:
            continue
        waiting_ids.add(w.message.id)
        row = _row(w.message, labels, "waiting",
                   "you have written to this address before")
        row.days, row.waiting = w.days, conversations.waiting_text(w.days)
        row.key = w.key
        waiting_rows.append(row)

    cutoff = now - timedelta(days=s.digest_days)
    recent_rows = []
    for m in sorted(inbound, key=_when, reverse=True):
        if m.id in waiting_ids or _when(m) < cutoff:
            continue
        bucket, reason = classify.classify(m.from_addr, m.subject, m.preview, m.bulk)
        recent_rows.append(_row(m, labels, bucket, reason))
    for r in waiting_rows:
        r.bucket_label = "Waiting on you"
    return {"waiting": waiting_rows, "recent": recent_rows}


def oldest_waiting_days(scope, now):
    """Age in days of the oldest conversation waiting on the user, with no age
    limit (the worst case is exactly what the admin measure is for). Cheaper than
    build_digest: nothing is classified."""
    mailboxes = scope.mailboxes()
    sent = scope.messages("sent")
    own = {mb.username.lower() for mb in mailboxes if "@" in mb.username}
    own |= {m.from_addr.lower() for m in sent if m.from_addr}
    waiting = conversations.waiting_on_you(
        scope.messages("inbox") + sent, own, now,
        rules_conv=scope.handled_marks(), rules_sender=scope.sender_rule_addresses(),
        max_age_days=None, correspondents=scope.correspondents())
    return max((w.days for w in waiting), default=None)
