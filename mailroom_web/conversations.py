"""Group stored messages into conversations and decide who is waiting on you.

A conversation is "waiting on you" when its last message is from someone else,
a person (not no-reply, bulk, list or automated mail), and you are in To or Cc.
It clears by itself when a later message from one of your own addresses shows
up in Sent (from any app). Threading: Message-ID / In-Reply-To / References
(stored as thread_id); a reply with no such headers falls back to the same
subject plus a shared person.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime

from . import classify

_PREFIX_RE = re.compile(r"^\s*((re|fw|fwd|aw|antw|sv|vs)\s*:\s*)+", re.I)


def norm_subject(subject):
    return re.sub(r"\s+", " ", _PREFIX_RE.sub("", subject or "")).strip().lower()


def _people(m):
    out = set()
    for raw in (m.to_json, m.cc_json):
        for item in json.loads(raw or "[]"):
            if item.get("email"):
                out.add(item["email"].lower())
    if m.from_addr:
        out.add(m.from_addr.lower())
    return out


def _when(m):
    return m.date or m.fetched_at


def thread_keys(messages, own=frozenset()):
    """{message.id: conversation key}. Header threading first; a message that
    is a reply by subject ("Re: x") but carries no threading headers joins the
    conversation of the same subject that shares a person with it."""
    key = {m.id: (m.thread_id or f"msg{m.id}") for m in messages}
    mine = {(m.from_addr or "").lower() for m in messages if m.direction == "sent"}
    mine |= set(own)
    by_subject = {}
    for m in messages:
        by_subject.setdefault(norm_subject(m.subject), []).append(m)
    for m in sorted(messages, key=lambda m: (_when(m), m.id)):
        headerless = not m.in_reply_to and not m.references
        if not (headerless and _PREFIX_RE.match(m.subject or "")):
            continue
        subj = norm_subject(m.subject)
        if not subj:
            continue
        people = _people(m) - mine
        others = [o for o in by_subject[subj] if o.id != m.id and (_people(o) - mine) & people
                  and _when(o) <= _when(m)]
        if others:
            earliest = min(others, key=_when)
            key[m.id] = key[earliest.id]
    return key


def handled(marks, key, m):
    """True when Handled covers message `m` of conversation `key`. `marks` is {key: (through_id, created_at)} (the
    Mac's per-message HANDLED set: a message that arrived after the press is new); a plain set of keys covers the
    whole conversation (callers that only hold the keys)."""
    if key not in marks:
        return False
    if not isinstance(marks, dict):
        return True
    through, created = marks[key]
    if through is not None:
        return m.id <= through
    return m.fetched_at is None or created is None or m.fetched_at <= created


@dataclass
class Waiting:
    message: object
    key: str
    since: datetime
    days: int


def waiting_on_you(messages, own, now, rules_conv=frozenset(), rules_sender=frozenset(),
                   max_age_days=None, keep_keys=frozenset(), vip=frozenset(), correspondents=None):
    """messages: inbox + sent rows of one user. own: lowercase own addresses.
    With `correspondents` ({address: sends}, the Mac's definition of Needs you) a conversation needs you when it holds
    a message that is not list mail, from an address you have written to before (role addresses need two sends), that
    Handled does not cover; writing back does not end it, Handled does."""
    keys = thread_keys(messages, own)
    groups = {}
    for m in messages:
        groups.setdefault(keys[m.id], []).append(m)
    out = []
    for key, msgs in groups.items():
        if correspondents is not None:
            cand = [m for m in msgs if m.direction == "inbox" and not m.bulk and not handled(rules_conv, key, m)
                    and (m.from_addr or "").lower() not in own
                    and classify.is_correspondent((m.from_addr or "").lower(), correspondents.get((m.from_addr or "").lower(), 0))]
            if not cand:
                continue
            last = max(cand, key=lambda m: (_when(m), m.id))
            addr = last.from_addr.lower()
            if addr in rules_sender:
                continue
            when = _when(last)
            days = max(0, (now - when).days)
            if max_age_days is not None and days > max_age_days and key not in keep_keys and addr not in vip:
                continue
            out.append(Waiting(last, key, when, days))
            continue
        last = max(msgs, key=lambda m: (_when(m), m.id))
        if handled(rules_conv, key, last):
            continue
        # A later message of yours in Sent (any direction=sent row) ends it.
        if last.direction != "inbox":
            continue
        addr = (last.from_addr or "").lower()
        if (not addr or addr in own or addr in rules_sender or last.bulk
                or classify.is_noreply(addr)):
            continue
        if not (_people(last) - {addr}) & own:
            continue                                   # you are not in To/Cc
        when = _when(last)
        days = max(0, (now - when).days)
        if max_age_days is not None and days > max_age_days and key not in keep_keys and addr not in vip:
            continue
        out.append(Waiting(last, key, when, days))
    out.sort(key=lambda w: w.since)                    # longest wait first
    return out


def waiting_text(days):
    if days <= 0:
        return "waiting today"
    return f"waiting {days} day" + ("" if days == 1 else "s")
