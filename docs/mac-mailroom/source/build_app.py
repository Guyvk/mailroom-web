#!/usr/bin/env python3
"""Generate mailroom.html from the real archive, the real CRM, and nothing else.

    ./venv/bin/python build_app.py

Reads   data/messages.json   the merged four-account fetch
        contacts.json        the CRM contact store (via mailroom.crm_lookup)
Writes  mailroom.html        self-contained, mode 600, gitignored

Three things this deliberately does not do.

**It does not write to a mailbox.** Nothing here opens a network
connection at all. It is a pure function of two files on disk.

**It does not draft replies.** The old prototype shipped hand-written
drafts for a fictional author. Generating real ones needs a model, which
needs message bodies to leave the machine, which is gated on the
redaction pass in CLAUDE.md. Until someone decides to open that door the
tool reads and sorts; it does not write prose.

**It does not present guesses as facts.** Every CRM record still carries
confirmed=false, so each one renders with a badge saying so.

Redaction runs on everything embedded here. body_raw and body_html are
never emitted — only redacted body_text — so the archive's full copy of a
credential has no path into this file.
"""

import html
import json
import os
import sqlite3
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from mailroom import classify as classify_mod
from mailroom import config as config_mod
from mailroom import crm_lookup
from mailroom import store as store_mod
from mailroom import whatsapp
from mailroom.classify import BUCKETS, classify, thread_of
from mailroom.redact import redact_record, summarise

ROOT = os.path.dirname(os.path.abspath(__file__))
MESSAGES_FILE = os.path.join(ROOT, "data", "messages.json")
CONTACTS_FILE = os.path.join(ROOT, "contacts.json")
OUT_FILE = os.path.join(ROOT, "mailroom.html")

# Only these reach the page. body_raw and body_html are excluded by
# omission, and that omission is the point: body_raw retains the quoted
# credential chain that body_text happens to strip.
RENDER_FIELDS = ("body_text", "snippet", "subject")

BODY_LIMIT = 6000

ROLE_PREFIXES = ("no-reply", "noreply", "no_reply", "donotreply",
                 "do_not_reply", "mailer-daemon", "bounce", "notifications")


def load_corrections():
    """Standing bucket corrections, from the store.

    A correction is the reader saying "that belongs there" in the page. It
    is replayed by mailroom/classify.py above every rule, which is the whole
    of the learning: a stated fact, stored once, applied from then on.

    A store that is missing or unreadable is not an error here. The page
    still builds, the rules still sort, and nothing that was corrected is
    lost — it is in the database, and the next build with a readable store
    picks it up again. Refusing to build because an optional table could not
    be read would be the worse failure.
    """
    try:
        db = store_mod.open_db(create=False)
    except (OSError, sqlite3.Error):
        return []
    try:
        return store_mod.load_corrections(db)
    except sqlite3.Error:
        return []
    finally:
        db.close()


def load_reminders():
    """Mail put off until a morning, from the store.

    Baked into the page for the same reason the corrections are: the page
    is rebuilt for the request that asks for it, so the digest can be
    right on the first paint instead of drawing a message and taking it
    away again a second later when the endpoint answers. The fetch on load
    still runs and still wins — this is only what the page opens with.

    A missing or unreadable store is not an error. Nothing is lost: the
    reminders are in the database and the next build picks them up.
    """
    try:
        db = store_mod.open_db(create=False)
    except (OSError, sqlite3.Error):
        return []
    try:
        return store_mod.load_reminders(db)
    except sqlite3.Error:
        return []
    finally:
        db.close()


def crm_for(address):
    """CRM record for a sender, or None.

    Guard: the matcher will happily attach a *person* to a robot address
    on low confidence — it offered a named contact for a large file-sharing
    service's no-reply address. A no-reply address is never a person, so
    person-tier matches on one are dropped. Organisation matches survive,
    because a newsletter@ address really can be the organisation itself.
    """
    if not address:
        return None
    try:
        record = crm_lookup.lookup(address)
    except crm_lookup.CrmDataUnavailable:
        return None
    if not record:
        return None
    local = address.split("@")[0].lower()
    if any(local.startswith(p) for p in ROLE_PREFIXES):
        if record.get("kind") != "organisation" and record.get("name"):
            return None

    # A candidate address is a guess the matcher has not had confirmed —
    # usually "this address is at a company someone in the CRM works for".
    # Presented as a settled match it is worse than no match at all:
    # a sender resolved to a contact, who has 22 such candidates, so
    # the row claimed she was already a contact, the button read CRM
    # instead of + CRM, and pressing it opened his record. There was no
    # way left to add her.
    #
    # Kept rather than dropped, because "this address is somewhere near
    # a contact at PR.co" is worth showing — but flagged, so the page can
    # offer it as a suggestion and still let you add the person.
    if record.get("provenance") == "candidate" and not record.get("confirmed"):
        record = dict(record, suggested=True)
    return record


def unescape_snippet(message):
    """Undo the Gmail API's HTML escaping of `snippet`.

    62 of 144 snippets arrive holding `&lt;`, `&#39;` and friends. The page
    escapes everything it renders, so without this the reader sees a
    literal `&lt;sender@example.com&gt;`. body_text is unaffected — it is
    built from the decoded MIME parts, not from the API's summary field.

    Runs before redaction so the rules match real characters. Returns a
    new dict; the archive is not touched.
    """
    snippet = message.get("snippet")
    if not isinstance(snippet, str) or "&" not in snippet:
        return message
    out = dict(message)
    out["snippet"] = html.unescape(snippet)
    return out


def sender_of(message):
    first = message["from"][0] if message.get("from") else {}
    return (first.get("name") or "").strip(), (first.get("email") or "").lower()


def account_labels(messages):
    """account_key -> human label, gathered from the archive itself."""
    return {m["account_key"]: (m.get("account_label") or m["account_key"])
            for m in messages if m.get("account_key")}


def reply_others(message, sender, own):
    """The To and Cc people a reply may keep: not you, not the sender,
    each once. send_mail.reply_cc() allows exactly these headers."""
    skip = {(own or "").lower(), (sender or "").lower()}
    skip |= {(p.get("email") or "").lower()
             for p in message.get("reply_to") or []}
    out = []
    for person in (message.get("to") or []) + (message.get("cc") or []):
        email = person.get("email") or ""
        if email and email.lower() not in skip:
            skip.add(email.lower())
            out.append({"name": person.get("name") or "", "email": email})
    return out


def account_addresses(messages):
    """account_key -> the address that account receives at.

    The reply box says who a reply goes to; it should also say which of
    the four mailboxes it leaves from, because that is the half you cannot
    infer and the half that decides how the reply is signed.
    """
    return {m["account_key"]: m.get("account_address") or ""
            for m in messages if m.get("account_key")}


def received_by(message, labels):
    """The account a message ARRIVED at, and its label.

    Not message["account_key"]: after deduplication that is whichever copy
    had the fuller body, which for anything you also hold a Sent copy of is
    the sending account. Showing that as the account would name the wrong
    address in the send confirmation — the one place a wrong answer is
    expensive.
    """
    key = next((s["account_key"] for s in message.get("seen_in") or []
                if s.get("direction") == "inbox"),
               message.get("account_key"))
    return key, labels.get(key, key)


def correspondents(messages):
    """Addresses you have written to, and how many times.

    Counts every recipient of every sent message. The archive holds 2,286
    of them covering 927 people, which is a far deeper record of who you
    actually deal with than anything the inbox alone can show.

    cc counts. Someone you have only ever cc'd is still someone you know,
    and the cost of including them is that a message lands in "Needs you"
    for you to dismiss — much cheaper than the reverse.
    """
    tally = {}
    for message in messages:
        if message.get("direction") != "sent":
            continue
        for field in ("to", "cc"):
            for person in message.get(field) or []:
                address = (person.get("email") or "").strip().lower()
                if address:
                    tally[address] = tally.get(address, 0) + 1
    return tally


def initials(name, address):
    source = name or address.split("@")[0]
    parts = [p for p in source.replace(".", " ").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


# `email` is the primary address and `alternate_emails` the rest; the page
# edits them as one list with one row marked primary. `email_tags` labels
# them — a map of lowercased address -> free text the reader chose. Kept
# beside the addresses rather than folded into them because the matcher,
# the digest and crm_lookup all read `email` and `alternate_emails`, and a
# third shape would have to be taught to every one of them.
# `candidates` is the page's name for the store's unconfirmed_candidates;
# apply_edits.FIELD_MAP puts it back. Editable because rejecting one is a
# decision — the matcher proposed an address and you said no — and the
# only honest place to record that is the list it came from.
EDITABLE_FIELDS = ("display_name", "job_title", "email", "alternate_emails",
                   "email_tags", "company", "location",
                   "discipline", "kind", "stage", "notes", "phone", "links",
                   "confirmed", "profile", "follow_up", "candidates")


def last_sent_by_address(messages):
    """The most recent message *you* sent to each address.

    For the reminder notification: a date on a person is nearly always
    "pick this back up", and the thing to pick up is the last thing you
    said to them. Reading it here rather than in the page means the whole
    six months of archive is searched, not the fortnight the digest shows.

    Cc counts. Writing to three people and putting one of them in Cc is
    still writing to them, and the reminder does not care which header
    carried the address.
    """
    best = {}
    for message in messages:
        if message.get("direction") != "sent":
            continue
        date = message.get("date") or ""
        for person in (message.get("to") or []) + (message.get("cc") or []):
            address = (person.get("email") or "").strip().lower()
            if not address:
                continue
            if address not in best or date > best[address]["date"]:
                # message_id_raw, never message_id. The id is lowercased
                # for deduplication and Mail compares byte for byte, so a
                # lowercased one opens nothing and says error 1030 —
                # which reads as "the message is gone" when it is sitting
                # in the mailbox. raw_message_id() in normalize.py says
                # the same thing at the other end of this.
                best[address] = {"id": message.get("message_id_raw")
                                       or message.get("message_id"),
                                 "date": date,
                                 "subject": (message.get("subject") or "")[:120]}
    return best


def attach_last_sent(contacts, by_address):
    """Put it on the contact, under every address it has."""
    for contact in contacts:
        addresses = [contact.get("email") or ""]
        addresses += contact.get("alternate_emails") or []
        best = None
        for address in addresses:
            found = by_address.get((address or "").strip().lower())
            if found and (best is None or found["date"] > best["date"]):
                best = found
        if best:
            contact["last_sent"] = best
    return contacts


def load_contacts():
    """The contact store, for the CRM tab. Returns (contacts, meta).

    Everything is carried through, including unconfirmed_candidates: the
    candidate list is what makes the panel useful, since accepting one is
    the review action that has been outstanding since the matcher ran.

    Absent store is not fatal. The digest is the primary view and must
    still build without a CRM.
    """
    if not os.path.exists(CONTACTS_FILE):
        return [], {"present": False, "total": 0}

    with open(CONTACTS_FILE) as handle:
        store = json.load(handle)

    contacts = []
    for contact in store.get("contacts", []):
        contacts.append({
            "id": contact.get("id"),
            "display_name": contact.get("display_name"),
            "email": contact.get("email"),
            "alternate_emails": contact.get("alternate_emails") or [],
            "email_tags": contact.get("email_tags") or {},
            "company": contact.get("company"),
            "kind": contact.get("kind"),
            "discipline": contact.get("discipline"),
            "stage": contact.get("stage"),
            "follow_up": contact.get("follow_up") or "",
            "notes": contact.get("notes") or "",
            "phone": contact.get("phone") or [],
            "links": contact.get("links") or [],
            "confirmed": bool(contact.get("confirmed")),
            "match_confidence": contact.get("match_confidence"),
            "match_evidence": contact.get("match_evidence") or [],
            "candidates": contact.get("unconfirmed_candidates") or [],
            "first_seen": contact.get("first_seen_iso"),
            "last_seen": contact.get("last_seen_iso"),
            "message_count": contact.get("message_count") or 0,
            "same_company_others": contact.get("same_company_others") or [],
            "source_rows": (contact.get("source") or {}).get("rows") or [],
            "meetings": contact.get("meetings"),
            "whatsapp": contact.get("whatsapp"),
            "profile": contact.get("profile"),
        })

    contacts.sort(key=lambda c: (
        not c["email"],                       # addressed contacts first
        (c["display_name"] or c["company"] or "~").lower()))

    meta = {
        "present": True,
        "total": len(contacts),
        "with_email": sum(1 for c in contacts if c["email"]),
        "confirmed": sum(1 for c in contacts if c["confirmed"]),
        "with_candidates": sum(1 for c in contacts if c["candidates"]),
        "with_meetings": sum(1 for c in contacts if c["meetings"]),
        "with_chat": sum(1 for c in contacts if c["whatsapp"]),
        "with_profile": sum(1 for c in contacts if c["profile"]),
        "meetings_total": sum((c["meetings"] or {}).get("count", 0)
                              for c in contacts),
        "import": store.get("import"),
        "built_at": store.get("built_at"),
    }
    return contacts, meta


def within_digest_window(messages, now=None):
    """The recent slice of the archive that the page is about.

    `digest_days` comes from the roster, and the narrowest across the
    accounts wins: the window is a property of the page, not of one
    mailbox, and one account set to 3 days would otherwise decide nothing
    at all. A message with no date is kept — dropping mail over a missing
    header would hide it with no way to notice.
    """
    try:
        days = min(a.get("digest_days", 14)
                   for a in config_mod.load_roster())
    except Exception:                       # noqa: BLE001 — roster trouble
        days = 14                           # is no reason to show nothing
    cutoff = ((now or datetime.now(timezone.utc))
              - timedelta(days=days)).isoformat()
    return [m for m in messages
            if not m.get("date") or m["date"] >= cutoff]


def build():
    if not os.path.exists(MESSAGES_FILE):
        sys.exit(f"missing {MESSAGES_FILE} — run fetch_mail.py first")

    with open(MESSAGES_FILE) as handle:
        archive = json.load(handle)

    classify_mod.set_correspondents(correspondents(archive["messages"]))
    corrections = load_corrections()
    classify_mod.set_corrections(corrections)
    labels = account_labels(archive["messages"])
    addresses = account_addresses(archive["messages"])

    # The archive keeps six months; the digest shows a fortnight of it.
    # These were one number until 2026-08-31, so keeping more mail for a
    # model later would have meant reading more mail every morning. The
    # cut is here, at the page, and nothing below it — no stat, no bucket,
    # no health warning — sees the older mail, so every number on the page
    # goes on meaning what it meant.
    inbox = [m for m in archive["messages"] if m["direction"] == "inbox"]
    inbox = within_digest_window(inbox)
    inbox.sort(key=lambda m: m.get("date") or "", reverse=True)

    tallies = []
    rows = []
    for message in inbox:
        message = unescape_snippet(message)
        clean = redact_record(message, fields=RENDER_FIELDS)
        tallies.append(clean.get("redacted", {}))
        bucket, reason = classify(message)
        name, address = sender_of(message)
        body = (clean.get("body_text") or "").strip()
        truncated = len(body) > BODY_LIMIT
        rows.append({
            "id": message.get("message_id") or message.get("source_id"),
            "bucket": bucket,
            "reason": reason,
            "thread": thread_of(message),
            "from": name or address,
            "email": address,
            "initials": initials(name, address),
            "account": received_by(message, labels)[1],
            "account_address": addresses.get(
                received_by(message, labels)[0], ""),
            "date": (message.get("date") or "")[:10],
            "time": (message.get("date") or "")[11:16],
            "unread": bool(message.get("unread")),
            "subject": clean.get("subject") or "(no subject)",
            "snippet": (clean.get("snippet") or "")[:240],
            "body": body[:BODY_LIMIT] + ("\n\n[…truncated]" if truncated else ""),
            "redacted": clean.get("redacted") or {},
            # Everyone else who got this, from To and Cc both — Reply All
            # (2026-09-25; To was left out until a colleague was). Kept so a
            # reply can keep them rather than quietly dropping the
            # thread's other readers — the sender sees that happen and you
            # do not. Your own address is left out, there is no cc'ing
            # yourself, and so is the sender's, who is the reply's To.
            "cc": reply_others(message, address, addresses.get(
                received_by(message, labels)[0], "")),
            # Who it was addressed to, as Mail shows it: every To and Cc,
            # yourself included. For reading only — `cc` above is what a
            # reply may keep, and this list must never feed it.
            "recipients": {
                field: [{"name": person.get("name") or "",
                         "email": person.get("email")}
                        for person in (message.get(field) or [])
                        if person.get("email")]
                for field in ("to", "cc")},
            "crm": crm_for(address),
            "bulk": bool(message.get("bulk")),
            # What a correction can be filed against. Computed here because
            # the address is already parsed and normalised at this point,
            # and a second parse in the page would be a second answer.
            "domain": address.split("@")[-1] if "@" in address else "",
            # Grouping key for the digest. Falls back to the message's own
            # id so a message without a thread is a thread of one and the
            # rendering has no special case.
            "thread_id": message.get("thread_id")
                         or message.get("message_id"),
            # Original casing, for the Mail link only. message_id is
            # lowercased for deduplication and Mail will not match it.
            "mail_id": message.get("message_id_raw")
                       or message.get("message_id"),
        })

    # Two different denominators, kept apart deliberately. Coverage is a
    # property of senders — one newsletter sending 14 times is one contact
    # to resolve, not 14. Reach is a property of rows: how much of what you
    # actually see carries context. Reporting one as the other overstates
    # or understates depending on which way the volume happens to skew.
    senders = {r["email"] for r in rows if r["email"]}
    matched_senders = {r["email"] for r in rows if r["crm"] and r["email"]}
    stats = {
        "total": len(rows),
        "unread": sum(1 for r in rows if r["unread"]),
        "accounts": archive.get("accounts"),
        "complete": archive.get("complete"),
        "fetched_at": archive.get("fetched_at"),
        "redaction": summarise(tallies),
        "redacted_messages": sum(1 for t in tallies if t),
        "accounts_detail": [
            {"key": a.get("key"), "address": a.get("address"),
             "route": a.get("route"), "ok": bool(a.get("ok")),
             "error": a.get("error"),
             "pending_setup": bool(a.get("pending_setup")),
             "warnings": a.get("warnings") or [],
             "count": a.get("count") or 0,
             "from_previous_run": a.get("from_previous_run")}
            for a in (archive.get("accounts") or [])
            if isinstance(a, dict)],
        "newest_message": max((r["date"] for r in rows if r["date"]),
                              default=None),
        "distinct_senders": len(senders),
        "crm_senders": len(matched_senders),
        "crm_rows": sum(1 for r in rows if r["crm"]),
        "corrections": len(corrections),
    }

    contacts, contact_meta = load_contacts()
    # Sent mail, not the digest's inbox slice: the last thing you wrote to
    # someone is as likely to be from March as from this week.
    attach_last_sent(contacts, last_sent_by_address(archive["messages"]))
    stats["contacts"] = contact_meta
    stats["editable_fields"] = list(EDITABLE_FIELDS)
    stats["files"] = {
        "messages": os.path.relpath(MESSAGES_FILE, ROOT),
        "contacts": os.path.relpath(CONTACTS_FILE, ROOT),
        "output": os.path.relpath(OUT_FILE, ROOT),
    }

    page = render_page(rows, stats, contacts, corrections,
                       load_reminders(), load_opportunities(),
                       load_disciplines())
    write_page(page)

    report(rows, stats)


def write_page(page):
    """Write the page by rename, the way envfile.py writes .env.

    serve.py hands this file straight to a browser and rebuilds it on
    demand, so a reader can now arrive in the middle of a write. A rename
    is atomic: they get the previous page or the new one, never half of
    each. It also means two builds racing cost work rather than a file.

    0600 on the temporary file rather than on the result, so the page —
    which carries the whole archive — is never briefly readable by anyone
    else under another name.
    """
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=ROOT, prefix=".mailroom.", suffix=".tmp",
        delete=False)
    try:
        os.chmod(handle.name, 0o600)
        handle.write(page)
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
        os.replace(handle.name, OUT_FILE)
    except BaseException:
        handle.close()
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def load_opportunities():
    """The pipeline, from the store, for the same reason as the reminders:
    the board is right on the first paint and the fetch on load wins."""
    try:
        db = store_mod.open_db(create=False)
    except (OSError, sqlite3.Error):
        return []
    try:
        return store_mod.load_opportunities(db)
    except sqlite3.Error:
        return []
    finally:
        db.close()


def load_disciplines():
    """The discipline list from the store, or None for the page's
    built-in defaults. Same shape of shrug as load_reminders."""
    try:
        db = store_mod.open_db(create=False)
    except (OSError, sqlite3.Error):
        return None
    try:
        return store_mod.load_disciplines(db)
    except sqlite3.Error:
        return None
    finally:
        db.close()


def render_page(rows, stats, contacts, corrections, reminders,
                opportunities=None, disciplines=None):
    payload = json.dumps({"rows": rows, "buckets": BUCKETS, "stats": stats,
                          "contacts": contacts,
                          "corrections": corrections,
                          "reminders": reminders,
                          "opportunities": opportunities or [],
                          "disciplines": disciplines},
                         ensure_ascii=False)
    # </script> inside message text would close the tag early.
    payload = payload.replace("</", "<\\/")
    return (TEMPLATE.replace("__DATA__", payload)
            .replace("__MAX_DROP_MB__",
                     str(whatsapp.MAX_EXPORT_BYTES // (1024 * 1024)))
            .replace("__DEV_RELOAD__",
                     DEV_RELOAD_SCRIPT if config_mod.dev_mode() else ""))


def report(rows, stats):
    counts = Counter(r["bucket"] for r in rows)
    print(f"wrote {OUT_FILE}")
    print(f"  {stats['total']} inbox messages, {stats['unread']} unread")
    print(f"  fetch complete: {stats['complete']}")
    print()
    for bucket in BUCKETS:
        print(f"  {counts[bucket['id']]:4}  {bucket['id']}")
    print()
    if stats.get("corrections"):
        print(f"  {stats['corrections']} bucket correction(s) applied "
              f"above the rules")
        print()
    print(f"  CRM senders matched   {stats['crm_senders']} of "
          f"{stats['distinct_senders']} distinct")
    print(f"  rows carrying context {stats['crm_rows']} of {stats['total']}")
    print(f"  messages redacted     {stats['redacted_messages']}")
    if config_mod.dev_mode():
        print("  built in dev mode     the page reloads itself on a change")
    print(f"  redactions by kind    {stats['redaction'] or 'none'}")

    threads = defaultdict(list)
    for row in rows:
        if row["thread"]:
            threads[row["thread"]].append(row)
    if threads:
        print("\n  live threads:")
        for name, items in sorted(threads.items()):
            last = max(i["date"] for i in items)
            print(f"    {len(items):2} messages, last {last}  {name}")

    coverage_report(rows)


def coverage_report(rows, top=20):
    """CRM coverage, in counts and domains only.

    Deliberately carries no addresses, subjects or bodies: this output is
    meant to be readable in a terminal, pasteable into a note, and safe in
    both places. A domain is the coarsest thing that still says something
    useful about who is not covered.

    Coverage is reported per distinct sender, not per row. One newsletter
    that arrives fourteen times is one contact to resolve, not fourteen.
    Row reach is reported separately because it answers a different
    question: how much of what you actually look at carries context.
    """
    by_sender = defaultdict(list)
    for row in rows:
        if row["email"]:
            by_sender[row["email"]].append(row)

    matched = {a: rs for a, rs in by_sender.items() if rs[0]["crm"]}
    unmatched = {a: rs for a, rs in by_sender.items() if not rs[0]["crm"]}

    confirmed = sum(1 for rs in matched.values() if rs[0]["crm"].get("confirmed"))
    resolved_tier = sum(1 for rs in matched.values()
                        if rs[0]["crm"].get("provenance") == "resolved")

    # What the no-reply guard in crm_for() threw away: senders that DO have
    # a CRM record but were suppressed as person-matches on a robot address.
    suppressed = []
    for address, rs in unmatched.items():
        try:
            raw = crm_lookup.lookup(address)
        except crm_lookup.CrmDataUnavailable:
            raw = None
        if raw:
            suppressed.append((address, len(rs), raw.get("kind")))

    print("\n  ── CRM coverage " + "─" * 46)
    print(f"  distinct senders resolved   {len(matched)} of {len(by_sender)}"
          f"  ({100*len(matched)/max(1,len(by_sender)):.0f}%)")
    print(f"    of which confirmed        {confirmed}")
    print(f"    of which unconfirmed      {len(matched) - confirmed}")
    print(f"    resolved tier / candidate {resolved_tier} / "
          f"{len(matched) - resolved_tier}")
    print(f"  rows carrying context       {sum(len(rs) for rs in matched.values())}"
          f" of {len(rows)}")
    print(f"  suppressed by no-reply guard {len(suppressed)}"
          f"  (had a record, dropped as a person on a robot address)")
    for _, count, kind in sorted(suppressed, key=lambda s: -s[1]):
        print(f"    {count:3} msgs   kind={kind}")

    print(f"\n  top {top} unmatched senders by volume (domain only):")
    ranked = sorted(unmatched.items(), key=lambda kv: -len(kv[1]))[:top]
    # One domain can appear twice: these are senders, and a company often
    # sends from several addresses. Marked so the repeat reads as data
    # rather than as a duplicated line.
    seen = Counter(a.split("@")[-1] for a, _ in ranked)
    shown = Counter()
    for address, items in ranked:
        domain = address.split("@")[-1]
        shown[domain] += 1
        mark = (f"   (sender {shown[domain]} of {seen[domain]})"
                if seen[domain] > 1 else "")
        print(f"    {len(items):3}  {domain}{mark}")
    tail = len(unmatched) - len(ranked)
    if tail > 0:
        print(f"    …and {tail} further unmatched senders")


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>The Mailroom</title>
<!-- A mailbox with the flag up (U+1F4EC), drawn from the system emoji
     font into an inline SVG. A data: URI rather than a file for the
     reason everything else here is inline: this page makes zero network
     requests, and a favicon is a request like any other. It also stops
     the one the browser was making anyway — with no icon declared it
     goes and asks for /favicon.ico, which serve.py answers with a 404 in
     the log every time the page is opened.

     The angle brackets and the emoji are percent-encoded. Unencoded they
     work in most browsers and are not valid in a URI, which is the kind
     of thing that keeps working until the day it does not.

     font-size 32 in a 32 viewBox, baseline at 26.5: measured, not
     guessed. A glyph carries its own slack, and how much depends on the
     glyph — the envelope this replaced needed 30 on 27 and still came
     out short and wide, where the mailbox is nearly square and sits
     lower. At 16px in a tab strip the difference between a fitted glyph
     and a guessed one is the difference between a mailbox and a smudge.
     These numbers centre it to within a pixel on both axes.

     Not the tightest fit: 33 on 27 fills more and still does not clip,
     but leaves half a pixel at native size, which is the sort of margin
     the next revision of Apple Color Emoji eats. This one has room. -->
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Ctext x='16' y='26.5' font-size='32' text-anchor='middle'%3E%F0%9F%93%AC%3C/text%3E%3C/svg%3E">
<style>
/* ==================================================================
   Hyper-Fluid Engineering — applied to the Mailroom.

   Dark-first, tonal layering, no drop shadows, 8px radius, mint for
   active states. Two deliberate departures from the supplied system,
   both to preserve properties this page already guarantees:

   1. Fonts are loaded with local() only. The design system pulls Hanken
      Grotesk, Inter and JetBrains Mono from Google Fonts and Tailwind
      from a CDN. This file contains real correspondence and currently
      makes zero network requests; fetching a webfont would make it call
      out to Google every time it is opened, and leak that it was opened.
      Inter and JetBrains Mono are installed on this machine so they
      render exactly as specified. Hanken Grotesk is not, and falls back
      to Inter — the closest grotesk available without a download.

   2. Tailwind is not used. The page is a single self-contained file with
      no build step; a CDN script would break that for no gain.
   ================================================================== */

/* local() only — no @font-face src pointing at a URL anywhere in this
   file. If a face is not installed, the stack falls through rather than
   triggering a fetch. Inter and JetBrains Mono are present on this
   machine; Hanken Grotesk is not, and resolves to Inter. */
@font-face{font-family:'Inter';font-style:normal;font-weight:100 900;
  src:local('Inter'),local('Inter-Regular'),local('InterVariable');
  font-display:swap}
@font-face{font-family:'JetBrains Mono';font-style:normal;font-weight:100 800;
  src:local('JetBrains Mono'),local('JetBrainsMono-Regular');font-display:swap}
@font-face{font-family:'Hanken Grotesk';font-style:normal;font-weight:100 900;
  src:local('Hanken Grotesk'),local('HankenGrotesk-Regular');font-display:swap}
/* Asked for by the Kinetic Utility theme below, and not installed here, so
   this resolves to Inter. Declared anyway: if Geist is ever installed the
   theme picks it up with no change to this file, and the local() rule keeps
   the no-network guarantee either way. */
@font-face{font-family:'Geist';font-style:normal;font-weight:100 900;
  src:local('Geist'),local('Geist-Regular'),local('GeistVariable');
  font-display:swap}

:root{
  /* ==================================================================
     KINETIC UTILITY — the design (design/kinetic_utility/DESIGN.md)

     Modern-minimal and high-density, structural rather than decorative:
     corners at 4px, panels separated by 1px outlines instead of shadows,
     and one action blue spent only on things you can press.

     Light is the design; dark is the same system on navy, and lives in
     the one override block below. Nothing else in the page — no rule, no
     markup, no handler — knows which of the two is showing. That is the
     whole mechanism, and it is why adding a colour to a rule instead of
     to this list breaks the other half of it.

     Two deliberate departures:

     1. Geist is declared but not fetched. The system asks for it; it is
        not installed here and this page makes zero network requests by
        design, so it is listed with local() only and falls through to
        Inter. JetBrains Mono, also asked for, is installed and renders
        as specified.

     2. Dark is navy, not the near-black the prose names. The system's own
        token map puts its dark surface at #213145 with #eaf1ff on it, and
        the navy keeps the blue-grey cast that the light side is built on.
     ================================================================== */

  /* Declared, not implied. Without it the browser draws native controls
     for the wrong ground: the date field's calendar button came out
     invisible against its own field, and the follow-up date could only be
     typed. Every native control depends on it, so it belongs here rather
     than on the one input that showed it. */
  color-scheme:light;

  /* Surfaces read by role, not by name: the ladder steps up from the
     ground, so a card is white on a faint blue-grey page and a recessed
     well is the one that tints. The steps are small on purpose — this
     system separates panels with a 1px outline, and tonal shifts that did
     the work themselves would fight it. */
  --bg:#f8f9ff;
  --surface-lowest:#eff4ff;
  --surface:#ffffff;
  --surface-high:#f4f7ff;
  --surface-highest:#e5eeff;
  --border:#e2e8f0;
  /* Dividers recede; a thing you can press does not. So the edge of
     anything clickable comes from --btn-line, and every hairline that
     only separates two blocks keeps --border. */
  --border-strong:#c6c6cd;
  --btn-line:#94a3b8;
  --btn-line-hover:#475569;
  --btn-fill:#ffffff;

  /* text */
  --ink:#0f172a;
  --muted:#64748b;
  --muted-bright:#334155;

  /* One accent, and it means "you can press this". The system reserves
     its blue strictly for intent, so "live" and "interactive" resolve to
     the same colour rather than inventing a second one for the first. */
  --primary:#0f172a;
  --on-primary:#ffffff;
  --accent:#2563eb;
  --accent-bright:#1d4ed8;
  --indigo:#2563eb;
  --error:#ba1a1a;        --error-rgb:186,26,26;

  /* tints — low-opacity fills, per the chips/badges guidance */
  --accent-fill:rgba(37,99,235,.10);
  --indigo-fill:rgba(37,99,235,.12);
  --error-fill:rgba(186,26,26,.09);

  /* The three accent families that were spelled out in the rules rather
     than named: the amber of a warning, the green of something done or
     due, and WhatsApp's green. Each is an RGB triple as well as a colour,
     because the rules mix them at eight different alphas and one token
     per alpha would be a worse list than the one it replaced.

     Amber keeps its hue for fills and goes brown for text, because a pale
     amber on a white card is a colour you can see but not read. Green
     follows the accent, since this system spends one colour on "you can
     act on this" and a blue border under green text would be two.
     WhatsApp keeps its own green — that is a fact about where a message
     came from, not a state of ours.

     One of these is a fix, not a rename. `.rev .cm i` and `.rev .note` in
     the review dialog already said `color:var(--warn)` and nothing ever
     defined it, so the declaration was dropped and both inherited their
     colour instead of going amber. */
  --warn:#92400e;        --warn-rgb:202,138,4;
  --good-rgb:37,99,235;
  --chat-ink:#15803d;    --chat-rgb:22,163,74;
  --indigo-ink:#4338ca;  --indigo-ink-dim:#6366f1;
  --primary-hover:#1e293b;
  --tick-off:#cbd5e1;
  --muted-dim:#94a3b8;

  --r-sm:2px; --r:4px; --r-md:6px; --r-lg:8px;
  /* The pill radius is a token because seventeen places used to say
     9999px. This system squares them off; keeping the name means a rule
     still says what the shape is for rather than what it measures. */
  --r-pill:4px;

  /* Surfaces written as rgba because they sit over something rather than
     beside it. A focus ring has to be the action blue here: a white one
     is invisible on a white card. */
  --header-bg:rgba(248,249,255,.85);
  --header-bg-strong:rgba(248,249,255,.92);
  --focus-ring:rgba(37,99,235,.18);
  --accent-ring:rgba(37,99,235,.22);
  --accent-ring-soft:rgba(37,99,235,.12);
  --accent-glow:rgba(37,99,235,.10);
  --hair:rgba(15,23,42,.07);
  --scrim:rgba(15,23,42,.35);
  --scrim-strong:rgba(15,23,42,.45);
  --code-fill:rgba(15,23,42,.06);
  /* Level 2 is a sharp 4px block, not an ambient blur — the system
     rejects fuzzy elevation outright. */
  --pop-shadow:0 4px 0 0 rgba(15,23,42,.06);
  /* Bucket dots are coloured from classify.py, which picked values that
     read against a dark ground. On this one the palest of them needs a
     containing edge or it reads as a smudge. */
  --dot-edge:inset 0 0 0 1px rgba(15,23,42,.22);

  /* Everything that floats over the page rather than sitting in it —
     toasts, reminders, the bulk bar, the drawer. Near-white rather than
     white, so a thing over the page still reads as over it. */
  --float:rgba(255,255,255,.96);
  --float-warn:rgba(255,251,240,.97);
  --float-bad:rgba(255,245,244,.97);
  --float-rem:rgba(246,249,255,.97);
  --float-accent:rgba(239,244,255,.94);
  --float-accent-line:rgba(37,99,235,.35);
  --float-foot:rgba(239,244,255,.7);

  --font-display:'Geist','Inter',-apple-system,BlinkMacSystemFont,
    'Helvetica Neue',sans-serif;
  --font-body:'Geist','Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',
    'Helvetica Neue',sans-serif;
  --font-mono:'JetBrains Mono',ui-monospace,'SF Mono',Menlo,monospace;
}

/* ------------------------------------------------------------------
   Night mode. One attribute on <html>, set before first paint by the
   script in the head, and colour is all it changes: radii, fonts and
   every rule in the file are shared with the light side above.

   `light` and `dark` are the two grounds; `system` is not a third one —
   it is resolved to whichever of them the OS is asking for, in the same
   script, so the CSS never has to know the difference. That keeps this
   to one block instead of the same values written twice, once here and
   once inside a prefers-color-scheme query.

   The attribute is `data-appearance` rather than the more usual
   `data-theme` on purpose: browser extensions that force dark mode set
   `data-theme` on <html>, and this file already carries one hard-won
   note about an extension quietly styling the page underneath us.
   ------------------------------------------------------------------ */
:root[data-appearance="dark"]{
  color-scheme:dark;

  --bg:#0d1420;
  --surface-lowest:#0a1019;
  --surface:#131c2b;
  --surface-high:#1a2537;
  --surface-highest:#223146;
  --border:#243247;
  --border-strong:#33455f;
  --btn-line:#3d5170;
  --btn-line-hover:#6b83a6;
  --btn-fill:#16202f;

  --ink:#eaf1ff;
  --muted:#8fa3bd;
  --muted-bright:#c3d2e6;

  --primary:#ffffff;
  --on-primary:#0d1420;
  --accent:#5b8dff;
  --accent-bright:#8ab0ff;
  --indigo:#5b8dff;
  --error:#ffb4ab;        --error-rgb:255,180,171;

  --accent-fill:rgba(91,141,255,.16);
  --indigo-fill:rgba(91,141,255,.18);
  --error-fill:rgba(255,180,171,.12);

  /* Amber can be itself again on navy, and green goes back to reading as
     green — the reasons it had to darken on white do not apply here. */
  --warn:#f5c563;        --warn-rgb:245,197,99;
  --good-rgb:91,141,255;
  --chat-ink:#5ee08d;    --chat-rgb:37,211,102;
  --indigo-ink:#a9c1ff;  --indigo-ink-dim:#7d9ce0;
  --primary-hover:#e2e2e2;
  --tick-off:#31435c;
  --muted-dim:#5f7593;

  --header-bg:rgba(13,20,32,.82);
  --header-bg-strong:rgba(13,20,32,.9);
  --focus-ring:rgba(91,141,255,.28);
  --accent-ring:rgba(91,141,255,.30);
  --accent-ring-soft:rgba(91,141,255,.16);
  --accent-glow:rgba(91,141,255,.12);
  --hair:rgba(234,241,255,.06);
  --scrim:rgba(4,8,14,.66);
  --scrim-strong:rgba(4,8,14,.76);
  --code-fill:rgba(4,8,14,.45);
  --pop-shadow:0 4px 0 0 rgba(0,0,0,.35);
  /* The bucket colours were chosen against a ground like this one, so
     they need no help here. */
  --dot-edge:none;

  --float:rgba(19,28,43,.95);
  --float-warn:rgba(35,29,18,.96);
  --float-bad:rgba(40,23,23,.96);
  --float-rem:rgba(19,28,43,.96);
  --float-accent:rgba(22,32,47,.9);
  --float-accent-line:rgba(91,141,255,.4);
  --float-foot:rgba(10,16,25,.6);
}

*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);
  font:400 16px/1.6 var(--font-body);letter-spacing:-0.01em;
  -webkit-font-smoothing:antialiased}

/* label-caps: the mono micro-label used throughout the system */
.caps,.f label,.chip,.tag,.edited,.met,.gone-tag,.new-tag,.merge-tag,.chat-tag,.dup-tag{font-family:var(--font-mono);
  font-size:11px;font-weight:600;line-height:1;letter-spacing:.1em;
  text-transform:uppercase}

/* ---- header: glassmorphism, per the elevation guidance ---- */
/* min-height, because the header is a pixel shorter on Settings — the
   search box is not there — and everything measured against --hdr then
   moves by a pixel when you change tab. One height across the app, and
   it still grows when the bar wraps on a narrow window. */
header{position:sticky;top:0;z-index:10;
  background:var(--header-bg);backdrop-filter:blur(12px);
  -webkit-backdrop-filter:blur(12px);
  border-bottom:1px solid var(--border);
  min-height:60px;box-sizing:border-box;
  padding:14px 28px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
h1{font:700 22px/1 var(--font-display);letter-spacing:-0.04em;margin:0}
h1 span{color:var(--accent)}
.chip{color:var(--muted);border:1px solid var(--border);border-radius:var(--r-pill);
  padding:6px 11px;background:var(--surface)}
.chip.live{color:var(--accent);border-color:transparent;background:var(--accent-fill)}
.spacer{margin-left:auto;color:var(--muted);font-size:13px;
  font-family:var(--font-mono);letter-spacing:0}

main{max-width:1100px;margin:0 auto;padding:38px 28px 90px}
.lede{font:600 32px/1.2 var(--font-display);letter-spacing:-0.02em;margin:0 0 10px}
.lede b{color:var(--accent);font-weight:600}
.sub{color:var(--muted);margin:0 0 24px;max-width:72ch;font-size:15px}

/* ---- tabs ---- */
.tabs{display:flex;gap:4px}
.tab{border:1px solid transparent;background:none;border-radius:var(--r-pill);
  padding:7px 15px;font:500 14px/1 var(--font-body);color:var(--muted);
  cursor:pointer;transition:color .12s,background .12s,border-color .12s}
.tab:hover{color:var(--ink)}
.tab.on{background:var(--surface-highest);border-color:var(--border);
  color:var(--primary);font-weight:600}
.tab b{font-family:var(--font-mono);font-size:11px;font-weight:600;
  letter-spacing:.06em;color:var(--muted)}
.tab.on b{color:var(--accent)}
.view{display:none}
.view.on{display:block}

/* ---- bucket filter pills ---- */
/* Always one row. Wrapping was width-dependent, so a count going from 9
   to 10 was enough to fold the last pill onto a line of its own, and the
   set read as two groups again. Nothing wraps now: the pills shrink, the
   long names first, and a name out of room is cut with an ellipsis and
   kept whole in the tooltip. A strip that changes width as the numbers
   move is fine; one that changes height is not. */
/* Below about 380px even the shortened names are at their floor, and the
   strip itself gives way rather than pushing a scrollbar under the whole
   page — the one thing a filter row must never do. */
.pills{display:flex;flex-wrap:nowrap;gap:6px;margin-bottom:8px;
  overflow-x:auto}
.pill{display:flex;align-items:center;gap:7px;border:1px solid var(--btn-line);
  background:var(--surface);border-radius:var(--r-pill);padding:0 11px;
  font:400 14px/1 var(--font-body);color:var(--ink);white-space:nowrap;
  flex:0 1 auto;min-width:0;
  transition:border-color .12s,background .12s}
.pill:hover{border-color:var(--btn-line-hover);background:var(--surface-high)}
.pill.off{opacity:.5}
.pill .lbl{background:none;border:0;color:inherit;font:inherit;cursor:pointer;
  padding:9px 0;display:flex;align-items:center;gap:7px;min-width:0}
/* The name is what gives way; the dot and the count stay whole, because a
   pill with a truncated number in it would be worse than useless. */
.pill .nm{overflow:hidden;text-overflow:ellipsis;min-width:1.5em}
.pill .dot{width:9px;height:9px;border-radius:50%;padding:0;flex:none;
  border:1.5px solid;cursor:pointer;transition:background .12s}
.pill .dot:hover{transform:scale(1.25)}
/* The edge is `none` unless a theme asks for one. Bucket colours come
   from classify.py and were chosen against a dark ground; on a light one
   the palest of them needs containing or it reads as a smudge. */
.dot{width:7px;height:7px;border-radius:50%;box-shadow:var(--dot-edge)}
.pill b{font-family:var(--font-mono);font-size:12px;font-weight:600;
  color:var(--muted);flex:none;font-variant-numeric:tabular-nums}

/* ---- message list ---- */
.bucket{margin:38px 0 0}

/* The bucket you are in, kept on screen.
   Forty rows into a pile, the heading is long gone and one newsletter row
   looks like every other newsletter row: "which pile am I actually in" had
   no answer short of scrolling back up. The heading stays put instead, and
   hands over to the next one as that section arrives.

   --hdr is measured at runtime rather than assumed, for the same reason
   the CRM column header measures it: the page header wraps to two lines on
   a narrow window, and a hard-coded offset would either leave a gap or
   hide the first row behind it.

   The negative margin widens the blurred bar past the rows it covers, so
   nothing shows through at the edges. It stays inside main's 28px padding,
   so it cannot cause a horizontal scrollbar. */
.bhead{position:sticky;top:var(--hdr,54px);z-index:6;
  display:flex;align-items:center;gap:11px;flex-wrap:wrap;
  margin:0 -10px;padding:10px;
  background:var(--header-bg-strong);backdrop-filter:blur(12px);
  -webkit-backdrop-filter:blur(12px);
  border-bottom:1px solid transparent;transition:border-color .14s}
/* Only once it has actually stuck. A rule under every heading all the time
   is noise; this line is what says the bar is floating over rows rather
   than sitting in the flow with them. */
.bhead.stuck{border-bottom-color:var(--border)}
.bhead h2{font:600 20px/1.2 var(--font-display);letter-spacing:-0.02em;margin:0}
.bhead .n{color:var(--muted);font-family:var(--font-mono);font-size:12px}
/* The bucket's own colour, so the bar is identified before it is read —
   the same colour the filter pill for this bucket carries. */
.bhead .bdot{width:9px;height:9px;border-radius:50%;flex:none;
  background:var(--bc,var(--muted))}
.bhead .btop{margin-left:auto;background:none;border:0;cursor:pointer;
  color:var(--muted);font:400 12px/1 var(--font-mono);letter-spacing:.06em;
  padding:5px 7px;border-radius:var(--r-sm)}
.bhead .btop:hover{color:var(--ink);background:var(--surface-high)}
.lock{color:var(--accent);font-weight:500}
.bnote{color:var(--muted);font-size:14px;margin:6px 0 16px;max-width:80ch}

/* ---- correcting a bucket ----------------------------------------------
   The rules in mailroom/classify.py are keywords and domain lists, so some
   mail lands in the wrong pile. Saying so is one click, on the line that
   already explains why it was filed where it was — the correction belongs
   next to the reasoning it corrects. */
.fixb{background:var(--btn-fill);border:1px solid var(--btn-line);
  border-radius:var(--r-pill);
  color:var(--muted);cursor:pointer;margin-left:9px;padding:3px 10px;
  font:400 11px/1.5 var(--font-mono);letter-spacing:.06em;
  text-transform:uppercase}
.fixb:hover{border-color:var(--btn-line-hover);color:var(--ink)}
.fix{display:none;margin:14px 0 4px;padding:13px 11px;
  background:var(--surface-lowest);border:1px solid var(--border);
  border-radius:var(--r)}
.fix.on{display:block}
.fix .fl{color:var(--muted);font-size:13px;margin-bottom:9px}
/* One row, by the same means as the filter pills at the top: the buttons
   shrink and the names ellipsize, with the whole name in the tooltip. It
   scrolled sideways before, which put the last choices behind a gesture
   nobody makes inside a page that scrolls the other way. */
.fix .fb{display:flex;gap:5px;flex-wrap:nowrap;margin-bottom:12px}
.fix .fb button{display:flex;align-items:center;gap:6px;cursor:pointer;
  background:var(--btn-fill);border:1px solid var(--btn-line);
  border-radius:var(--r-pill);padding:7px 9px;color:var(--ink);
  flex:0 1 auto;min-width:0;
  font:400 11.5px/1 var(--font-body);white-space:nowrap}
.fix .fb button .nm{overflow:hidden;text-overflow:ellipsis;min-width:1.5em}
.fix .fb button:hover{border-color:var(--btn-line-hover);
  background:var(--surface-high)}
.fix .fb button .dot{flex:none;width:6px;height:6px}
.fix .fs{display:flex;gap:14px;flex-wrap:wrap;color:var(--muted);
  font-size:13px}
.fix .fs label{display:flex;align-items:center;gap:7px;cursor:pointer}
.fix input[type=radio]{appearance:none;-webkit-appearance:none;margin:0;
  width:14px;height:14px;flex:none;border:1px solid var(--border-strong);
  border-radius:50%;background:var(--bg);cursor:pointer;display:grid;
  place-content:center}
.fix input[type=radio]:checked{border-color:var(--accent)}
.fix input[type=radio]:checked::after{content:"";width:6px;height:6px;
  border-radius:50%;background:var(--accent)}
/* A message sitting somewhere because you put it there, not because a rule
   guessed. Worth marking on the row: it is the one label on this page that
   came from a person. */
.tag.moved{background:var(--indigo-fill);color:var(--indigo-ink)}
.corr{display:flex;align-items:center;gap:10px;padding:9px 0;
  border-bottom:1px solid var(--border);font-size:13px;flex-wrap:wrap}
.corr:last-child{border-bottom:none}
.corr .cm{font-family:var(--font-mono);font-size:12px;color:var(--ink);
  overflow:hidden;text-overflow:ellipsis}
.corr .cs{color:var(--muted);font-size:12px}
.corr .cx{margin-left:auto}

/* ---- things that moved into the header and the toast stack ------------ */
/* Both tabs put the same two controls in the same place: a search box and
   the tab's one action, together at the right end of the bar. The box is
   the width of the button beside it rather than the width of the bar —
   a 420px field for a name is a field that looks like the page's subject. */
.hslot{display:flex;align-items:center;gap:8px;flex:1;margin-left:8px;
  justify-content:flex-end}
.hsearch{width:140px;flex:none;background:var(--surface);
  border:1px solid var(--btn-line);border-radius:var(--r-sm);
  color:var(--ink);padding:7px 12px;font:400 13px/1 var(--font-body)}
.hsearch:focus{outline:none;border-color:var(--accent);width:260px}
.hsearch{transition:width .14s}
.hslot .btn{font-size:13px;padding:7px 14px;white-space:nowrap}

/* The CRM's count line and its filters on one row. */
.crmhead{display:flex;align-items:flex-end;gap:18px;flex-wrap:wrap;
  justify-content:space-between}
/* The sentence gets the room first and the filters take what is left: at
   32px the count wraps to two lines long before the dropdowns would have
   to, and a headline broken across two lines to keep a select box on one
   is the wrong trade. Both wrap onto separate rows on a narrow window. */
.crmhead .crmwords{min-width:min(560px,100%);flex:1 1 560px}
.crmhead .toolbar{margin-bottom:14px;flex:0 1 auto}
.btn.shuf{font-size:13px;padding:8px 13px}

/* A pill you can put away. The button only appears on hover or focus, so
   a row of pills does not read as a row of close buttons. */
.hpill summary{position:relative}
.hpill .hx{background:none;border:0;color:var(--muted);cursor:pointer;
  font-size:15px;line-height:1;padding:0 2px;margin-left:8px;opacity:0;
  transition:opacity .12s,color .12s}
.hpill:hover .hx,.hpill .hx:focus{opacity:1}
.hpill .hx:hover{color:var(--ink)}

/* Warnings, in the same column and with the same standing as a reminder. */
.toast.warn{border-color:rgba(var(--warn-rgb),.38);
  background:var(--float-warn)}
.toast.warn .tt{color:var(--warn)}
.toast.warn.bad{border-color:rgba(255,180,171,.42);
  background:var(--float-bad)}
.toast.warn.bad .tt{color:var(--error)}
.toast.warn .tx{font-size:12.5px}

/* Reminders, in the toast stack, with no timer on them. */
.toast.rem{border-color:rgba(var(--good-rgb),.34);
  background:var(--float-rem)}
.toast.rem .tt{color:var(--accent)}
.toast.rem .tt{flex-wrap:wrap}
.toast.rem .rwhen{margin-left:auto;font:400 11px/1 var(--font-mono);
  color:var(--muted)}
.toast.rem .tact{flex-wrap:wrap}
.toast.rem .tx a{color:var(--ink);text-decoration:none;
  border-bottom:1px solid rgba(var(--good-rgb),.45)}
.toast.rem .tx a:hover{border-bottom-color:var(--accent)}

/* Warnings, listed in Settings whether or not they are showing. */
.wrow{display:flex;gap:14px;align-items:flex-start;justify-content:space-between;
  padding:11px 0;border-bottom:1px solid var(--border);font-size:14px}
.wrow:last-child{border-bottom:0}
.wrow.off{opacity:.55}
/* Never let it wrap: a padded inline span breaking across two lines
   draws as two boxes, and reads as two tags. */
.wrow .wtag,.remrow .wtag{white-space:nowrap;font:400 10.5px/1 var(--font-mono);letter-spacing:.08em;
  text-transform:uppercase;color:var(--muted);border:1px solid var(--border);
  border-radius:var(--r-pill);padding:3px 7px;margin-left:6px}
.wrow .btn{flex:none;font-size:12px;padding:6px 12px}

/* Sent, in Settings. One line per reply that left: subject, who to whom,
   when, and the x that puts the line away. The subject is the part that
   gives, so it is the one that ellipses. */
.srow{display:flex;gap:12px;align-items:baseline;padding:9px 0;
  border-bottom:1px solid var(--border);font-size:13.5px}
.srow:last-of-type{border-bottom:0}
/* A failed send, or one that went but was never filed, says why on its own
   line rather than behind a hover: it is the whole reason the row is here. */
.srow{flex-wrap:wrap}
.srow .swhy{flex:1 0 100%;margin:2px 0 0;font:400 11.5px/1.5 var(--font-mono);
  color:var(--muted)}
.srow .ssub{flex:1 1 auto;min-width:0;color:var(--ink);font-weight:500;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.srow .swho{flex:0 1 auto;min-width:0;font:400 11.5px/1.5 var(--font-mono);
  color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.srow .swhen{flex:none;font:400 11.5px/1.5 var(--font-mono);color:var(--muted)}
.srow .sdrop{flex:none;background:none;border:0;padding:0 2px;cursor:pointer;
  font:400 16px/1 var(--font-body);color:var(--muted);border-radius:var(--r-sm);
  transition:color .12s}
.srow .sdrop:hover{color:var(--ink)}
.srow .sdrop:focus-visible{outline:none;box-shadow:0 0 0 3px var(--accent-ring)}

.msg{background:var(--surface);border:1px solid var(--border);
  border-radius:var(--r);margin-bottom:8px;overflow:hidden;
  transition:border-color .14s,background .14s}
.msg:hover{border-color:var(--border-strong)}
/* Interactive glow instead of a shadow, per the elevation guidance. */
.msg.hot{border-color:rgba(0,229,153,.35);
  box-shadow:0 0 0 1px var(--accent-glow)}
.msg.hot:hover{border-color:var(--accent)}
.row{display:flex;gap:14px;align-items:flex-start;
  padding:var(--row-pad,15px) 17px;cursor:pointer}
.av{width:36px;height:36px;border-radius:50%;flex:none;display:grid;
  place-items:center;background:var(--surface-highest);color:var(--muted-bright);
  font:600 12px/1 var(--font-mono);letter-spacing:.04em}
.mid{min-width:0;flex:1}
.top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.who{font-weight:600;color:var(--primary)}
.tag{padding:4px 9px;border-radius:var(--r-pill);background:var(--surface-highest);
  color:var(--muted)}
.tag.acct{background:var(--indigo-fill);color:var(--indigo-ink)}
.tag.red{background:var(--error-fill);color:var(--error)}
.tag.unread{background:var(--accent-fill);color:var(--accent)}
.subj{margin-top:4px;color:var(--ink)}
.snip{color:var(--muted);font-size:14px;margin-top:3px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* On the copy side, at the end of the tag line: the row reads as one
   block of text on the left and one group of buttons on the right,
   instead of the date sitting between them. */
.when{color:var(--muted);font:400 11.5px/1.5 var(--font-mono);
  font-variant-numeric:tabular-nums;white-space:nowrap}
.body{display:none;padding:2px 17px 20px 67px;border-top:1px solid var(--border)}
.msg.expanded{background:var(--surface-high)}
.msg.expanded .body{display:block}
.msg.expanded .snip{display:none}

/* ---- an opened message is a frame, not a page ---------------------------
   The banner at the top carries every button, the reply and its Send sit
   at the bottom, and the mail scrolls between them. Both bars stay on
   screen, so Handled and Send are where they were when you opened it. A
   long thread used to put its own Send button two screens below the fold,
   and reaching it meant scrolling past the mail you had just read.

   `tall` is set by toggle(), and only for a message that would not fit
   anyway. Short mail keeps the old behaviour and grows to what it needs:
   a three-line notification does not want two thirds of the screen, and
   giving it that is how a frame turns into empty space.

   The height has to be definite rather than a max: the two panes below
   have flex-basis 0, so with an auto height there is no free space to
   share out and both collapse to nothing. That is also what makes the
   split exactly two thirds and one third instead of the ratio of however
   long the mail happens to be. */
/* What the card has to clear: the page header, the bucket header that
   sticks under it, and a little air. One number, read back by fitOpen()
   so the measurement and the layout cannot drift apart. */
:root{--frame-chrome:116px}
.msg{scroll-margin-top:108px}
.msg.expanded.tall{display:flex;flex-direction:column;
  height:calc(100vh - var(--frame-chrome))}
.msg.expanded.tall>.row{flex:none}
.msg.expanded.tall>.body{flex:1;min-height:0;display:flex;flex-direction:column;
  overflow:hidden;padding-bottom:0}
/* The body indents 67px to sit under the avatar, which is a column of
   nothing once the message is open — and the pane scrolls, so anything
   pulled back out of that gutter with a negative margin gets clipped
   rather than widened. Give the width back instead: it is what lets seven
   bucket buttons sit on one row, and the mail reads better for it too. */
.msg.expanded .body{padding-left:22px}
/* The mail takes what is left, not a fixed two-thirds: the reply is as
   tall as its own text, so a four-line answer shows four lines of box and
   gives the rest back to the message it is answering. */
.msg.expanded.tall .mbody{flex:1 1 auto;min-height:80px;overflow-y:auto;
  padding-right:10px}
.msg.expanded.tall .reply{flex:0 0 auto;display:flex;
  flex-direction:column;margin-top:0}
.msg.expanded.tall .rlbl,.msg.expanded.tall .rscaf{flex:none}
.msg.expanded.tall .rtext{flex:none;resize:none}
.msg.expanded.tall .ractions{flex:none;border-top:1px solid var(--border);
  margin-top:0;padding:11px 0 14px}
pre.txt{white-space:pre-wrap;word-wrap:break-word;
  font:400 13px/1.6 var(--font-mono);margin:16px 0;color:var(--muted-bright)}
/* To and Cc above the body, as Mail puts them: who else is on the
   thread is part of reading it (2026-09-25). */
.rcpt{font-size:13px;color:var(--muted);margin:0 0 10px;line-height:1.5}
.rcpt b{font-weight:500;color:var(--muted-bright);margin-right:4px}
.rcpt .you{color:var(--muted)}
.meta{font-size:13px;color:var(--muted);margin-top:14px;
  border-top:1px solid var(--border);padding-top:11px;
  font-family:var(--font-mono);letter-spacing:0}

/* ---- crm block inside a message ----
   `.crmblock`, not `.crm`: the button in the banner is `.act crm`, so this
   rule was styling both and giving the button 12px of padding and a mint
   left border the other three did not have. */
.crmblock{background:var(--surface-lowest);border:1px solid var(--border);
  border-left:2px solid var(--accent);border-radius:var(--r);
  padding:12px 14px;margin:16px 0;font-size:14px}
.crmblock b{color:var(--primary)}
.crm-sub{color:var(--muted)}
.crm-span{color:var(--muted);font:400 12px/1.5 var(--font-mono);margin-top:3px;
  font-variant-numeric:tabular-nums}
.crm-note{color:var(--muted-bright);margin-top:8px;padding-top:8px;
  border-top:1px solid var(--border);font-size:13px}
/* A guess, drawn as one: the mint left border says "this is who wrote to
   you", and a candidate has not earned it. */
.crmblock.guess{border-left-color:var(--muted)}
.crm-guess{font-family:var(--font-mono);font-size:11px;font-weight:600;
  letter-spacing:.1em;text-transform:uppercase;color:var(--warn);
  margin-bottom:6px}

/* ---- redaction ---- */
.redbox{background:var(--error-fill);border:1px solid rgba(255,180,171,.22);
  border-radius:var(--r);padding:11px 14px;margin:16px 0;font-size:13px;
  color:var(--error)}
.redbox b{color:var(--error)}
.caveat{display:block;margin:6px 0;color:rgba(255,180,171,.72)}
mark{background:var(--error-fill);color:var(--error);padding:1px 5px;
  border-radius:var(--r-sm);font-family:var(--font-mono);font-size:.86em;
  font-weight:600}

.empty{color:var(--muted);font-style:italic;padding:12px 0}
footer{max-width:1100px;margin:0 auto;padding:0 28px 70px;color:var(--muted);
  font-size:13px;border-top:1px solid var(--border);padding-top:22px}
footer code,code.path{background:var(--surface-highest);padding:2px 6px;
  border-radius:var(--r-sm);font-family:var(--font-mono);font-size:12px;
  color:var(--muted-bright)}

/* ---- crm tab ---- */
.toolbar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 18px}
.toolbar input[type=search],.toolbar select{padding:10px 13px;
  border:1px solid var(--border);border-radius:var(--r);
  font:400 14px/1.4 var(--font-body);background:var(--surface-lowest);
  color:var(--ink);transition:border-color .12s,box-shadow .12s}
.toolbar input[type=search]{flex:1;min-width:220px}
.toolbar input[type=search]:focus,.toolbar select:focus{outline:none;
  border-color:var(--primary);box-shadow:0 0 0 3px var(--focus-ring)}
.count{color:var(--muted);font:400 12px/1 var(--font-mono)}
/* No overflow:hidden — it would make the sticky header inside inert.
   Corners are rounded on the header and the last row instead. */
.clist{border:1px solid var(--border);border-radius:var(--r);
  background:var(--surface)}
/* Bulk bar. Only rendered when something is selected, so the CRM tab is
   unchanged until the reader opts into selecting.

   Fixed to the bottom of the viewport rather than sitting above the list:
   in flow it scrolled away, and selecting a contact 200 rows down meant
   scrolling back to the top to act on it. The top of the viewport is
   already taken by the sticky column header, so stacking another bar there
   would fight it every time this one appeared or vanished. Out of flow
   also means the rows no longer shift down when it opens.

   z-index sits below the drawer scrim (20), so an open contact covers it. */
.bulk{display:none;align-items:center;gap:10px;padding:11px 15px;
  position:fixed;bottom:20px;left:50%;transform:translateX(-50%);
  width:min(1044px,calc(100vw - 32px));z-index:15;
  background:var(--float-accent);backdrop-filter:blur(14px);
  -webkit-backdrop-filter:blur(14px);
  border:1px solid var(--float-accent-line);border-radius:var(--r-md);
  flex-wrap:wrap}
.bulk.on{display:flex}
/* Room for the bar so it never covers content. The footer is a sibling of
   main, not inside it, so padding main alone left the last footer line
   sitting behind the bar. */
body.picking footer{padding-bottom:150px}
.bulk .n{font-family:var(--font-mono);font-size:12px;letter-spacing:.06em;
  text-transform:uppercase;color:var(--accent)}
.bulk .sp{margin-left:auto}
/* Checkboxes are drawn rather than native: the platform control paints a
   filled white block, which on a near-black canvas reads as the brightest
   thing on the page. An outlined rectangle whose interior is the page
   background sits back where it belongs, and the checked state is carried
   by a mint rule and tick instead of a fill. Applies to every checkbox on
   the page, not just the CRM rows, so the settings toggles match. */
input[type=checkbox]{
  appearance:none;-webkit-appearance:none;margin:0;flex:none;
  width:16px;height:16px;border:1px solid var(--border-strong);
  border-radius:var(--r-sm);background:var(--bg);cursor:pointer;
  display:grid;place-content:center;
  transition:border-color .12s,box-shadow .12s}
input[type=checkbox]:hover{border-color:var(--muted)}
input[type=checkbox]::after{
  content:"";width:9px;height:5px;margin-top:-2px;
  border-left:2px solid var(--accent);border-bottom:2px solid var(--accent);
  transform:rotate(-45deg) scale(0);transition:transform .12s}
input[type=checkbox]:checked{border-color:var(--accent)}
input[type=checkbox]:checked::after{transform:rotate(-45deg) scale(1)}
input[type=checkbox]:focus-visible{outline:none;
  box-shadow:0 0 0 3px var(--accent-ring)}
.selbox{cursor:pointer}
/* The hit target is grown with an absolutely positioned pseudo-element
   rather than with padding, so it stays generous without widening the
   grid column. A bare 16px box is a miss waiting to happen. */
.pickcell{position:relative;display:grid;place-items:center;cursor:pointer}
.pickcell::before{content:"";position:absolute;inset:-9px -10px;
  border-radius:var(--r-sm)}
.selall{display:flex;align-items:center;gap:8px;color:var(--muted);
  font-family:var(--font-mono);font-size:11px;letter-spacing:.08em;
  text-transform:uppercase;cursor:pointer;user-select:none}
.tick{color:var(--accent);flex:none;font-size:13px}
.tick.off{color:var(--tick-off)}

/* One grid definition shared by the header and every row, so the columns
   line up by construction rather than by keeping two sets of widths in
   agreement by hand. */
.crow,.chead{display:grid;align-items:center;gap:14px;padding:12px 16px;
  grid-template-columns:16px 14px minmax(0,1.5fr) minmax(0,1fr)
                        minmax(0,1.4fr) 150px}

/* Sticky beneath the page header. --hdr is measured at runtime: the header
   wraps to two lines on a narrow window, and a hard-coded offset would
   either leave a gap or hide the first row behind it. */
.chead{position:sticky;top:var(--hdr,54px);z-index:5;
  background:var(--surface-highest);
  border-bottom:1px solid var(--border);
  border-radius:var(--r) var(--r) 0 0;
  color:var(--muted);font-family:var(--font-mono);font-size:11px;
  font-weight:600;letter-spacing:.1em;text-transform:uppercase;
  padding-top:10px;padding-bottom:10px;user-select:none}
.chead .so{display:flex;align-items:center;gap:5px;cursor:pointer;
  min-width:0;color:var(--muted);background:none;border:none;padding:0;
  font:inherit;letter-spacing:inherit;text-transform:inherit;text-align:left}
.chead .so:hover{color:var(--ink)}
.chead .so.on{color:var(--accent)}
.chead .ar{font-size:8px}
.chead .st{justify-content:flex-end}

.crow{cursor:pointer;border-bottom:1px solid var(--border);
  transition:background .1s}
.crow:last-child{border-bottom:none;border-radius:0 0 var(--r) var(--r)}
.crow:hover{background:var(--surface-high)}
.crow.sel{background:var(--accent-fill)}
.crow .nm{font-weight:600;color:var(--primary);min-width:0;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.crow .co{color:var(--muted);font-size:13px;min-width:0;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.crow .ad{color:var(--muted-bright);font:400 12px/1.4 var(--font-mono);
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.crow .ad.none{color:var(--muted-dim);font-style:italic;font-family:var(--font-body)}
.crow .st{display:flex;gap:6px;justify-content:flex-end;min-width:0;
  overflow:hidden}

/* The reminder column, when the filter is one of the two that is about
   reminders. The table gets wider rather than squeezing the rest. */
.withrem .crow,.withrem .chead{grid-template-columns:16px 14px minmax(0,1.4fr)
  minmax(0,0.9fr) minmax(0,1.2fr) 150px 150px}
.crow .rm{font:400 12px/1.4 var(--font-mono);color:var(--muted-bright);
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.crow .rm i{font-style:normal;color:var(--muted)}
.crow .rm.due{color:var(--warn)}
.crow .rm.due i{color:var(--warn)}

@media (max-width:820px){
  .crow,.chead{grid-template-columns:16px 14px minmax(0,1.4fr)
                                     minmax(0,1.4fr) 96px}
  .crow .co,.chead .co{display:none}
  .withrem .crow,.withrem .chead{grid-template-columns:16px 14px
    minmax(0,1.3fr) minmax(0,1.3fr) 120px 96px}
}
.edited{background:var(--indigo-fill);color:var(--indigo-ink);border-radius:var(--r-pill);
  padding:4px 9px;flex:none}
.met{background:var(--accent-fill);color:var(--accent);border-radius:var(--r-pill);
  padding:4px 9px;flex:none}
.new-tag{background:rgba(198,198,199,.14);color:var(--muted-bright);
  border-radius:var(--r-pill);padding:4px 9px;flex:none}
.phone-tag{background:var(--accent-fill);color:var(--accent);
  border-radius:var(--r-pill);padding:4px 9px;flex:none}
.dup-tag{background:rgba(var(--warn-rgb),.16);color:var(--warn);
  border-radius:var(--r-pill);padding:4px 9px;flex:none}
.dupblock{border:1px solid rgba(var(--warn-rgb),.45);border-radius:var(--r);
  padding:10px 12px;margin:0 0 14px}
.dupblock .cand{display:flex;align-items:center;gap:8px;justify-content:space-between}
.dupblock .dbtns{display:flex;gap:6px;flex-wrap:wrap}
.merge-tag{background:var(--indigo-fill);color:var(--indigo-ink);border-radius:var(--r-pill);
  padding:4px 9px;flex:none}
.choices{display:grid;gap:7px;margin:4px 0 6px}
.choice{display:flex;gap:10px;align-items:flex-start;padding:9px 11px;
  border:1px solid var(--border);border-radius:var(--r);cursor:pointer;
  background:var(--surface-lowest)}
.choice:hover{border-color:var(--border-strong)}
.choice span{font-size:14px;color:var(--ink);min-width:0}
.choice .cmeta{display:block;font-size:12px;color:var(--muted);
  font-family:var(--font-mono);margin-top:3px;overflow-wrap:anywhere}

/* ---- drawer: glassmorphism ---- */
.scrim{position:fixed;inset:0;background:var(--scrim);display:none;z-index:20}
.scrim.on{display:block}
.drawer{position:fixed;top:0;right:0;bottom:0;width:min(480px,92vw);
  background:var(--float);backdrop-filter:blur(14px);
  -webkit-backdrop-filter:blur(14px);
  border-left:1px solid var(--border);z-index:21;
  transform:translateX(100%);transition:transform .2s cubic-bezier(.4,0,.2,1);
  display:flex;flex-direction:column}
.drawer.on{transform:none}
/* Docked: opened from a message, so the mail stays readable and clickable
   beside it. No scrim — the point is working in both at once, and a scrim
   that dims the thing you are replying to defeats it. */
/* margin, not padding. Padding came out of main's 1100px content box, so
   opening the panel squeezed the message column from 1044px to 564px —
   every block reflowed and the text re-wrapped. A margin takes the space
   from outside the box instead, so the column keeps its width wherever the
   viewport has room for both, and only narrows when it genuinely cannot. */
body.docked main{margin-right:min(480px,92vw)}
body.docked .bulk{right:calc(min(480px,92vw) + 18px)}
@media (max-width:900px){
  body.docked main{margin-right:0}
}
/* The same height as the page header, so the two rules across the top of
   the screen are one line rather than two a few pixels apart. --hdr is
   the header's measured height, which changes when it wraps on a narrow
   window; box-sizing keeps the border inside that number, and min-height
   lets a long name push the panel's own header taller if it has to. */
.dhead{padding:10px 24px;border-bottom:1px solid var(--border);
  min-height:var(--hdr,60px);box-sizing:border-box;
  display:flex;align-items:center;gap:12px}
.dhead h3{margin:0;font:600 20px/1.25 var(--font-display);
  letter-spacing:-0.02em;flex:1;color:var(--primary)}
.dbody{overflow-y:auto;padding:20px 24px 30px;flex:1}
.x{border:none;background:none;font-size:22px;line-height:1;color:var(--muted);
  cursor:pointer;padding:0 4px}
.x:hover{color:var(--primary)}
.f{margin-bottom:16px}
.f label{display:block;color:var(--muted);margin-bottom:6px}
/* Checkboxes are excluded rather than patched up afterwards. They are
   drawn out of a border and a background by the rule above, so this
   full-width text-box styling both stretches one and paints over the box
   until nothing of it is left — which is how the Confirmed control came
   to be invisible for a while. No .f field holds a checkbox today; the
   exclusion is what stops the next one repeating it. */
.f input:not([type=checkbox]),.f textarea,.f select{width:100%;padding:9px 12px;
  border:1px solid var(--border);border-radius:var(--r);
  font:400 14px/1.5 var(--font-body);background:var(--surface-lowest);
  color:var(--ink);transition:border-color .12s,box-shadow .12s}
.f input:not([type=checkbox]):focus,.f textarea:focus,.f select:focus{outline:none;
  border-color:var(--primary);box-shadow:0 0 0 3px var(--focus-ring)}
.f textarea{min-height:80px;resize:vertical;font-size:13px}
.f .hint{font-size:12px;color:var(--muted);margin-top:4px}

/* ---- addresses ---------------------------------------------------------
   A contact is one person with several ways to reach them, so they are a
   list and not a field. The tag box is narrow and the buttons are small
   on purpose: the address is what you read down the column, and the row
   should not make its own controls the loudest thing in it. */
.arow{display:grid;grid-template-columns:1fr 132px auto auto;gap:7px;
  align-items:center;margin-bottom:7px}
.arow .amini{font:500 12px/1 var(--font-body);padding:8px 10px;
  border:1px solid var(--border);border-radius:var(--r-sm);
  background:transparent;color:var(--muted);cursor:pointer;white-space:nowrap;
  transition:border-color .12s,color .12s,background .12s}
.arow .amini:hover:not(:disabled){border-color:var(--border-strong);
  color:var(--ink)}
.arow .amini:disabled{cursor:default}
/* The primary is stated, not implied by position: a list where the first
   row is special looks like a list where the order is arbitrary. */
.arow .amini.on{border-color:rgba(0,229,153,.45);color:var(--accent);
  background:var(--accent-fill);opacity:1}
.arow .amini.drop:hover{border-color:rgba(255,180,171,.5);color:var(--error)}
.aadd{margin-top:2px}
/* Mint glow marks an unsaved local change — an "active" state. The glow
   alone for a button: its border already carries whether it is on, and
   overwriting that would lose the state to show the change. */
.f.changed input,.f.changed textarea,.f.changed select{
  border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-ring-soft)}
.f.changed .btn{box-shadow:0 0 0 3px var(--accent-ring-soft)}
/* ---- view mode ---------------------------------------------------------
   The panel opens showing the contact, not a form. Reading is what you do
   most; a screen of input boxes makes you parse widgets to find a phone
   number, and it invites edits you did not come to make.
   ------------------------------------------------------------------------ */
.vsub{color:var(--muted-bright);font-size:14px;margin:-6px 0 18px}
.vsub .at{color:var(--muted)}
.vrow{display:grid;grid-template-columns:104px 1fr;gap:4px 14px;
  padding:7px 0;border-bottom:1px solid var(--hair);
  font-size:13.5px;align-items:baseline}
.vrow:last-of-type{border-bottom:0}
.vrow dt{color:var(--muted);font-family:var(--font-mono);font-size:11px;
  letter-spacing:.06em;text-transform:uppercase}
.vrow dd{margin:0;color:var(--ink);word-break:break-word}
.vrow dd a{color:var(--accent);text-decoration:none}
.vrow dd a:hover{text-decoration:underline}
.vrow.multi dd div+div{margin-top:3px}
.vempty{color:var(--muted);font-size:13px;font-style:italic;margin:14px 0 4px}
.vtag{display:inline-block;border:1px solid var(--border);border-radius:999px;
  padding:1px 9px;font-size:12px;color:var(--muted-bright);margin-right:5px}
.vtag.on{border-color:rgba(0,229,153,.4);color:var(--accent)}
/* Edit, in the header rather than the footer: it changes what the panel is,
   which is a different kind of act from the buttons that change the data. */
.dedit{border:1px solid var(--btn-line);background:var(--btn-fill);
  border-radius:var(--r);
  color:var(--muted-bright);font:500 13px/1 var(--font-body);
  padding:7px 13px;cursor:pointer;transition:border-color .12s,color .12s}
.dedit:hover{border-color:var(--primary);color:var(--ink)}
/* ---- form sections ----------------------------------------------------- */
.fsec{font-family:var(--font-mono);font-size:10.5px;letter-spacing:.1em;
  text-transform:uppercase;color:var(--muted);margin:24px 0 12px;
  padding-bottom:7px;border-bottom:1px solid var(--border)}
.fsec:first-child{margin-top:4px}
.frow{display:grid;grid-template-columns:1fr 1fr;gap:0 12px}
@media (max-width:520px){ .frow{grid-template-columns:1fr} }
.ro{border-top:1px solid var(--border);margin-top:22px;padding-top:18px;
  font-size:13px;color:var(--muted)}
.ro b{color:var(--ink)}
.ro dl{display:grid;grid-template-columns:auto 1fr;gap:6px 16px;margin:0}
.ro dt{color:var(--muted);font-family:var(--font-mono);font-size:11px;
  letter-spacing:.06em;text-transform:uppercase;padding-top:2px}
.ro dd{margin:0;color:var(--muted-bright)}
.ro a{color:var(--accent);text-decoration:none}
.ro a:hover{text-decoration:underline}
.cdrop{margin-left:6px}
.cand{border:1px solid var(--border);border-radius:var(--r);padding:11px 13px;
  margin-bottom:8px;font-size:13px;background:var(--surface-lowest)}
.cand .ce{font-family:var(--font-mono);font-size:12px;color:var(--ink)}
.dfoot{border-top:1px solid var(--border);padding:16px 24px;display:flex;
  gap:9px;align-items:center;background:var(--float-foot)}
.dstate{color:var(--muted);font:400 11px/1 var(--font-mono);
  letter-spacing:.06em;margin-left:auto;text-transform:uppercase}

/* ---- buttons: solid white primary, border-only secondary ---- */
.btn,.cand button{font:500 14px/1 var(--font-body);padding:9px 16px;
  border-radius:var(--r);border:1px solid var(--btn-line);
  background:var(--btn-fill);cursor:pointer;color:var(--ink);
  transition:border-color .12s,background .12s,color .12s}
.btn:hover:not(:disabled),.cand button:hover{border-color:var(--btn-line-hover);
  background:var(--surface-highest)}
.btn.primary{background:var(--primary);border-color:var(--primary);
  color:var(--on-primary);font-weight:600}
.btn.primary:hover:not(:disabled){background:var(--primary-hover);border-color:var(--primary-hover)}
.btn:disabled{opacity:.35;cursor:default}
/* A button that holds a state rather than firing and forgetting. Mint-on,
   the same language Handled uses in the digest, so "this is switched on"
   reads the same wherever it appears. */
.btn.on{border-color:rgba(0,229,153,.45);color:var(--accent);
  background:var(--accent-fill)}
.btn.on:hover:not(:disabled){border-color:var(--accent);
  background:var(--accent-ring)}
.cand button{margin-top:8px;font-size:12px;padding:5px 11px;
  font-family:var(--font-mono);letter-spacing:.04em}

/* ---- health banner ----
   The point of automation is that nobody watches it. A scheduled fetch
   that quietly stops leaves a page that looks fine and is days old, so
   staleness and partial fetches are stated at the top of every tab
   rather than left in a log nobody opens. */
.thread{border:1px solid var(--border);border-radius:var(--r);
  margin-bottom:var(--row-gap,10px);overflow:hidden;
  background:var(--surface)}
.thread.done{opacity:.42}
.thread.done .thead .subj{text-decoration:line-through;
  text-decoration-color:var(--muted)}
.thead{display:flex;gap:14px;padding:var(--row-pad,15px) 17px;
  align-items:flex-start;border-bottom:1px solid var(--border);
  background:var(--surface-high)}
.thead .subj{font-weight:600;margin-top:3px}
/* Level with the buttons on the messages underneath, not with the edge of
   the thread: .tmsgs insets each row by 10, its border by 1 and .row's own
   padding by 17, where .thead stops at 17. The 11 is the difference, so
   the whole column lines up. Centred, because the head is one line of
   copy and one button and there is nothing to align to the top of. */
.thead .acts{align-self:center;flex-direction:row;margin-right:11px}
.tag.count{background:rgba(var(--good-rgb),.10);color:var(--accent)}
/* Folded by default. The head is the newest message in the thread and is
   a summary of it; opening one is a decision, the way opening a message
   is. */
.thead{cursor:pointer}
.thead:hover{background:var(--surface-highest)}
.tmsgs{display:none;padding:8px 10px 10px}
.thread.unfolded .tmsgs{display:block}
.thread.unfolded .thead .snip{display:none}
/* A caret, so the head reads as something that opens. */
.thead .mid{position:relative}
.thead .subj::after{content:"";display:inline-block;width:6px;height:6px;
  margin-left:9px;vertical-align:2px;border-right:1.5px solid var(--muted);
  border-bottom:1.5px solid var(--muted);transform:rotate(45deg);
  transition:transform .14s}
.thread.unfolded .thead .subj::after{transform:rotate(-135deg)
  translate(-2px,-2px)}
.tmsgs .msg{margin-bottom:6px;background:transparent}
.tmsgs .msg:last-child{margin-bottom:0}
/* The thread head carries one CRM button, so the messages under it would
   each repeat it — but only when they are all from the same person. A
   thread with two correspondents in it has two contacts to reach and one
   button, which reached whichever of them happened to be first and left
   the other with no way in at all. one sender, in a thread headed by
   someone else, simply could not be added.

   So: hidden when the thread is one person talking, shown per message
   when it is more than one. `onesender` is set in threadHtml, where the
   group is already in hand. */
.tmsgs.onesender .msg .acts .crm{display:none}
/* ---- notifications ----
   Top left, out of the way of the reading column, and self-dismissing.
   These replaced modal dialogs for everything that is only telling you
   something: a dialog for "sent" makes you acknowledge a thing you already
   knew, in the middle of the next thing you were doing. */
.toasts{position:fixed;top:74px;left:12px;z-index:60;display:flex;
  flex-direction:column;gap:9px;width:min(300px,calc(100vw - 24px));
  pointer-events:none;
  /* The stack scrolls rather than running off the bottom of the window
     (2026-09-11: two health banners and four reminders hid a "not
     attached" under the fold). The container keeps pointer-events off so
     clicks between toasts reach the page; a wheel over a toast still
     scrolls the stack, and a new toast scrolls itself into view. */
  max-height:calc(100vh - 86px);overflow-y:auto;scrollbar-width:none;
  padding-bottom:12px;box-sizing:border-box}
.toasts::-webkit-scrollbar{display:none}
/* One width for every notification. Reminders and warnings used to be
   sized to the margin beside the centred column, so the same stack held
   two shapes: a narrow reminder above a full-width "Fetched", which read
   as two kinds of thing rather than one list. They are the column's width
   now, like everything else in it. They can overlap the page on a narrow
   window, which is what a toast has always done. */
/* The page stays centred. Pushing it right to clear the column moved
   every page over, including the two with nothing in the column, and a
   layout that shifts depending on whether you have a reminder is worse
   than a card overlapping a margin. */
.toast{pointer-events:auto;background:var(--float);
  backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
  border:1px solid var(--border-strong);border-radius:var(--r);
  padding:12px 14px;box-shadow:var(--pop-shadow);
  animation:toastin .16s cubic-bezier(.4,0,.2,1)}
.toast.out{opacity:0;transform:translateX(-8px);transition:opacity .18s,
  transform .18s}
@keyframes toastin{from{opacity:0;transform:translateX(-10px)}
  to{opacity:1;transform:none}}
.toast .tt{font-weight:600;font-size:14px;color:var(--ink);
  display:flex;align-items:center;gap:8px}
.toast .tx{font-size:13px;color:var(--muted);margin-top:4px;line-height:1.5;
  white-space:pre-wrap;max-height:150px;overflow:auto}
.toast .tx code{background:var(--code-fill);padding:1px 5px;
  border-radius:var(--r-sm);font-size:12px}
.toast.ok{border-color:rgba(var(--good-rgb),.42)}
.toast.ok .tt{color:var(--accent)}
.toast.bad{border-color:rgba(255,180,171,.42)}
.toast.bad .tt{color:var(--error)}
.toast .tclose{margin-left:auto;background:none;border:0;color:var(--muted);
  cursor:pointer;font-size:16px;line-height:1;padding:0 2px}
.toast .tclose:hover{color:var(--ink)}
.toast .tact{margin-top:9px;display:flex;gap:7px;align-items:center}
.toast .tbtn{background:transparent;border:1px solid var(--border-strong);
  color:var(--ink);border-radius:var(--r-sm);padding:5px 11px;font:inherit;
  font-size:12px;cursor:pointer}
.toast .tbtn:hover{border-color:var(--accent);color:var(--accent)}
.toast .tbtn:disabled{color:var(--muted);border-color:var(--border);
  cursor:default}
.toast .tbtn:disabled:hover{color:var(--muted);border-color:var(--border)}
.toast .tcount{font-family:var(--font-mono);font-size:11px;color:var(--muted)}

.calrow{display:flex;gap:10px;flex-wrap:wrap}
/* ---- remind me, and the month it opens onto ----------------------------
   Every colour here is a token. A hardcoded one survives into the ground
   it cannot be read on, which is how the toasts came out as black on
   black the first time this page went light. */
.act.later.on{border-color:rgba(var(--warn-rgb),.5);color:var(--warn);
  background:rgba(var(--warn-rgb),.08)}
.tag.later{background:rgba(var(--warn-rgb),.14);color:var(--warn)}
.tag.back{background:var(--accent-fill);color:var(--accent)}

/* The five answers that cover most of "not now". Each says the day it
   means, so pressing one and reading the grid are the same act. */
/* One row, always: four chips sharing the width equally. `flex:1 1 0`
   rather than a wrap, so a week that swallows one of them (on a Friday,
   tomorrow IS Saturday) leaves three even chips rather than a short row
   and a stretched orphan. */
.rmquick{display:flex;gap:6px;margin-bottom:14px}
.rmq{flex:1 1 0;min-width:0;background:var(--surface);cursor:pointer;
  border:1px solid var(--border-strong);border-radius:var(--r);
  padding:7px 10px;font:inherit;font-size:12.5px;color:var(--ink);
  text-align:left;transition:border-color .12s,background .12s}
.rmq:hover{border-color:var(--btn-line-hover);background:var(--surface-high)}
.rmq.on{border-color:var(--accent);background:var(--accent-fill);
  color:var(--accent)}
.rmq span{display:block;font-family:var(--font-mono);font-size:11px;
  color:var(--muted);margin-top:2px}
.rmq.on span{color:var(--accent)}

.rmcal{border:1px solid var(--border);border-radius:var(--r);
  padding:10px 12px 12px;background:var(--surface)}
.rmtop{display:flex;align-items:center;justify-content:space-between;
  margin-bottom:8px}
.rmtop b{font:600 14px/1.3 var(--font-display);color:var(--ink)}
.rmnav{background:transparent;border:1px solid var(--border-strong);
  border-radius:var(--r);color:var(--ink);cursor:pointer;
  width:26px;height:26px;font-size:15px;line-height:1;padding:0}
.rmnav:hover{border-color:var(--accent);color:var(--accent)}
.rmdow,.rmgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:3px}
.rmdow{margin-bottom:4px}
.rmdow span{text-align:center;font-family:var(--font-mono);font-size:10px;
  letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
.rmday,.rmpad{height:30px}
.rmday{background:transparent;border:1px solid transparent;
  border-radius:var(--r);color:var(--ink);cursor:pointer;
  font:inherit;font-size:13px;font-variant-numeric:tabular-nums;padding:0}
.rmday:hover:not(:disabled){border-color:var(--btn-line-hover);
  background:var(--surface-high)}
.rmday:disabled{color:var(--muted-dim);cursor:default}
/* Today is marked but not selectable after seven in the morning — the
   ring says where you are in the month either way. */
.rmday.today{box-shadow:inset 0 0 0 1px var(--border-strong)}
/* `:hover` alone outweighs `.rmday.on`, so the day you had just picked
   went pale again the moment the pointer was still over it — which reads
   as the click not having landed. */
.rmday.on,.rmday.on:hover{background:var(--accent);border-color:var(--accent);
  color:var(--on-primary);font-weight:600}
.rmsum{margin:12px 0 0;font-size:13px;color:var(--muted)}
.rmsum b{color:var(--ink);font-weight:600}

.calrow{display:flex;gap:10px;flex-wrap:wrap}
.calrow .cf{flex:1 1 120px;min-width:110px}
.calnotes{min-height:150px;resize:vertical;font-size:12.5px;
  line-height:1.5;white-space:pre-wrap}
.act.cal{border-color:rgba(99,102,241,.5)}
.act.track.on{border-color:rgba(var(--good-rgb),.5);color:var(--accent)}
.act.cal.on{border-color:rgba(var(--good-rgb),.5);color:var(--accent);
  background:rgba(var(--good-rgb),.08)}
.calskip{margin-top:12px;padding-top:10px;border-top:1px solid var(--border)}
.mlink:disabled,select.mlink:disabled{opacity:.45;cursor:not-allowed}
select.mlink{appearance:none;background-image:none}

.mlink{width:100%;box-sizing:border-box;background:var(--surface);
  border:1px solid var(--border-strong);border-radius:var(--r);
  padding:8px 10px;font:inherit;font-size:13px;color:var(--ink)}
.mlink:focus{outline:none;border-color:var(--accent);
  box-shadow:0 0 0 3px var(--accent-ring)}

.reply{margin-top:12px;border-top:1px solid var(--border);padding-top:12px}
.rlbl{font-family:var(--font-mono);font-size:11px;letter-spacing:.06em;
  text-transform:uppercase;color:var(--muted);margin-bottom:8px}
.rscaf{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:9px}
/* Copy text and the language button are the two controls that are about
   the box rather than about what goes in it, so they sit together at the
   right end, away from the four that write something. */
/* The buttons that act on the text you have written sit right, in their
   own box. It was margin-left:auto on whichever happened to be first,
   which put them a row apart from each other the moment the card was
   narrow enough to wrap. A container wraps as one thing and keeps them
   on a line together. */
.rscaf .rside{display:flex;gap:6px;align-items:center;flex-wrap:wrap;
  margin-left:auto}
.rlang{font-family:var(--font-mono);font-size:11px;
  min-height:26px;letter-spacing:.04em}
/* The four are this message's own words rather than the standard four.
   A tint, not a badge: worth knowing, not worth announcing. */
.msg.written .rscaf .act{border-color:rgba(var(--good-rgb),.28)}
.act.drafter{border-color:rgba(var(--good-rgb),.4);color:var(--accent)}
.act.drafter:hover:not(:disabled){background:rgba(var(--good-rgb),.10);
  border-color:var(--accent)}
.redwrap{display:none}
.redwrap.on{display:block}
/* The redacted tag is a button now, so it has to be told what the spans
   beside it get for free: `font:inherit` picked up the row's 16px Inter
   and drew it half again the size of every other tag. */
button.tag{font:inherit;cursor:pointer;border:1px solid transparent;
  font-family:var(--font-mono);font-size:11px;font-weight:600;
  line-height:1;padding:3px 8px;
  letter-spacing:.1em;text-transform:uppercase}
button.tag.red:hover{border-color:var(--error)}
.rnote{display:none;font-size:12px;color:var(--muted);margin-bottom:8px;
  line-height:1.5}
.rnote.on,.rnote.bad{display:block}
.rnote.bad{color:var(--error);white-space:pre-wrap}
.rtext{width:100%;background:var(--surface);border:1px solid var(--border);
  border-radius:var(--r-sm);color:var(--ink);padding:11px 13px;
  font:400 14px/1.6 var(--font-body);resize:vertical;box-sizing:border-box}
.rtext:focus{outline:none;border-color:var(--accent)}
.ractions{display:flex;gap:6px;align-items:center;margin-top:9px;flex-wrap:wrap}
.act.send{border-color:rgba(var(--good-rgb),.45);color:var(--accent)}
.act.send:hover{background:rgba(var(--good-rgb),.10)}
/* Cc, above the box: who else is on this, and which of them to keep. */
.rcc{display:flex;gap:9px;flex-wrap:wrap;align-items:center;
  margin-bottom:9px;font-size:12px}
.rcc .rcclbl{font-family:var(--font-mono);font-size:10.5px;
  letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.rcc .rccp{display:flex;gap:5px;align-items:center;cursor:pointer;
  border:1px solid var(--border);border-radius:var(--r);padding:3px 8px;
  color:var(--muted-bright);transition:border-color .12s,color .12s}
.rcc .rccp:hover{border-color:var(--btn-line)}
.rcc .rccp.keep{border-color:var(--accent);color:var(--ink)}
.rcc .rccp input{margin:0}

.rto{font-family:var(--font-mono);font-size:11px;color:var(--muted);
  margin-left:auto;text-align:right;line-height:1.6}
.msg.done{opacity:.42}
.msg.done .subj{text-decoration:line-through;text-decoration-color:var(--muted)}
/* The buttons were a column beside the message, with the date and time
   sitting between them and the text. One row of buttons, then the date
   hard right: the things you press are together, and the thing you only
   read is not in the middle of them. */
.acts{display:flex;flex-direction:row;gap:6px;flex:none;
  align-self:center;padding-left:4px;flex-wrap:wrap;
  justify-content:flex-end}
/* Wrong bucket? asks about the message you are reading, so it turns up
   when there is one. On every closed row it was four words of noise. */
.msg:not(.expanded) .acts .rebucket{display:none}
/* One height for the row, set here rather than left to the padding: the
   buttons carry one, two and three words, and .crm used to pick up the
   CRM *block*'s padding as well, so four buttons meant to be a set were
   three different sizes. inline-flex centres the label inside it. */
.act{background:var(--btn-fill);border:1px solid var(--btn-line);
  color:var(--muted-bright);border-radius:var(--r-sm);
  display:inline-flex;align-items:center;justify-content:center;
  min-height:30px;padding:0 11px;font:inherit;font-size:12px;
  cursor:pointer;white-space:nowrap;transition:border-color .12s,color .12s,
  background .12s}
.act:hover{border-color:var(--btn-line-hover);color:var(--ink);
  background:var(--surface-highest)}
.act.tick.on{border-color:rgba(var(--good-rgb),.45);color:var(--accent);
  background:rgba(var(--good-rgb),.08)}
.act:disabled{opacity:.5;cursor:default}
.triage{display:flex;gap:10px;align-items:center;flex-wrap:wrap;
  margin:0 0 16px;font-size:13px;color:var(--muted)}
.triage .btn{font-size:13px}
.health{max-width:1100px;margin:0 auto;padding:0 28px}
.hbar{display:flex;gap:12px;align-items:flex-start;padding:12px 15px;
  border-radius:var(--r);margin-top:20px;font-size:14px;
  border:1px solid rgba(255,180,171,.3);background:var(--error-fill);
  color:var(--error)}
.hbar.due{border-color:rgba(var(--good-rgb),.30);
  background:rgba(var(--good-rgb),.07)}
.hbar.due a{color:var(--fg);text-decoration:none;border-bottom:1px solid
  rgba(var(--good-rgb),.45);cursor:pointer}
.hbar.due a:hover{border-bottom-color:var(--accent)}
.hbar .when{color:var(--accent);margin-left:8px}
.hbar .who{color:var(--muted);margin-left:8px}
.hbar .hacts{display:inline-flex;gap:6px;margin-left:10px;
  vertical-align:middle}
.hbar .hacts .act{padding:2px 9px;font-size:11px}
.hbar .hdet{display:flex;align-items:center;flex-wrap:wrap;gap:2px}
.hbar .hdet .hacts{margin-left:auto}
.hbar.warn{border-color:rgba(var(--warn-rgb),.32);
  background:rgba(var(--warn-rgb),.1);color:var(--warn)}
.hbar b{display:block;margin-bottom:2px}
.hbar .hdet{color:var(--muted-bright);font-size:13px;margin-top:3px}
.hbar code{background:var(--code-fill);padding:1px 5px;border-radius:var(--r-sm);
  font-family:var(--font-mono);font-size:12px}

/* ---- health, folded up -------------------------------------------------
   These were full-width bars, stacked, above every tab. Three of them —
   stale page, an account that failed, an account with a warning — pushed
   the actual mail below the fold on a laptop screen, every single day,
   including the days when the answer was "yes, still the same warning".

   A pill each now, in one row, opening on click. The wording in the pill
   is the whole finding: "2 accounts need attention", "3 days old". What
   opens is the detail — which account, which error, what to run — which is
   what you want once, not on every page load.

   A failed fetch opens itself. The page is missing mail in that state and
   showing it as a closed pill would be understating it: the detail is not
   a footnote, it is what the page cannot show you. */
.hrow{display:flex;gap:8px;flex-wrap:wrap;margin-top:18px;align-items:flex-start}
details.hpill{border:1px solid rgba(255,180,171,.3);background:var(--error-fill);
  color:var(--error);border-radius:var(--r-pill);font-size:13px;max-width:100%}
details.hpill[open]{border-radius:var(--r);flex:1 1 100%;padding-bottom:11px}
details.hpill.warn{border-color:rgba(var(--warn-rgb),.32);
  background:rgba(var(--warn-rgb),.1);color:var(--warn)}
details.hpill summary{cursor:pointer;padding:7px 14px;display:flex;
  align-items:center;gap:8px;list-style:none;user-select:none;
  font-weight:500}
details.hpill summary::-webkit-details-marker{display:none}
details.hpill summary::after{content:"";width:5px;height:5px;flex:none;
  border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;
  transform:rotate(45deg) translate(-1px,-1px);opacity:.65;
  transition:transform .14s}
details.hpill[open] summary::after{transform:rotate(-135deg) translate(-2px,-2px)}
details.hpill .hbody{padding:2px 15px 0 15px;color:var(--muted-bright);
  font-size:13px;line-height:1.55}
details.hpill .hdet{margin-top:4px}
details.hpill code{background:var(--code-fill);padding:1px 5px;
  border-radius:var(--r-sm);font-family:var(--font-mono);font-size:12px}

/* ---- redaction, folded up ---------------------------------------------
   Same problem, smaller box, opened far more often: every message with a
   pattern match carried four lines of caveat above its body. The caveat
   has to stay — a reader who takes this page as scrubbed will eventually
   paste a secret, and that is the whole reason the wording is what it is —
   but it does not have to be re-read every time a message is opened.

   The summary keeps the finding ("2× email removed"). The caveat is one
   click away, and the marker in the text stays exactly as visible as it
   was. */
details.redbox{background:var(--error-fill);
  border:1px solid rgba(255,180,171,.22);border-radius:var(--r-pill);
  margin:16px 0;font-size:13px;color:var(--error);display:inline-block;
  max-width:100%}
details.redbox[open]{border-radius:var(--r);display:block;padding-bottom:11px}
details.redbox summary{cursor:pointer;padding:6px 13px;list-style:none;
  display:flex;align-items:center;gap:8px;user-select:none}
details.redbox summary::-webkit-details-marker{display:none}
details.redbox summary::after{content:"";width:5px;height:5px;flex:none;
  border-right:1.5px solid currentColor;border-bottom:1.5px solid currentColor;
  transform:rotate(45deg) translate(-1px,-1px);opacity:.65;
  transition:transform .14s}
details.redbox[open] summary::after{transform:rotate(-135deg) translate(-2px,-2px)}
details.redbox .rbody{padding:0 14px}
details.redbox b{color:var(--error)}

/* ---- credentials -------------------------------------------------------
   A form over .env. Values are typed here and written there; nothing is
   stored in the browser and no secret is ever sent back to this page. */
/* One account, folded. Four mailboxes with six boxes each is a wall of
   form nobody is editing today: the summary says which account it is and
   whether it is working, and the boxes are behind a click. Adding a fifth
   and sixth mailbox — which is the point of the button below — would have
   made the wall twice as tall. */
details.cred{border:1px solid var(--border);border-radius:var(--r);
  margin-top:10px;background:var(--surface-lowest)}
details.cred[open]{background:var(--surface)}
details.cred summary{cursor:pointer;list-style:none;user-select:none;
  display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:13px 15px}
details.cred summary::-webkit-details-marker{display:none}
details.cred summary::after{content:"";width:5px;height:5px;flex:none;
  margin-left:auto;order:9;
  border-right:1.5px solid var(--muted);border-bottom:1.5px solid var(--muted);
  transform:rotate(45deg) translate(-1px,-1px);transition:transform .14s}
details.cred[open] summary::after{transform:rotate(-135deg) translate(-2px,-2px)}
details.cred summary:hover{background:var(--surface-high);
  border-radius:var(--r)}
details.cred[open] summary{border-bottom:1px solid var(--border);
  border-radius:var(--r) var(--r) 0 0}
.cred .cbody{padding:2px 15px 15px}
.cred .ch b{color:var(--primary);font-weight:600}
.cred .ca{color:var(--muted);font:400 12px/1.5 var(--font-mono)}
/* Whether this mailbox actually works, on the closed row — the one thing
   worth knowing without opening anything. */
.cstate{font-family:var(--font-mono);font-size:11px;font-weight:600;
  letter-spacing:.08em;text-transform:uppercase;padding:4px 9px;
  border-radius:var(--r-pill)}
.cstate.ready{background:var(--accent-fill);color:var(--accent)}
.cstate.part{background:rgba(var(--warn-rgb),.12);color:var(--warn)}
.cstate.none{background:var(--error-fill);color:var(--error)}

/* Adding one. A form rather than a line in accounts.yaml, but the same
   two steps underneath: the roster entry first, its credentials second. */
.addbtn{margin-top:14px}
.addform{margin-top:12px;padding:15px;border:1px dashed var(--border-strong);
  border-radius:var(--r);background:var(--surface-lowest)}
.addform h4{margin:0 0 4px;font:600 15px/1.3 var(--font-display);
  color:var(--primary)}
.addform .ahint{color:var(--muted);font-size:13px;margin:0 0 12px;
  max-width:70ch}
.addform .cfields{margin-top:0}
.rgroup{display:flex;gap:16px;flex-wrap:wrap;margin-top:5px}
.rgroup label{display:flex;align-items:center;gap:7px;cursor:pointer;
  color:var(--ink);font-size:14px}
.rgroup input[type=radio]{appearance:none;-webkit-appearance:none;margin:0;
  width:14px;height:14px;flex:none;border:1px solid var(--border-strong);
  border-radius:50%;background:var(--bg);cursor:pointer;display:grid;
  place-content:center}
.rgroup input[type=radio]:checked{border-color:var(--accent)}
.rgroup input[type=radio]:checked::after{content:"";width:6px;height:6px;
  border-radius:50%;background:var(--accent)}
.cfields{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));
  gap:12px;margin:12px 0 0}
.cf label{display:block;font-family:var(--font-mono);font-size:11px;
  font-weight:600;letter-spacing:.1em;text-transform:uppercase;
  color:var(--muted);margin-bottom:5px}
.cf input{width:100%;padding:9px 12px;border:1px solid var(--border);
  border-radius:var(--r);background:var(--surface-lowest);color:var(--ink);
  font:400 14px/1.4 var(--font-body)}
.cf input:focus{outline:none;border-color:var(--primary);
  box-shadow:0 0 0 3px var(--focus-ring)}
.cf .cd{color:var(--muted);font-size:12px;margin-top:5px;line-height:1.45}
.cf .cd a{color:var(--accent);text-decoration:none}
.cf .cd a:hover{text-decoration:underline}
/* The dialog's With field, the face that adds a contact: a fieldset
   inside the form, its own fields nested one level. */
.cf.oppnc{padding:12px 14px;border:1px solid var(--border);border-radius:var(--r);
  background:var(--bg)}
.cf.oppnc>label{margin-bottom:8px}
.modal .cf.oppnc .cf{margin:0}
.modal .cf.oppnc>.cf{margin-top:12px}
.cf .cset{color:var(--accent);font-family:var(--font-mono);font-size:11px;
  letter-spacing:.06em;text-transform:uppercase}
.cf .cmiss{color:var(--warn);font-family:var(--font-mono);font-size:11px;
  letter-spacing:.06em;text-transform:uppercase}
.cactions{display:flex;gap:9px;align-items:center;flex-wrap:wrap;
  margin-top:14px}
.cresult{font-size:13px;color:var(--muted)}
.ahint2{display:block;color:var(--muted);font-size:12px;margin-top:3px;
  line-height:1.45}
/* The apply diff. Scrolls inside the dialog rather than growing it, so a
   set of 130 additions is still a dialog and not a page. */
.asec{margin-bottom:14px;max-height:210px;overflow:auto;
  border-left:2px solid var(--border);padding-left:12px}
.asec b{display:block;margin-bottom:6px;color:var(--ink);font-size:13px;
  font-family:var(--font-mono);letter-spacing:.06em;text-transform:uppercase}
.asec.bad{border-left-color:var(--error)}
.asec.bad b{color:var(--error)}
.aline{display:flex;gap:10px;justify-content:space-between;
  padding:3px 0;font-size:13px;flex-wrap:wrap}
.aline .al{color:var(--ink)}
.aline .ae{color:var(--muted);font:400 12px/1.5 var(--font-mono);
  overflow:hidden;text-overflow:ellipsis}
.amore{color:var(--muted);font-size:12px;margin-top:5px;font-style:italic}
.aconfirm{border-top:1px solid var(--border);padding-top:12px;margin-top:6px}
.aconfirm label{display:block;color:var(--muted);font-size:13px;
  margin-bottom:7px}
.aconfirm input{width:100%;padding:9px 12px;border:1px solid var(--border);
  border-radius:var(--r);background:var(--surface-lowest);color:var(--ink);
  font:400 14px/1.4 var(--font-mono)}
.aconfirm input:focus{outline:none;border-color:var(--error)}
.aerr{color:var(--error);font-size:12px;margin-top:7px}
.cresult.ok{color:var(--accent)}
.cresult.bad{color:var(--error)}

/* ---- chat profile ---- */
/* ---- dropping a chat export on a contact ----
   The panel is the drop target, not this box: aiming for a small rectangle
   with a file under the cursor is fussy, and the contact is already the
   thing being pointed at. The box is what makes the target findable, and
   what gives the keyboard and the file dialog a way in. */
.chatdrop{border:1px dashed var(--border-strong);border-radius:10px;
  padding:16px;margin-top:22px;text-align:center;color:var(--muted);
  font-size:13px;transition:border-color .12s,background .12s}
.chatdrop b{display:block;color:var(--ink);font-size:14px;margin-bottom:4px}
.chatdrop .btn{display:block;margin:12px auto 0}
.drawer.dropping{outline:2px dashed var(--accent);outline-offset:-8px}
.drawer.dropping .chatdrop{border-color:var(--accent);
  background:var(--accent-fill)}
.prof{background:var(--surface-lowest);border:1px solid var(--border);
  border-left:2px solid var(--indigo);border-radius:var(--r);
  padding:12px 14px;margin:0 0 16px;font-size:14px}
.prof.empty{border-left-color:var(--border-strong)}
.prof>b{color:var(--primary)}
.prow{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.prow b{color:var(--primary)}
.prow .btn{margin-left:auto;font-size:12px;padding:5px 11px;
  font-family:var(--font-mono);letter-spacing:.04em}
.pmeta{font:400 11px/1.4 var(--font-mono);color:var(--muted);
  letter-spacing:.04em}
ul.pbul{margin:9px 0 0;padding-left:17px;color:var(--ink)}
ul.pbul li{margin-bottom:5px}
.pchips{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.pchip{background:var(--indigo-fill);color:var(--indigo-ink);border-radius:var(--r-pill);
  padding:4px 10px;font-size:12px}
.pchip i{color:var(--indigo-ink-dim);font-style:normal;font-family:var(--font-mono);
  font-size:10px;letter-spacing:.08em;text-transform:uppercase;margin-right:5px}
.pline{margin-top:7px;font-size:13px;color:var(--muted-bright)}
.pline i{color:var(--muted);font-style:normal;font-family:var(--font-mono);
  font-size:10px;letter-spacing:.08em;text-transform:uppercase;margin-right:6px}
.chat-tag{background:rgba(var(--chat-rgb),.14);color:var(--chat-ink);border-radius:var(--r-pill);
  padding:4px 9px;flex:none}

/* ---- modal ----
   An in-page dialog rather than window.confirm(): the native one cannot be
   themed, and it is the one thing on the page that would still be light. */
.mscrim{position:fixed;inset:0;background:var(--scrim-strong);display:none;z-index:40}
.mscrim.on{display:block}
/* A column with a fixed head and foot and a scrolling middle, capped at
   the height of the window. An apply plan is as long as the number of
   changes in it, and without the cap a big one ran off the bottom of the
   screen taking Apply and Cancel with it — a dialog you cannot read is
   bad; one whose buttons you cannot reach is a trap. */
.modal{position:fixed;top:50%;left:50%;transform:translate(-50%,-50%) scale(.97);
  width:min(440px,92vw);max-height:88vh;background:var(--surface);
  border:1px solid var(--border);
  border-radius:var(--r-md);z-index:41;padding:22px 24px 18px;display:none;
  opacity:0;transition:opacity .12s,transform .12s;flex-direction:column}
.modal.on{display:flex;opacity:1;transform:translate(-50%,-50%) scale(1)}
.modal h3{flex:none}
#mBody{flex:1 1 auto;min-height:0;overflow-y:auto;margin:0 -4px 18px;
  padding:0 4px;color:var(--muted);font-size:14px;line-height:1.55}
#mBody b{color:var(--ink);font-weight:600}
.modal .mfoot{flex:none}
.modal h3{margin:0 0 8px;font:600 18px/1.3 var(--font-display);
  letter-spacing:-0.02em;color:var(--primary)}
.modal p{margin:0 0 18px;color:var(--muted);font-size:14px;line-height:1.55}
.modal p b{color:var(--ink);font-weight:600}
.modal.wide{width:min(720px,94vw)}
/* The new-opp dialog: wider, and air between the fields. */
.modal.roomy{width:min(640px,94vw);padding:32px 36px 28px}
.modal.roomy h3{margin-bottom:18px}
.modal.roomy .cf{margin-bottom:22px}
.modal.roomy .cf label{margin-bottom:8px}
.modal.roomy .calrow{gap:20px}
.modal.roomy .cf input,.modal.roomy .cf textarea{padding:11px 13px;font-size:14px}
.modal.roomy .cf .cd{margin-top:7px}
.modal.roomy .calnotes{min-height:110px;line-height:1.5}
.modal.roomy .mfoot{margin-top:6px}
.rev{max-height:52vh;overflow:auto;margin:0 -4px 16px;padding:0 4px}
/* The dialog scrolls as a whole now, so the sections inside it must not
   also try to: two nested scrollbars on one list is how you lose track of
   which end you are at. */
.modal.wide .asec{max-height:none;overflow:visible}
.rev .ch{border:1px solid var(--border);border-radius:var(--r-sm);
  padding:11px 13px;margin-bottom:8px;font-size:14px}
.rev .ch.open{border-color:rgba(var(--warn-rgb),.42);background:rgba(var(--warn-rgb),.05)}
.rev .ct{font-weight:600;color:var(--ink)}
.rev .cm{color:var(--muted);font-size:12px;font-family:var(--font-mono);
  margin-top:2px}
.rev .cm b{color:var(--accent);font-weight:400}
.rev .cm i{color:var(--warn);font-style:normal}
.rev .pickrow{display:flex;gap:8px;margin-top:9px;align-items:center}
.rev select{flex:1;min-width:0}
.rev .note{color:var(--warn);font-size:12px;margin-top:7px}
.rev .ch.staged{border-color:rgba(var(--good-rgb),.5);
  background:rgba(var(--good-rgb),.06)}
.rev .staged-note{color:var(--accent);font-size:12px;margin-top:7px}
.rev .staged-note b{font-weight:600}
.mfoot{display:flex;gap:9px;justify-content:flex-end;flex-wrap:wrap}
.btn.danger{border-color:rgba(255,180,171,.4);color:var(--error)}
.btn.danger:hover:not(:disabled){background:var(--error-fill);
  border-color:var(--error)}
.crow.gone{opacity:.5}
.gone-tag{background:var(--error-fill);color:var(--error);border-radius:var(--r-pill);
  padding:4px 9px;flex:none}

/* ---- settings ---- */
.card{background:var(--surface);border:1px solid var(--border);
  border-radius:var(--r);padding:20px 22px;margin-bottom:14px;
  transition:border-color .14s}
.card:hover{border-color:var(--border-strong)}
.card h3{margin:0 0 6px;font:600 17px/1.3 var(--font-display);
  letter-spacing:-0.02em;color:var(--primary)}
.card p{margin:0 0 14px;color:var(--muted);font-size:14px}
.kv{display:grid;grid-template-columns:auto 1fr;gap:8px 18px;font-size:14px}
.kv dt{color:var(--muted);font-family:var(--font-mono);font-size:11px;
  letter-spacing:.06em;text-transform:uppercase;padding-top:3px}
.kv dd{margin:0;color:var(--ink);font-variant-numeric:tabular-nums}
.opt{display:flex;gap:11px;align-items:flex-start;padding:11px 0;
  border-top:1px solid var(--border)}
.opt:first-of-type{border-top:none}
.opt input{margin-top:3px;accent-color:var(--accent)}
.opt .t{font-size:14px;color:var(--ink)}
.opt .d{font-size:13px;color:var(--muted);display:block}

/* Settings: the list on the left, the folded sections on the right.

   The list is sticky against --hdr, the header's measured height, so it
   stays beside whatever section you opened. Below 860px there is no room
   for two columns and it becomes a strip above them, which is the same
   thing in one column rather than a second layout to keep working. */
.setwrap{display:grid;grid-template-columns:212px minmax(0,1fr);gap:18px;
  align-items:start}
.setnav{position:sticky;top:calc(var(--hdr,64px) + 14px);
  border:1px solid var(--border);border-radius:var(--r);
  background:var(--surface);padding:8px;display:flex;flex-direction:column;
  gap:1px}
.setnavh{display:flex;align-items:center;justify-content:space-between;
  gap:6px;padding:3px 6px 8px;font-family:var(--font-mono);font-size:10px;
  letter-spacing:.08em;text-transform:uppercase;color:var(--muted);
  border-bottom:1px solid var(--border);margin-bottom:6px}
.setnavb{display:flex;gap:4px}
.setnavb .fixb{padding:2px 7px;font-size:10px}
/* Names only. The numbers are on the cards, an arm's length to the right,
   and saying them twice made the list a table rather than a way in. */
.setlink{display:block;width:100%;box-sizing:border-box;
  background:transparent;border:1px solid transparent;border-radius:var(--r);
  padding:6px 8px;font:inherit;font-size:13px;font-weight:600;
  color:var(--ink);cursor:pointer;text-align:left}
.setlink:hover{background:var(--surface-high)}
.setlink.on{background:var(--accent-fill);color:var(--accent);
  border-color:var(--accent)}
.secbadge b.bad{color:var(--error);font-weight:600}

/* `sec` and `expanded`, never `open` or `fold`: a class name an extension also
   styles costs an hour of reading CSS that is not in the page. */
.card.sec{padding:0;overflow:hidden}
.sechead{display:flex;align-items:center;gap:10px;width:100%;
  box-sizing:border-box;background:transparent;border:0;cursor:pointer;
  padding:15px 20px;text-align:left;font:inherit;color:inherit}
.sechead:hover h3{color:var(--accent)}
.sechead:focus-visible{outline:none;box-shadow:inset 0 0 0 3px var(--accent-ring)}
.sechead h3{flex:1 1 auto;min-width:0;margin:0}
.secbadge{flex:none;font-family:var(--font-mono);font-size:11px;
  color:var(--muted);font-variant-numeric:tabular-nums}
.secchev{flex:none;width:16px;text-align:center;color:var(--muted);
  font-size:15px;line-height:1}
.secchev::after{content:'+'}
.card.sec.expanded .secchev::after{content:'\2212'}
.secbody{display:none;padding:0 20px 20px}
.card.sec.expanded .secbody{display:block}
.secbody>p:first-child,.secbody>.opt:first-child{margin-top:0}

/* The two halves of the Reminders section — people, then mail. */
/* Settings → iPhone contacts. */
.ipnums{display:flex;flex-wrap:wrap;gap:6px 18px;margin:10px 0}
.ipnums b{font-weight:600;color:var(--ink)}
.iprow{border-top:1px solid var(--border);padding:10px 0}
.iprow .ipwho{font-weight:600;cursor:pointer;color:var(--ink)}
.iprow .ipwhy{color:var(--muted);font-size:12.5px;margin:2px 0 6px}
.ipcand{display:flex;gap:10px;align-items:center;justify-content:space-between;
  padding:6px 9px;margin:4px 0;border:1px solid var(--border);
  border-radius:var(--r,4px)}
.ipcand .ipd{color:var(--muted);font-size:12.5px;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.ippulled{color:var(--muted-bright);font-size:12.5px;margin:2px 0}
.iperr{color:var(--error)}

/* Settings → Welcome mail. */
.wmgrid{display:grid;grid-template-columns:90px 1fr;gap:8px 12px;
  align-items:start;margin-top:12px}
.wmgrid label,.wmlbl{font-family:var(--font-mono);font-size:10.5px;
  letter-spacing:.08em;text-transform:uppercase;color:var(--muted);
  padding-top:9px}
.wmgrid input,.wmgrid select,.wmgrid textarea{width:100%;font:inherit;
  color:var(--ink);background:var(--surface-lowest,var(--surface));
  border:1px solid var(--border);border-radius:var(--r,4px);padding:7px 9px}
.wmgrid .wmmet{display:flex;gap:10px;align-items:flex-start;margin:0 0 10px;
  padding:0;font:inherit;font-family:var(--font-body);font-size:13px;letter-spacing:0;text-transform:none;
  color:var(--muted-bright);cursor:pointer}
.wmgrid .wmmet input{width:auto;flex:none;margin:3px 0 0;padding:0}
.wmgrid .wmmet b{color:var(--ink);font-weight:600}
.wmlink{display:grid;grid-template-columns:auto 130px 1fr auto;gap:6px;margin:0 0 6px;
  align-items:center}
.wmlink.met{grid-template-columns:auto 1fr;border:1px dashed var(--border);
  border-radius:var(--r,4px);padding:6px 8px}
.wmlink.met .wmmet{margin:0}
.wmlink.dragging{opacity:.45}
.wmgrip{cursor:grab;color:var(--muted);font-size:16px;line-height:1;padding:0 2px;
  user-select:none}
.metbtn{display:inline-block;text-decoration:none;font-size:12.5px;padding:6px 12px}
.wmprev{margin-top:14px}
.wmprev pre,.wmpre{white-space:pre-wrap;font:13px/1.5 var(--font-mono);
  background:var(--surface-lowest,var(--surface));border:1px solid var(--border);
  border-radius:var(--r,4px);padding:10px 12px;margin:6px 0 0;color:var(--ink)}
.wmrow{display:grid;grid-template-columns:70px 1fr auto;gap:4px 10px;
  font-size:13px;padding:5px 0;border-bottom:1px solid var(--border)}
.wmrow .wms{font-weight:600}
.wmrow.failed .wms{color:var(--error)}
.wmrow.skipped .wms{color:var(--muted)}
.wmrow .wma{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wmrow .wmt{color:var(--muted);font-family:var(--font-mono);font-size:12px}
.wmrow .wmd{grid-column:2 / -1;color:var(--muted);font-size:12px}
.remgroup{margin:18px 0 6px;font-family:var(--font-mono);font-size:10.5px;
  letter-spacing:.08em;text-transform:uppercase;color:var(--muted)}
.secbody>.remgroup:first-child{margin-top:0}
.wrow .wtag.due,.remrow .wtag.due{background:rgba(var(--warn-rgb),.16);
  color:var(--warn)}

/* A reminder row: what it is, when it is due, what you can do about it —
   in that order, on one line for a person and two for a message, and the
   right-hand end holding still between the two lists so they read down
   the page as one page. The copy sits centred against the buttons. */
.remrow{display:flex;align-items:center;gap:10px;padding:9px 0;
  border-bottom:1px solid var(--border)}
.remrow:last-child{border-bottom:0}
.remrow .rl{flex:1 1 auto;min-width:0;font-size:14px;color:var(--ink);
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.remrow .rsub{color:var(--muted);font-size:13px}
/* A subject is one line and then an ellipsis, with the whole of it on
   hover: two lines of wrapped subject pushed the sender line about and
   made every row a different height. */
.remrow.two .rl{white-space:normal}
.remrow.two .rl b{display:block;min-width:0;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.remrow.two .rsub{display:block;font-size:12px;margin-top:3px;
  font-family:var(--font-mono)}
.remrow .rl a{color:inherit;font-weight:600;text-decoration:none}
.remrow .rl a:hover{color:var(--accent);text-decoration:underline}
.remrow .btn:disabled{opacity:.45;cursor:not-allowed}
.remrow .btn{flex:none;font-size:12px;padding:6px 12px}

/* The reminder control in the contact panel's standard view. It writes
   through on change, so there is no Save beside it to explain. */
.vrem{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.vrem input{background:var(--surface);color:var(--ink);font:inherit;
  font-size:13px;border:1px solid var(--border-strong);
  border-radius:var(--r);padding:5px 8px}
.vrem input:focus{outline:none;border-color:var(--accent);
  box-shadow:0 0 0 3px var(--accent-ring)}
.vrem .at{flex:1 1 100%}

/* ---- pipeline board ----
   Five columns, the reminders first: a date on a person or a message put
   off is the stage before there is anything to write down. Cards are
   white on the column's lower ground, the way the CRM list sits on the
   page, and a reminder card is dashed because it is not a record yet. */
/* Five columns want more than the reading width the other tabs use;
   the class goes on <body> in show() for this tab alone. */
/* The columns have a fixed width and the page scrolls sideways to show
   them (asked for 2026-09-11): the docked panel can then sit over the
   right-hand columns and you scroll to peek under it, rather than the
   board squeezing itself to fit beside it. */
body.boardwide main{max-width:none;margin-left:324px;margin-right:0}
/* Docked, the panel overlaps the board rather than squeezing it, and the
   board gains the panel's width on the right so scrolling it sideways
   brings the covered columns out from under the panel. It is the board
   that scrolls, not the page: the header stays where it is (asked for
   2026-09-11). */
body.boardwide.docked main{margin-right:0}
body.boardwide.docked .board{padding-right:min(480px,92vw)}
@media (max-width:1100px){
  body.boardwide main{margin-left:auto}
}
.board{display:grid;grid-template-columns:repeat(6,272px);
  gap:12px;align-items:start;padding-bottom:8px;overflow-x:auto}
/* Dropping onto a card puts the dragged one above it. */
.pcard.before{box-shadow:0 -3px 0 0 var(--accent)}
/* The discipline is a 2px line along the top of the card and nothing
   else: the colour says which part of life this is, the card stays
   clean. The colour comes from discColor() as an inline style, the way
   bucket colours do — it is data, not a stylesheet rule. */
.pcard.disc{border-top-width:2px;border-top-style:solid}
.pcard .pfiles{font-size:12.5px;color:var(--muted);margin-top:4px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.pcard .pfiles a{color:var(--accent);text-decoration:none}
.pcard .pfiles a:hover{text-decoration:underline}
.hsel{background:var(--surface);color:var(--ink);font:inherit;font-size:13px;
  border:1px solid var(--border-strong);border-radius:var(--r);padding:7px 8px}
/* Settings → Disciplines. */
.discrow{display:flex;align-items:center;gap:10px;padding:8px 0;
  border-bottom:1px solid var(--border)}
.discrow:last-of-type{border-bottom:0}
.discrow input[type=color]{width:28px;height:22px;padding:0;border:1px solid var(--border);
  border-radius:var(--r-sm);background:none;cursor:pointer}
.discrow .dn{flex:1 1 auto;font-size:14px}
.discrow .dn input{font:inherit;font-size:14px;background:transparent;color:var(--ink);
  border:1px solid transparent;border-radius:var(--r);padding:6px 9px;width:200px}
.discrow .dn input:hover{border-color:var(--border)}
.discrow .dn input:focus{outline:none;border-color:var(--accent);background:var(--surface);
  box-shadow:0 0 0 3px var(--accent-ring)}
.opp select{appearance:auto}
.discrow .dcount{color:var(--muted);font-family:var(--font-mono);font-size:11px}
.discrow .ax{background:none;border:0;color:var(--muted);cursor:pointer;font-size:16px}
.discrow .ax:hover{color:var(--error)}
/* Files on the opp, in the panel. */
.att{display:flex;align-items:center;gap:10px;padding:10px 0;
  border-bottom:1px solid var(--border);font-size:13.5px}
.att:last-of-type{border-bottom:0}
.att a{color:var(--accent);text-decoration:none;flex:1 1 auto;min-width:0;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.att a:hover{text-decoration:underline}
.att .asz{color:var(--muted);font-family:var(--font-mono);font-size:11px;flex:none}
.att .ax{background:none;border:0;color:var(--muted);cursor:pointer;
  font-size:16px;line-height:1;padding:0 2px;flex:none}
.att .ax:hover{color:var(--error)}
/* The file drop zone on an opp, the chat one's twin. */
.filedrop{border:1px dashed var(--border-strong);border-radius:10px;
  padding:16px;margin-top:10px;text-align:center;color:var(--muted);
  font-size:13px;line-height:1.5;transition:border-color .12s,background .12s}
.filedrop b{display:block;color:var(--ink);font-size:14px;margin-bottom:4px}
.filedrop .btn{display:block;margin:12px auto 0}
.filedrop input[type=file]{display:none}
.drawer.dropping .filedrop{border-color:var(--accent);background:var(--accent-fill)}
.pcol.over{border-color:var(--accent);background:var(--surface-high)}
.pcard[draggable=true]{cursor:grab}
.pcard.dragging{opacity:.45}
.pcol{background:var(--surface-lowest);border:1px solid var(--border);
  border-radius:var(--r);min-height:140px;padding:10px;display:flex;
  flex-direction:column;gap:10px;min-width:0}
.pcol h3{margin:0 0 2px;padding:3px 4px 0;display:flex;justify-content:space-between;
  font:600 10.5px/1.4 var(--font-mono);letter-spacing:.08em;
  text-transform:uppercase;color:var(--muted)}
.pcol h3 b{font-weight:500}
.pcard{background:var(--surface);border:1px solid var(--border);
  border-radius:var(--r);padding:14px 15px 13px;cursor:pointer;min-width:0}
.pcard:hover{border-color:var(--border-strong)}
.pcard.rem{border-style:dashed;cursor:default}
.pcard .pwho{display:flex;gap:8px;align-items:baseline;
  justify-content:space-between;font-size:13px;color:var(--muted);min-width:0}
.pcard .pwho a{color:var(--ink);font-weight:600;text-decoration:none;
  min-width:0;word-break:break-word}
.pcard .pwho a:hover{color:var(--accent)}
/* An opportunity card leads with what it is; who it is with comes
   second and smaller. A reminder card has no title, so it leads with
   the name. */
.pcard .ptop{display:flex;gap:8px;align-items:baseline;
  justify-content:space-between;min-width:0}
.pcard .ptop .ptitle{margin-top:0;font-weight:600;flex:1 1 auto}
.pcard .pwho.pwith{margin-top:5px;font-size:12.5px}
.pcard .porg{font-size:12.5px;color:var(--muted);margin-top:3px;
  overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
/* The opp panel: the card's own fields first, the contact a link away. */
.opp .oppwho{display:flex;gap:8px;align-items:stretch}
.opp .oppwho input{flex:1;width:auto;min-width:0}
.opp .oppwho .btn{font-size:12px;padding:6px 12px;white-space:nowrap}
.fsec.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.fsec.row .fixb{text-transform:none;letter-spacing:0;font-size:12px}
.pcard .pwho.pwith .pname{flex:1 1 auto;min-width:0;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.pcard .pwho.pwith a{font-weight:500;color:var(--muted)}
.pcard .ptitle{font-size:14px;color:var(--ink);font-weight:500;margin-top:5px;
  word-break:break-word}
.pcard .pnext{font-size:13px;color:var(--muted);margin-top:8px;word-break:break-word;
  line-height:1.45}
.pcard .pnext b{color:var(--ink);font-weight:500;font-family:var(--font-mono);
  font-size:10.5px;letter-spacing:.08em;text-transform:uppercase;margin-right:4px}
.pcard .pact{display:flex;gap:6px;margin-top:12px;flex-wrap:wrap;align-items:center;
  cursor:default}
.pcard .pact .btn{font-size:12px;padding:5px 10px}
.pcard .pact .sp{flex:1}
.pcard .pact .btn:disabled{opacity:.45;cursor:not-allowed}
.wrow .wtag,.remrow .wtag,.pcard .wtag,.opp .wtag{flex:none}
.pempty{font-size:13px;color:var(--muted);padding:6px 4px 10px;line-height:1.45}
.pcard .otag{display:inline-block;border:1px solid var(--border);
  border-radius:999px;padding:2px 8px;font-size:12px;color:var(--muted);
  margin-top:6px}
.pcard .otag.won{border-color:rgba(var(--good-rgb),.5);color:var(--accent)}
.toast.rem .tnext{margin-top:4px;color:var(--ink)}

/* An opportunity in the contact panel. Every field writes through on
   change, like the reminder date above it: this is the standard view,
   which has no Save button, and a stage moved here is real the moment
   it is moved. */
.opp{border:1px solid var(--border);border-radius:var(--r);padding:20px 22px 22px;
  margin-top:12px;background:var(--surface)}
.opp.due{border-color:rgba(var(--warn-rgb),.55)}
.opp.new{border-color:var(--accent)}
.opp input,.opp textarea,.opp select{width:100%;box-sizing:border-box;
  background:var(--surface);color:var(--ink);font:inherit;font-size:13.5px;
  border:1px solid var(--border);border-radius:var(--r);padding:10px 12px;
  margin-top:0;font-size:14px}
.opp input:focus,.opp textarea:focus,.opp select:focus{outline:none;
  border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-ring)}
.opp textarea{min-height:96px;resize:vertical;line-height:1.5}
/* Write, under the opp's details. */
.opp .wsec{margin-top:14px}
.opp .wbtn{width:100%}
.twrite{margin-top:10px;display:flex;flex-direction:column;gap:8px}
.twrite[hidden]{display:none}
.twrite textarea{min-height:140px}
.twrite .wact{display:flex;gap:8px;align-items:center}
.twrite .twto{font-size:12px;color:var(--muted);overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.opp .ol{display:block;font:500 10.5px/1 var(--font-mono);letter-spacing:.08em;
  text-transform:uppercase;color:var(--muted);margin-top:24px;margin-bottom:8px}
/* Only the very first label in the box sits on the top edge; a label
   that starts a column in a two-up row is not first in the box and must
   keep its gap from the field above. */
.opp > .ol:first-child{margin-top:0}
.opp .orow{display:flex;gap:18px;margin-top:0}
.opp .orow .ol{margin-top:24px}
.opp .orow>div{flex:1;min-width:0}
.opp .oact{display:flex;gap:8px;margin-top:18px;align-items:center;flex-wrap:wrap}
.opp .oact .at,.oppadd .at{color:var(--muted);font-size:12px}
.opp .oact .sp{flex:1}
.opp .oact .btn,.oppadd .btn{font-size:12px;padding:6px 12px;white-space:nowrap}
.oppadd{margin-top:10px;display:flex;gap:8px;align-items:center}
/* A line per opportunity on the contact card; pressing it opens the
   opportunity. Archived ones are the same line, quieter. */
.dback{border:0;background:none;padding:4px 0;cursor:pointer;
  color:var(--accent);font:500 13px/1.2 var(--font-body);white-space:nowrap;
  max-width:40%;overflow:hidden;text-overflow:ellipsis}
.dback:hover{text-decoration:underline}
.archlist{margin-top:10px}
.archrow{display:flex;align-items:center;gap:8px;padding:10px 0;
  border-bottom:1px solid var(--border)}
.archrow:last-child{border-bottom:0}
.archrow .archw{flex:1;min-width:0;display:flex;flex-direction:column;gap:2px}
.archrow .archw span{color:var(--muted);font-size:12px}
.archrow .btn{font-size:12px;padding:6px 12px;white-space:nowrap}
.dupline{color:var(--muted);font-size:13px}
.oppline{display:grid;grid-template-columns:1fr auto;column-gap:12px;
  width:100%;text-align:left;margin-top:8px;padding:12px 14px;
  background:var(--surface);color:var(--ink);font:inherit;
  border:1px solid var(--border);border-radius:var(--r);cursor:pointer}
.oppline:hover{border-color:var(--accent)}
.oppline:focus-visible{outline:none;box-shadow:0 0 0 3px var(--accent-ring)}
.oppline.due{border-color:rgba(var(--warn-rgb),.55)}
.oppline .olt{font-weight:600;font-size:14px;min-width:0;overflow:hidden;
  text-overflow:ellipsis;white-space:nowrap}
.oppline .olm{grid-column:1;color:var(--muted);font-size:12px;margin-top:3px;
  min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.oppline .olo{grid-column:2;grid-row:1 / span 2;align-self:center;
  color:var(--accent);font-size:12px;font-weight:500}
.oppline.gone{background:transparent}
.oppline.gone .olt{font-weight:500;color:var(--muted)}
.opp.gone .oarch{color:var(--muted);font-size:12.5px;padding-bottom:14px;
  border-bottom:1px solid var(--border)}
.opp.gone .oro{font-size:14px;line-height:1.5}
.opp.gone .onotes{white-space:pre-wrap}
/* The one removal on a card: the whole width, outlined in red and
   filled with nothing, so it reads as a different kind of press from
   everything above it and is never mistaken for Open mail. */
/* Delete contact: the last thing on every contact card (asked for
   2026-09-23) — card wide, red words, a 3px red outline, nothing filled. */
.cdel{display:block;width:100%;margin:22px 0 4px;padding:11px 12px;
  background:transparent;color:var(--error);border:3px solid var(--error);
  border-radius:var(--r);font:inherit;font-size:14px;font-weight:600;
  cursor:pointer}
.cdel:hover{background:var(--error-fill)}
.cdel:focus-visible{outline:none;box-shadow:0 0 0 3px rgba(var(--error-rgb),.3)}
.cundel{display:block;width:100%;margin:22px 0 4px}
.typed{width:100%;margin-top:12px;padding:10px;font:inherit;font-size:15px;
  letter-spacing:.08em;border:1px solid var(--border-strong);border-radius:var(--r);
  background:var(--surface);color:var(--ink)}
.typed:focus{outline:none;border-color:var(--error);
  box-shadow:0 0 0 3px rgba(var(--error-rgb),.2)}
.opp .oppdel{display:block;width:100%;margin-top:14px;padding:9px 12px;
  background:transparent;color:var(--error);
  border:1.5px solid rgba(var(--error-rgb),.55);border-radius:var(--r);
  font:inherit;font-size:13px;font-weight:500;cursor:pointer}
.opp .oppdel:hover{background:var(--error-fill);border-color:var(--error)}
.opp .oppdel:focus-visible{outline:none;
  box-shadow:0 0 0 3px rgba(var(--error-rgb),.25)}

/* The reminders that have already landed, under the ones that have not. */
.rmdone{margin:16px 0 0;padding-top:12px;border-top:1px solid var(--border);
  font-family:var(--font-mono);font-size:10.5px;letter-spacing:.08em;
  text-transform:uppercase;color:var(--muted)}

@media (max-width:860px){
  .setwrap{grid-template-columns:minmax(0,1fr)}
  .setnav{position:static}
}

/* The night-mode switch. Three radios drawn as rows so the one that is on
   is readable at a glance — the point of the control is knowing which
   ground you are on, and being able to change it. */
.opt.themes .t{width:100%}
.tsw{display:flex;flex-direction:column;gap:6px;margin-top:10px}
.topt{display:flex;gap:10px;align-items:flex-start;cursor:pointer;
  border:1px solid var(--border);border-radius:var(--r);
  padding:10px 12px;background:var(--surface);
  transition:border-color .12s,background .12s}
.topt:hover{border-color:var(--btn-line-hover);background:var(--surface-high)}
.topt.picked{border-color:var(--accent);background:var(--accent-fill)}
.topt input{margin:3px 0 0;accent-color:var(--accent);flex:none}
.topt b{font-weight:600;font-size:14px;color:var(--ink);display:block}
.topt .d{margin-top:2px}

@media (max-width:720px){
  main,footer{padding-left:16px;padding-right:16px}
  header{padding:12px 16px;gap:10px}
  .lede{font-size:24px}
  .body{padding-left:17px}
}
</style>
<script>
/* Night mode is decided here, in the head, before anything paints. The
   preference lives in localStorage with the rest of them, but the script
   that reads PREFS runs at the bottom of the page — by then the browser
   has already drawn a screen, and the wrong one, which is a white flash
   on every single load for anyone reading in the dark.

   `system` is resolved to a ground here rather than in a media query, so
   the stylesheet needs one dark block instead of the same values written
   twice. The cost is that this must agree with applyAppearance() further
   down; they are deliberately the same three lines.

   No preference, an unreadable store, or a value this page does not know
   all land in the same place: no attribute, and the page is light. */
(function(){
  var mode='light';
  try{
    var p=JSON.parse(localStorage.getItem('mailroom.prefs.v1')||'{}');
    if(p.appearance==='light'||p.appearance==='dark'||p.appearance==='system')
      mode=p.appearance;
    else if(p.theme==='kinetic-dark') mode='dark';   /* the old key */
  }catch(e){}
  if(mode==='dark' || (mode==='system' && window.matchMedia &&
      window.matchMedia('(prefers-color-scheme: dark)').matches))
    document.documentElement.setAttribute('data-appearance','dark');
})();
</script>
</head>
<body>
<header>
  <h1>The <span>Mailroom</span></h1>
  <nav class="tabs" id="tabs"></nav>
  <!-- Filled by the tab that has something to put here; empty on the rest.
       What used to live along this bar — "real mail", the redaction tally
       and the fetch stamp — said the same three things on every page load
       and is all in Settings, where a fact you check occasionally belongs. -->
  <div class="hslot" id="hslot"></div>
</header>

<main>

  <section class="view on" id="view-digest">
    <p class="lede" id="lede"></p>
    <p class="sub" id="sub"></p>
    <div class="pills" id="pills"></div>
    <div id="list"></div>
  </section>

  <section class="view" id="view-crm">
    <div class="crmhead">
      <div class="crmwords">
        <p class="lede" id="crmLede"></p>
        <p class="sub" id="crmSub"></p>
      </div>
    <div class="toolbar">
      <select id="filter" onchange="renderCrm()">
        <option value="all">All contacts</option>
        <option value="phone">From your phone · 30 days</option>
        <option value="addressed">Has an address</option>
        <option value="unaddressed">No address yet</option>
        <option value="candidates">Has candidates to review</option>
        <option value="met">Met in person</option>
        <option value="chat">Has a chat export</option>
        <option value="profile">Has a profile</option>
        <option value="confirmed">Confirmed</option>
        <option value="edited">Edited locally</option>
        <option value="added">Added, not yet applied</option>
        <option value="merged">Merged</option>
        <option value="deleted">Deleted (restorable)</option>
        <option value="due">Reminder due</option>
        <option value="followup">Has a reminder</option>
      </select>
      <select id="fdisc" onchange="renderCrm()"
              title="Filter by discipline">
        <option value="">Any discipline</option>
        <option value="none">No discipline set</option>
      </select>
      <button class="btn shuf" onclick="reshuffle(true)"
        title="Draw a new order. The list is shuffled on every load, so the
               names at the top are different each time.">Shuffle</button>
      <span class="count" id="crmCount"></span>
    </div>
    </div>
    <div class="bulk" id="bulk"></div>
    <div class="clist" id="clist"></div>
  </section>

  <section class="view" id="view-pipeline">
    <p class="lede">Pipeline</p>
    <p class="sub" id="pipeSub"></p>
    <div class="board" id="board"></div>
  </section>

  <section class="view" id="view-settings">
    <p class="lede">Settings</p>
    <p class="sub">Display preferences are stored in this browser. Everything
       else on this page is fixed at build time by <code>build_app.py</code>.</p>
    <div id="settings"></div>
  </section>
</main>

<footer id="foot"></footer>

<div class="toasts" id="toasts"></div>
<div class="scrim" id="scrim" onclick="guardedClose()"></div>

<div class="mscrim" id="mscrim"></div>
<div class="modal" id="modal" role="dialog" aria-modal="true"
     aria-labelledby="mTitle">
  <h3 id="mTitle"></h3>
  <div id="mBody"></div>
  <div class="mfoot" id="mFoot"></div>
</div>
<aside class="drawer" id="drawer" aria-label="Contact detail">
  <div class="dhead">
    <button class="dback" id="dBack" onclick="showContactCard()"
      style="display:none" title="Back to the contact this is with"></button>
    <h3 id="dTitle"></h3>
    <button class="dedit" id="dEdit" onclick="enterEdit()">Edit</button>
    <button class="x" onclick="guardedClose()" title="Close">&times;</button>
  </div>
  <div class="dbody" id="dBody"></div>
  <div class="dfoot">
    <button class="btn primary" id="dSave" onclick="saveContact()">Save</button>
    <button class="btn" id="dRevert" onclick="revertContact()">Revert</button>
    <span class="dstate" id="dState"></span>
  </div>
</aside>
<script>
const DATA = __DATA__;

/* Written in by build_app.py from mailroom.whatsapp.MAX_EXPORT_BYTES, which
   is the same number /crm/drop-chat refuses on. */
const MAX_DROP_MB = __MAX_DROP_MB__;

/* One list, two places: the drawer's dropdown and the toolbar filter. They
   were separate long enough to drift once. */
const DISCIPLINES=['music','pr','pr_co','web3','regen'];
const off = new Set();

function esc(t){return String(t==null?'':t).replace(/[&<>"]/g,
  c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}

/* ---- notifications -----------------------------------------------------
   Everything that only reports a result goes here instead of into a modal.
   A dialog is for a decision; being told "sent" is not a decision, and
   making someone dismiss one interrupts whatever they moved on to.

   Dialogs are kept for the things that still are decisions: the send
   confirmation, unsaved changes, deletions, and the chat-import review.
   ------------------------------------------------------------------------ */
const TOAST_MS=30000;
let toastSeq=0;

function notify(title, text, opts){
  opts=opts||{};
  const id='toast-'+(++toastSeq);
  const el=document.createElement('div');
  el.className='toast'+(opts.kind?' '+opts.kind:'');
  el.id=id;
  /* One button or several. `action` stays because most callers have
     exactly one thing to offer; the send countdown has two. */
  const acts=opts.actions||(opts.action?[opts.action]:[]);
  el.innerHTML=`<div class="tt">${esc(title)}
      <button class="tclose" onclick="dropToast('${id}')"
        aria-label="Dismiss">&times;</button></div>
    ${text?`<div class="tx">${opts.html?text:esc(text)}</div>`:''}
    ${acts.length?`<div class="tact">
      ${acts.map((a,n)=>`<button class="tbtn" id="${id}-btn${n}"
        >${esc(a.label)}</button>`).join('')}
      ${opts.countdown?`<span class="tcount" id="${id}-c"></span>`:''}
    </div>`:''}`;
  document.getElementById('toasts').appendChild(el);
  /* Newest at the bottom, which with a full stack is below the fold. */
  try{ el.scrollIntoView({block:'nearest'}); }catch(e){}

  acts.forEach((a,n)=>{
    const button=document.getElementById(id+'-btn'+n);
    if(button) button.onclick=()=>a.fn(id);
  });

  /* A countdown that is also the dismissal: the banner is the undo window,
     so it must not outlive it or vanish before it. */
  const ms=opts.ms||TOAST_MS;
  if(opts.countdown){
    const until=Date.now()+ms;
    const tick=()=>{
      const left=Math.ceil((until-Date.now())/1000);
      const c=document.getElementById(id+'-c');
      if(!c) return;
      if(left<=0){ dropToast(id); return; }
      c.textContent=left+'s';
      setTimeout(tick, 250);
    };
    tick();
  }
  if(!opts.sticky) setTimeout(()=>dropToast(id), ms);
  return id;
}

function dropToast(id){
  const el=document.getElementById(id);
  if(!el) return;
  el.classList.add('out');
  setTimeout(()=>{ if(el.parentNode) el.parentNode.removeChild(el); }, 200);
}

/* Redaction markers are the one thing rendered as markup rather than
   text, so a removed credential is visible at a glance instead of
   looking like something the sender typed. */
function withMarks(t){
  return esc(t).replace(/\[REDACTED:([a-z]+)\]/g,
    (m,k)=>`<mark>[redacted: ${k}]</mark>`);
}

/* An at-a-glance overview, not a sentence. Identity on one line, the
   contact window on the next, the CRM's own note last and verbatim.

   No confidence hedging by explicit instruction: the reader knows these
   people and does not need the tool qualifying every line. `confirmed`,
   `provenance`, `match_confidence` and `competing_contacts` all remain in
   the data and in the coverage counts — they are simply not expressed
   here. A row with no match renders nothing at all, not an empty box. */
/* "To Alex | Example Co · Cc you": everyone the message was addressed
   to, names with the address on hover, the account's own address shown
   as "you". Reading only; the reply's Cc boxes come from r.cc. */
function recipientsLine(r){
  const rc=r.recipients||{}, me=(r.account_address||'').toLowerCase();
  const who=list=>(list||[]).map(p=>p.email.toLowerCase()===me
    ? `<span class="you" title="${esc(p.email)}">you</span>`
    : `<span title="${esc(p.email)}">${esc(p.name||p.email)}</span>`).join(', ');
  const parts=[];
  if((rc.to||[]).length) parts.push('<b>To</b>'+who(rc.to));
  if((rc.cc||[]).length) parts.push('<b>Cc</b>'+who(rc.cc));
  return parts.length ? `<div class="rcpt">${parts.join(' &middot; ')}</div>` : '';
}

function crmBlock(c){
  if(!c) return '';
  /* Stating an unconfirmed candidate as this sender's identity is how
     one sender came to be labelled a contact in her own message. */
  const guess=!!c.suggested;
  const day=v=>String(v||'').slice(0,10);
  /* Organisations carry no display_name, so the bold slot falls back to
     the company. Without this, a null name promoted the discipline into
     it and rendered "music" as though that were who wrote to you. */
  const head=c.name || c.company || c.role;
  const rest=[c.role, c.company].filter(v=>v && v!==head);
  const span=(c.first_seen||c.last_seen)
    ? `${day(c.first_seen)||'?'} &rarr; ${day(c.last_seen)||'?'}` : '';
  const lines=[];
  if(head) lines.push(
    `<div class="crm-id"><b>${esc(head)}</b>`
    + (rest.length ? ' <span class="crm-sub">'
        + esc(rest.join(' · ')) + '</span>' : '')
    + '</div>');
  if(span) lines.push(`<div class="crm-span">${span}</div>`);
  if(c.note) lines.push(`<div class="crm-note">${esc(c.note)}</div>`);
  if(!lines.length) return '';
  if(guess) lines.unshift('<div class="crm-guess">possible match &mdash; '
    + 'not confirmed</div>');
  return `<div class="crmblock${guess?' guess':''}">${lines.join('')}</div>`;
}

/* The wording here is load-bearing. An earlier version read "Redacted
   before display", which promises completeness the redactor cannot
   deliver — it is pattern matching, not comprehension. Anyone who trusts
   this page as scrubbed will eventually paste a message that still holds
   a secret. Name what matched, and say what the matching cannot do. */
function redBlock(r){
  const kinds=Object.entries(r.redacted||{});
  if(!kinds.length) return '';
  const parts=kinds.map(([k,n])=>`${n}&times; ${esc(k)}`).join(', ');
  /* The finding is in the summary, so it is still readable at a glance and
     still names what matched. What folds away is the caveat — four lines
     that are identical on every message and were being re-read every time
     one was opened. The marks in the text itself are untouched. */
  return `<details class="redbox">
    <summary><b>Pattern matches removed here:</b> ${parts}</summary>
    <div class="rbody">
    <span class="caveat">Detection is best-effort. These are the strings that
    matched a rule — an unlabelled secret can pass through, and a harmless
    string that looks credential-shaped gets removed anyway. Absence of a
    marker is not evidence that a message is clean.</span>
    The archive on disk still holds the original; only this page is
    filtered.</div></details>`;
}

function msgHtml(r,i){
  const hot = bucketOf(r)==='needsyou';
  const moved = correctionFor(r);
  const done = HANDLED.has(r.id);
  return `<div class="msg${hot?' hot':''}${done?' done':''}${
    cachedOpenings(r)?' written':''}" id="m${i}">
    <div class="row" onclick="toggle(${i})">
      <div class="av">${esc(r.initials)}</div>
      <div class="mid">
        <div class="top">
          <span class="who">${esc(r.from)}</span>
          ${r.unread?'<span class="tag unread">unread</span>':''}
          ${r.thread?`<span class="tag">${esc(r.thread)}</span>`:''}
          <span class="tag acct">${esc(r.account||'')}</span>
          ${Object.keys(r.redacted||{}).length?`<button class="tag red"
            onclick="event.stopPropagation();toggleRed(${i})"
            title="What was removed, and the caveat that comes with it"
            >redacted</button>`:''}
          ${moved?`<span class="tag moved" title="You filed this here, not a rule">moved</span>`:''}
          ${remindWaiting(r)?`<span class="tag later"
            title="Put off on ${esc(String((MAIL_LATER[r.id]||{}).at||'')
              .slice(0,10))}. Only a search shows it before then."
            >until ${esc(remindShort(MAIL_LATER[r.id].date))}</span>`
           :(remindLanded(r)?`<span class="tag back"
            title="You put this off on ${esc(String(MAIL_LATER[r.id].at||'')
              .slice(0,10))} until ${esc(remindDateText(
              MAIL_LATER[r.id].date))}. This is it coming back."
            >back</span>`:'')}
          <span class="when">${esc(r.date)} ${esc(r.time)}</span>
        </div>
        <div class="subj">${withMarks(r.subject)}</div>
        <div class="snip">${withMarks(r.snippet)}</div>
      </div>
      <div class="acts" onclick="event.stopPropagation()">
        <button class="act crm" onclick="crmFor(${i})"
          title="${settled(r.crm)?'Open this contact in the CRM'
                                 :'Add this sender to the CRM'}">${
          settled(r.crm)?'CRM':'+ CRM'}</button>
        <button class="act mail" onclick="openInMail('${esc(r.mail_id||r.id)}')"
          title="Open this message in Mail">Mail</button>
        ${calOffered(r) ? `<button class="act cal${
          CAL_ADDED[r.id]?' on':''}" onclick="openCalendar(${i})"
          title="${CAL_ADDED[r.id]
            ? 'Already in '+esc(CAL_ADDED[r.id].calendar||'your calendar')
              +' — added '+esc(calAddedWhen(r.id))
            : 'Read the date, time and place out of this and put it in your '
              +'calendar'}">${CAL_ADDED[r.id]?'In calendar':'Calendar'
          }</button>`:''}
        <button class="act later${remindWaiting(r)?' on':''}"
          onclick="openRemind(${i})"
          title="${remindWaiting(r)
            ? 'Back on '+esc(remindDateText(MAIL_LATER[r.id].date))
              +' — press to change it or bring it back now'
            : 'Take this out of the digest until a morning you pick. It '
              +'comes back in the same place.'}">${remindWaiting(r)
            ? 'Until '+esc(remindShort(MAIL_LATER[r.id].date)) : 'Remind me'
          }</button>
        <button class="act track${oppForMessage(r)?' on':''}" onclick="trackOpp(${i})"
          title="${oppForMessage(r)
            ? 'On the Pipeline board as '+esc(oppForMessage(r).title)
            : 'Make an opp of this — a piece of work that might happen — '
              +'on the Pipeline board'}">${oppForMessage(r)?'Opp ✓':'+ Opp'}</button>
        <button class="act rebucket" onclick="openFix(${i})"
          title="Move this to another bucket, and teach the classifier"
          >Wrong bucket?</button>
        <button class="act tick${done?' on':''}" onclick="handle(${i})"
          title="${done?'Put it back':'Mark handled, and read in the mailbox'}"
          >${done?'&#10003; done':'Handled'}</button>
      </div>
    </div>
    <div class="body">
      <div class="mbody">
        ${fixHtml(r,i)}
        ${crmBlock(r.crm)}
        <div class="redwrap" id="red-${i}">${redBlock(r)}</div>
        ${recipientsLine(r)}
        <pre class="txt">${withMarks(r.body)||'<i>No plain-text body stored.</i>'}</pre>
        <div class="meta">
          ${esc(r.email)} &middot; filed here because ${esc(reasonOf(r))}
        </div>
      </div>
      ${replyBlock(r,i)}
    </div>
  </div>`;
}

/* ---- replying ----------------------------------------------------------
   Scaffolds, not drafts. Four openings that cover most of what a short
   reply actually is, in the language the message arrived in, filled in
   with the name and your sign-off. They are a starting point to edit, and
   the box is empty until you pick one — nothing is written for you.

   Sign-offs and greetings are the ones you actually use: Hi/Thanks in
   English, Hallo/Groet in Dutch, from 2,233 sent messages.
   ------------------------------------------------------------------------ */
const SCAFFOLDS=[
  {id:'ack',  label:'Acknowledge',
   en:'Thanks for this — received and noted.',
   nl:'Dank je, ontvangen en genoteerd.'},
  {id:'yes',  label:'Yes, will do',
   en:"Yes, will do. I'll come back to you on this.",
   nl:'Ja, doe ik. Ik kom hierop terug.'},
  {id:'more', label:'Need more',
   en:'Could you send me a bit more detail before I pick this up?',
   nl:'Kun je me hier wat meer details over sturen voordat ik dit oppak?'},
  {id:'no',   label:'Not now',
   en:'Thanks for thinking of me. Not something I can take on right now.',
   nl:'Dank voor het denken aan mij. Dit kan ik nu even niet oppakken.'},
];

/* Still crude, and deliberately so — but it counts now instead of
   triggering. One Dutch function word anywhere in a long English mail used
   to decide the whole reply was Dutch, and "je" and "even" turn up in
   English text often enough (and in every German quote, and in half the
   newsletters) that the answer was wrong a lot.

   Two lists, whichever side scores higher wins, and English takes a tie —
   an English reply to a Dutch speaker is a smaller mistake than the other
   way round. Only the subject and the first 400 characters count: the
   opening of the message is what the reply answers, and a quoted chain
   below it is somebody else's language. */
/* No word that is also an ordinary English one. `even`, `over`, `door`,
   `die` and `met` were all in here at first and all of them are English
   too — they are how a wholly English mail scores as Dutch, which is the
   fault being fixed, not one to reintroduce. */
const NL_LIST=['het','een','van','niet','graag','hoi','hallo',
  'bedankt','groet','groeten','je','jij','wij','ook','maar','nog','zijn',
  'heb','hebben','kunnen','kun','zou','wel','dus','voor','naar',
  'deze','dit','dat','als','bij','onze','jullie','geachte','beste',
  'alvast','hartelijk','uw','wordt','worden','naar','mvg'];
const EN_LIST=['the','and','you','your','for','with','this','that','have',
  'has','will','would','from','are','was','were','our','their','about',
  'please','thanks','hi','hello','regards','best','been','just','know',
  'like','make','time','when','what','there','here','they','can','could',
  'should','its'];
/* Built rather than written as literals: a list this long does not fit on
   one line, and a regex literal cannot be wrapped onto a second. */
const NL_WORDS=new RegExp('\\b(' + NL_LIST.join('|') + ')\\b','gi');
const EN_WORDS=new RegExp('\\b(' + EN_LIST.join('|') + ')\\b','gi');

/* A language the reader has set by hand, keyed by message id. It is a
   stated fact and it outranks the counting, the same way a bucket
   correction outranks the rules. Not stored: it is about this reply, and
   the reply does not outlive the page either. */
const REPLY_LANG={};

function detectLang(r){
  const text=`${r.subject||''} ${(r.body||r.snippet||'').slice(0,400)}`;
  const nl=(text.match(NL_WORDS)||[]).length;
  const en=(text.match(EN_WORDS)||[]).length;
  /* Two hits at least, and English takes a tie. One stray match should not
     carry a whole reply, and mail that is neither language — there is
     German and Portuguese in this inbox — scores low on both sides and
     should come out English rather than Dutch by default. */
  return (nl>en && nl>=2) ? 'nl' : 'en';
}

function replyLang(r){
  return REPLY_LANG[r.id] || detectLang(r);
}

/* The label was a statement the reader could not argue with. It is the
   one control here that always knows better than the detector, so it is a
   button: press it and the reply changes language, including a scaffold
   already in the box — as long as the box still holds exactly what the
   scaffold put there, so nothing typed is ever overwritten. */
function flipLang(i){
  const row=DATA.rows[i];
  if(!row) return;
  REPLY_LANG[row.id] = replyLang(row)==='nl' ? 'en' : 'nl';
  const btn=document.getElementById('rl-'+i);
  if(btn) btn.textContent=replyLang(row)==='nl'?'Dutch':'English';
  const box=document.getElementById('rt-'+i);
  if(box && box.dataset.scaffoldId
        && box.value.trim()===(box.dataset.scaffold||'')){
    const text=scaffoldText(row, box.dataset.scaffoldId);
    box.value=text; box.dataset.scaffold=text.trim();
  }
}

function firstName(r){
  const raw=(r.from||'').trim();
  if(!raw || raw.indexOf('@')>-1) return '';
  const first=raw.split(/[\s,]+/)[0];
  return /^[A-Za-zÀ-ÿ'\-]{2,}$/.test(first) ? first : '';
}

function scaffoldText(r,which){
  /* What the model wrote for this message, if it has been written. The
     canned sentence below is the fallback, not the default — it answers
     every message identically, which is the thing this replaced. */
  const hit=cachedOpenings(r);
  if(hit && hit.openings[which]) return hit.openings[which];
  const lang=replyLang(r);
  const s=SCAFFOLDS.find(x=>x.id===which);
  if(!s) return '';
  const name=firstName(r);
  const greet=lang==='nl' ? (name?`Hallo ${name},`:'Hallo,')
                          : (name?`Hi ${name},`:'Hi,');
  const sign=lang==='nl' ? 'Groet,\nGuy' : 'Thanks,\nGuy';
  return `${greet}\n\n${s[lang]}\n\n${sign}`;
}

/* Links worth a button rather than a paste. Add one here and a button
   appears beside Copy text; nothing else needs changing. */
const REPLY_LINKS=[
  {label:'Add cal link', url:'https://bit.ly/Meet-Guy',
   title:'Your booking link, at the cursor — or after the words you have '
        +'selected. Cmd-K adds any other link the same way.'},
];

/* At the cursor, not appended: the link nearly always belongs mid
   sentence ("grab a slot here: <link>"), and a reply that puts it on the
   end every time is one you then have to edit.

   With words selected it writes [words](url) — the one source both
   renderings are built from at send time. Nobody receives that syntax:

       box     Grab a slot [here](https://bit.ly/Meet-Guy).
       text    Grab a slot here <https://bit.ly/Meet-Guy>.
       html    Grab a slot <a href="...">here</a>.

   See send_mail.render_plain / render_html, which are the authority. The
   preview in the send dialog mirrors render_plain and is the ONLY copy of
   that logic on this side — keep it that way, and keep it in step. */
function insertLink(i,url){
  const box=document.getElementById('rt-'+i);
  if(!box||!url) return;
  const value=box.value;
  const at=(typeof box.selectionStart==='number')?box.selectionStart
                                                 :value.length;
  const end=(typeof box.selectionEnd==='number')?box.selectionEnd:at;
  const before=value.slice(0,at), after=value.slice(end);

  const raw=value.slice(at,end);
  const picked=raw.trim();
  let piece;
  if(picked){
    /* Whitespace the selection happened to include is kept outside the
       wrap, so dragging one word past its space does not eat the space.
       Square brackets in the selection would end the anchor early, so
       they go. */
    piece=raw.match(/^\s*/)[0] + '[' + picked.replace(/[\[\]]/g,'') + ']('
          + cleanUrl(url) + ')' + raw.match(/\s*$/)[0];
  }else{
    const lead=(!before||/\s$/.test(before))?'':' ';
    const tail=(!after||/^\s/.test(after))?'':' ';
    piece=lead+url+tail;
  }
  box.value=before+piece+after;
  const caret=(before+piece).length;
  box.focus();
  try{ box.setSelectionRange(caret,caret); }catch(e){}
  growBox(box);
}

/* Cmd-K (Ctrl-K elsewhere) in a reply box: any link, not just the ones
   with buttons. Same insertion, so selected words are wrapped the same
   way. The selection is read before the dialog opens and put back before
   inserting — opening a dialog takes focus out of the textarea, and
   browsers do not agree about whether the selection survives that. */
function askLink(i){
  const box=document.getElementById('rt-'+i);
  if(!box) return;
  const at=box.selectionStart, end=box.selectionEnd;
  const picked=box.value.slice(at,end).trim();
  askModal('Add a link',
    `<p style="margin-bottom:10px">${picked
      ? 'The words <b>'+esc(picked)+'</b> will be followed by the address.'
      : 'The address goes in where the cursor is.'}</p>
     <input id="linkUrl" class="mlink" type="url" placeholder="https://"
       autocomplete="off" spellcheck="false"
       onkeydown="if(event.key==='Enter'){event.preventDefault();
                  modalPick(0);}">
     <p class="hint" style="display:block;margin-top:9px">Replies are plain
       text, so the words cannot themselves become clickable — the address
       goes in beside them, which every mail app turns into a link.</p>`,
    [{label:'Add it', cls:'primary', fn:()=>{
        const field=document.getElementById('linkUrl');
        let url=(field?field.value:'').trim();
        if(!url) return;
        /* Typed without a scheme: assume the common case rather than
           writing something no client will linkify. */
        url=cleanUrl(url);
        if(!/^[a-z][a-z0-9+.-]*:/i.test(url)) url='https://'+url;
        try{ box.setSelectionRange(at,end); }catch(e){}
        insertLink(i,url);
      }},
     {label:'Cancel', safe:true}]);
  /* After askModal, which focuses a button. */
  setTimeout(()=>{
    const field=document.getElementById('linkUrl');
    if(field){ field.value=''; field.focus(); }
  },0);
}

document.addEventListener('keydown',e=>{
  if((e.key!=='k'&&e.key!=='K')||!(e.metaKey||e.ctrlKey)) return;
  const box=e.target;
  if(!box||!box.classList||!box.classList.contains('rtext')) return;
  e.preventDefault();
  askLink(box.id.replace('rt-',''));
});

/* What the text part will actually say. The mirror of
   send_mail.render_plain, and deliberately the only copy of it here: the
   dialog has to show what is sent, not what was typed, or the one screen
   that exists to be read before an irreversible press is showing
   something nobody receives. */
const LINK_RE=/\[([^\]\n]+)\]\(([^)\n]*)\)/g;

/* Mirrors send_mail.clean_url: a space cannot be in an address, so it is
   encoded rather than allowed to stop the match — which is what once put
   literal brackets in a sent reply. */
function cleanUrl(url){
  return String(url||'').trim().replace(/\s+/g,'%20');
}

function renderPlain(body){
  return String(body||'').replace(LINK_RE,(whole,text,raw)=>{
    const url=cleanUrl(raw);
    if(!url) return text;
    return /^(?:https?|mailto):/i.test(url) ? text+' <'+url+'>'
                                            : text+' ('+url+')';
  });
}

function hasLink(body){
  LINK_RE.lastIndex=0;
  return LINK_RE.test(String(body||''));
}

/* Which of the Cc addresses are ticked. Read off the boxes at the moment
   of sending rather than kept in a variable, so what is sent is what is
   on screen. */
function keptCc(i){
  const box=document.getElementById('rcc-'+i);
  if(!box) return [];
  return [...box.querySelectorAll('input:checked')].map(el=>el.value);
}

/* Which buckets get a Calendar button. Mirrors calendar_event
   .CALENDAR_BUCKETS: classify.py's "events" is the invitations and
   event-platform pile, which is where ticket confirmations land too.
   Everywhere else the button would be noise on mail with no date. */
const CALENDAR_BUCKETS=['events'];
const CALENDAR_URL='http://127.0.0.1:8765/mail/calendar';
const CALENDAR_ADD_URL='http://127.0.0.1:8765/mail/calendar/add';
const CALENDAR_STATE_URL='http://127.0.0.1:8765/mail/calendar/state';
const CALENDAR_SKIP_URL='http://127.0.0.1:8765/mail/calendar/skip';

/* What is already in a calendar, and what calendars there are. Read from
   the server rather than this browser, because the answer is a fact about
   your Mac — the same message opened in another tab must not offer to add
   it a second time as though nothing had happened. */
let CAL_ADDED={};
let CAL_NAMES=[];
let CAL_ERROR=null;
let CAL_SKIPS=[];

/* Narrowest first, the same order bucket corrections use: a sender you
   have silenced can still have one message you want the button on. */
function calSkipped(r){
  for(const s of CAL_SKIPS){
    if(s.scope==='message' && s.match===r.id) return s;
    if(s.scope==='sender' && s.match===(r.email||'').toLowerCase()) return s;
    if(s.scope==='domain' && s.match===(r.domain||'').toLowerCase()) return s;
  }
  return null;
}

function calOffered(r){
  return CALENDAR_BUCKETS.indexOf(r.bucket)>-1 && !calSkipped(r);
}

function calAddedWhen(id){
  const at=(CAL_ADDED[id]||{}).at;
  if(!at) return '';
  const d=new Date(at);
  if(isNaN(d.getTime())) return at;
  return d.getDate()+' '+['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug',
    'Sep','Oct','Nov','Dec'][d.getMonth()];
}

function loadCalendarState(){
  return fetch(CALENDAR_STATE_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(d=>{
      CAL_ADDED=d.added||{}; CAL_NAMES=d.calendars||[];
      CAL_SKIPS=d.skips||[]; CAL_ERROR=d.error||null;
      render();
      if(view==='settings') renderSettings();
    })
    .catch(()=>{});     /* the page opens without the endpoint */
}

/* Ask the server what it read out of the message, then show it for
   correcting. The dialog is the point: the extraction is rules, and rules
   misread a date sooner or later — a wrong one you can see beats a right
   one you never looked at. */
function openCalendar(i){
  const row=DATA.rows[i];
  if(!row) return;
  const already=CAL_ADDED[row.id];
  if(already){
    /* Not a refusal — you may well want it in a second calendar. But
       Calendar has no idea these are the same event, so a second press
       leaves two, and that has to be said before it happens rather than
       discovered later. */
    askModal('Already in your calendar',
      `<p>Added <b>${esc(calAddedWhen(row.id))}</b> to
         <b>${esc(already.calendar||'a calendar')}</b>
         as “${esc(already.title||row.subject||'')}”.</p>
       <p class="hint" style="display:block">Adding it again makes a second
         entry — nothing here can find or replace the first one.</p>`,
      [{label:'Add again', cls:'primary', fn:()=>proposeCalendar(row)},
       {label:'Leave it', safe:true}]);
    return;
  }
  proposeCalendar(row);
}

/* Open on the rules immediately, then let the model improve it while you
   are already reading. Waiting five seconds on a model before showing
   anything is the thing that made Send feel broken; this shows the
   answer it already has and fills in the better one when it arrives. */
function proposeCalendar(row){
  fetch(CALENDAR_URL,{method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:row.id})})
    .then(r=>r.json().then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||'HTTP '+r.status);
      return d;
    }))
    .then(d=>{ calendarDialog(row,d.fields); askModelForEvent(row); })
    .catch(exc=>notify('Could not read the event', String(exc.message||exc)
      + '\n\nIf nothing answered, check that the endpoint is running.',
      {kind:'bad'}));
}

/* Fields you have typed in are never overwritten by the model landing a
   moment later. */
function calDirty(id){
  const el=document.getElementById(id);
  return el && el.dataset.touched==='1';
}

function askModelForEvent(row){
  fetch(CALENDAR_URL,{method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:row.id, model:true})})
    .then(r=>r.json().then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||'HTTP '+r.status);
      return d;
    }))
    .then(d=>{
      const note=document.getElementById('cal_source');
      if(!document.getElementById('cal_title')) return;   /* closed */
      if(d.fields.source!=='model'){
        if(note) note.textContent='Claude could not read it ('
          +(d.fields.model_error||'no reason given')
          +'). These are from the built-in rules.';
        return;
      }
      const put=(id,value)=>{
        const el=document.getElementById(id);
        if(el && !calDirty(id) && value!==undefined) el.value=value||'';
      };
      put('cal_title', d.fields.title); put('cal_date', d.fields.date);
      put('cal_start', d.fields.start); put('cal_end', d.fields.end);
      put('cal_loc', d.fields.location); put('cal_notes', d.fields.notes);
      CAL_SOURCE='model';
      if(note) note.textContent='Filled in by Claude, which read this one '
        +'message with passwords and keys removed first. Check the date.';
    })
    .catch(exc=>{
      const note=document.getElementById('cal_source');
      if(note) note.textContent='Claude could not be reached ('
        +String(exc.message||exc)+'). These are from the built-in rules.';
    });
}

let CAL_SOURCE='rules';

function calendarField(id,label,value,placeholder,hint){
  return `<div class="cf">
    <label for="${id}">${esc(label)}</label>
    <input id="${id}" class="mlink" type="text" autocomplete="off"
      spellcheck="false" value="${esc(value||'')}"
      oninput="this.dataset.touched='1'"
      placeholder="${esc(placeholder||'')}">
    ${hint?`<div class="cd">${esc(hint)}</div>`:''}
  </div>`;
}

function calendarDialog(row,fields){
  const missing=!fields.date;
  askModal('Add to calendar',
    `${missing?`<p class="hint" style="display:block;margin-bottom:10px">No
       date was found in this message. Fill one in and the rest will
       follow.</p>`:''}
     ${calendarField('cal_title','Title',fields.title)}
     <div class="calrow">
       ${calendarField('cal_date','Date',fields.date,'YYYY-MM-DD')}
       ${calendarField('cal_start','Starts',fields.start,'22:00')}
       ${calendarField('cal_end','Ends',fields.end,'05:00')}
     </div>
     ${calendarField('cal_loc','Where',fields.location,'',
        'Left blank if the message did not say plainly.')}
     <div class="cf">
       <label for="cal_which">Calendar</label>
       ${CAL_NAMES.length ? `<select id="cal_which" class="mlink">
         ${CAL_NAMES.map(n=>`<option value="${esc(n)}"${
           n===(PREFS.calendarName||CAL_NAMES[0])?' selected':''
           }>${esc(n)}</option>`).join('')}
       </select>` : `<div class="cd">${esc(CAL_ERROR
         || 'No calendars found. Allow access in System Settings > Privacy '
          + '& Security > Automation.')}</div>`}
     </div>
     <div class="cf">
       <label for="cal_notes">Notes</label>
       <textarea id="cal_notes" class="mlink calnotes"
         spellcheck="false">${esc(fields.notes||'')}</textarea>
       <div class="cd">Goes into the calendar entry. Passwords and keys
         were removed on the way here, because a calendar syncs to iCloud
         and this text goes with it.</div>
     </div>
     <div class="opt calskip">
       <input type="checkbox" id="cal_skip" onchange="calSkipToggled()">
       <span class="t">This is not an invitation
         <span class="d">Stop offering the Calendar button for mail from
           <b>${esc(row.email||'this sender')}</b>. Stored as a fact you
           can undo in Settings, not something guessed.</span></span>
     </div>
     <p class="hint" style="display:block;margin-top:10px"
        id="cal_source">Read by the built-in rules. Asking Claude…</p>
     <p class="hint" style="display:block">Goes straight into Calendar when
       you press the button — no file to open. An end before the start is
       read as running past midnight.</p>`,
    [{label:'Add to calendar', cls:'primary', fn:()=>saveCalendar(row)},
     {label:'Cancel', safe:true}],
    null, {wide:true});
  CAL_SOURCE='rules';
  setTimeout(()=>{
    const first=document.getElementById(missing?'cal_date':'cal_title');
    if(first) first.focus();
  },0);
}

/* Ticking it changes what the button does, so the button has to say so —
   pressing "Add to calendar" and having nothing added would be the worst
   version of this. */
function calSkipToggled(){
  const box=document.getElementById('cal_skip');
  const button=document.getElementById('mFoot').children[0];
  if(!box||!button) return;
  button.textContent=box.checked ? 'Not an invitation' : 'Add to calendar';
  ['cal_title','cal_date','cal_start','cal_end','cal_loc','cal_which',
   'cal_notes'].forEach(id=>{
    const el=document.getElementById(id);
    if(el) el.disabled=box.checked;
  });
}

/* Write it, from what is on screen rather than from what was guessed.
   Straight into Calendar.app — the .ics is kept only as the way out when
   macOS has not granted access. */
function saveCalendar(row){
  const skip=document.getElementById('cal_skip');
  if(skip && skip.checked){ notCalendar(row); return; }
  const value=id=>{const el=document.getElementById(id);
                   return el?el.value:'';};
  const which=value('cal_which');
  const fields={title:value('cal_title'), date:value('cal_date'),
                start:value('cal_start'), end:value('cal_end'),
                location:value('cal_loc'), notes:value('cal_notes')};
  if(which) setPref('calendarName', which);
  fetch(CALENDAR_ADD_URL,{method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:row.id, fields:fields, calendar:which,
                         source:CAL_SOURCE})})
    .then(r=>r.json().then(d=>{
      if(!r.ok||!d.ok) throw Object.assign(new Error(
        d.error||'HTTP '+r.status),{status:r.status});
      return d;
    }))
    .then(d=>{
      CAL_ADDED[row.id]=d;
      render();
      notify('In your calendar',
        (fields.title||'Event')+'\n'+fields.date
        +(fields.start?' at '+fields.start:' (all day)')
        +'\nin '+(which||'your calendar'), {kind:'ok'});
    })
    .catch(exc=>{
      /* No access is the one failure with a way round it, so it is the
         one failure that offers something rather than only apologising. */
      if(exc.status===403){
        notify('Calendar would not let this in', String(exc.message||exc),
          {kind:'bad', sticky:true,
           action:{label:'Save a file instead',
                   fn:id=>{dropToast(id); saveCalendarFile(row,fields);}}});
        return;
      }
      notify('Not added', String(exc.message||exc), {kind:'bad'});
    });
}

/* "Not an invitation." Stored against the sender, because the complaint
   is never about one message — it is about a kind of mail that mentions a
   date. Undoable from Settings, and said back plainly here rather than
   disappearing silently. */
function notCalendar(row){
  fetch(CALENDAR_SKIP_URL,{method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({scope:'sender', match:row.email,
                         subject:row.subject})})
    .then(r=>r.json().then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||'HTTP '+r.status);
      return d;
    }))
    .then(d=>{
      CAL_SKIPS=d.skips||[];
      render();
      notify('Not an invitation',
        'No Calendar button on mail from '+(row.email||'this sender')
        +' from now on.',
        {kind:'ok', action:{label:'Undo', fn:id=>{
          dropToast(id); undoNotCalendar(row.email);
        }}});
    })
    .catch(exc=>notify('Not stored', String(exc.message||exc)
      + '\n\nThe button is still there.', {kind:'bad'}));
}

function undoNotCalendar(address){
  fetch(CALENDAR_SKIP_URL,{method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({scope:'sender', match:address, clear:true})})
    .then(r=>r.json())
    .then(d=>{ CAL_SKIPS=d.skips||[]; render();
      if(view==='settings') renderSettings(); })
    .catch(()=>{});
}

/* The way out when Calendar cannot be written to. */
function saveCalendarFile(row,fields){
  fetch(CALENDAR_URL,{method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:row.id, fields:fields})})
    .then(r=>r.json().then(d=>{
      if(!r.ok||!d.ok||!d.ics) throw new Error(d.error||'HTTP '+r.status);
      return d;
    }))
    .then(d=>{
      downloadFile(d.filename, d.ics, 'text/calendar');
      notify('Calendar file saved', (fields.title||'Event')
        +'\n\nOpen it to add it.', {kind:'ok'});
    })
    .catch(exc=>notify('Not saved', String(exc.message||exc), {kind:'bad'}));
}

/* A blob rather than a link to the server: the file is built for this
   press and there is no reason for it to have a URL that outlives it. */
function downloadFile(name, text, type){
  const blob=new Blob([text],{type:type+';charset=utf-8'});
  const url=URL.createObjectURL(blob);
  const link=document.createElement('a');
  link.href=url; link.download=name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url), 30000);
}

/* ---- remind me ---------------------------------------------------------

   "Not now. Bring it back on the 10th." One message goes out of the
   digest until the morning of the day you pick, and then comes back
   **where it was** — which costs nothing to arrange, because the digest
   is sorted by each message's own date inside its bucket. A reminder does
   not move anything; it only stops hiding it. Coming back to a message
   that has jumped to the top, out of the order you know it by, is the
   version of this that would be worse than nothing.

   Stored in data/mailroom.db and not in this browser, for the reason the
   corrections and the calendar skips are: the laptop that put something
   off in the evening is often not the machine that reads it back.

   Nothing about it touches a mailbox. The message stays exactly as it
   is — unread if it was unread — and the page simply does not draw it.
   ------------------------------------------------------------------------ */
const REMIND_URL='http://127.0.0.1:8765/mail/remind';
const REMINDERS_URL='http://127.0.0.1:8765/mail/reminders';

/* Mirrors store.REMINDER_HOUR. Seven is before the day's first fetch at
   eight, so a message is already back by the time the morning's mail
   lands beside it. If it changes there it changes here, and the two must
   agree: this is the hour the page hides until. */
const REMIND_HOUR=7;

/* Keyed by message id. Baked into the page by the build so the digest is
   right on the first paint, and refreshed from the store on load — the
   store is the copy that counts, since the machine that put something off
   in the evening is often not the one that reads it back. */
let MAIL_LATER={};

function indexReminders(list){
  const out={};
  for(const r of (list||[])) out[r.message_id]=r;
  return out;
}

MAIL_LATER=indexReminders(DATA.reminders);

function loadReminders(){
  return fetch(REMINDERS_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(d=>{
      MAIL_LATER=indexReminders(d.reminders);
      render();
      if(view==='settings') renderSettings();
    })
    .catch(()=>{});    /* the page opens and works without the endpoint */
}

/* The morning a date names, as a local time. Built the long way rather
   than by parsing a string, because `new Date('2026-09-10')` is UTC and
   `new Date('2026-09-10T07:00:00')` is local — a difference that shows up
   as a reminder landing at the wrong hour for half the year. */
function remindMorning(date){
  const [y,m,d]=String(date||'').split('-').map(Number);
  if(!y||!m||!d) return null;
  return new Date(y, m-1, d, REMIND_HOUR, 0, 0, 0);
}

function ymdOf(d){
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${
    String(d.getDate()).padStart(2,'0')}`;
}

/* Waiting: the morning it names has not arrived yet. This is the only
   thing that hides a message. Once the morning has passed the reminder
   stops filtering and becomes a note about why this is back. */
function remindWaiting(row){
  const r=MAIL_LATER[row.id];
  if(!r) return null;
  const due=remindMorning(r.date);
  return (due && due>new Date()) ? r : null;
}

function remindLanded(row){
  const r=MAIL_LATER[row.id];
  return (r && !remindWaiting(row)) ? r : null;
}

function laterCount(){
  return DATA.rows.filter(r=>remindWaiting(r)).length;
}

const REMIND_MONTHS=['January','February','March','April','May','June',
  'July','August','September','October','November','December'];
const REMIND_SHORT=['Jan','Feb','Mar','Apr','May','Jun',
  'Jul','Aug','Sep','Oct','Nov','Dec'];
const REMIND_DAYS=['Sunday','Monday','Tuesday','Wednesday','Thursday',
  'Friday','Saturday'];

function remindDateText(date){
  const d=remindMorning(date);
  if(!d) return String(date||'');
  const day=REMIND_DAYS[d.getDay()];
  return `${day} ${d.getDate()} ${REMIND_MONTHS[d.getMonth()]}`;
}

function remindShort(date){
  const d=remindMorning(date);
  if(!d) return String(date||'');
  return `${d.getDate()} ${REMIND_SHORT[d.getMonth()]}`;
}

/* A morning already past would bring the message straight back, which
   looks like the button not working. So those days are not offered, and
   today stops being offered at seven in the morning. */
function remindGone(date){
  const d=remindMorning(date);
  return !d || d<=new Date();
}

/* The popup's own state: which month is showing, and what is picked. */
let PICK={year:0, month:0, chosen:''};

function openRemind(i){
  const row=DATA.rows[i];
  if(!row) return;
  const existing=MAIL_LATER[row.id];
  const start=(existing && !remindGone(existing.date))
    ? remindMorning(existing.date) : remindPlus(1);
  PICK={year:start.getFullYear(), month:start.getMonth(),
        chosen:(existing && !remindGone(existing.date)) ? existing.date : ''};

  const actions=[{label:'Remind me', cls:'primary',
                  fn:()=>saveRemind(row)}];
  if(existing) actions.push({label:'Bring it back now',
                             fn:()=>clearRemind(row.id, row.subject)});
  actions.push({label:'Cancel', safe:true});

  askModal('Remind me about this',
    `<p class="hint" style="display:block;margin:0 0 12px">This message
       leaves the digest until the morning of the day you pick, and comes
       back in the same place — same bucket, same order. Nothing is sent,
       nothing is marked read, and the message itself is not touched.</p>
     ${existing ? `<p class="hint" style="display:block;margin:0 0 12px">
       ${remindGone(existing.date)
         ? `It came back on <b>${esc(remindDateText(existing.date))}</b>.
            Picking a date puts it off again.`
         : `Currently due back <b>${esc(remindDateText(existing.date))}</b>.`}
       </p>`:''}
     <div class="rmquick">${remindQuickHtml()}</div>
     <div class="rmcal" id="rmcal">${remindCalHtml()}</div>
     <p class="rmsum" id="rmsum">${remindSummary()}</p>`,
    actions, null, {wide:false});
}

/* Days from today, at whatever hour — only the date is used. */
function remindPlus(days){
  const d=new Date();
  d.setHours(REMIND_HOUR,0,0,0);
  d.setDate(d.getDate()+days);
  return d;
}

function remindNextWeekday(target){
  const d=remindPlus(1);
  while(d.getDay()!==target) d.setDate(d.getDate()+1);
  return d;
}

/* The four or five answers that cover most of "not now". Written out as
   dates rather than as rules, so what the chip does is what the grid then
   shows highlighted — one thing being picked, in two places. */
function remindQuickHtml(){
  /* Four, so they sit on one row at the width of the dialog. Anything
     further out is one press of the month arrow, which is what the grid
     underneath is for. */
  const opts=[['Tomorrow', remindPlus(1)],
              ['Saturday', remindNextWeekday(6)],
              ['Monday', remindNextWeekday(1)],
              ['In a week', remindPlus(7)]];
  const seen={};
  return opts.filter(([,d])=>{
    const iso=ymdOf(d);
    if(seen[iso]) return false;    /* on a Friday, tomorrow IS Saturday */
    seen[iso]=1; return true;
  }).map(([label,d])=>{
    const iso=ymdOf(d);
    return `<button class="rmq${PICK.chosen===iso?' on':''}"
      onclick="remindPick('${iso}')">${esc(label)}
      <span>${esc(remindShort(iso))}</span></button>`;
  }).join('');
}

function remindCalHtml(){
  const first=new Date(PICK.year, PICK.month, 1);
  const lead=(first.getDay()+6)%7;                 /* weeks start Monday */
  const days=new Date(PICK.year, PICK.month+1, 0).getDate();
  const now=today();
  let cells='';
  for(let n=0;n<lead;n++) cells+='<span class="rmpad"></span>';
  for(let d=1;d<=days;d++){
    const iso=ymdOf(new Date(PICK.year, PICK.month, d));
    const gone=remindGone(iso);
    cells+=`<button class="rmday${PICK.chosen===iso?' on':''}${
      iso===now?' today':''}"${gone?' disabled title="That morning has '
      +'already gone by"':''} onclick="remindPick('${iso}')">${d}</button>`;
  }
  return `<div class="rmtop">
      <button class="rmnav" onclick="remindMonth(-1)"
        title="The month before">&lsaquo;</button>
      <b>${REMIND_MONTHS[PICK.month]} ${PICK.year}</b>
      <button class="rmnav" onclick="remindMonth(1)"
        title="The month after">&rsaquo;</button>
    </div>
    <div class="rmdow">${['Mon','Tue','Wed','Thu','Fri','Sat','Sun']
      .map(d=>`<span>${d}</span>`).join('')}</div>
    <div class="rmgrid">${cells}</div>`;
}

function remindSummary(){
  if(!PICK.chosen) return 'Pick a day. It comes back that morning, at '
    + String(REMIND_HOUR).padStart(2,'0') + ':00.';
  return `Back on <b>${esc(remindDateText(PICK.chosen))}</b>, at ${
    String(REMIND_HOUR).padStart(2,'0')}:00 — before the day's first fetch.`;
}

function remindMonth(step){
  const d=new Date(PICK.year, PICK.month+step, 1);
  PICK.year=d.getFullYear(); PICK.month=d.getMonth();
  remindRedraw();
}

function remindPick(iso){
  if(remindGone(iso)) return;
  PICK.chosen=iso;
  const d=remindMorning(iso);
  PICK.year=d.getFullYear(); PICK.month=d.getMonth();
  remindRedraw();
}

/* Redrawn in place rather than by reopening the dialog, so the month you
   are looking at and the focus you have do not jump. */
function remindRedraw(){
  const cal=document.getElementById('rmcal');
  if(cal) cal.innerHTML=remindCalHtml();
  const quick=document.querySelector('.rmquick');
  if(quick) quick.innerHTML=remindQuickHtml();
  const sum=document.getElementById('rmsum');
  if(sum) sum.innerHTML=remindSummary();
}

function saveRemind(row){
  if(!PICK.chosen){
    notify('No day picked', 'Nothing was put off — pick a day in the '
      + 'calendar and press Remind me.', {kind:'bad'});
    return;
  }
  const date=PICK.chosen;
  postRemind({id:row.id, date:date, subject:row.subject, sender:row.email})
    .then(()=>{
      render();
      notify('Put off until '+remindShort(date),
        (row.subject||'(no subject)')+'\nBack on '+remindDateText(date)
        +' at '+String(REMIND_HOUR).padStart(2,'0')+':00, in the same place.',
        {kind:'ok', action:{label:'Undo', fn:t=>{
          dropToast(t); clearRemind(row.id, row.subject, true);
        }}});
    })
    .catch(exc=>notify('Not put off', String(exc.message||exc)
      + '\n\nThe message is still in the digest.', {kind:'bad'}));
}

function clearRemind(id, subject, quiet){
  const was=MAIL_LATER[id];              /* the row, for Undo to put back */
  return postRemind({id:id, clear:true})
    .then(()=>{
      render();
      if(view==='settings') renderSettings();
      if(!quiet) notify('Reminder cleared',
        (subject||'That message')+'\nBack in the digest now.',
        {kind:'ok', action:was&&{label:'Undo', fn:t=>{
          dropToast(t);
          postRemind({id:id, date:was.date, subject:was.subject, sender:was.sender})
            .then(()=>{ render(); if(view==='settings') renderSettings(); })
            .catch(exc=>notify('Not put back', String(exc.message||exc), {kind:'bad'}));
        }}});
    })
    .catch(exc=>notify('Reminder unchanged', String(exc.message||exc),
      {kind:'bad'}));
}

function postRemind(body){
  return fetch(REMIND_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body)})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      MAIL_LATER=indexReminders(d.reminders);
      return d;
    }));
}

/* ---- the list of them, in Settings -------------------------------------
   A reminder you cannot find is mail you have lost. Everything put off is
   listed here with the day it comes back, whether or not the message is
   still inside the digest window — the subject and the sender are stored
   with the reminder, so the list stays readable even for a message the
   archive has aged past.

   Rows are addressed by their position in REMIND_ROWS rather than by
   message id: an id is somebody else's string, full of angle brackets and
   quotes, and building an onclick out of one is how a quote in a header
   becomes a broken button. */
let REMIND_ROWS=[];

function remindAll(){
  return Object.keys(MAIL_LATER).map(id=>MAIL_LATER[id])
    .sort((a,b)=>String(a.due||'').localeCompare(String(b.due||'')));
}

function remindWaitingList(){
  const now=new Date();
  return remindAll().filter(r=>{
    const due=remindMorning(r.date);
    return due && due>now;
  });
}

function remindLandedList(){
  const now=new Date();
  return remindAll().filter(r=>{
    const due=remindMorning(r.date);
    return !due || due<=now;
  }).reverse();                    /* the most recent to land, first */
}

/* Two lines, because a subject is not a name: the subject and its date on
   the first, who it was from and when you put it off on the second. The
   date tag and the button hold the right-hand column on both, so the two
   lists still line up down the page. */
function remindRow(r,n,back){
  const when=back
    ? `came back ${esc(r.date)}`
    : `${esc(r.date)} · ${esc(whenText(r.date))}`;
  const subject=String(r.subject||'(no subject)');
  return `<div class="remrow two">
    <span class="rl"><b title="${esc(subject)}">${esc(subject)}</b>
      <span class="rsub">${r.sender?esc(r.sender)+' · ':''}put off ${
        esc(String(r.at||'').slice(0,10))}</span></span>
    <span class="wtag">${when}</span>
    <button class="btn" onclick="clearRemindAt(${n})">${
      back?'Clear':'Bring it back'}</button>
  </div>`;
}

/* The dates put on people. Same shape as the list below it, because they
   are the same promise made about two different things. */
function contactReminderList(){
  const gone=absorbed();
  return baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !gone.has(c.id) && c.follow_up)
    .sort((a,b)=>String(a.follow_up).localeCompare(String(b.follow_up)));
}

function contactRemindersHtml(){
  const rows=contactReminderList();
  if(!rows.length) return `<p class="hint" style="display:block">No contact
    has a date on it. Open one and set <b>Reminder</b> in the panel.</p>`;
  return rows.map(c=>{
    const due=isDue(c.follow_up);
    const sent=c.last_sent;
    return `<div class="remrow">
      <span class="rl"><a href="#" onclick="goContact('${esc(c.id)}');
          return false;" title="Open this contact beside what you are
          looking at">${esc(contactLabel(c))}</a>${
        c.company?` <span class="rsub">${esc(c.company)}</span>`:''}</span>
      <span class="wtag${due?' due':''}">${esc(c.follow_up)} · ${
        esc(whenText(c.follow_up))}</span>
      <button class="btn" onclick="openLastMail('${esc(c.id)}')"${
        sent&&sent.id?'':' disabled'}
        title="${sent&&sent.id
          ? 'Open the last mail you sent them — '+esc(sentWhen(sent.date))
            +(sent.subject?', '+esc(sent.subject):'')
          : 'Nothing in the archive was ever sent to this address'
        }">Open mail</button>
      <button class="btn" onclick="reminderDone('${esc(c.id)}')"
        title="Clear the date. Only the reminder goes.">Done</button>
    </div>`;
  }).join('');
}

/* From a line in Settings to the contact itself — and no further. The
   panel docks beside whatever tab you are on when it is not the CRM one,
   which is the whole point: you came here to check a reminder, not to be
   moved to another tab and have to find your way back. */
function goContact(id){
  guard(()=>openContact(id));
}

function remindersHtml(){
  const waiting=remindWaitingList();
  const landed=remindLandedList();
  REMIND_ROWS=waiting.concat(landed);
  if(!REMIND_ROWS.length) return `<p class="hint" style="display:block">
    Nothing is put off. Press <b>Remind me</b> on a message and pick a
    day.</p>`;
  return `${waiting.length
      ? waiting.map((r,n)=>remindRow(r,n,false)).join('')
      : `<p class="hint" style="display:block">Nothing is waiting — every
          reminder set has already come back.</p>`}
    ${landed.length ? `<p class="rmdone">Already back in the digest</p>`
      + landed.map((r,n)=>remindRow(r,waiting.length+n,true)).join('') : ''}`;
}

function clearRemindAt(n){
  const r=REMIND_ROWS[n];
  if(r) clearRemind(r.message_id, r.subject);
}

function replyBlock(r,i){
  return `<div class="reply" onclick="event.stopPropagation()">
    <div class="rlbl">Your reply</div>
    <div class="rscaf">
      ${SCAFFOLDS.map(s=>`<button class="act" onclick="openScaffold(${i},'${s.id}')"
        title="Written from this message if it has been read ahead;
               otherwise the standard opening, and the model is asked."
        >${esc(s.label)}</button>`).join('')}
      <button class="act drafter" id="dr-${i}" onclick="runDraft(${i})"
        title="Read this message and write a reply to edit. Sends the
               message, redacted, to the Anthropic API.">Draft a reply</button>
      <span class="rside">
        ${REPLY_LINKS.map(l=>`<button class="act rlink"
          onclick="insertLink(${i},'${esc(l.url)}')"
          title="${esc(l.title)}">${esc(l.label)}</button>`).join('')}
        <button class="act rcopy" onclick="copyReply(${i})"
          title="Put the text of this reply on the clipboard">Copy text</button>
        <button class="act rlang" id="rl-${i}" onclick="flipLang(${i})"
          title="The language the openings are written in. Press to switch."
          >${replyLang(r)==='nl'?'Dutch':'English'}</button>
      </span>
    </div>
    ${(r.cc||[]).length ? `<div class="rcc" id="rcc-${i}">
      <span class="rcclbl">Cc</span>
      ${r.cc.map((p,n)=>`<label class="rccp keep" id="ccl-${i}-${n}"
        title="${esc(p.email)}">
        <input type="checkbox" value="${esc(p.email)}" checked
          onchange="this.closest('.rccp').classList.toggle('keep',
                    this.checked)">
        <span>${esc(p.name||p.email)}</span>
      </label>`).join('')}
      <span class="hint" style="display:inline">Kept on the reply, the way
        Reply All does it. Untick anyone who should not get it.</span>
    </div>` : ''}
    <div class="rnote" id="rn-${i}"></div>
    <textarea class="rtext" id="rt-${i}" rows="4" spellcheck="true"
      oninput="growBox(this)"
      placeholder="Write a reply, or pick an opening above."></textarea>
    <div class="ractions">
      <button class="act send" onclick="sendReply(${i})">Send</button>
      <span class="rto">Reply from ${esc(r.account_address||r.account||'')}<br>
        to ${esc(r.email||'')}</span>
    </div>
  </div>`;
}

/* Instant when the openings are already written, a single call when they
   are not — which is any message outside Needs you, or one whose turn in
   the queue has not come. Either way the box is never left empty. */
function openScaffold(i,which){
  const r=DATA.rows[i];
  if(r && cachedOpenings(r)) { useScaffold(i,which); return; }
  runDraft(i,which);
}

function useScaffold(i,which){
  const box=document.getElementById('rt-'+i);
  const row=DATA.rows[i];
  if(!box||!row) return;
  const text=scaffoldText(row,which);
  /* Replace only an untouched box. Overwriting something you typed because
     you brushed a button is the kind of loss there is no undo for here. */
  if(box.value.trim() && box.value.trim()!==box.dataset.scaffold){
    askModal('Replace what you have written?',
      'The reply box already has text in it that you typed.',
      [{label:'Replace it', cls:'danger', fn:()=>{
          box.value=text; box.dataset.scaffold=text.trim();
          box.dataset.scaffoldId=which; growBox(box); box.focus(); }},
       {label:'Keep it', safe:true}]);
    return;
  }
  box.value=text; box.dataset.scaffold=text.trim();
  box.dataset.scaffoldId=which; growBox(box); box.focus();
}

/* ---- drafting one reply ------------------------------------------------
   The four openings above are the same four sentences whatever the mail
   says. This reads the message and answers it — which is the one thing on
   this page that needs the message to leave the machine, so it asks
   first, every time, and says what is being sent and to whom.

   It is still a suggestion in a text box. Nothing is stored, nothing is
   queued, and sending is unchanged: the whole message, the account it
   leaves from and the recipient, on screen, before anything goes. "Never
   auto-drafted" on the digest stays true — nothing here runs on its own.
   ------------------------------------------------------------------------ */
const DRAFT_URL='http://127.0.0.1:8765/mail/draft-reply';

/* One path for all five buttons. `which` is a scaffold id — the stance
   the reply should take — or nothing, for a draft that decides for
   itself. The four openings are the same four intentions they always
   were; what changed is that the words now come from the message rather
   than from a constant.

   No dialog. It used to ask every time, which was right when the button
   was new and is friction now that it is the ordinary way to start a
   reply; the button *is* the deliberate act, and what left the machine is
   still reported underneath the box afterwards.

   If the model cannot be reached, the canned opening goes in instead —
   the button did something either way, which matters most on the plane
   or with the endpoint down. */
function runDraft(i,which){
  const r=DATA.rows[i];
  if(!r) return;
  const btn=which ? null : document.getElementById('dr-'+i);
  const note=document.getElementById('rn-'+i);
  const label=which
    ? (SCAFFOLDS.find(x=>x.id===which)||{}).label
    : 'a reply';
  if(btn){ btn.disabled=true; btn.textContent='Drafting…'; }
  if(note){ note.className='rnote on'; note.textContent=
    'Reading the message and writing ' + label.toLowerCase()
    + '. A few seconds.'; }

  const done=()=>{ if(btn){ btn.disabled=false;
                            btn.textContent='Draft a reply'; } };
  /* Never leave the box empty because a network call failed. */
  const fallback=why=>{
    done();
    if(which){
      useScaffold(i,which);
      if(note){ note.className='rnote bad';
                note.textContent='Could not reach the model, so the '
                  + 'standard opening went in instead. '+why; }
    }else{
      if(note){ note.className='rnote bad'; note.textContent=why; }
    }
    notify('No draft', why, {kind:'bad'});
  };

  fetch(DRAFT_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      /* r.id, not r.mail_id: the archive is keyed by message_id and
         source_id, and mail_id is the raw <...> form kept for the Mail
         app's URL scheme. Sending that asked the endpoint for a message
         it does not index, which came back as "no archived message with
         that id" on a message plainly sitting on the screen. */
      body:JSON.stringify({id:r.id, language:replyLang(r), intent:which||''})})
    .then(res=>res.json().catch(()=>({})).then(d=>({ok:res.ok,
                                                    status:res.status,d})))
    .then(({ok,status,d})=>{
      if(!ok||!d.reply){
        fallback(String((d&&d.error)||('the endpoint returned '+status)));
        return;
      }
      done();
      putDraft(i,d);
    })
    .catch(err=>fallback('Nothing answered on 127.0.0.1:8765. '
                         + String(err.message||'')));
}

/* The same rule the scaffolds follow: a box with something you typed in
   it is never overwritten without being asked. */
function putDraft(i,d){
  const box=document.getElementById('rt-'+i);
  if(!box) return;
  const place=()=>{
    box.value=d.reply;
    box.dataset.scaffold=d.reply.trim();
    delete box.dataset.scaffoldId;   /* a flip must not rewrite a draft */
    growBox(box);
    box.focus();
    showDraftNote(i,d);
  };
  if(box.value.trim() && box.value.trim()!==box.dataset.scaffold){
    askModal('Replace what you have written?',
      'The reply box already has text in it that you typed.',
      [{label:'Replace it', cls:'danger', fn:place},
       {label:'Keep it', safe:true, fn:()=>showDraftNote(i,d,true)}]);
    return;
  }
  place();
}

/* What the model was not able to do, and what was taken out before it
   read anything. Both are things the reader has to know before pressing
   Send, and neither is visible in the text itself. */
function showDraftNote(i,d,kept){
  const note=document.getElementById('rn-'+i);
  if(!note) return;
  const bits=[];
  if(kept) bits.push('Draft discarded — your text is untouched.');
  if(d.unanswerable)
    bits.push('This looks like mail that does not need a reply.');
  if((d.gaps||[]).length)
    bits.push('Left for you: '+d.gaps.join('; ')+'.');
  const marks=Object.keys(d.redacted||{});
  if(marks.length)
    bits.push('Removed before sending: '
      + marks.map(k=>`${d.redacted[k]}\u00d7 ${k}`).join(', ')+'.');
  bits.push('Written by '+esc(d.model||'the model')+'. Check it before you send.');
  note.className='rnote on';
  note.innerHTML=bits.join(' ');
}

/* The reply takes the height its text needs and the mail gives it up,
   rather than the two splitting the frame two-thirds to one. A draft is
   four lines or twelve depending on the message, and a fixed third was
   either a box with a scrollbar in it or a lot of empty grey under three
   lines of text. Capped, so a long one still leaves the mail on screen. */
function growBox(box){
  if(!box) return;
  box.style.height='auto';
  box.style.height=Math.min(box.scrollHeight+2,
                            Math.round(window.innerHeight*0.42))+'px';
}

/* ---- the four openings, written ahead of the press ---------------------
   The buttons are contextual and instant because the work is done while
   you are reading, not when you click. One request per message returns
   all four; the result is cached by message and language, so a reload —
   and this page is rebuilt on every request — does not pay again.

   Only Needs you, only messages still waiting on you, and only while the
   preference is on. That bucket is mail from someone you have actually
   written to, which is the mail a reply is plausible for; spending four
   sentences on a newsletter would be spending money to no purpose.
   ------------------------------------------------------------------------ */
const OPENINGS_URL='http://127.0.0.1:8765/mail/openings';
const openKey=(r)=>r.id+'|'+replyLang(r);
let openingsQueue=[], openingsBusy=false;

function cachedOpenings(r){
  const hit=OPENINGS[openKey(r)];
  return hit && hit.openings ? hit : null;
}

function rememberOpenings(r,data){
  OPENINGS[openKey(r)]={openings:data.openings, unanswerable:!!data.unanswerable,
                        model:data.model||'', at:Date.now()};
  /* Oldest out first, so a long-running browser does not fill its quota
     with sentences for mail that was dealt with weeks ago. */
  const keys=Object.keys(OPENINGS);
  if(keys.length>OPEN_MAX){
    keys.sort((a,b)=>(OPENINGS[a].at||0)-(OPENINGS[b].at||0))
        .slice(0,keys.length-OPEN_MAX)
        .forEach(k=>delete OPENINGS[k]);
  }
  saveJson(OPEN_KEY,OPENINGS);
}

/* One at a time, not four at once. Four parallel requests to one local
   process that is calling an API each time is how you get a page that
   cannot answer anything else while it works. */
function queueOpenings(){
  if(!PREFS.autoOpenings) return;
  DATA.rows.forEach(r=>{
    if(HANDLED.has(r.id)) return;
    if(bucketOf(r)!=='needsyou') return;
    if(cachedOpenings(r)) return;
    if(openingsQueue.indexOf(r.id)>-1) return;
    openingsQueue.push(r.id);
  });
  runOpeningsQueue();
}

function runOpeningsQueue(){
  if(openingsBusy || !openingsQueue.length) return;
  const id=openingsQueue.shift();
  const r=DATA.rows.find(x=>x.id===id);
  if(!r){ runOpeningsQueue(); return; }
  openingsBusy=true;
  fetch(OPENINGS_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:r.id, language:replyLang(r)})})
    .then(res=>res.json().catch(()=>({})).then(d=>({ok:res.ok,d})))
    .then(({ok,d})=>{
      if(ok && d.openings) rememberOpenings(r,d);
      markOpeningsReady(r);
    })
    /* A failure is not worth a banner: the buttons still work, they just
       fall back to the canned sentence. Stopping the queue on the first
       error is deliberate — if the endpoint or the key is gone, the next
       twenty requests will fail the same way. */
    .catch(()=>{ openingsQueue=[]; })
    .then(()=>{ openingsBusy=false;
                setTimeout(runOpeningsQueue,250); });
}

/* The buttons say so once they have something to say. */
function markOpeningsReady(r){
  const i=DATA.rows.indexOf(r);
  if(i<0) return;
  const row=document.getElementById('m'+i);
  if(row) row.classList.add('written');
}

function copyReply(i){
  const box=document.getElementById('rt-'+i);
  if(!box||!box.value.trim()) return;
  navigator.clipboard.writeText(box.value).then(
    ()=>notify('Copied', 'The reply is on your clipboard.', {kind:'ok',
                                                             ms:6000}),
    ()=>notify('Could not copy',
      'This browser refused clipboard access. Select the text and copy it '
      + 'by hand.', {kind:'bad'}));
}

function flashAct(i,word){
  const box=document.getElementById('rt-'+i);
  const btn=box&&box.parentElement.querySelector('.ractions .act');
  if(!btn) return;
  const was=btn.textContent; btn.textContent=word;
  setTimeout(()=>{ btn.textContent=was; }, 1200);
}

/* Sender, subject, snippet, address and the stored body. The body is in
   here because the reason you remember a message is usually a word inside
   it, not the subject line someone else chose. */
function mailMatches(r,q){
  if(!q) return true;
  return [r.from,r.subject,r.snippet,r.email,r.account,r.body]
    .some(v=>String(v||'').toLowerCase().indexOf(q)>-1);
}

function render(){
  const s=DATA.stats;
  renderHeaderSlot();
  const mbox=document.getElementById('mq');
  const q=((mbox&&mbox.value)||'').trim().toLowerCase();
  /* Everything below counts the search, not the archive: a bucket heading
     saying 12 above three rows is the page arguing with itself. */
  /* A search still finds what is put off — "where did that go" is the
     one question hiding something has to be able to answer. Everywhere
     else it is simply not drawn, and every count below is taken from this
     line, so nothing on the page counts mail you have deferred. */
  const pool=DATA.rows.filter(r=>mailMatches(r,q) && (q || !remindWaiting(r)));
  const later=laterCount();
  const live=pool.filter(r=>!HANDLED.has(r.id));
  const shown=live.filter(r=>!off.has(bucketOf(r)));
  const need=live.filter(r=>bucketOf(r)==='needsyou').length;
  const unread=shown.filter(r=>r.unread).length;
  const doneCount=pool.length-live.length;

  document.getElementById('lede').innerHTML = q
    ? (pool.length
       ? `<b>${pool.length} ${pool.length===1?'message matches'
                                                :'messages match'}</b>
          &ldquo;${esc(q)}&rdquo;.`
       : `<b>Nothing matches</b> &ldquo;${esc(q)}&rdquo;.`)
    : (live.length
       ? `<b>${need} ${need===1?'thread needs':'threads need'} you.</b> ${unread} unread in what you are showing.`
       : (later
          ? `<b>Nothing waiting.</b> ${DATA.rows.length-later} handled, `
            + `${later} put off until later.`
          : `<b>Nothing left.</b> All ${DATA.rows.length} messages are handled.`));
  /* The most useful number on the page: how much of this was written by a
     person. Sender-declared via List-Unsubscribe, not guessed. */
  const human=DATA.rows.filter(r=>!r.bulk).length;
  document.getElementById('sub').innerHTML = q
    ? `Searching ${DATA.rows.length} archived messages. `
      + `${doneCount} of the matches ${doneCount===1?'is':'are'} handled.`
    : `${s.total} inbox messages across ${(s.accounts||[]).length||'all'} accounts. `+
      `<b>${human} written by a person</b>, ${s.total-human} declare themselves `+
      `as list mail.`;
  if(later && !q) document.getElementById('sub').innerHTML +=
    ` <b>${later} put off</b> until a morning you picked`
    + `, listed under Settings &rarr; Reminders.`;


  /* Click goes to the bucket. Hiding it is the dot, which is a separate
     target — using one click for both meant the obvious gesture on a
     heading did the one thing you did not want. */
  document.getElementById('pills').innerHTML = DATA.buckets.map(b=>{
    const n=live.filter(r=>bucketOf(r)===b.id).length;
    if(!n) return '';
    const short=shortBucket(b.name);
    return `<span class="pill${off.has(b.id)?' off':''}">
      <button class="dot" style="background:${off.has(b.id)?'transparent':b.color};
        border-color:${b.color}" onclick="flip('${b.id}')"
        title="${off.has(b.id)?'Show':'Hide'} ${b.name}"></button>
      <button class="lbl" onclick="goBucket('${b.id}')"
        title="Jump to ${b.name}"><span class="nm">${short}</span>
        <b>${n}</b></button></span>`;
  }).join('');

  document.getElementById('list').innerHTML = DATA.buckets.map(b=>{
    if(off.has(b.id)) return '';
    const items=((PREFS.showHandled||q)?pool:live)
      .filter(r=>bucketOf(r)===b.id);
    if(!items.length) return '';
    const groups=threadGroups(items);
    return `<section class="bucket" id="b-${b.id}">
      <div class="bhead" style="--bc:${b.color}">
        <span class="bdot"></span>
        <h2>${b.name}</h2><span class="n">${items.length}</span>
        <button class="btop" onclick="toTop()"
          title="Back to the top of the page">top &uarr;</button>
      </div>
      <div class="bnote">${b.note}</div>
      ${groups.map(threadHtml).join('')}
    </section>`;
  }).join('') || `<p class="empty">${
    q ? 'Nothing matches that search.'
      : (live.length ? 'Every bucket is hidden.'
                     : 'Everything is handled. Nothing is waiting on you.')}</p>`;

  scheduleStuck();
  queueOpenings();

  const rd=Object.entries(s.redaction||{})
    .sort((a,b)=>b[1]-a[1]).map(([k,n])=>`${n} ${k}`).join(', ');
  document.getElementById('foot').innerHTML =
    `Generated by <code>build_app.py</code> from <code>data/messages.json</code> and
     <code>contacts.json</code>. ${s.crm_senders} of ${s.distinct_senders} distinct
     senders matched a CRM record, covering ${s.crm_rows} of ${s.total} rows.
     Message text passes through <code>mailroom/redact.py</code> before it
     reaches this file; <code>body_raw</code> and <code>body_html</code> are never
     written here at all.
     <br><br>
     <b>On the redaction markers.</b> ${rd || 'Nothing matched'} across
     ${s.redacted_messages} of ${s.total} messages. The rules match assignment
     context &mdash; a value after a label, a <code>token=</code> parameter, a
     high-entropy run &mdash; so they catch what is <i>shaped</i> like a credential,
     not what <i>is</i> one. The bias is deliberately towards removing too much:
     one 43-character string in this archive was redacted with no surrounding
     context to justify it, because leaving an unknown token in is the worse
     mistake. The reverse also happens &mdash; a password that is an ordinary
     lowercase word, with no label, is indistinguishable from prose and will
     survive. Treat a message without markers as unchecked, not as clean.
     <br><br>
     This file contains real correspondence &mdash; it is gitignored and mode 600.`;
}

/* Age of the data, in hours. The scheduler runs four times a day, so
   anything past ~14h means a run was missed or is failing. */
function fetchAgeHours(){
  const t=Date.parse(DATA.stats.fetched_at||'');
  if(!t) return null;
  return (Date.now()-t)/3600000;
}

/* One pill. Everything is closed by default, including a failed fetch:
   the summary line carries the whole finding — "2 of 4 accounts did not
   fetch" is not a smaller statement for being one line — and what folds
   away is the raw error, which is read once and then re-read every day
   for no reason. The red pill is what keeps it impossible to miss. */
/* A warning is a notification, in the same column as the reminders and
   with the same standing: it is addressed to you, it stays until you deal
   with it, and dealing with it is one press. It was a bar across the top
   of every tab, and the one about spacekadett had been sitting there for
   weeks — long enough that it had stopped being read and was only taking
   up the top of the page.

   The × puts it away rather than closing it. Dismissal is keyed on the
   pill's own wording, so a warning that changes to a different sentence
   comes back, and Settings lists every one whether or not it is showing.
   Put away is not the same as gone. */
function healthId(label){
  return 'hw-'+String(label).toLowerCase().replace(/[^a-z0-9]+/g,'-');
}

function renderHealth(){
  const box=document.getElementById('toasts');
  if(!box) return;
  const off=PREFS.healthOff||[];
  const items=healthItems().filter(i=>off.indexOf(i.label)===-1);
  const wanted=new Set(items.map(i=>healthId(i.label)));

  [...box.querySelectorAll('.toast.warn')].forEach(el=>{
    if(!wanted.has(el.id)) el.remove();
  });

  items.forEach(item=>{
    if(document.getElementById(healthId(item.label))) return;
    const el=document.createElement('div');
    el.className='toast warn'+(item.cls==='bad'?' bad':'');
    el.id=healthId(item.label);
    el.innerHTML=`<div class="tt">${esc(item.label)}
        <button class="tclose" title="Put this away. It stays in Settings,
          under Warnings." onclick="dismissHealth('${
          esc(item.label).replace(/'/g,"\\'")}')">&times;</button></div>
      ${(item.lines||[]).length?`<div class="tx">${
        item.lines.map(l=>esc(l)).join('<br>')}</div>`:''}`;
    box.appendChild(el);
  });
}

function dismissHealth(key){
  const off=(PREFS.healthOff||[]).slice();
  if(off.indexOf(key)===-1) off.push(key);
  setPref('healthOff',off);
  renderHealth();
  if(view==='settings') renderSettings();
  notify('Put away', key + ' — still in Settings, under Warnings.',
    {kind:'ok', ms:6000, action:{label:'Undo', fn:t=>{
      dropToast(t); restoreHealth(key);
    }}});
}

function restoreHealth(key){
  setPref('healthOff',(PREFS.healthOff||[]).filter(k=>k!==key));
  renderHealth();
  renderSettings();
}

/* Every health item, dismissed or not, with what it says and a way back.
   Built from the same data the notifications use, so the two cannot
   disagree about what is wrong. */
function healthItems(){
  const s=DATA.stats;
  const out=[];
  const age=fetchAgeHours();
  if(age!==null && age>14){
    const days=Math.floor(age/24);
    out.push({cls:'warn', label:`This page is ${days>=1
      ? `${days} day${days===1?'':'s'}` : `${Math.round(age)} hours`} old`});
  }
  const detail=s.accounts_detail||[];
  const bad=detail.filter(a=>!a.ok&&!a.pending_setup);
  if(bad.length) out.push({cls:'bad',
    label:`${bad.length} of ${detail.length} accounts did not fetch`,
    lines:bad.map(a=>`${a.key} ${a.address||''} — `
      + String(a.error||'failed').replace(/^\w*Error:\s*/,''))});
  /* A mailbox added to the roster and never signed into. Not `bad`: no
     mail is missing, because none was ever available from it — it is a
     to-do with a command attached, and it opens folded like every other
     warning rather than shouting on each load. */
  const unset=detail.filter(a=>!a.ok&&a.pending_setup);
  if(unset.length) out.push({cls:'warn',
    label:`${unset.length} mailbox${unset.length===1?'':'es'} `
        + `waiting to be set up`,
    lines:unset.map(a=>`${a.key} ${a.address||''} — sign in once with `
      + `./venv/bin/python fetch_mail.py --only ${a.key}`)});
  const warned=(s.accounts_detail||[])
    .filter(a=>a.ok&&(a.warnings||[]).length);
  if(warned.length){
    const n=warned.reduce((t,a)=>t+(a.warnings||[]).length,0);
    out.push({cls:'warn',
      label:`${n} warning${n===1?'':'s'} on ${warned.length} account${
        warned.length===1?'':'s'}`,
      lines:[].concat(...warned.map(a=>(a.warnings||[])
        .map(w=>`${a.key} ${w}`)))});
  }
  return out;
}

/* ---- reminders ---------------------------------------------------------
   A date on a contact, and a notification when it comes due. Local dates
   throughout: a follow-up is a day in the reader's calendar, not an
   instant, so comparing YYYY-MM-DD strings is both correct and cheap.
   Parsing them as Date would drag UTC into it and make a morning
   follow-up in Amsterdam look due the evening before.
   ------------------------------------------------------------------------ */
function today(){
  const d=new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${
    String(d.getDate()).padStart(2,'0')}`;
}

function isDue(date){ return !!date && date<=today(); }

function daysUntil(date){
  const [y,m,d]=String(date).split('-').map(Number);
  const then=new Date(y,m-1,d), now=new Date();
  now.setHours(0,0,0,0);
  return Math.round((then-now)/86400000);
}

function whenText(date){
  const n=daysUntil(date);
  if(n===0)  return 'today';
  if(n===1)  return 'tomorrow';
  if(n===-1) return '1 day overdue';
  if(n<0)    return `${-n} days overdue`;
  return `in ${n} days`;
}

function reminderHint(date){
  if(!date) return 'Empty. Set a date and a reminder appears on the day.';
  return `Due ${whenText(date)}. A reminder appears on the left on the day, `
       + `and stays there until you press Done or set a new date.`;
}

/* Rendered from the merged contacts, so a date typed in the drawer and
   saved locally counts immediately — the same as every other edit. */
function dueReminders(){
  ABSORBED=absorbed();
  return baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !ABSORBED.has(c.id) && isDue(c.follow_up))
    .sort((a,b)=>a.follow_up<b.follow_up?-1:1);
}

/* One notification per reminder, on the left, staying until it is
   answered. It was a banner across the top of every tab, which is space
   the mail wants and which said the same thing on every page load whether
   or not you were going to act on it. A notification is the right shape
   for this: it is addressed to you, there are exactly two things to do
   with it, and doing either makes it go away.

   They live in the same stack as every other toast, so a "Saved" arriving
   underneath them behaves normally. What is different is that these have
   no timer — nothing clears a reminder except Done or New date. */
function renderReminders(){
  const box=document.getElementById('toasts');
  if(!box) return;
  const due=dueReminders();
  const dueO=dueOpps();
  const wanted=new Set(due.map(c=>'rem-'+c.id)
                       .concat(dueO.map(o=>'rem-opp-'+o.id)));

  [...box.querySelectorAll('.toast.rem')].forEach(el=>{
    if(!wanted.has(el.id)) el.remove();
  });

  /* A due opportunity says the next step, which is the context a bare
     date on a person never had. Done clears the date and only the date:
     the step stays written on the card until you change it there. */
  dueO.forEach(o=>{
    if(document.getElementById('rem-opp-'+o.id)) return;
    const c=merged(byId[o.contact_id]||{});
    const mid=oppMailId(o,c);
    const el=document.createElement('div');
    el.className='toast rem';
    el.id='rem-opp-'+o.id;
    el.innerHTML=`<div class="tt">Next step
        <span class="rwhen">${esc(whenText(o.due))}</span></div>
      <div class="tx"><a href="#" onclick="goContact('${esc(o.contact_id)}');return false;"
           title="Open this contact beside what you are looking at">${
           esc(contactLabel(c))}</a> &middot; ${esc(o.title)}${
        o.next_step?`<div class="tnext">${esc(o.next_step)}</div>`:''}</div>
      <div class="tact">
        <button class="tbtn" onclick="openInMail('${esc(mid)}')"${mid?'':' disabled'}
          title="${mid?'Open the mail this is about':'No mail on record for this'}"
          >Open mail</button>
        <button class="tbtn" onclick="oppDateDone('${esc(o.id)}')"
          title="Clear the date. The opportunity and its next step stay
                 on the board.">Done</button>
        <button class="tbtn" onclick="openOpp('${esc(o.id)}')"
          title="Show the card in the contact panel">Show card</button>
      </div>`;
    box.appendChild(el);
  });

  due.forEach(c=>{
    if(document.getElementById('rem-'+c.id)) return;
    const el=document.createElement('div');
    el.className='toast rem';
    el.id='rem-'+c.id;
    /* The name opens the contact, docked on the right, so the toast can
       stay where it is; the last mail you sent them is its own button.
       They were one link at first — the name opened Mail — and the card
       was reachable only through New date, which is not what "who is
       this?" wants (asked for 2026-09-11). Same two gestures as the row
       in Settings → Reminders, so a name means one thing everywhere.

       Open mail is disabled, not hidden, with nothing ever sent to that
       address: a button that comes and goes makes the toast a different
       shape for every person, and the title says why it is grey. */
    const sent=c.last_sent;
    const canMail=!!(sent&&sent.id);
    el.innerHTML=`<div class="tt">Reminder
        <span class="rwhen">${esc(whenText(c.follow_up))}</span></div>
      <div class="tx"><a href="#" onclick="goContact('${esc(c.id)}');return false;"
             title="Open this contact beside what you are looking at">${
             esc(contactLabel(c))}</a>${
        c.company?` &middot; ${esc(c.company)}`:''}</div>
      <div class="tact">
        <button class="tbtn" onclick="openLastMail('${esc(c.id)}')"${
          canMail?'':' disabled'}
          title="${canMail
            ? 'Open the last mail you sent them — '+esc(sentWhen(sent.date))
              +(sent.subject?', '+esc(sent.subject):'')
            : 'Nothing in the archive was ever sent to this address'
          }">Open mail</button>
        <button class="tbtn" onclick="reminderDone('${esc(c.id)}')"
          title="Clear the date. Only the reminder goes; the contact is
                 untouched.">Done</button>
        <button class="tbtn" onclick="reminderNew('${esc(c.id)}')"
          title="Open the contact and pick the next date">New date</button>
      </div>`;
    box.appendChild(el);
  });
}

/* Both buttons write through the same path a typed edit does — EDITS, then
   the debounced push to /crm/save — so a date cleared from the banner is
   the same proposal as one cleared in the panel. Nothing here reaches
   contacts.json; apply_edits.py still does that, and still sees one kind
   of change rather than two.

   A patch that restores the built value removes the override instead of
   recording it, the way edit() does. Without that, pressing Done and then
   Undo would leave "follow_up: unchanged" sitting in the pending set,
   which every later diff would have to show and no one could act on. */
function patchContact(id,patch){
  const added=ADDED.find(c=>c.id===id);
  if(added){ Object.assign(added,patch); return saveJson(ADD_KEY,ADDED); }
  const base=byId[id]||{};
  const next=Object.assign({}, EDITS[id]||{}, patch);
  /* Structurally, not by reference: a list put back exactly as it was —
     undoing a rejected candidate — is not a change, and leaving it in
     EDITS would report the contact as edited and apply an identical
     value. Same rule edit() uses, so the two agree about what "changed"
     means. */
  for(const k of Object.keys(patch))
    if(sameField(base[k], patch[k]) && !inFlight(id)) delete next[k];
  if(Object.keys(next).length) EDITS[id]=next; else delete EDITS[id];
  return saveJson(EDIT_KEY,EDITS);
}

/* Setting a date from the panel's standard view. It writes through with
   patchContact — the same call Done uses — because this mode has no Save
   button and a date that sat unsaved in a draft nobody could see would be
   a reminder you think you set and never get.

   The empty string is a clear, which is what the date box gives back when
   it is emptied and what the Clear button sends. */
function setContactReminder(value){
  const id=current;
  if(!id) return;
  const was=(merged(byId[id]||{}).follow_up)||'';
  const now=String(value||'');
  if(now===was) return;
  const ok=patchContact(id,{follow_up:now});
  delete draft.follow_up;
  reindex(); drawContact(); renderCrm(); renderReminders();
  if(view==='settings') renderSettings();
  if(!ok){
    notify('Could not save','This browser refused to write to localStorage, '
      + 'so the change is in memory only.',{kind:'bad'});
    return;
  }
  notify(now?'Reminder set':'Reminder cleared',
    contactLabel(merged(byId[id]||{}))
    + (now?'\n'+now+' — '+whenText(now):'\nNo date on them now.'),
    {kind:'ok', action:{label:'Undo', fn:t=>{
      dropToast(t);
      patchContact(id,{follow_up:was});
      reindex(); drawContact(); renderCrm(); renderReminders();
      if(view==='settings') renderSettings();
    }}});
}

/* The last mail you sent them, opened in Mail.app.

   The id is put on the contact at build time by attach_last_sent(), out
   of the sent half of the archive — six months of it, not the fortnight
   the digest shows. openInMail is the same one-line hop the digest rows
   use; nothing is read, written or marked, it is a URL handed to Mail. */
function openLastMail(id){
  const c=merged(byId[id]||{});
  const sent=c.last_sent;
  if(!sent||!sent.id){
    notify('Nothing to open',
      contactLabel(c)+'\nNo mail to this address in the archive.',
      {kind:'bad'});
    return;
  }
  openInMail(sent.id);
}

/* ---- Write, on an opportunity ------------------------------------------
   Asked for 2026-10-19, and moved the same day from the notifications to
   the opp panel, where it was wanted: Write beside Open mail folds open
   an account, a subject and a body. The first send that is not a reply.
   It goes to the contact's primary email and nowhere else: there is no
   box for an address, the server reads the address from the store, and
   it refuses the send if that is not the address this confirmation
   showed. The account is always picked by hand, never guessed (Guy's
   choice). After the press it is a reply in every other way — the thirty
   seconds, Undo send, Send now, the journal, Settings → Sent, and
   noteAttempt for a press that never arrives.

   The panel redraws on every save, drop and reload, so what is typed
   lives in WRITE_DRAFT (memory only, keyed by opp) and is put back on
   each draw. It is gone with the tab, like a reply box's text. */
const WRITE_URL='http://127.0.0.1:8765/mail/write';
const WRITE_DRAFT={};

function sendAccounts(){
  return ((DATA.stats||{}).accounts_detail||[])
    .filter(a=>a.key && !a.pending_setup);
}

/* Under the opp's details and above the file drop, in the card and in
   the form alike: it was a small button at the foot of the card at
   first, under the drop zone, and could not be found. */
function writeSection(key,c){
  const to=String(c.email||'').trim();
  return `<div class="wsec">
      <button class="btn wbtn" onclick="toggleWrite('${esc(key)}')"${
        to?'':' disabled'}
        title="${to?'Write them a message — to '+esc(to)
                  :'No email address on this contact'}">${
        to?'Write to '+esc(contactLabel(c)):'No email address to write to'}</button>
      ${writeBlock(key,c.id)}
    </div>`;
}

function writeBlock(key,cid){
  const to=String(merged(byId[cid]||{}).email||'').trim();
  if(!to) return '';
  const k=esc(key), d=WRITE_DRAFT[key]||{};
  return `<div class="twrite" id="tw-${k}"${d.open?'':' hidden'}>
      <select id="tw-${k}-acct" onchange="writeKeep('${k}')"
        title="The account it is sent from">
        <option value="">Send from…</option>
        ${sendAccounts().map(a=>`<option value="${esc(a.key)}"${
          a.key===d.acct?' selected':''}>${esc(a.address||a.key)}</option>`)
          .join('')}
      </select>
      <input id="tw-${k}-subj" placeholder="Subject" maxlength="200"
        value="${esc(d.subj||'')}" oninput="writeKeep('${k}')">
      <textarea id="tw-${k}-body" placeholder="Message"
        oninput="writeKeep('${k}')">${esc(d.body||'')}</textarea>
      <div class="wact">
        <button class="btn primary" onclick="writeSend('${k}','${esc(cid)}')"
          >Send…</button>
        <span class="twto" title="${esc(to)}">to ${esc(to)}</span>
      </div>
    </div>`;
}

function writeKeep(key){
  const val=n=>(document.getElementById('tw-'+key+'-'+n)||{}).value||'';
  WRITE_DRAFT[key]={open:true, acct:val('acct'), subj:val('subj'),
                    body:val('body')};
}

function toggleWrite(key){
  const box=document.getElementById('tw-'+key);
  if(!box) return;
  box.hidden=!box.hidden;
  WRITE_DRAFT[key]=Object.assign(WRITE_DRAFT[key]||{}, {open:!box.hidden});
  if(!box.hidden){
    const first=document.getElementById('tw-'+key+'-'
      +(document.getElementById('tw-'+key+'-acct').value?'subj':'acct'));
    if(first) first.focus();
  }
}

/* Put the words back, after an Undo or a refusal: into the draft, and
   into the form too if the panel is showing it. */
function fillWrite(key,acct,subject,text){
  WRITE_DRAFT[key]={open:true, acct:acct||'', subj:subject||'',
                    body:text||''};
  const box=document.getElementById('tw-'+key);
  if(!box) return;
  document.getElementById('tw-'+key+'-acct').value=acct||'';
  document.getElementById('tw-'+key+'-subj').value=subject||'';
  document.getElementById('tw-'+key+'-body').value=text||'';
  box.hidden=false;
}

function writeSend(key,cid){
  const box=document.getElementById('tw-'+key);
  if(!box) return;
  const to=String(merged(byId[cid]||{}).email||'').trim();
  const acct=document.getElementById('tw-'+key+'-acct').value;
  const subject=document.getElementById('tw-'+key+'-subj').value
    .replace(/\s+/g,' ').trim();
  const text=document.getElementById('tw-'+key+'-body').value.trim();
  const missing=[!acct&&'an account to send from', !subject&&'a subject',
                 !text&&'a message'].filter(Boolean);
  if(missing.length){
    askModal('Not ready to send', 'It still needs '+missing.join(', ')+'.',
      [{label:'OK', safe:true}]);
    return;
  }
  const a=sendAccounts().find(x=>x.key===acct)||{};
  askModal('Send this message?',
    `<dl class="kv" style="margin-bottom:12px">
       <dt>to</dt><dd>${esc(to)}</dd>
       <dt>from</dt><dd>${esc(a.address||acct)}</dd>
       <dt>subject</dt><dd>${esc(subject)}</dd>
     </dl>
     <div style="white-space:pre-wrap;max-height:220px;overflow:auto;
       border:1px solid var(--border);border-radius:var(--r-sm);
       padding:10px 12px;font-size:13px">${esc(renderPlain(text))}</div>
     ${hasLink(text) ? `<div class="hint" style="display:block;
       margin-top:8px">${PREFS.htmlLinks
        ? 'Sent twice over: as the text above, and as HTML where the words '
          +'themselves are clickable. Whichever their mail app prefers.'
        : 'Sent as the text above. Turn on <b>Clickable links</b> in '
          +'Settings to make the words themselves link.'}</div>` : ''}
     <div class="hint">It goes in thirty seconds. Until then the
       notification on the left has an Undo; after that it is gone and
       cannot be taken back.</div>`,
    [{label:'Send it', cls:'primary',
      fn:()=>doWrite(key,cid,to,acct,subject,text,!!PREFS.htmlLinks)},
     {label:'Cancel', safe:true}]);
}

function doWrite(key,cid,to,acct,subject,text,html){
  closeModal();
  const attempt=noteAttempt({id:'contact:'+cid, email:to, account:acct,
                             subject:subject}, text, []);
  fetch(WRITE_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({contact_id:cid, account:acct, to:to,
                         subject:subject, body:text, html:!!html,
                         confirm:true}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'the mail server refused it');
    return d;
  })).then(d=>{
    clearAttempt(attempt);
    fillWrite(key,acct,'','');
    delete WRITE_DRAFT[key];
    const box=document.getElementById('tw-'+key);
    if(box) box.hidden=true;
    notify('Sending to '+((d.to||[])[0]||to),
      `From ${d.from||''}\n${d.subject||''}`,
      {kind:'ok', ms:(d.delay||30)*1000, countdown:true,
       actions:[{label:'Undo send',
                 fn:id=>undoWrite(id,d,key,acct,subject,text)},
                {label:'Send now', fn:id=>sendNow(id,d)}]});
  }).catch(exc=>{
    const msg=String(exc.message||exc);
    failAttempt(attempt, msg);
    fillWrite(key,acct,subject,text);
    notify('Not sent', msg + '\n\nYour message is still in the form.',
      {kind:'bad', sticky:true,
       actions:[{label:'Dismiss', fn:tid=>{clearAttempt(attempt);
                                           dropToast(tid);}}]});
  });
}

function undoWrite(toastId,queued,key,acct,subject,text){
  fetch(CANCEL_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({queued_id:queued.queued_id}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'could not stop it');
    return d;
  })).then(()=>{
    dropToast(toastId);
    fillWrite(key,acct,subject,text);
    notify('Not sent', 'Pulled back. Your message is in the form on the '
      + 'opportunity again.', {kind:'ok'});
  }).catch(exc=>{
    dropToast(toastId);
    notify('Too late', String(exc.message||exc), {kind:'bad'});
  });
}

/* ---- pipeline ------------------------------------------------------------
   An opportunity is a stored fact you typed: who it is with, what it is,
   the one thing to do next and when. The board is six columns — the
   reminders, then the five stages — and a card is edited in the contact
   panel on the right, not on the board, so the board stays something you
   can read across. Nothing here deletes: dropping one is Closed with an
   outcome, and the row stays readable. Not a mailbox write, not a model
   call, not `pending` — it is its own table, like reminders. */
const PIPELINE_URL='http://127.0.0.1:8765/pipeline';
const PIPELINE_SAVE_URL='http://127.0.0.1:8765/pipeline/save';
const PIPELINE_ORDER_URL='http://127.0.0.1:8765/pipeline/order';
const PIPELINE_ATTACH_URL='http://127.0.0.1:8765/pipeline/attach';
const PIPELINE_DETACH_URL='http://127.0.0.1:8765/pipeline/detach';
const PIPELINE_DELETE_URL='http://127.0.0.1:8765/pipeline/delete';
const PIPELINE_RESTORE_URL='http://127.0.0.1:8765/pipeline/restore';
const PIPELINE_ARCHIVE_URL='http://127.0.0.1:8765/pipeline/archive';
const PIPELINE_UNARCHIVE_URL='http://127.0.0.1:8765/pipeline/unarchive';
const PIPELINE_FILE_URL='http://127.0.0.1:8765/pipeline/file';
const MAX_ATTACH_MB=25;      /* mirrors store.MAX_ATTACH_BYTES */

/* One colour per discipline, fixed for the ones the CRM already knows
   and hashed onto a palette for any typed later, so a discipline keeps
   its colour from one load to the next without anyone assigning it. */
const DISC_COLORS={music:'#22d3ee', regen:'#16a34a', web3:'#a855f7',
                   pr:'#f59e0b', pr_co:'#f97316'};
const DISC_PALETTE=['#ef4444','#3b82f6','#ec4899','#14b8a6','#eab308',
                    '#8b5cf6','#f43f5e','#0ea5e9'];
/* The list lives in the store (Settings → Disciplines) so it is the
   same on every machine; until someone edits it, the defaults above. */
const DISCIPLINES_URL='http://127.0.0.1:8765/settings/disciplines';
const DISCIPLINE_RENAME_URL='http://127.0.0.1:8765/settings/disciplines/rename';
let DISC_LIST=Array.isArray(DATA.disciplines) ? DATA.disciplines
  : DISCIPLINES.map(n=>({name:n, color:DISC_COLORS[n]||''}));
/* Names keep their case ("PR.co") and match without it: discKey is the
   one place that rule lives, and every comparison goes through it. */
function discKey(name){ return String(name||'').trim().toLowerCase(); }
function discEntry(name){
  const k=discKey(name);
  return DISC_LIST.find(d=>discKey(d.name)===k)||null;
}
function discColor(name){
  const k=discKey(name);
  if(!k) return '';
  const e=discEntry(k);
  if(e&&e.color) return e.color;
  if(DISC_COLORS[k]) return DISC_COLORS[k];
  let h=0; for(const ch of k) h=(h*31+ch.charCodeAt(0))>>>0;
  return DISC_PALETTE[h%DISC_PALETTE.length];
}
/* The name as the list spells it, for a value that may have been typed
   in another case on a contact or an older opp. */
function discLabel(name){
  const e=discEntry(name);
  return e ? e.name : String(name||'').trim();
}
/* Baked in for the first paint, fetched on load because the page is not
   rebuilt for a change that happens only in the store — a rename in
   Settings on another machine, say — and the store is the copy that
   counts. Same rule as the reminders and the opps. */
function loadDisciplines(){
  return fetch(DISCIPLINES_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(d=>{
      if(Array.isArray(d.disciplines)){
        DISC_LIST=d.disciplines;
        disciplinesChanged();
      }
    })
    .catch(()=>{});
}
function saveDisciplines(list){
  return fetch(DISCIPLINES_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({disciplines:list})})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      DISC_LIST=d.disciplines||DISC_LIST;
      disciplinesChanged();
    }))
    .catch(exc=>notify('Not saved', String(exc.message||exc), {kind:'bad'}));
}
function discCounts(){
  const n={};
  OPPS.forEach(o=>{ const d=oppDisc(o, merged(byId[o.contact_id]||{})); if(d) n[d]=(n[d]||0)+1; });
  return n;
}
function discCount(name){ return discCounts()[discKey(name)]||0; }
function disciplinesHtml(){
  const counts=discCounts();
  const rows=DISC_LIST.map((d,i)=>`<div class="discrow">
      <input type="color" value="${esc(d.color||discColor(d.name))}"
        title="The colour of the line on the card"
        onchange="DISC_LIST[${i}].color=this.value;saveDisciplines(DISC_LIST)">
      <span class="dn"><input value="${esc(d.name)}" spellcheck="false"
        title="Rename it. Every card and contact carrying the old name follows."
        onchange="renameDiscipline('${esc(d.name)}',this.value)"
        onkeydown="if(event.key==='Enter'){event.preventDefault();this.blur();}"></span>
      <span class="dcount">${counts[discKey(d.name)]||0} ${counts[discKey(d.name)]===1?'opp':'opps'}</span>
      <button class="ax" title="Take it off the list. Cards that carry it keep the
        word and get a colour of their own."
        onclick="saveDisciplines(DISC_LIST.filter((x,j)=>j!==${i}))">&times;</button>
    </div>`).join('');
  return `${rows||'<p class="hint" style="display:block">None yet.</p>'}
    <div class="discrow" style="border-bottom:0;margin-top:6px">
      <input type="color" id="discNewColor" value="#3b82f6" title="Its colour">
      <span class="dn"><input id="discNewName" placeholder="new discipline"
        onkeydown="if(event.key==='Enter'){event.preventDefault();addDiscipline();}"></span>
      <button class="btn" onclick="addDiscipline()">Add</button>
    </div>`;
}
/* A rename follows through: the store renames the list entry and every
   opp carrying the name in one go; contacts carrying it get an ordinary
   local edit each — their discipline is a CRM field that goes through
   Apply — so nothing here writes a contact behind that gate. */
function renameDiscipline(oldName,newName){
  const from=String(oldName||'').trim();
  const to=String(newName||'').trim();
  if(!to||to===from){ if(view==='settings') renderSettings(); return; }
  fetch(DISCIPLINE_RENAME_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({old:from, new:to})})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      if(Array.isArray(d.disciplines)) DISC_LIST=d.disciplines;
      takeOpps(d.opportunities);
      let people=0;
      baseContacts().forEach(c=>{
        if(discKey(merged(c).discipline)===discKey(from)){
          patchContact(c.id,{discipline:to}); people++;
        }
      });
      if(people) reindex();
      afterPipelineChange();
      disciplinesChanged();
      notify('Renamed', `${from} → ${to}\n${d.renamed||0} ${d.renamed===1?'opp':'opps'}`
        +(people?`, ${people} ${people===1?'contact':'contacts'} (edited locally, `
                +`applied with the next Apply)`:''), {kind:'ok'});
    }))
    .catch(exc=>{
      notify('Not renamed', String(exc.message||exc), {kind:'bad'});
      if(view==='settings') renderSettings();
    });
}

function addDiscipline(){
  const nameEl=document.getElementById('discNewName');
  const colEl=document.getElementById('discNewColor');
  const name=String(nameEl.value||'').trim();
  if(!name){ nameEl.focus(); return; }
  saveDisciplines(DISC_LIST.concat([{name:name, color:colEl.value}]));
}
/* The discipline on a card is the contact's unless the opp says
   otherwise — the same rule as the organisation. */
/* Lowercased: this is the key, for comparing and colouring. discLabel
   turns it back into the list's spelling for showing. */
function oppDisc(o,c){
  return discKey(o.discipline || (c&&c.discipline) || '');
}
/* Every discipline name in play, in the list's spelling, one per key. */
function discsInUse(){
  const seen=new Map();
  DISC_LIST.forEach(d=>seen.set(discKey(d.name), d.name));
  OPPS.forEach(o=>{ const d=oppDisc(o, merged(byId[o.contact_id]||{}));
    if(d && !seen.has(d)) seen.set(d, discLabel(d)); });
  baseContacts().forEach(c=>{ const d=discKey(merged(c).discipline);
    if(d && !seen.has(d)) seen.set(d, discLabel(d)); });
  return [...seen.values()].sort((a,b)=>a.localeCompare(b));
}
/* The discipline control on an opp: a proper select over the list, with
   the empty choice reading as the contact's own discipline — that is
   what empty means, so the control should say so. */
function discSelectOptions(sel, c){
  const inherit=c&&c.discipline ? `Contact's — ${discLabel(c.discipline)}` : 'None';
  const names=discsInUse();
  const k=discKey(sel);
  if(k && !names.some(n=>discKey(n)===k)) names.push(sel);
  return `<option value=""${k?'':' selected'}>${esc(inherit)}</option>`
    + names.map(d=>`<option value="${esc(d)}"${discKey(d)===k?' selected':''}>${esc(d)}</option>`).join('');
}
/* The discipline on a contact: the Settings list, in its order — the
   same list the board uses (2026-09-23: the card still offered the five
   built-in names after the list had been edited). A value the contact
   already carries that is not on the list stays, and says so, rather
   than being silently replaced by the first option. */
function contactDiscOptions(value){
  const k=discKey(value);
  const names=DISC_LIST.map(d=>d.name);
  const opts=[`<option value=""${k?'':' selected'}>—</option>`]
    .concat(names.map(n=>`<option value="${esc(n)}"${discKey(n)===k?' selected':''}>${esc(n)}</option>`));
  if(k && !names.some(n=>discKey(n)===k))
    opts.push(`<option value="${esc(value)}" selected>${esc(value)} (not in Settings)</option>`);
  return opts.join('');
}
/* Everything that draws a discipline list redraws when the list moves. */
function disciplinesChanged(){
  fillDisciplines();
  if(view==='pipeline') renderPipeline();
  if(view==='settings') renderSettings();
  if(view==='crm') renderCrm();
  if(current) drawContact();
}
function fillPipeDisciplines(){
  const sel=document.getElementById('pdisc');
  if(!sel) return;
  const keep=sel.value;
  sel.innerHTML='<option value="">Any discipline</option>'
    + discsInUse().map(d=>`<option value="${esc(discKey(d))}">${esc(d)}</option>`).join('');
  sel.value=keep;
  if(sel.value!==keep) sel.value='';
}
function pipeDisc(){
  const el=document.getElementById('pdisc');
  return el ? el.value : '';
}

/* Mirrors store.PIPELINE_STAGES and store.OUTCOMES, in order. Keys are
   what the store validates against; the words are what the board says.
   If it changes there it changes here — test_pipeline.py checks. */
const PIPELINE_STAGES=[['open','Open'],['talking','Talking'],
                       ['waiting','Waiting on them'],['active','Active'],
                       ['closed','Closed']];
const OUTCOMES=[['won','Won'],['lost','Lost'],['not_now','Not now']];

/* The store sends every opportunity; an archived one (`archived_at`,
   2026-09-28) is kept apart in ARCHIVED so nothing that reads OPPS — the
   board, its counts, the due toasts, Opp ✓ on the digest — ever sees it.
   The contact card is the one place that lists them. */
let OPPS=[], ARCHIVED=[];
function takeOpps(list){
  if(!Array.isArray(list)) return;
  OPPS=list.filter(o=>!o.archived_at);
  ARCHIVED=list.filter(o=>o.archived_at)
    .sort((a,b)=>String(b.archived_at).localeCompare(String(a.archived_at)));
}
takeOpps(DATA.opportunities||[]);
let CLOSING=null;     /* the card whose outcome is being chosen on the board */

function stageLabel(s){ const f=PIPELINE_STAGES.find(x=>x[0]===s); return f?f[1]:s; }
function outcomeLabel(o){ const f=OUTCOMES.find(x=>x[0]===o); return f?f[1]:o; }
function oppById(id){ return OPPS.find(o=>o.id===id)||ARCHIVED.find(o=>o.id===id)||null; }
function oppsFor(cid){ return OPPS.filter(o=>o.contact_id===cid); }
function archivedFor(cid){ return ARCHIVED.filter(o=>o.contact_id===cid); }
function liveOpps(){ return OPPS.filter(o=>o.stage!=='closed'); }
function dueOpps(){
  return liveOpps().filter(o=>isDue(o.due))
    .sort((a,b)=>String(a.due).localeCompare(String(b.due)));
}
/* The mail a card opens: the one it was made from if there is one, else
   the last mail sent to the contact. Both are raw ids, the only kind Mail
   will open. */
function oppMailId(o,c){
  return o.message_id || (c&&c.last_sent&&c.last_sent.id) || '';
}
/* The organisation on a card is the contact's company unless the opp
   says otherwise — set on the opp it stays with the opp, so a person
   who moves company keeps the work filed where it happened. */
function oppOrg(o,c){ return o.organisation || (c&&c.company) || ''; }

/* One write for a whole column, in the order it now reads. */
function orderColumn(stage,ids){
  return fetch(PIPELINE_ORDER_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({stage:stage, ids:ids})})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      takeOpps(d.opportunities);
      afterPipelineChange();
    }))
    .catch(exc=>{
      notify('Not moved', String(exc.message||exc), {kind:'bad'});
      afterPipelineChange();
    });
}
function columnIds(stage){
  const col=document.querySelector(`.pcol[data-stage="${CSS.escape(stage)}"]`);
  return col ? [...col.querySelectorAll('.pcard[data-opp]')].map(el=>el.dataset.opp) : [];
}

function loadPipeline(){
  return fetch(PIPELINE_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(d=>{ takeOpps(d.opportunities||[]); afterPipelineChange(); })
    .catch(()=>{});    /* the page opens with what the build baked in */
}

function afterPipelineChange(){
  if(view==='pipeline') renderPipeline();
  if(view==='settings') renderSettings();
  if(current && document.getElementById('drawer').classList.contains('on'))
    drawContact();
  renderReminders();
  renderTabs();
}

/* One route writes. The store validates — an unknown stage, a closed row
   with no outcome, a date that is not one — and a refusal is shown, not
   swallowed, because a change that looked saved and was not is the worse
   failure. The store's answer replaces OPPS whole, so the page never
   shows a row the store does not hold. */
function savePipeline(fields){
  return fetch(PIPELINE_SAVE_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(fields)})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      takeOpps(d.opportunities);
      afterPipelineChange();
      return d.opportunity;
    }))
    .catch(exc=>{
      notify('Not saved', String(exc.message||exc)
        +'\nThe change did not reach the store.', {kind:'bad'});
      afterPipelineChange();       /* redraw from what the store holds */
      throw exc;
    });
}

function pipeQuery(){
  const el=document.getElementById('pq');
  return el ? el.value.trim().toLowerCase() : '';
}
function oppMatches(o,q){
  if(!q) return true;
  const c=merged(byId[o.contact_id]||{});
  return [o.title,o.next_step,o.notes,contactLabel(c),c.company,c.email]
    .filter(Boolean).join(' ').toLowerCase().includes(q);
}
function remContactMatches(c,q){
  return !q || [contactLabel(c),c.company,c.email].filter(Boolean)
    .join(' ').toLowerCase().includes(q);
}
function remMailMatches(r,q){
  return !q || [r.subject,r.sender].filter(Boolean)
    .join(' ').toLowerCase().includes(q);
}

function renderPipeline(){
  const box=document.getElementById('board');
  if(!box) return;
  fillPipeDisciplines();
  const q=pipeQuery(), dq=pipeDisc();
  const remC=contactReminderList().filter(c=>remContactMatches(c,q)
    && (!dq || discKey(c.discipline)===dq));
  /* A put-off mail has no discipline of its own; with one chosen, only
     the ones whose sender is a contact of that discipline stay. */
  const remM=remindWaitingList().filter(r=>remMailMatches(r,q)
    && (!dq || discKey((contactForAddress(r.sender)||{}).discipline)===dq));
  const cols=[];
  const remCards=remC.map(remContactCard).concat(remM.map(remMailCard));
  cols.push(pipeColumn('reminders','Reminders', remCards.length,
    remCards.join('') || `<div class="pempty">${q ? 'Nothing matches.'
      : 'Nothing waiting. A date on a contact, or a message put off with '
        + '<b>Remind me</b>, starts here.'}</div>`));
  PIPELINE_STAGES.forEach(([s,label])=>{
    let list=OPPS.filter(o=>o.stage===s && oppMatches(o,q)
      && (!dq || oppDisc(o, merged(byId[o.contact_id]||{}))===dq));
    if(s==='closed')
      list=list.slice().sort((a,b)=>String(b.closed_at||'')
                                     .localeCompare(String(a.closed_at||'')));
    cols.push(pipeColumn(s,label, list.length,
      list.map(oppCard).join('') || `<div class="pempty">${
        q||dq ? 'Nothing matches.'
        : s==='open' ? 'Nothing here yet. Press <b>+ New opportunity</b> '
                   + 'above, <b>Track</b> on a message, or drag a reminder in.'
        : s==='closed' ? 'Nothing closed yet.' : 'Drag a card here.'}</div>`));
  });
  box.innerHTML=cols.join('');
  const live=liveOpps().length, closed=OPPS.length-live;
  const sub=document.getElementById('pipeSub');
  if(sub) sub.textContent=
    `${remCards.length} ${remCards.length===1?'reminder':'reminders'}, `
    + `${live} ${live===1?'opportunity':'opportunities'} live, `
    + `${closed} closed. A card opens beside the board; that is where it `
    + `is edited. Drag to move, sideways or up and down.`;
}

function pipeColumn(id,title,n,body){
  const target=id!=='reminders';
  return `<div class="pcol" data-stage="${esc(id)}"${target
      ? ` ondragover="dragOver(event)" ondragleave="dragLeave(event)"
          ondrop="dropCard(event,'${esc(id)}')"` : ''}>
    <h3>${esc(title)}<b>${n||''}</b></h3>${body}</div>`;
}

/* ---- drag and drop ----
   The same moves the arrows make, by hand. What is dragged is an id and a
   kind, nothing else; the drop does exactly what the button would — an
   opportunity moves (into Closed, it asks the outcome first), a reminder
   opens the dialog that makes it one. */
let DRAG=null;
function dragStart(ev,kind,id){
  DRAG={kind:kind,id:id};
  ev.dataTransfer.effectAllowed='move';
  try{ ev.dataTransfer.setData('text/plain', kind+':'+id); }catch(e){}
  ev.currentTarget.classList.add('dragging');
}
function dragEnd(ev){
  ev.currentTarget.classList.remove('dragging');
  [...document.querySelectorAll('.pcol.over')].forEach(el=>el.classList.remove('over'));
}
function dragOver(ev){
  if(!DRAG) return;
  ev.preventDefault();
  ev.dataTransfer.dropEffect='move';
  ev.currentTarget.classList.add('over');
}
function dragLeave(ev){
  if(ev.currentTarget.contains(ev.relatedTarget)) return;
  ev.currentTarget.classList.remove('over');
}
function dropCard(ev,stage,beforeId){
  ev.preventDefault();
  ev.stopPropagation();
  ev.currentTarget.classList.remove('over');
  ev.currentTarget.classList.remove('before');
  const d=DRAG; DRAG=null;
  if(!d) return;
  if(d.kind==='opp'){
    const o=oppById(d.id);
    if(!o || d.id===beforeId) return;
    /* Into Closed is a question, not a position: the outcome first. */
    if(stage==='closed' && o.stage!=='closed'){ moveOpp(d.id, stage); return; }
    const ids=columnIds(stage).filter(i=>i!==d.id);
    const at=beforeId ? ids.indexOf(beforeId) : -1;
    if(at<0) ids.push(d.id); else ids.splice(at,0,d.id);
    orderColumn(stage, ids);
  } else if(d.kind==='contact'){
    promoteReminder(d.id, stage);
  } else if(d.kind==='mail'){
    promoteMail(d.id, stage);
  }
}
function cardOver(ev){
  if(!DRAG || DRAG.kind!=='opp') return;
  ev.preventDefault();
  ev.stopPropagation();
  ev.dataTransfer.dropEffect='move';
  ev.currentTarget.classList.add('before');
}
function cardLeave(ev){ ev.currentTarget.classList.remove('before'); }

function whenTag(date){
  if(!date) return '';
  return `<span class="wtag${isDue(date)?' due':''}" title="${esc(date)}">${
    esc(whenText(date))}</span>`;
}

/* A date on a person. Not a record yet — hence the dashed edge — and the
   one button that matters is the one that makes it into one. */
function remContactCard(c){
  const sent=c.last_sent;
  return `<div class="pcard rem" draggable="true"
      ondragstart="dragStart(event,'contact','${esc(c.id)}')" ondragend="dragEnd(event)">
    <div class="pwho"><a href="#" onclick="goContact('${esc(c.id)}');return false;"
        title="Open this contact beside the board">${esc(contactLabel(c))}</a>${
      whenTag(c.follow_up)}</div>
    ${c.company?`<div class="pnext">${esc(c.company)}</div>`:''}
    <div class="pact">
      <button class="btn" onclick="promoteReminder('${esc(c.id)}')"
        title="Write down what this is about and the next step. The date
               moves onto the opportunity.">Make it an opportunity</button>
      <span class="sp"></span>
      <button class="btn" onclick="openLastMail('${esc(c.id)}')"${
        sent&&sent.id?'':' disabled'}
        title="${sent&&sent.id
          ? 'Open the last mail you sent them — '+esc(sentWhen(sent.date))
          : 'Nothing in the archive was ever sent to this address'}"
        >Open mail</button>
    </div></div>`;
}

/* A message put off. The sender may or may not be a contact; the button
   finds out when pressed rather than hiding when it cannot tell. */
function remMailCard(r){
  const row=DATA.rows.find(x=>x.id===r.message_id);
  const mid=row?(row.mail_id||row.id):r.message_id;
  const c=contactForAddress(r.sender);
  return `<div class="pcard rem" draggable="true"
      ondragstart="dragStart(event,'mail','${esc(r.message_id)}')" ondragend="dragEnd(event)">
    <div class="pwho">${c
      ? `<a href="#" onclick="goContact('${esc(c.id)}');return false;"
           title="Open this contact beside the board">${esc(contactLabel(c))}</a>`
      : `<span title="${esc(r.sender||'')}">${esc(r.sender||'(unknown sender)')}</span>`}${
      whenTag(r.date)}</div>
    <div class="ptitle" title="${esc(r.subject||'')}">${esc(r.subject||'(no subject)')}</div>
    <div class="pnext">Put off until ${esc(remindShort(r.date))}</div>
    <div class="pact">
      <button class="btn" onclick="promoteMail('${esc(r.message_id)}')"
        title="Write down what this is about and the next step">Make it an opportunity</button>
      <span class="sp"></span>
      <button class="btn" onclick="openInMail('${esc(mid)}')"
        title="Open this message in Mail">Open mail</button>
    </div></div>`;
}

function oppCard(o){
  const c=merged(byId[o.contact_id]||{});
  const known=!!byId[o.contact_id];
  const mid=oppMailId(o,c);
  const closed=o.stage==='closed';
  let acts;
  if(CLOSING===o.id){
    acts=`<span class="at" style="font-size:12px;color:var(--muted)">Closed as</span>`
      + OUTCOMES.map(([k,l])=>`<button class="btn" onclick="closeOpp('${
          esc(o.id)}','${k}')">${l}</button>`).join('')
      + `<button class="btn" onclick="CLOSING=null;renderPipeline()">Cancel</button>`;
  } else if(closed){
    acts=`<button class="btn" onclick="moveOpp('${esc(o.id)}','open')"
        title="Back to Open">Reopen</button>
      <span class="sp"></span>
      <button class="btn" onclick="openInMail('${esc(mid)}')"${mid?'':' disabled'}
        title="${mid?'Open the mail this is about':'No mail on record'}">Open mail</button>`;
  } else {
    /* No arrows: dragging is the way a card moves (asked for 2026-09-11). */
    acts=`<span class="sp"></span>
      <button class="btn" onclick="openInMail('${esc(mid)}')"${mid?'':' disabled'}
        title="${mid?'Open the mail this is about':'No mail on record'}">Open mail</button>`;
  }
  const org=oppOrg(o,c);
  const disc=oppDisc(o,c), dcol=discColor(disc);
  const files=o.attachments||[];
  return `<div class="pcard${dcol?' disc':''}" data-opp="${esc(o.id)}" onclick="openOpp('${esc(o.id)}')"
      ${dcol?`style="border-top-color:${dcol}"`:''}${disc?` data-disc="${esc(disc)}"`:''}
      draggable="true"
      ondragstart="dragStart(event,'opp','${esc(o.id)}')" ondragend="dragEnd(event)"
      ondragover="cardOver(event)" ondragleave="cardLeave(event)"
      ondrop="dropCard(event,'${esc(o.stage)}','${esc(o.id)}')"
      title="Open this beside the board">
    <div class="ptop"><div class="ptitle">${esc(o.title)}</div></div>
    <div class="pwho pwith"><span class="pname">${known
      ? `<a href="#" onclick="event.stopPropagation();goContact('${esc(o.contact_id)}');return false;"
           title="Open the contact card">${esc(contactLabel(c))}</a>`
      : `<span title="This contact is no longer in the CRM">(contact gone)</span>`}</span>${
      closed?'':whenTag(o.due)}</div>
    ${org?`<div class="porg" title="${esc(org)}">${esc(org)}</div>`:''}
    ${files.length?`<div class="pfiles" onclick="event.stopPropagation()"><a
        href="${PIPELINE_FILE_URL}?id=${encodeURIComponent(files[0].id)}" target="_blank"
        rel="noopener" title="${esc(files[0].name)}">${esc(files[0].name)}</a>${
        files.length>1?` <span>+${files.length-1} more</span>`:''}</div>`:''}
    ${o.next_step&&!closed?`<div class="pnext"><b>Next</b>${esc(o.next_step)}</div>`:''}
    ${closed?`<span class="otag${o.outcome==='won'?' won':''}">${
      esc(outcomeLabel(o.outcome))} · ${esc(String(o.closed_at||'').slice(0,10))}</span>`:''}
    <div class="pact" onclick="event.stopPropagation()">${acts}</div>
  </div>`;
}

/* Moving is one write of one field. Into Closed it asks for the outcome
   first, on the card, because "closed" without knowing how is the one
   thing the column cannot say. */
function moveOpp(id,stage){
  if(!stage) return;
  if(stage==='closed'){ CLOSING=id; renderPipeline(); return; }
  savePipeline({id:id, stage:stage}).catch(()=>{});
}
function closeOpp(id,outcome){
  CLOSING=null;
  savePipeline({id:id, stage:'closed', outcome:outcome}).catch(()=>{});
}
function oppDateDone(id){
  savePipeline({id:id, due:''}).catch(()=>{});
}

/* A card opens as itself (asked for 2026-09-11): the panel leads with
   the opp's fields and the contact is a link under them, rather than
   the contact card with the opp somewhere down it. Same drawer, a
   third mode beside view and edit. */
let OPP_FOCUS=null;
function openOpp(id, retried){
  const o=oppById(id);
  if(!o) return;
  /* A card whose contact this tab has not heard of yet — a form entry
     that brought a project, collected while the tab sat open — fetches
     the pending set once and tries again, rather than a click that does
     nothing (2026-10-13, a form project). */
  if(!byId[o.contact_id]){
    if(!retried) Promise.resolve(hydrate()).then(()=>openOpp(id,true));
    else notify('Contact not found',
      'This opportunity is with a contact the CRM no longer has.',{kind:'warn'});
    return;
  }
  guard(()=>{
    current=o.contact_id; draft={}; EXTRA_ADDR=0;
    Object.assign(draft, EDITS[current]||{});
    panelMode='opp'; OPP_FOCUS=id; OPP_EDIT=false;
    drawContact();
    openDrawer();
    renderCrm();
  });
}
function showContactCard(){
  panelMode='view'; OPP_FOCUS=null; OPP_EDIT=false;
  drawContact();
}
function drawOppPanel(){
  const o=oppById(OPP_FOCUS);
  const base=byId[current];
  if(!o||!base){ showContactCard(); return; }
  const c=merged(base);
  document.getElementById('dTitle').textContent=o.title||'(unnamed)';
  /* The way back to the person (asked for 2026-09-28: the X was the only
     way out, and it closed the panel altogether). */
  const back=document.getElementById('dBack');
  back.textContent='\u2039 '+contactLabel(c);
  back.style.display='';
  /* Opens as a card to read, with Edit for the fields, the same as a
     contact (asked for 2026-10-13: it opened straight into the form and
     looked like a different kind of panel). An archived one has its own
     read-only view and no Edit. */
  const editing=OPP_EDIT && !o.archived_at;
  const h=`<div class="fsec">Opportunity</div>`
    +(editing||o.archived_at ? oppEditor(o,c) : oppView(o,c));
  document.getElementById('dBody').innerHTML=h;
  document.getElementById('dEdit').style.display=
    editing||o.archived_at ? 'none' : '';
  /* The fields save as they change, so the way out of the form is Done,
     not Save: there is nothing left to save by the time it is pressed. */
  const done=document.getElementById('dSave');
  done.style.display=editing ? '' : 'none';
  done.disabled=false;
  done.textContent='Done';
  document.getElementById('dRevert').style.display='none';
  document.getElementById('dState').textContent=
    'opportunity · '+(o.archived_at?'archived':stageLabel(o.stage).toLowerCase())
    +(editing?' · saves as you go':'');
}
let OPP_EDIT=false;
function enterOppEdit(){
  OPP_EDIT=true;
  drawOppPanel();
  const first=document.querySelector('#dBody .opp input');
  if(first) first.focus();
}
function leaveOppEdit(){
  OPP_EDIT=false;
  drawOppPanel();
}
function oppView(o,c){
  const id=esc(o.id);
  const closed=o.stage==='closed';
  const mid=oppMailId(o,c);
  const rows=[];
  const row=(label,value,cls)=>rows.push(
    `<div class="vrow${cls?' '+cls:''}"><dt>${label}</dt><dd>${value}</dd></div>`);
  row('With', `<a href="#" onclick="openOppContact('${esc(c.id)}');return false;"
    title="The whole contact: address, notes, profile">${esc(contactLabel(c))}</a>`);
  const org=oppOrg(o,c);
  if(org) row('Organisation', esc(org));
  const disc=oppDisc(o,c);
  const tags=[`<span class="vtag">${esc(stageLabel(o.stage))}</span>`];
  if(closed) tags.push(`<span class="vtag${o.outcome==='won'?' on':''}">${
    esc(outcomeLabel(o.outcome))}</span>`);
  if(disc) tags.push(`<span class="vtag">${esc(discLabel(disc))}</span>`);
  row('Where it is', tags.join(''));
  if(o.next_step) row('Next step', esc(o.next_step));
  if(o.due) row('When', `${esc(fmtDay(o.due))} ${closed?'':whenTag(o.due)}`);
  if(o.notes) row('Notes', linkifyNotes(o.notes), 'multi');
  const files=o.attachments||[];
  if(files.length) row('Files', files.map(a=>`<div><a
    href="${PIPELINE_FILE_URL}?id=${encodeURIComponent(a.id)}" target="_blank"
    rel="noopener" title="Open ${esc(a.name)}">${esc(a.name)}</a>
    <span class="asz">${esc(fileSize(a.size))}</span></div>`).join(''), 'multi');
  return `<div class="opp" id="opp-${id}">
    <dl style="margin:0">${rows.join('')}</dl>
    ${!o.next_step&&!o.notes?`<div class="vempty">No next step or notes yet.
      Press Edit to fill them in.</div>`:''}
    ${writeSection('o-'+o.id, c)}
    <div class="filedrop">
      <b>Drop a file here</b>
      A proposal, a quote, a deck — anywhere on this panel. PDF and the
      usual office kinds, up to ${MAX_ATTACH_MB} MB.
      <input type="file" id="attpick-${id}" multiple
        onchange="[...this.files].forEach(f=>attachFile('${id}',{files:[f],value:''}));this.value=''">
      <button class="btn" onclick="document.getElementById('attpick-${id}').click()"
        >Choose a file…</button>
    </div>
    <div class="oact">
      <span class="at">${closed
        ? `Closed ${esc(String(o.closed_at||'').slice(0,10))} · ${esc(outcomeLabel(o.outcome))}`
        : `Since ${esc(String(o.created_at||'').slice(0,10))}`}</span>
      <span class="sp"></span>
      <button class="btn" onclick="openInMail('${esc(mid)}')"${mid?'':' disabled'}
        title="${mid?'Open the mail this is about':'No mail on record for this'}"
        >Open mail</button>
    </div>
    <button class="oppdel" onclick="archiveOpp('${id}')"
      title="Take it off the board. It stays on the contact card under Archived, with its notes and files.">Archive opportunity</button>
  </div>`;
}

/* From a date on a person to a record of what the date is for. The
   draft opens in the panel with the date and the last mail already on
   it; the title is the one thing only you can write. The contact's own
   date is cleared when the draft is added — the same date listed twice,
   once bare and once with context, is the muddle this tab replaces. */
function promoteReminder(cid,stage){
  const c=merged(byId[cid]||{});
  if(!byId[cid]) return;
  oppDialog({contact_id:cid, due:c.follow_up||'',
             message_id:(c.last_sent&&c.last_sent.id)||'',
             clearFollowUp:!!c.follow_up, stage:stage||'open'});
}

function promoteMail(mid,stage){
  const r=MAIL_LATER[mid];
  if(!r) return;
  const c=contactForAddress(r.sender);
  if(!c){
    notify('No contact for this sender',
      (r.sender||'This address')+'\nAdd them to the CRM first — <b>+ CRM</b> '
      +'on the message — then track it.', {kind:'bad'});
    return;
  }
  const row=DATA.rows.find(x=>x.id===r.message_id);
  oppDialog({contact_id:c.id, title:r.subject||'', due:r.date||'',
             message_id:row?(row.mail_id||row.id):r.message_id,
             stage:stage||'open'});
}

/* Track, on a digest message. The contact is the sender, found the way
   the CRM button finds them; a sender not in the CRM is pointed at + CRM
   rather than let into the store as a bare address. */
function oppForMessage(r){
  const ids=new Set([r.id, r.mail_id].filter(Boolean));
  return OPPS.find(o=>o.message_id && ids.has(o.message_id)) || null;
}
function trackOpp(i){
  const r=DATA.rows[i];
  const have=oppForMessage(r);
  if(have){ show('pipeline'); openOpp(have.id); return; }
  const c=contactForAddress(r.email);
  if(!c){
    notify('Not in the CRM yet',
      (r.from||r.email||'This sender')+'\nPress <b>+ CRM</b> on the message '
      +'first, then Track.', {kind:'bad'});
    return;
  }
  oppDialog({contact_id:c.id, title:r.subject||'',
             message_id:r.mail_id||r.id, stage:'open'});
}

/* ---- the new-opportunity dialog ----
   One way to make one, from wherever it starts: the header button with
   nothing filled in, Track on a message with the sender and subject,
   a reminder with the contact and the date. The contact is picked from
   the CRM by name — a datalist over the same contacts the board draws —
   and the store gets an id, never a typed name, so an opportunity cannot
   be with someone who is not a contact. */
let OPP_SEED=null;
let OPP_PICK={};       /* label -> contact id, for the datalist */

function oppContactLabel(c){
  const bits=[contactLabel(c)];
  if(c.company && c.company!==contactLabel(c)) bits.push(c.company);
  else if(c.email) bits.push(c.email);
  return bits.join(' — ');
}

/* Every pickable contact as "Name — Company" (or address), and the map
   back to ids. Built fresh each time so a contact added a moment ago is
   in it. The picker matches what is typed against these labels, so a
   name saved with a typo is found only by the typo — check the contact
   card if someone is missing. */
function contactPickLabels(){
  const gone=absorbed();
  OPP_PICK={};
  return baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !gone.has(c.id))
    .map(c=>{ const l=oppContactLabel(c); OPP_PICK[l]=c.id; return l; })
    .sort((a,b)=>a.localeCompare(b));
}
function changeOppContact(oid,input){
  const who=String(input.value||'').trim();
  if(!who) return;
  const cid=OPP_PICK[who]||'';
  if(!cid){
    notify('Who is that?', who+'\nis not a contact in the CRM. Pick one from '
      +'the list, or add them first.', {kind:'bad'});
    input.value='';
    return;
  }
  const from=(oppById(oid)||{}).contact_id;
  savePipeline({id:oid, contact_id:cid}).then(o=>{
    current=cid; draft={}; Object.assign(draft, EDITS[cid]||{});
    drawContact();
    notify('Moved', o.title+'\nNow with '+who+'.', {kind:'ok',
      action:from&&byId[from]&&{label:'Undo', fn:t=>{
        dropToast(t);
        savePipeline({id:oid, contact_id:from}).then(()=>{
          current=from; draft={}; Object.assign(draft, EDITS[from]||{});
          drawContact();
        }).catch(()=>{});
      }}});
  }).catch(()=>{ input.value=''; });
}

/* The With field under the title is the way to the contact (asked for
   2026-09-13: "first what the opp is, then the contact" — and the
   details are one press away rather than a block under Delete). It
   reads as a field like the others, and it *is* the picker: click in,
   start typing another name, pick one, and the opp moves (the third
   shape that day — a link, then a field with Change, then this). From
   the board the contact is already `current`, so Contact only switches
   the drawer's mode; from anywhere else it opens them. */
function openOppContact(cid){
  if(cid===current) showContactCard(); else openContact(cid);
}
/* The list is filled on focus rather than at draw time, so a contact
   added a moment ago is in it; the name is selected so typing replaces
   it. A pick that names a contact goes through changeOppContact, the
   same call the dialog's picker uses; anything else — a half-typed
   name, a stranger, nothing — is put back to who it was on blur,
   quietly, because a field you clicked into and left is not a mistake
   worth a toast. */
function oppWhoFocus(oid,input){
  const list=document.getElementById('oppContacts-'+oid);
  if(list) list.innerHTML=contactPickLabels().map(l=>
    `<option value="${esc(l)}"></option>`).join('');
  input.select();
}
function oppWhoPick(oid,input){
  const who=String(input.value||'').trim();
  const cid=OPP_PICK[who];
  if(!cid) return;
  const o=oppById(oid);
  if(!o || cid===o.contact_id){ input.blur(); return; }
  if(input.dataset.moving) return;   /* a pick fires input and change both */
  input.dataset.moving='1';
  changeOppContact(oid,input);
}
function oppWhoBlur(input){
  if(OPP_PICK[String(input.value||'').trim()]) return;   /* a pick; on its way */
  input.value=input.dataset.name||'';
}

function oppDialog(seed){
  OPP_SEED=Object.assign({contact_id:'', title:'', next_step:'', due:'',
                          notes:'', message_id:'', stage:'open',
                          organisation:'', discipline:'',
                          new_contact:null, who:'',
                          clearFollowUp:false}, seed||{});
  const opts=contactPickLabels();
  const seedC=OPP_SEED.contact_id ? merged(byId[OPP_SEED.contact_id]||{}) : null;
  const who=seedC&&byId[OPP_SEED.contact_id] ? oppContactLabel(seedC)
            : (OPP_SEED.who||'');
  const nc=OPP_SEED.new_contact;
  const stage=stageLabel(OPP_SEED.stage);
  /* Two faces of the same field: pick someone in the CRM, or add them
     here (asked for 2026-09-13, so "add them first" stops being a trip
     to another tab). The contact is made when the opportunity is. */
  const withBlock = nc
    ? `<div class="cf oppnc">
         <label>With — a new contact</label>
         <div class="calrow">
           ${calendarField('opp_nc_name','Name',nc.display_name,'Their name')}
           ${calendarField('opp_nc_email','Email',nc.email,'Their address')}
         </div>
         ${calendarField('opp_nc_company','Company',nc.company,'Optional')}
         <div class="cd">Goes into the CRM as a hand-added contact, waiting on
           Apply like any other. <a href="#" onclick="oppToggleNewContact(false);return false;"
           >Pick someone already in the CRM instead.</a></div>
       </div>`
    : `<div class="cf">
         <label for="opp_who">With</label>
         <input id="opp_who" class="mlink" type="text" autocomplete="off"
           spellcheck="false" list="oppContacts" value="${esc(who)}"
           placeholder="Start typing a contact's name">
         <datalist id="oppContacts">${opts.map(l=>
           `<option value="${esc(l)}"></option>`).join('')}</datalist>
         <div class="cd">Someone in the CRM. Not there yet?
           <a href="#" onclick="oppToggleNewContact(true);return false;"
           >Add a new contact.</a></div>
       </div>`;
  askModal('New opportunity',
    `${calendarField('opp_title','Title',OPP_SEED.title,'What it is, in one line')}
     ${withBlock}
     <div class="calrow">
       ${calendarField('opp_org','Organisation',OPP_SEED.organisation,
          seedC&&seedC.company ? seedC.company : 'Empty means the contact\'s company')}
       <div class="cf">
         <label for="opp_disc">Discipline</label>
         <select id="opp_disc" class="mlink">${
           discSelectOptions(OPP_SEED.discipline||'', seedC)}</select>
       </div>
     </div>
     ${calendarField('opp_next','Next step',OPP_SEED.next_step,
        'The one thing to do next')}
     <div class="cf">
       <label for="opp_due">When</label>
       <input id="opp_due" class="mlink" type="date" value="${esc(OPP_SEED.due)}">
       ${OPP_SEED.clearFollowUp
         ? '<div class="cd">The reminder date on the contact moves onto this.</div>'
         : '<div class="cd">Optional. A due date shows up on the left as a reminder.</div>'}
     </div>
     <div class="cf">
       <label for="opp_notes">Notes</label>
       <textarea id="opp_notes" class="mlink calnotes" spellcheck="false">${
         esc(OPP_SEED.notes)}</textarea>
     </div>
     <p class="hint" style="display:block;margin:4px 0 0">Goes into <b>${
       esc(stage)}</b>${OPP_SEED.message_id
         ? ', with <b>Open mail</b> pointing at the message it came from':''}.</p>`,
    [{label:'Cancel', safe:true},
     {label:'Add', cls:'primary', fn:addOppFromDialog}], null, {roomy:true});
  const el=document.getElementById(nc ? (nc.display_name?'opp_title':'opp_nc_name')
                                       : (who?'opp_title':'opp_who'));
  if(el) el.focus();
}

/* Everything typed in the dialog, as a seed that reopens it unchanged.
   `who` is the picker's text even when it names nobody yet, so a switch
   between the two faces, or a refusal, never loses a half-typed name. */
function readOppDialog(){
  const v=id=>{ const el=document.getElementById(id); return el?el.value:''; };
  const seed=Object.assign({}, OPP_SEED, {
    title:v('opp_title').trim(), next_step:v('opp_next').trim(),
    organisation:v('opp_org').trim(),
    discipline:v('opp_disc').trim(),
    due:v('opp_due'), notes:v('opp_notes')});
  if(OPP_SEED.new_contact){
    seed.new_contact={display_name:v('opp_nc_name').trim(),
                      email:v('opp_nc_email').trim(),
                      company:v('opp_nc_company').trim()};
    seed.contact_id=''; seed.who='';
  }else{
    const who=v('opp_who').trim();
    seed.who=who;
    seed.contact_id=OPP_PICK[who] || (who && byId[who] ? who : '');
  }
  return seed;
}

function oppToggleNewContact(on){
  const seed=readOppDialog();
  seed.new_contact=on ? {display_name:'', email:'', company:''} : null;
  closeModal();
  oppDialog(seed);
}

/* modalPick closes the dialog before calling this, so the values are read
   first, then judged; a refusal reopens the dialog with them still in. */
function addOppFromDialog(){
  const seed=readOppDialog();
  const nc=seed.new_contact, who=seed.who;
  let cid=seed.contact_id;
  const complain=(title,text,focus)=>{
    notify(title,text,{kind:'bad'});
    oppDialog(seed);
    const el=document.getElementById(focus); if(el) el.focus();
  };
  if(!seed.title) return complain('Say what it is',
    'An opportunity needs a title before it goes on the board.','opp_title');
  if(nc && !nc.display_name && !nc.email) return complain('Who is it with?',
    'A new contact needs a name or an address — one is enough.','opp_nc_name');
  if(!nc && !cid) return complain('Who is it with?',
    who ? who+'\nis not a contact in the CRM. Pick one from the list, or add them.'
        : 'Pick a contact from the list, or add a new one.', 'opp_who');
  /* The contact first, because the store wants an id. It is a proposal in
     ADDED like one made in the CRM tab, so a refused opportunity leaves a
     contact you can still see; Undo on either toast withdraws it. */
  const made = nc ? makeContact(Object.assign({}, nc,
    {match_evidence:['added with a new opportunity']})).c : null;
  if(made) cid=made.id;
  const withdraw=()=>{
    if(!made) return;
    if(oppsFor(made.id).length) return;   /* something else took them since */
    ADDED=ADDED.filter(c=>c.id!==made.id);
    saveJson(ADD_KEY,ADDED);
    if(current===made.id) closeContact();
    reindex(); renderCrm(); renderReminders();
  };
  savePipeline({contact_id:cid, title:seed.title, next_step:seed.next_step,
                organisation:seed.organisation, discipline:seed.discipline,
                due:seed.due, notes:seed.notes, message_id:seed.message_id,
                stage:seed.stage||'open'})
    .then(o=>{
      /* Read from the contact, not the seed: Undo gives back the date
         they actually had, which is nothing if they had nothing. */
      const hadDate=seed.clearFollowUp ? (merged(byId[cid]||{}).follow_up||'') : '';
      if(seed.clearFollowUp){
        patchContact(cid,{follow_up:''});
        if(cid===current) delete draft.follow_up;
        reindex(); renderCrm();
      }
      if(current) drawContact();
      render(); renderReminders();
      if(view==='pipeline') renderPipeline();
      if(view==='settings') renderSettings();
      notify('On the board', o.title+'\nIn '+stageLabel(o.stage)+'.'
        +(made ? '\n'+contactLabel(merged(made))+' was added to the CRM.' : ''),
        {kind:'ok', action:{label:'Undo', fn:t=>{
          dropToast(t);
          postOppDelete(o.id).then(()=>{
            withdraw();
            if(hadDate){
              patchContact(cid,{follow_up:hadDate});
              if(cid===current) draft.follow_up=hadDate;
              reindex(); renderCrm(); renderReminders();
              if(current) drawContact();
            }
          }).catch(exc=>notify('Not undone', String(exc.message||exc), {kind:'bad'}));
        }}});
    })
    .catch(()=>{
      if(!made) return;
      notify('Contact added', contactLabel(merged(made))
        +'\nis in the CRM; the opportunity was not saved.', {kind:'ok',
        action:{label:'Undo', fn:t=>{ dropToast(t); withdraw(); }}});
    });
}

/* ---- the panel side ---- */

/* The contact card lists their opportunities, one line each, and a line
   opens the opportunity as itself (asked for 2026-09-28, "when opening a
   contact card there should be the option to open a project from
   there"). The editor is the opp panel; the card is the way in. Archived
   ones follow, under their own heading, so an old project can still be
   read — and brought back — from the person it was with. */
function oppsBlock(c){
  const list=oppsFor(c.id).slice().sort((a,b)=>
    (a.stage==='closed')-(b.stage==='closed')
    || String(a.due||'9999').localeCompare(String(b.due||'9999')));
  const old=archivedFor(c.id);
  let h=`<div class="fsec row">Pipeline
    <button class="fixb" onclick="oppDialog({contact_id:'${esc(c.id)}'})"
      title="A new opportunity with them">+ New</button></div>`;
  if(!list.length)
    h+=`<div class="vempty">No opportunity with them${old.length?' on the board':' yet'}.</div>`;
  h+=list.map(oppLine).join('');
  if(old.length){
    h+=`<div class="fsec">Archived · ${old.length}</div>`;
    h+=old.map(oppLine).join('');
  }
  return h;
}

function oppLine(o){
  const id=esc(o.id);
  const closed=o.stage==='closed';
  const when=o.archived_at
    ? 'archived '+fmtDay(o.archived_at)
    : (!closed&&o.due ? 'next '+fmtDay(o.due) : '');
  const where=closed ? 'Closed · '+outcomeLabel(o.outcome) : stageLabel(o.stage);
  const cls=['oppline'];
  if(o.archived_at) cls.push('gone');
  else if(!closed&&isDue(o.due)) cls.push('due');
  return `<button class="${cls.join(' ')}" onclick="openOpp('${id}')"
      title="Open this opportunity">
    <span class="olt">${esc(o.title||'(unnamed)')}</span>
    <span class="olm">${esc(where)}${when?' · '+esc(when):''}${
      o.next_step&&!o.archived_at&&!closed?' — '+esc(o.next_step):''}</span>
    <span class="olo">Open</span>
  </button>`;
}
function fmtDay(v){
  const d=new Date(String(v).slice(0,10)+'T12:00:00');
  return isNaN(d) ? String(v).slice(0,10)
    : d.toLocaleDateString(undefined,{day:'numeric',month:'short',
        year: d.getFullYear()===new Date().getFullYear()?undefined:'numeric'});
}

function stageOptions(sel){
  return PIPELINE_STAGES.map(([k,l])=>
    `<option value="${k}"${k===sel?' selected':''}>${l}</option>`).join('');
}
function outcomeOptions(sel){
  return `<option value=""${sel?'':' selected'}>Choose…</option>`
    + OUTCOMES.map(([k,l])=>
      `<option value="${k}"${k===sel?' selected':''}>${l}</option>`).join('');
}

function oppEditor(o,c){
  if(o.archived_at) return oppArchivedView(o,c);
  const closed=o.stage==='closed';
  const pending=!!o._closing;
  const mid=oppMailId(o,c);
  const id=esc(o.id);
  return `<div class="opp${!closed&&isDue(o.due)?' due':''}" id="opp-${id}">
    <label class="ol">Title</label>
    <input value="${esc(o.title)}" onchange="editOpp('${id}','title',this.value)">
    <label class="ol">With</label>
    <div class="oppwho">
      <input value="${esc(contactLabel(c))}" autocomplete="off" spellcheck="false"
        data-name="${esc(contactLabel(c))}" list="oppContacts-${id}"
        title="Who this is with. Start typing another name to move it to them."
        onfocus="oppWhoFocus('${id}',this)"
        oninput="oppWhoPick('${id}',this)" onchange="oppWhoPick('${id}',this)"
        onblur="oppWhoBlur(this)">
      <datalist id="oppContacts-${id}"></datalist>
      <button class="btn" onclick="openOppContact('${esc(c.id)}')"
        title="The whole contact: address, notes, profile">Contact</button>
    </div>
    <div class="orow">
      <div><label class="ol">Organisation</label>
        <input value="${esc(o.organisation||'')}" placeholder="${esc(c.company||'None on the contact')}"
          title="Empty means the contact's company. Set it here and it stays with this opportunity."
          onchange="editOpp('${id}','organisation',this.value)"></div>
      <div><label class="ol">Discipline</label>
        <select title="Which part of life this is. The first choice follows the contact."
          onchange="editOpp('${id}','discipline',this.value)">${
          discSelectOptions(o.discipline||'', c)}</select></div>
    </div>
    <label class="ol">Next step</label>
    <input value="${esc(o.next_step||'')}" placeholder="The one thing to do next"
      onchange="editOpp('${id}','next_step',this.value)">
    <div class="orow">
      <div><label class="ol">When</label>
        <input type="date" id="opp-due-${id}" value="${esc(o.due||'')}"
          onclick="openPicker(this)" onchange="editOpp('${id}','due',this.value)"></div>
      <div><label class="ol">Where it is</label>
        <select onchange="editOpp('${id}','stage',this.value)">${
          stageOptions(pending?'closed':o.stage)}</select></div>
      ${closed||pending?`<div><label class="ol">Outcome</label>
        <select onchange="editOpp('${id}','outcome',this.value)">${
          outcomeOptions(o.outcome)}</select></div>`:''}
    </div>
    ${pending?`<div class="at" style="margin-top:6px;font-size:12px;color:var(--warn)">
      Pick an outcome to close it.</div>`:''}
    <label class="ol">Notes</label>
    <textarea onchange="editOpp('${id}','notes',this.value)">${esc(o.notes||'')}</textarea>
    <label class="ol">Files</label>
    ${(o.attachments||[]).map(a=>`<div class="att">
      <a href="${PIPELINE_FILE_URL}?id=${encodeURIComponent(a.id)}" target="_blank"
        rel="noopener" title="Open ${esc(a.name)}">${esc(a.name)}</a>
      <span class="asz">${esc(fileSize(a.size))}</span>
      <button class="ax" onclick="detachFile('${esc(a.id)}','${esc(a.name)}')"
        title="Take this file off the opportunity">&times;</button>
    </div>`).join('')}
    ${writeSection('o-'+o.id, c)}
    <div class="filedrop">
      <b>Drop a file here</b>
      A proposal, a quote, a deck — anywhere on this panel. PDF and the
      usual office kinds, up to ${MAX_ATTACH_MB} MB.
      <input type="file" id="attpick-${id}" multiple
        onchange="[...this.files].forEach(f=>attachFile('${id}',{files:[f],value:''}));this.value=''">
      <button class="btn" onclick="document.getElementById('attpick-${id}').click()"
        >Choose a file…</button>
    </div>
    <div class="oact">
      <span class="at">${closed
        ? `Closed ${esc(String(o.closed_at||'').slice(0,10))} · ${esc(outcomeLabel(o.outcome))}`
        : `Since ${esc(String(o.created_at||'').slice(0,10))}`}</span>
      <span class="sp"></span>
      <button class="btn" onclick="openInMail('${esc(mid)}')"${mid?'':' disabled'}
        title="${mid?'Open the mail this is about':'No mail on record for this'}"
        >Open mail</button>
    </div>
    <button class="oppdel" onclick="archiveOpp('${id}')"
      title="Take it off the board. It stays on the contact card under Archived, with its notes and files.">Archive opportunity</button>
  </div>`;
}

/* An archived opportunity is read, not edited: what it was, where it had
   got to, the notes and the files, and the one way back. Edit it by
   bringing it back first — a change to something put away is a change
   nobody would see on the board. */
function oppArchivedView(o,c){
  const id=esc(o.id);
  const mid=oppMailId(o,c);
  const row=(k,v)=>v?`<label class="ol">${k}</label><div class="oro">${esc(v)}</div>`:'';
  return `<div class="opp gone" id="opp-${id}">
    <div class="oarch">Archived ${esc(fmtDay(o.archived_at))}. Off the board;
      everything on it is kept.</div>
    ${row('Title',o.title||'(unnamed)')}
    ${row('With',contactLabel(c))}
    ${row('Organisation',oppOrg(o,c))}
    ${row('Where it got to', o.stage==='closed'
        ? 'Closed · '+outcomeLabel(o.outcome) : stageLabel(o.stage))}
    ${row('Next step',o.next_step)}
    ${row('When',o.due)}
    ${o.notes?`<label class="ol">Notes</label><div class="oro onotes">${esc(o.notes)}</div>`:''}
    ${(o.attachments||[]).length?`<label class="ol">Files</label>`:''}
    ${(o.attachments||[]).map(a=>`<div class="att">
      <a href="${PIPELINE_FILE_URL}?id=${encodeURIComponent(a.id)}" target="_blank"
        rel="noopener" title="Open ${esc(a.name)}">${esc(a.name)}</a>
      <span class="asz">${esc(fileSize(a.size))}</span></div>`).join('')}
    <div class="oact">
      <span class="at">Since ${esc(String(o.created_at||'').slice(0,10))}</span>
      <span class="sp"></span>
      <button class="btn" onclick="openInMail('${esc(mid)}')"${mid?'':' disabled'}
        title="${mid?'Open the mail this is about':'No mail on record for this'}"
        >Open mail</button>
      <button class="btn primary" onclick="unarchiveOpp('${id}')"
        title="Back on the board, at the bottom of ${esc(stageLabel(o.stage))}">Back on the board</button>
    </div>
  </div>`;
}

function fileSize(n){
  n=Number(n||0);
  if(n<1024) return n+' B';
  if(n<1024*1024) return (n/1024).toFixed(0)+' KB';
  return (n/1024/1024).toFixed(1)+' MB';
}

/* The file goes up as base64 in JSON, the way a chat export does. The
   store decides what kinds are allowed and how big; a refusal is shown
   and nothing is kept. */
function attachFile(oid,input){
  const f=input.files&&input.files[0];
  input.value='';
  if(!f) return;
  if(f.size>MAX_ATTACH_MB*1024*1024){
    notify('Too big', f.name+'\n'+fileSize(f.size)+' — the limit is '
      +MAX_ATTACH_MB+' MB.', {kind:'bad'});
    return;
  }
  const reader=new FileReader();
  reader.onload=()=>{
    const b64=String(reader.result).split(',')[1]||'';
    fetch(PIPELINE_ATTACH_URL,{method:'POST', cache:'no-store',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({id:oid, name:f.name, data_base64:b64})})
      .then(r=>r.json().catch(()=>({})).then(d=>{
        if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
        takeOpps(d.opportunities);
        afterPipelineChange();
        const aid=(d.attachment||{}).id;
        notify('Attached', f.name+'\n'+fileSize(f.size), {kind:'ok',
          action:aid&&{label:'Undo', fn:t=>{
            dropToast(t);
            postDetach(aid).catch(exc=>notify('Not removed', String(exc.message||exc), {kind:'bad'}));
          }}});
      }))
      .catch(exc=>notify('Not attached', String(exc.message||exc), {kind:'bad'}));
  };
  reader.onerror=()=>notify('Not attached','The file could not be read.',{kind:'bad'});
  reader.readAsDataURL(f);
}

function detachFile(aid,name){
  askModal('Take this file off?',
    `<b>${esc(name)}</b> goes; the opportunity stays. The history keeps
     that it was here, but the file itself is not kept.`,
    [{label:'Keep it', safe:true},
     {label:'Remove', cls:'danger', fn:()=>{
       postDetach(aid)
         .catch(exc=>notify('Not removed', String(exc.message||exc), {kind:'bad'}));
     }}]);
}

/* The detach call, for the dialog above and for Undo on Attached. */
function postDetach(aid){
  return fetch(PIPELINE_DETACH_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:aid})})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      takeOpps(d.opportunities);
      afterPipelineChange();
      return d;
    }));
}

/* Archive is what the button on a card does now (asked for 2026-09-28):
   the row stays, with its notes, files and history, off the board and
   listed on the contact card. Nothing is lost, so it does not ask first;
   the toast carries Undo, and the archived card carries the way back. */
/* Settings → Archived projects: newest first, one line each. */
function archivedListHtml(){
  if(!ARCHIVED.length) return '<div class="vempty">Nothing archived.</div>';
  return `<div class="archlist">${ARCHIVED.map(o=>{
    const c=byId[o.contact_id]?merged(byId[o.contact_id]):null;
    const id=esc(o.id);
    return `<div class="archrow">
      <div class="archw"><b>${esc(o.title||'(unnamed)')}</b>
        <span>${c?esc(contactLabel(c))+' · ':''}archived ${esc(fmtDay(o.archived_at))}</span></div>
      <button class="btn" onclick="openOpp('${id}')"${c?'':' disabled title="The contact is not in the CRM"'}>Open</button>
      <button class="btn" onclick="unarchiveOpp('${id}')">Back on the board</button>
    </div>`;}).join('')}</div>`;
}

function archiveOpp(id){
  const o=oppById(id);
  if(!o) return;
  postArchive(PIPELINE_ARCHIVE_URL,id).then(()=>{
    if(OPP_FOCUS===id) showContactCard();
    notify('Archived', (o.title||'(unnamed)')
      +'\nOff the board; on the contact card under Archived.',
      {kind:'ok', sticky:true,
       action:{label:'Undo', fn:tid=>{ dropToast(tid); unarchiveOpp(id,true); }}});
  }).catch(exc=>notify('Not archived', String(exc.message||exc), {kind:'bad'}));
}
function unarchiveOpp(id,quiet){
  const o=oppById(id);
  postArchive(PIPELINE_UNARCHIVE_URL,id).then(()=>{
    if(quiet) return;
    notify('Back on the board', (o&&o.title||'(unnamed)')
      +'\nIn '+stageLabel(o?o.stage:'open')+'.',
      {kind:'ok', sticky:true,
       action:{label:'Undo', fn:tid=>{ dropToast(tid); archiveOpp(id); }}});
  }).catch(exc=>notify('Not brought back', String(exc.message||exc), {kind:'bad'}));
}
function postArchive(url,id){
  return fetch(url,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:id})})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      takeOpps(d.opportunities);
      afterPipelineChange();
      return d;
    }));
}

/* The one call that deletes outright, now only for Undo on the toast
   that reports an opp was just made — a row that existed for seconds
   has nothing worth archiving. The route still wants `confirm: true`.
   Every other way off the board is archiveOpp. */
function postOppDelete(id){
  return fetch(PIPELINE_DELETE_URL,{method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({id:id, confirm:true})})
    .then(r=>r.json().catch(()=>({})).then(d=>{
      if(!r.ok||!d.ok) throw new Error(d.error||('HTTP '+r.status));
      takeOpps(d.opportunities||[]);
      if(OPP_FOCUS===id) OPP_FOCUS=null;
      afterPipelineChange();
      return d;
    }));
}

/* One field, one write. Closing is the exception: the stage is held on
   the row as `_closing` until an outcome is picked, and the two go
   together — the store refuses a closed row with no outcome, and it is
   right to. */
function editOpp(id,key,value){
  const o=oppById(id);
  if(!o) return;
  if(key==='stage' && value==='closed' && !o.outcome){
    o._closing=true; drawContact();
    const sel=document.querySelector(`#opp-${CSS.escape(id)} select:last-of-type`);
    if(sel) sel.focus();
    return;
  }
  if(key==='outcome'){
    if(!value){ return; }
    savePipeline({id:id, stage:'closed', outcome:value}).catch(()=>{});
    return;
  }
  if(key==='stage' && o._closing) delete o._closing;
  savePipeline({id:id, [key]:value}).catch(()=>{});
}

/* Done clears the date and nothing else. It is one press with no dialog,
   so it carries its own undo for as long as the banner would have been
   there — the date it removed is not written down anywhere else. */
function reminderDone(id){
  const was=(merged(byId[id]||{}).follow_up)||'';
  const name=contactLabel(merged(byId[id]||{}));
  const ok=patchContact(id,{follow_up:''});
  if(id===current){ delete draft.follow_up; drawContact(); }
  reindex(); renderCrm(); renderReminders();
  if(view==='settings') renderSettings();
  if(!ok){
    notify('Could not save','This browser refused to write to localStorage, '
      + 'so the change is in memory only.',{kind:'bad'});
    return;
  }
  notify('Reminder cleared', name + ' had ' + was + '.',
    {kind:'ok', countdown:true, ms:12000,
     action:{label:'Undo', fn:t=>{
       patchContact(id,{follow_up:was});
       if(id===current){ delete draft.follow_up; drawContact(); }
       reindex(); renderCrm(); renderReminders(); dropToast(t);
     }}});
}

/* New date lands on the job rather than beside it: the CRM tab, this
   contact, the field scrolled to and the calendar open. It used to have
   to open the form to get there, which was four clicks to do the one
   thing the button is for; the date is in the panel's standard view now,
   so it is two.

   guard() first, because switching contacts with an unsaved draft is
   exactly what it exists to catch — and it runs the rest synchronously,
   which is what keeps the click alive as the gesture showPicker needs. */
function reminderNew(id){
  guard(()=>{
    if(view!=='crm') show('crm');
    if(id!==current) openContact(id);
    /* No enterEdit any more: the date lives in the panel's standard view,
       which is what this button used to have to dig through the form to
       reach. */
    const el=document.getElementById('f_follow_up');
    if(!el) return;
    el.scrollIntoView({block:'center'});
    openPicker(el);
  });
}

/* Both browsers hide the picker behind a glyph a few pixels wide inside
   the field. showPicker() puts it on the whole box instead, which is what
   clicking a date field is asking for. It throws without a user gesture
   and is missing in older browsers, and neither may take the field down
   with it — typing the date still has to work. */
function openPicker(el){
  el.focus();
  try{ if(el.showPicker) el.showPicker(); }catch(e){}
}

/* From the banner on any tab: switch to the CRM and open the contact, so
   the click lands on the thing to act on rather than near it. */
function goToContact(id){
  if(view!=='crm') show('crm');
  guardedOpen(id);
}

/* ---- triage ------------------------------------------------------------
   Two separate things, deliberately not conflated.

   HANDLED is local and reversible: it is your judgement that a message is
   dealt with, it lives in this browser, and clicking again undoes it.

   Marking read is a write to the mailbox and is not reversible from here.
   It goes through the one endpoint that holds a write credential, and it
   is best-effort: if it fails, the message still counts as handled, with
   the failure shown rather than swallowed. Losing the local state because
   a network call failed would be the wrong way round.
   ------------------------------------------------------------------------ */
const MARK_URL='http://127.0.0.1:8765/mail/mark-read';
const SEND_URL='http://127.0.0.1:8765/mail/send';
const CANCEL_URL='http://127.0.0.1:8765/mail/cancel-send';
const SEND_NOW_URL='http://127.0.0.1:8765/mail/send-now';

/* ---- a press that never reached the server ---------------------------

   On 4 September a reply was written, approved and sent, and nothing
   happened: no row in the journal, no request in the server log, nothing
   in the mailbox — and the words were gone with the tab. The server can
   only record what reaches it, so for this failure the record has to
   start here, on the page, BEFORE the request.

   An attempt is written before the fetch and removed the moment the
   server confirms the reply is queued. Anything still sitting here on the
   next load is a press whose outcome nobody knows, and it is shown, with
   the words handed back, instead of disappearing.

   It holds the draft text, which nothing else in this project stores
   anywhere. That is deliberate and it is bounded: your own unsent words,
   in your own browser, deleted the moment the send is confirmed. A
   recovery buffer measured in seconds, not a second copy of your mail. */
const ATTEMPT_KEY='mailroom.sendattempts.v1';

function readAttempts(){
  try{ return JSON.parse(localStorage.getItem(ATTEMPT_KEY)||'[]')||[]; }
  catch(e){ return []; }
}
function writeAttempts(list){
  try{ localStorage.setItem(ATTEMPT_KEY,JSON.stringify(list.slice(-20))); }
  catch(e){}   /* a browser refusing storage must not block a send */
}
function noteAttempt(row,text,cc){
  const id='a'+Date.now().toString(36)+Math.random().toString(36).slice(2,7);
  const list=readAttempts();
  list.push({id:id, rowId:row.id, to:row.email||'', account:row.account||'',
             subject:row.subject||'', cc:cc||[], text:text,
             at:new Date().toISOString()});
  writeAttempts(list);
  return id;
}
function clearAttempt(id){
  writeAttempts(readAttempts().filter(a=>a.id!==id));
}
function failAttempt(id,why){
  const list=readAttempts();
  const one=list.find(a=>a.id===id);
  if(one){ one.failed=why||''; writeAttempts(list); }
}

/* "May not have been sent", never "was not sent". The one case this
   cannot tell apart is a reply that was queued and confirmed a moment
   before the tab died, so it points at the record that does know rather
   than claiming something it cannot check. */
function checkStrandedSends(){
  readAttempts().forEach(a=>{
    notify(a.failed ? 'This reply was not sent'
                    : 'This reply may not have been sent',
      (a.subject?a.subject+'\n':'')+'To '+(a.to||'')
        +(a.failed?'\n\n'+a.failed:'')
        +'\n\nYour words were kept. Check Settings → Sent before'
        +' sending it again.',
      {kind:'bad', sticky:true,
       actions:[{label:'Show the text', fn:()=>showAttempt(a.id)},
                {label:'Discard', fn:tid=>{clearAttempt(a.id);
                                           dropToast(tid);}}]});
  });
}

function showAttempt(id){
  const a=readAttempts().find(x=>x.id===id);
  if(!a) return;
  askModal('The reply that may not have gone',
    `<dl class="kv" style="margin-bottom:12px">
       <dt>to</dt><dd>${esc(a.to||'')}</dd>
       <dt>subject</dt><dd>${esc(a.subject||'')}</dd>
       <dt>written</dt><dd>${esc(sentWhen(a.at))}</dd>
     </dl>
     <div style="white-space:pre-wrap;max-height:320px;overflow:auto;
       border:1px solid var(--border);border-radius:var(--r-sm);
       padding:10px 12px;font-size:13px;-webkit-user-select:text;
       user-select:text">${esc(a.text||'')}</div>
     <div class="hint" style="display:block;margin-top:8px">Select and copy
       it. This is the only copy: nothing on disk holds what a reply
       said.</div>`,
    [{label:'Close', safe:true}]);
}

/* Sending is the one thing this page does that cannot be undone. So it
   asks first, and the question shows the whole message — who it goes to,
   which account it leaves from, the subject and every word of the body.
   A confirmation that only says "send this?" is not a confirmation. */
function sendReply(i){
  const row=DATA.rows[i];
  const box=document.getElementById('rt-'+i);
  if(!row||!box) return;
  const text=box.value.trim();
  if(!text){
    askModal('Nothing to send', 'The reply is empty.',
      [{label:'OK', safe:true}]);
    return;
  }
  const subject=/^re:/i.test(row.subject||'') ? row.subject : 'Re: '+(row.subject||'');
  const cc=keptCc(i);
  askModal('Send this reply?',
    `<dl class="kv" style="margin-bottom:12px">
       <dt>to</dt><dd>${esc(row.email||'')}</dd>
       ${cc.length?`<dt>cc</dt><dd>${esc(cc.join(', '))}</dd>`:''}
       <dt>from</dt><dd>${esc(row.account||'')}</dd>
       <dt>subject</dt><dd>${esc(subject)}</dd>
     </dl>
     <div style="white-space:pre-wrap;max-height:220px;overflow:auto;
       border:1px solid var(--border);border-radius:var(--r-sm);
       padding:10px 12px;font-size:13px">${esc(renderPlain(text))}</div>
     ${hasLink(text) ? `<div class="hint" style="display:block;
       margin-top:8px">${PREFS.htmlLinks
        ? 'Sent twice over: as the text above, and as HTML where the words '
          +'themselves are clickable. Whichever their mail app prefers.'
        : 'Sent as the text above. Turn on <b>Clickable links</b> in '
          +'Settings to make the words themselves link.'}</div>` : ''}
     <div class="hint">It goes in thirty seconds. Until then the
       notification on the left has an Undo; after that it is gone and
       cannot be taken back.</div>`,
    [{label:'Send it', cls:'primary',
      fn:()=>doSend(i,row,text,cc,!!PREFS.htmlLinks)},
     {label:'Cancel', safe:true}]);
}

function doSend(i,row,text,cc,html){
  closeModal();
  /* Written before the request, so a press that never becomes a request
     is still a press this page knows about. */
  const attempt=noteAttempt(row,text,cc);
  fetch(SEND_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({message_id:row.id, body:text, cc:cc||[],
                         html:!!html, confirm:true}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'the mail server refused it');
    return d;
  })).then(d=>{
    /* Confirmed queued: the server has it, the journal has a row for it,
       and this page is no longer the only thing that knows. */
    clearAttempt(attempt);
    /* Handled straight away rather than after the window closes: the reply
       is written and confirmed, and if you undo it you get the message back
       along with the text. Leaving it sitting in the digest for thirty
       seconds would just look like the press did nothing. */
    HANDLED.add(row.id); saveHandled();
    if(row.unread) markRead([row.id]);
    render();
    const ms=(d.delay||30)*1000;
    notify('Sending to '+((d.to||[])[0]||''),
      `From ${d.from||''}`+((d.cc||[]).length
        ? `\ncc ${(d.cc||[]).join(', ')}`:'')+`\n${d.subject||''}`,
      {kind:'ok', ms:ms, countdown:true,
       actions:[{label:'Undo send',
                 fn:id=>undoSend(id, d, row, text, i)},
                {label:'Send now', fn:id=>sendNow(id, d)}]});
  }).catch(exc=>{
    const msg=String(exc.message||exc);
    failAttempt(attempt, msg);
    /* Sticky. This used to time out like any other toast, so the one
       report that a reply had not gone was gone itself in a few seconds
       and the reader was left believing the opposite. */
    notify('Not sent', msg + (/write token|SMTP/.test(msg)
        ? '' : '\n\nYour reply is still in the box.'),
      {kind:'bad', sticky:true,
       actions:[{label:'Dismiss', fn:tid=>{clearAttempt(attempt);
                                           dropToast(tid);}}]});
  });
}

/* The thirty seconds are there to be changed your mind in, not waited
   out. This skips the rest of them; it cannot start a send, because the
   words, the recipients and the account were all settled when Send it was
   pressed. */
function sendNow(toastId, queued){
  fetch(SEND_NOW_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({queued_id:queued.queued_id}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'it could not be sent yet');
    return d;
  })).then(()=>{
    dropToast(toastId);
    notify('Sent', 'To '+((queued.to||[])[0]||'')
      + ((queued.cc||[]).length?'\ncc '+(queued.cc||[]).join(', '):'')
      + '\n'+(queued.subject||''), {kind:'ok'});
  }).catch(exc=>{
    dropToast(toastId);
    notify('Not sent now', String(exc.message||exc)
      + '\n\nIf its thirty seconds were already up, it has gone anyway —'
      + ' check Sent in Settings.', {kind:'bad'});
  });
}

function undoSend(toastId, queued, row, text, i){
  fetch(CANCEL_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({queued_id:queued.queued_id}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'could not stop it');
    return d;
  })).then(()=>{
    dropToast(toastId);
    /* Give the message and the words back, so undo means undo rather than
       "stopped, and your reply is gone". */
    HANDLED.delete(row.id); saveHandled();
    render();
    const box=document.getElementById('rt-'+i);
    if(box) box.value=text;
    notify('Not sent', 'Pulled back. Your reply is in the box again.',
      {kind:'ok'});
  }).catch(exc=>{
    dropToast(toastId);
    notify('Too late', String(exc.message||exc), {kind:'bad'});
  });
}

function saveHandled(){ saveJson(HANDLED_KEY,[...HANDLED]); }

/* Open the real message in Mail.app.

   message: takes an RFC 822 Message-ID in angle brackets, percent-encoded.
   No AppleScript and no automation permission: it is a URL, the OS hands it
   to whichever client registered the scheme, and Mail opens the message it
   already has indexed. If Mail has never seen the message — an account it
   is not set up for — nothing happens, which is why the button says where
   it is going rather than promising it arrived. */
function openInMail(messageId){
  const bare=String(messageId||'').replace(/^<|>$/g,'');
  if(!bare) return;
  /* message: with no slashes. "message://" makes everything after it the
     URL's authority component, and Mail cannot resolve that — it answers
     MCMailErrorDomain 1030, which reads as "no such message" when in fact
     the message is sitting in the mailbox.

     encodeURI, not encodeURIComponent: a Message-ID is full of @ + / and =,
     all legal here, and percent-encoding them relies on the receiver
     decoding properly before matching. Only the angle brackets and genuinely
     unsafe characters are escaped. */
  window.location.href='message:%3C'+encodeURI(bare).replace(/#/g,'%23')+'%3E';
}

function handle(i){
  const row=DATA.rows[i];
  if(!row) return;
  if(HANDLED.has(row.id)){
    HANDLED.delete(row.id);
    saveHandled(); render();
    return;                     /* undoing is local only — it cannot
                                   un-read a message in the mailbox */
  }
  HANDLED.add(row.id);
  saveHandled(); render();
  if(row.unread) markRead([row.id]);
}

function markRead(ids){
  return fetch(MARK_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({message_ids:ids}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'the mailbox refused it');
    /* A 200 is not the same as a change. The route answers ok:true with
       marked:0 when it cannot find the message in the archive to mark,
       which is exactly the case where Handled quietly does not reach the
       mailbox — so it must be said out loud rather than inferred from a
       status code. `marked` can exceed the id count: a message seen in
       two accounts is one row and two mailboxes. */
    const missed=(d.skipped||[]).length;
    if(missed || !d.marked)
      notify('Handled here, but not in the mailbox',
        (missed ? missed+' of '+ids.length+' could not be found in the '
                 +'archive to mark'
                : 'the mailbox reported that nothing changed')
        + '.\n\nStill marked handled in this browser. The next fetch '
        + 'will show it as unread again.', {kind:'bad'});
    return d;
  })).catch(exc=>{
    const msg=String(exc.message||exc);
    notify('Handled here, but not in the mailbox',
      msg + '\n\nStill marked handled in this browser.', {kind:'bad'});
  });
}

/* Fix 2: catch up anything the mailbox still says is unread.

   Handled is pressed once. If the write failed — no token yet, the server
   down, the endpoint unreachable — the message stays handled on the page
   for ever and nothing tries again; the only report was a toast that was
   gone in thirty seconds. Two messages sat like that from 19 August until
   they were found by hand.

   The server decides what qualifies and applies the rule that makes this
   safe: only a message handled BEFORE the current archive was fetched,
   and still unread in it. Anything handled since is expected to read
   unread — that is the snapshot being old, not a failed write — so a
   press a minute ago is never re-sent. */
function retryUnmarked(){
  return fetch(UNMARKED_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(d=>{
      const ids=(d&&d.unmarked)||[];
      if(!ids.length) return;
      return markRead(ids).then(res=>{
        if(!res||!res.marked) return;
        notify('Caught up in the mailbox',
          ids.length+(ids.length===1?' message was':' messages were')
          +' marked handled here but never actually marked read. Done now.',
          {kind:'ok'});
      });
    })
    /* Silent. The page has to open with nothing listening on 8765, and a
       catch-up that cannot run is not news. */
    .catch(()=>{});
}

/* The scheduler fetches four times a day. This is for the times you are
   looking at the page and know something has arrived. */
function fetchNow(){
  const btn=document.getElementById('fetchBtn');
  if(btn){ btn.disabled=true; btn.textContent='Fetching…'; }
  fetch('http://127.0.0.1:8765/mail/refresh',{cache:'no-store'})
    .then(r=>r.json())
    .then(d=>{
      if(!d.ok) throw new Error(d.error||d.output||'the fetch failed');
      notify('Fetched', 'New mail is in and the page was rebuilt.',
        {kind:'ok', sticky:true,
         action:{label:'Reload', fn:()=>location.reload()}});
    })
    .catch(exc=>notify('Could not fetch',
      String(exc.message||exc)
      + '\n\nIf nothing answered, check that serve.py is running.',
      {kind:'bad'}))
    .finally(()=>{ if(btn){ btn.disabled=false;
      btn.textContent='Fetch new mail'; } });
}

function handleAllShown(){
  const shown=DATA.rows.filter(r=>!off.has(bucketOf(r)) && !HANDLED.has(r.id));
  if(!shown.length) return;
  askModal(`Mark ${shown.length} message${shown.length===1?'':'s'} handled?`,
    `Everything currently showing. ${shown.filter(r=>r.unread).length} of them
     are unread and will be <b>marked read in the mailbox</b>, which cannot be
     undone from this page.`,
    [{label:'Mark them handled', cls:'primary', fn:()=>{
        const unread=shown.filter(r=>r.unread).map(r=>r.id);
        shown.forEach(r=>HANDLED.add(r.id));
        saveHandled(); render();
        if(view==='settings') renderSettings();
        if(unread.length) markRead(unread);
      }},
     {label:'Cancel', safe:true}]);
}

function clearHandled(){
  if(!HANDLED.size) return;
  askModal('Show handled messages again?',
    `This clears <b>${HANDLED.size}</b> handled mark${HANDLED.size===1?'':'s'}
     in this browser. Nothing in any mailbox changes — messages already
     marked read stay read.`,
    [{label:'Clear the marks', cls:'danger', fn:()=>{
        HANDLED=new Set(); saveHandled(); render(); }},
     {label:'Keep them', safe:true}]);
}

/* The CRM button on a message. Already a contact: open that panel. Not a
   contact: open a fresh one with the address filled in, and offer to fold
   it into an existing record instead. */
/* A match the page is willing to state as fact. An unconfirmed candidate
   address is a guess, and a guess must not stand between you and adding
   the person who actually wrote to you. */
function settled(crm){
  return !!(crm && crm.id && !crm.suggested);
}

function crmFor(i){
  const row=DATA.rows[i];
  if(!row) return;
  /* The build-time match wins when it is a settled one. It came from
     crm_lookup, which resolves alternate addresses that a plain email
     comparison here would miss — and disagreeing with the badge on the
     button is worse than either answer alone. A candidate match is not
     settled: it goes to the modal below, which offers to add the sender
     or to fold the address into whoever the guess named. */
  const matched=(settled(row.crm) && byId[row.crm.id]) ? row.crm.id : null;
  const existing=matched ? merged(byId[matched]) : contactForAddress(row.email);
  /* Stays on the digest. The drawer is already fixed-position, so the only
     thing that ever moved you to the CRM tab was this call switching it —
     which split the work in two every time you looked someone up mid-thread. */
  if(existing){ guardedOpen(existing.id); return; }

  /* Ask first, switch tab second. Moving to the CRM before there is
     anything to look at meant Cancel left you on an unrelated screen,
     having to find your way back to the message you were reading. */
  const back=view;
  const guess=(row.crm && row.crm.suggested) ? row.crm : null;
  askModal('Not in the CRM yet',
    `<b>${esc(row.from)}</b><div class="hint">${esc(row.email)}</div>`
    + (guess?`<div class="hint" style="margin-top:9px">The matcher
        suggested this address might belong to
        <b>${esc(guess.name||guess.company||'a contact')}</b>
        — a candidate it has never had confirmed, so it is not being
        applied. Use <b>Add this address to someone</b> if the guess is
        right.</div>`:''),
    [{label:'Add as a new contact', cls:'primary',
      fn:()=>newContactFrom(row)},
     {label:'Add this address to someone', fn:()=>attachAddress(row)},
     {label:'Cancel', safe:true, fn:()=>{ if(view!==back) show(back); }}]);
}

function contactForAddress(address){
  if(!address) return null;
  const want=normaliseAddress(address);
  const gone=absorbed();
  return baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !gone.has(c.id))
    .find(c=>[c.email].concat(c.alternate_emails||[])
      .filter(Boolean).some(a=>normaliseAddress(a)===want)) || null;
}

/* Mirrors normalise() in mailroom/crm_lookup.py: strip a +tag anywhere, and
   strip dots only at the domains where they are not significant. Kept in
   step with that file — the page must not decide two addresses are the same
   person when the store would not. */
const DOT_INSENSITIVE=new Set(['gmail.com','googlemail.com']);
function normaliseAddress(address){
  const raw=String(address||'').trim().toLowerCase();
  const at=raw.lastIndexOf('@');
  if(at<1) return raw;
  let local=raw.slice(0,at), domain=raw.slice(at+1);
  const plus=local.indexOf('+');
  if(plus>-1) local=local.slice(0,plus);
  if(DOT_INSENSITIVE.has(domain)) local=local.split('.').join('');
  return local+'@'+domain;
}

function newContactFrom(row){
  guard(()=>{
    byId[NEW_ID]=Object.assign(blankContact(), {
      display_name:row.from&&row.from!==row.email?row.from:'',
      email:row.email,
      match_evidence:['added from a message in the digest'],
    });
    current=NEW_ID; EXTRA_ADDR=0;
    draft={display_name:byId[NEW_ID].display_name, email:row.email};
    drawContact();
    openDrawer();
    const name=document.getElementById('f_display_name');
    if(name) name.focus();
  });
}

/* Fold the address into a contact that already exists, as an alternate
   rather than replacing a primary that is probably the better address. */
function attachAddress(row){
  const gone=absorbed();
  const list=baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !gone.has(c.id))
    .sort((a,b)=>pickerLabel(a).toLowerCase()
      .localeCompare(pickerLabel(b).toLowerCase()));
  askModal('Add this address to which contact?',
    `<div class="hint" style="margin-bottom:10px">${esc(row.email)} becomes
      ${'an alternate address, or the primary if they have none.'}</div>
     <select id="attachTo" style="width:100%">
       <option value="">— pick a contact —</option>
       ${list.map(c=>`<option value="${esc(c.id)}">${esc(pickerLabel(c))}</option>`)
          .join('')}</select>`,
    [{label:'Add the address', cls:'primary', fn:()=>{
        const id=document.getElementById('attachTo').value;
        if(!id) return;
        const c=merged(byId[id]);
        const patch=c.email
          ? {alternate_emails:uniq((c.alternate_emails||[]).concat([row.email]))}
          : {email:row.email};
        EDITS[id]=Object.assign({}, EDITS[id]||{}, patch);
        saveJson(EDIT_KEY,EDITS);
        reindex(); renderCrm(); guardedOpen(id);
      }},
     {label:'Cancel', safe:true}]);
}

/* ---- threads -----------------------------------------------------------
   A thread is one thing to deal with, not four. Grouping them means one
   Handled press clears the whole conversation instead of asking you to
   agree with yourself once per reply.

   Rows arrive newest first, so first appearance sets the group's position
   and the group's own order is already right.
   ------------------------------------------------------------------------ */
function threadGroups(rows){
  const byThread=new Map();
  rows.forEach(r=>{
    const key=r.thread_id||r.id;
    if(!byThread.has(key)) byThread.set(key,[]);
    byThread.get(key).push(r);
  });
  return [...byThread.values()];
}

/* A thread is folded, and the banner is the newest message in it: its
   sender, its subject, its snippet, its date. Rows come newest-first from
   build_app.py, so group[0] is the latest.

   Unfolded, it listed every message in full whether or not you wanted
   them — a six-message thread was six rows of the same subject line
   before the next conversation started. The head is the summary now, and
   the rest is one click away. */
function threadHtml(group){
  const head=group[0];
  if(group.length===1) return msgHtml(head, DATA.rows.indexOf(head));

  const ids=group.map(r=>r.id);
  const done=ids.every(id=>HANDLED.has(id));
  const unread=group.filter(r=>r.unread).length;
  const key=head.thread_id||head.id;
  /* Who is actually in this thread. One person means the head's CRM
     button speaks for all of it; more than one means each message needs
     its own, and the head's would be a guess about which of them you
     meant. */
  const senders=new Set(group.map(r=>(r.email||'').toLowerCase())
                             .filter(Boolean));
  const oneSender=senders.size<=1;
  return `<div class="thread${done?' done':''}" id="t-${esc(key)}">
    <div class="thead" onclick="foldThread('${esc(key)}')">
      <div class="av">${esc(head.initials)}</div>
      <div class="mid">
        <div class="top">
          <span class="who">${esc(head.from)}</span>
          <span class="tag count">${group.length} messages</span>
          ${oneSender?'':`<span class="tag">+${senders.size-1} other${
            senders.size===2?'':'s'}</span>`}
          ${unread?`<span class="tag unread">${unread} unread</span>`:''}
          ${head.thread?`<span class="tag">${esc(head.thread)}</span>`:''}
          <span class="when">${esc(head.date)} ${esc(head.time)}</span>
        </div>
        <div class="subj">${withMarks(head.subject)}</div>
        <div class="snip">${withMarks(head.snippet)}</div>
      </div>
      <div class="acts" onclick="event.stopPropagation()">
        ${oneSender?`<button class="act crm"
          onclick="crmFor(${DATA.rows.indexOf(head)})"
          title="${settled(head.crm)?'Open this contact in the CRM'
                                    :'Add this sender to the CRM'}"
          >${settled(head.crm)?'CRM':'+ CRM'}</button>`:''}
        <button class="act tick${done?' on':''}"
          onclick="handleThread('${esc(key)}')"
          title="${done?'Put the whole thread back'
                       :'Mark the whole thread handled'}"
          >${done?'&#10003; All handled':'All handled'}</button>
      </div>
    </div>
    <div class="tmsgs${oneSender?' onesender':''}">
      ${group.map(r=>msgHtml(r,DATA.rows.indexOf(r))).join('')}
    </div>
  </div>`;
}

/* The head shows the latest sender and a count of the others, so the
   banner names one person rather than a list that grew a comma every time
   someone replied. */
function foldThread(key){
  const el=document.getElementById('t-'+key);
  if(el) el.classList.toggle('unfolded');
}

function handleThread(key){
  const group=DATA.rows.filter(r=>(r.thread_id||r.id)===key);
  if(!group.length) return;
  const done=group.every(r=>HANDLED.has(r.id));
  if(done){
    group.forEach(r=>HANDLED.delete(r.id));
    saveHandled(); render();
    return;
  }
  group.forEach(r=>HANDLED.add(r.id));
  saveHandled(); render();
  const unread=group.filter(r=>r.unread).map(r=>r.id);
  if(unread.length) markRead(unread);
}

function flip(id){ off.has(id)?off.delete(id):off.add(id); render(); }

/* Jump to a bucket. Un-hides it first: asking to go somewhere and landing
   nowhere because it was hidden is a dead end with no explanation. */
function goBucket(id){
  if(off.has(id)){ off.delete(id); render(); }
  const target=document.getElementById('b-'+id);
  if(!target) return;
  const top=target.getBoundingClientRect().top + window.scrollY
            - (document.querySelector('header').offsetHeight + 12);
  /* The two-argument form, not {behavior:'smooth'}. Smooth scrolling is
     silently a no-op here — the page stays exactly where it was, which
     reads as a dead button rather than as a missing animation. */
  window.scrollTo(0, Math.max(0, top));
}
function frameChrome(){
  const v=parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--frame-chrome'));
  return v||116;
}

/* The class is `expanded`, not `open`. A browser extension injecting CSS
   into the page — Claude's, here — carries a rule for `.open`, a class
   name generic enough that something eventually will, and injected sheets
   do not appear in document.styleSheets: nothing in this file, and nothing
   in devtools' stylesheet list, explains why `height` on the card is
   ignored while `height !important` works. It cost an hour to find. Keep
   layout-critical state under a name that is ours. */
function toggle(i){
  const el=document.getElementById('m'+i);
  if(el.classList.contains('expanded')){
    el.classList.remove('expanded','tall');
    return;
  }
  el.classList.add('expanded');
  fitOpen(el);
  /* 'start' with the scroll margin above, so the banner lands under the
     two sticky headers rather than behind them. */
  el.scrollIntoView({block:'start',behavior:'smooth'});
}

/* Measured with the body already shown and `tall` off, because a hidden
   element has no height to compare and a framed one reports the frame. */
function fitOpen(el){
  el.classList.remove('tall');
  if(el.scrollHeight > window.innerHeight - frameChrome())
    el.classList.add('tall');
}

/* A window that changes size changes the answer, in both directions: a
   framed message that would now fit, and a loose one that no longer does. */
let fitTimer=null;
window.addEventListener('resize',()=>{
  clearTimeout(fitTimer);
  fitTimer=setTimeout(
    ()=>document.querySelectorAll('.msg.expanded').forEach(el=>fitOpen(el)), 150);
});

/* ==================================================================
   LOCAL EDITS

   Edits live in this browser's localStorage, keyed by contact id, and
   never touch contacts.json. That is a deliberate limit, not an
   oversight: the page must open from a file:// URL with no server, so it
   has no write path, and a UI that silently diverged from its source
   file would be worse than one that says where the edits are.

   Only changed fields are stored, so a rebuild picks up new CRM data for
   everything the reader has not overridden. Use "Export edits" and
   apply_edits.py to fold them back into contacts.json.
   ================================================================== */
const EDIT_KEY='mailroom.edits.v1';
const PREF_KEY='mailroom.prefs.v1';
/* Deletions are tombstones, not removals. contacts.json is written by the
   pipeline and this page cannot edit it, so a "deleted" contact is one
   this browser hides — reversible from the Deleted filter right up until
   apply_edits.py makes it real against a backed-up store. */
const DEL_KEY='mailroom.deleted.v1';
/* Contacts typed in by hand, and pending merges. Same principle as the
   edits: proposals held here until apply_edits.py writes them. */
const HANDLED_KEY='mailroom.handled.v1';
const ADD_KEY='mailroom.added.v1';
const MERGE_KEY='mailroom.merges.v1';
/* Which generation of the pending set this browser last saw. See hydrate():
   without it, applying edits does not stick — the browser pushes its copy
   of the same proposals straight back. */
const GEN_KEY='mailroom.pending_gen.v1';
/* Openings written by the model, keyed by message and language. Cached
   because this is the one store here that costs money to fill: the page
   is rebuilt for every request, so without a cache a reload would pay
   again for four sentences it already had. Not synced to the server —
   it is a convenience, not work, and it can always be made again. */
const OPEN_KEY='mailroom.openings.v1';
const OPEN_MAX=300;

function loadJson(key,fallback){
  try{ return JSON.parse(localStorage.getItem(key)) || fallback; }
  catch(e){ return fallback; }
}
/* Stores that are work, and are mirrored to serve.py. Preferences are
   not in this set: a density setting is not work, and losing it costs a
   click. */
const SYNCED_KEYS=new Set([EDIT_KEY,DEL_KEY,ADD_KEY,MERGE_KEY,HANDLED_KEY]);

function saveJson(key,value){
  let ok=true;
  try{ localStorage.setItem(key,JSON.stringify(value)); }
  catch(e){ ok=false; }      /* private mode, or quota */
  /* Scheduled whether or not localStorage took it. A browser that refuses
     to store is exactly when the copy in the database matters most. */
  if(SYNCED_KEYS.has(key)) scheduleSync();
  return ok;
}

let EDITS = loadJson(EDIT_KEY,{});
let DELETED = new Set(loadJson(DEL_KEY,[]));
let PREFS = Object.assign({density:'comfortable',showEvidence:true,
                           showHandled:false,healthOff:[],
                           autoOpenings:true,htmlLinks:true,
                           appearance:'light',settingsOpen:[]},
                          loadJson(PREF_KEY,{}));

/* ---- night mode ----
   Three choices, two grounds. `system` is resolved to one of the other
   two at the moment it is asked, here and in the head script, so the
   stylesheet only ever has to know about light and dark.

   Light is the default rather than `system`, because the design is a
   light one and someone who has never touched this should see it. */
const APPEARANCES=['light','dark','system'];
/* An absent or unrecognised value settles to light, and the one old key
   that meant something is carried across rather than silently dropped. */
if(!APPEARANCES.includes(PREFS.appearance))
  PREFS.appearance = (PREFS.theme==='kinetic-dark') ? 'dark' : 'light';

const DARK_QUERY = window.matchMedia
  ? window.matchMedia('(prefers-color-scheme: dark)') : null;
function systemIsDark(){ return !!(DARK_QUERY && DARK_QUERY.matches); }
function appearanceIsDark(){
  return PREFS.appearance==='dark' ||
         (PREFS.appearance==='system' && systemIsDark());
}
function applyAppearance(){
  if(appearanceIsDark())
    document.documentElement.setAttribute('data-appearance','dark');
  else document.documentElement.removeAttribute('data-appearance');
}
/* The head script has already done this. Doing it again costs nothing and
   means the two can never sit disagreeing about the same preference. */
applyAppearance();
/* Following the system means following it while the page is open, not
   only at load: macOS turns dark at sunset on its own. Only redraws
   Settings when Settings is what is on screen, so the switch to dark is
   the only thing that moves under you. */
if(DARK_QUERY && DARK_QUERY.addEventListener)
  DARK_QUERY.addEventListener('change',()=>{
    if(PREFS.appearance!=='system') return;
    applyAppearance();
    const view=document.getElementById('view-settings');
    if(view && view.classList.contains('on')) renderSettings();
  });

/* Contacts added by hand, and merges, live alongside the edits. All three
   are proposals against the build-time store: the page owns none of the
   data, it owns the pending changes to it. */
let OPENINGS = loadJson(OPEN_KEY,{});
let ADDED = loadJson(ADD_KEY,[]);
/* Messages you have dealt with. Local, keyed by Message-ID, and separate
   from `unread`: unread is what the mailbox says, handled is what you say.
   They usually agree after a mark-read, but a message can be read and
   still not dealt with, which is most of what makes an inbox feel full. */
let HANDLED = new Set(loadJson(HANDLED_KEY,[]));
let MERGES = loadJson(MERGE_KEY,[]);

/* ==================================================================
   BUCKET CORRECTIONS

   The classifier is keyword rules and domain lists (mailroom/classify.py),
   so some mail lands in the wrong pile. This is how you say so, and how
   saying so sticks.

   A correction is a fact, stored once and replayed above every rule from
   then on — build_app.py reads them back out of the store and hands them
   to the classifier before a single message is sorted. There is no model
   and there does not need to be one: a stated fact can be read, explained
   in one line, and undone. A model trained on a handful of corrections
   could do none of those, and could quietly re-learn the thing you just
   corrected.

   Three scopes, narrowest first:
     message  this one message
     sender   every message from that address
     domain   every message from that domain

   Scope is the difference between a fix and a rule. "This invoice is not
   music" is one message. "Everything from this label is music" is the one
   worth keeping, and it is what makes the next fetch land right without
   you touching it.
   ================================================================== */
const CORR_KEY='mailroom.corrections.v1';
const RECLASSIFY_URL='http://127.0.0.1:8765/mail/reclassify';
const CORRECTIONS_URL='http://127.0.0.1:8765/mail/corrections';

/* Indexed by scope for lookup. The build-time set is the starting point —
   those are already baked into r.bucket — and anything corrected since
   this page was generated is layered on top. Applying a baked-in one twice
   is a no-op, which is why there is one code path rather than two. */
let CORR={message:{},sender:{},domain:{}};

function indexCorrections(rows){
  const out={message:{},sender:{},domain:{}};
  (rows||[]).forEach(c=>{
    if(!c||!out[c.scope]) return;
    out[c.scope][c.scope==='message'?c.match:String(c.match||'').toLowerCase()]=c;
  });
  return out;
}

function correctionFor(r){
  return CORR.message[r.id]
      || CORR.sender[(r.email||'').toLowerCase()]
      || CORR.domain[(r.domain||'').toLowerCase()]
      || null;
}

/* The bucket a row is actually in. Every read of a row's pile goes through
   here rather than through r.bucket, so a correction moves the message the
   moment it is made instead of at the next build. */
function bucketOf(r){
  const c=correctionFor(r);
  return (c && c.bucket) || r.bucket;
}

function reasonOf(r){
  const c=correctionFor(r);
  if(!c) return r.reason;
  if(c.scope==='message') return 'you filed this message here';
  if(c.scope==='sender') return 'you file mail from '+c.match+' here';
  return 'you file mail from '+c.match+' here';
}

function bucketById(id){
  return DATA.buckets.find(b=>b.id===id) || {id:id,name:id,color:'#6b7280'};
}

/* The half of a bucket name that identifies it. Eight full names do not
   fit on one row at any sane size, and letting them all ellipsize took
   the bite out of "Needs you" to save two letters of "Product & service
   mail". The first half is the one that names the pile — "Money", not
   "admin" — and the whole name is a heading away, on the section the
   pill jumps to, and in the tooltip meanwhile. */
function shortBucket(name){
  return String(name).split(/\s(?:&|&amp;)\s/)[0];
}

/* Written locally first and posted second, deliberately in that order: the
   message moves under the cursor immediately, and a server that is not
   running costs you a banner rather than the correction. The local copy is
   what the next load replays if the post never landed. */
function saveCorrections(){
  const flat=[];
  for(const scope of ['message','sender','domain'])
    for(const key of Object.keys(CORR[scope])) flat.push(CORR[scope][key]);
  try{ localStorage.setItem(CORR_KEY,JSON.stringify(flat)); }catch(e){}
}

function postCorrection(payload){
  return fetch(RECLASSIFY_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(payload)})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }));
}

/* What a correction is filed against, for each scope. */
function matchFor(r,scope){
  if(scope==='message') return r.id;
  if(scope==='sender') return (r.email||'').toLowerCase();
  return (r.domain||'').toLowerCase();
}

function correct(i,bucket){
  const r=DATA.rows[i];
  if(!r) return;
  const scope=(document.querySelector(
    'input[name="fixscope'+i+'"]:checked')||{}).value||'sender';
  const match=matchFor(r,scope);
  if(!match){
    notify('Nowhere to file it',
      'This message has no address to attach a correction to. '
      + 'Correct just this message instead.',{kind:'bad'});
    return;
  }
  const was=bucketOf(r);
  const entry={scope:scope,match:match,bucket:bucket,was:was,
               subject:r.subject,at:new Date().toISOString()};
  const previous=CORR[scope][match];
  CORR[scope][match]=entry;
  saveCorrections();
  closeFix(i);
  render();

  const target=bucketById(bucket);
  const scopeWords={
    message:'This message only.',
    sender:'Everything from '+match+' goes here from now on.',
    domain:'Everything from '+match+' goes here from now on.'};
  notify('Moved to '+stripTags(target.name),
    scopeWords[scope]+' The classifier picks this up on the next build; '
    + 'the page has already moved it.',
    {kind:'ok', action:{label:'Undo', fn:(id)=>{
      if(previous) CORR[scope][match]=previous; else delete CORR[scope][match];
      saveCorrections(); render(); dropToast(id);
      postCorrection(previous
        ? Object.assign({},previous)
        : {scope:scope,match:match,clear:true}).catch(()=>{});
    }}});

  postCorrection(entry)
    .then(j=>{ if(j&&j.corrections){ CORR=indexCorrections(j.corrections);
                                     saveCorrections(); } })
    .catch(err=>notify('Correction not stored',
      'It has moved on this page, but nothing answered on '
      + '<code>127.0.0.1:8765</code>, so the classifier will not learn it '
      + 'until the store is reachable. Start it with '
      + '<code>./venv/bin/python serve.py</code>.',
      {kind:'bad',html:true}));
}

function forgetCorrection(scope,match){
  const entry=CORR[scope] && CORR[scope][match];
  if(!entry) return;
  delete CORR[scope][match];
  saveCorrections();
  render(); renderSettings();
  postCorrection({scope:scope,match:match,clear:true})
    .catch(()=>notify('Not stored','The correction is gone from this page '
      + 'but the store did not answer, so it may come back on reload.',
      {kind:'bad'}));
}

/* Bucket names carry markup (&amp;, and the "Never auto-drafted" span), so
   anywhere one is used as plain text it has to be flattened first. */
function stripTags(html){
  const d=document.createElement('div');
  d.innerHTML=html||'';
  return d.textContent||'';
}

/* The tag already says a redaction happened; the four lines of caveat
   under it said so again, at the top of every message that had one, in a
   block the size of a paragraph. Same words, one click away, on the tag
   that was already there to be read. */
function toggleRed(i){
  const msg=document.getElementById('m'+i);
  if(msg && !msg.classList.contains('expanded')) toggle(i);
  const wrap=document.getElementById('red-'+i);
  if(!wrap) return;
  wrap.classList.toggle('on');
  if(wrap.classList.contains('on'))
    wrap.scrollIntoView({block:'nearest',behavior:'smooth'});
}

function openFix(i){
  const box=document.getElementById('fix'+i);
  if(!box) return;
  box.classList.toggle('on');
  /* It is the first thing in the scrolling pane, so it opens directly
     under the banner the button is in — but only if the pane is actually
     showing its top. Opening a panel out of sight, wherever the reader
     happened to have scrolled to, reads as the button having done
     nothing at all. */
  if(box.classList.contains('on')){
    const pane=box.closest('.mbody');
    if(pane) pane.scrollTo({top:0,behavior:'smooth'});
    else box.scrollIntoView({block:'nearest',behavior:'smooth'});
  }
}
function closeFix(i){
  const box=document.getElementById('fix'+i);
  if(box) box.classList.remove('on');
}

/* The picker. Built on open rather than with every row: eight buttons and
   three radios on 144 messages is 1,500 nodes nobody has asked to see. */
function fixHtml(r,i){
  const here=bucketOf(r);
  const current=correctionFor(r);
  const choices=DATA.buckets.filter(b=>b.id!==here).map(b=>
    `<button onclick="correct(${i},'${b.id}')" title="Move to ${b.name}">
       <span class="dot" style="background:${b.color}"></span>
       <span class="nm">${shortBucket(b.name)}</span></button>`).join('');
  const scopes=[];
  if(r.email) scopes.push(
    `<label><input type="radio" name="fixscope${i}" value="sender" checked>
       everything from ${esc(r.email)}</label>`);
  if(r.domain) scopes.push(
    `<label><input type="radio" name="fixscope${i}" value="domain">
       everything from @${esc(r.domain)}</label>`);
  scopes.push(
    `<label><input type="radio" name="fixscope${i}" value="message"${
       r.email?'':' checked'}> just this message</label>`);
  return `<div class="fix" id="fix${i}" onclick="event.stopPropagation()">
    <div class="fl">Where does it belong?</div>
    <div class="fb">${choices}</div>
    <div class="fs">${scopes.join('')}</div>
    ${current?`<div class="fl" style="margin:11px 0 0">
      Currently here because you said so.
      <button class="fixb" onclick="forgetCorrection('${current.scope}',
        '${esc(String(current.match)).replace(/'/g,"\\'")}')"
        >Undo that</button></div>`:''}
  </div>`;
}

/* ==================================================================
   WRITE-THROUGH

   localStorage is a cache now, not the store. Every change also goes to
   serve.py, which writes it into data/mailroom.db before it answers.

   That is the whole difference between work that survives and work that
   does not. Edits used to live only in this browser until someone pressed
   "Export edits", so a cleared cache, a second profile or a new laptop
   lost them — and no backup could reach them, because they had never been
   in a file.

   Two halves, and the second matters as much as the first. hydrate()
   pulls the stored work back on load, so the browser showing it does not
   have to be the browser that typed it.

   These are still proposals against contacts.json, exactly as
   localStorage was. apply_edits.py is what makes them real, with its diff
   and its typed confirmation. Only the place the work waits has changed.
   ================================================================== */
const SAVE_URL='http://127.0.0.1:8765/crm/save';
const PENDING_URL='http://127.0.0.1:8765/crm/pending';
const INTAKE_URL='http://127.0.0.1:8765/crm/intake';
const UNMARKED_URL='http://127.0.0.1:8765/mail/unmarked';
const SYNC_MS=800;

/* kind -> {key: JSON of what the server has confirmed}. Written only from
   a reply, never from a request: recording a change as stored before the
   server said so would make a failed write look like a saved one, which
   is the failure this whole path exists to remove. */
let SYNCED={};
let syncTimer=null, syncing=false, syncDirty=false, syncBanner=null;
/* Contacts with an edit in the request currently in flight. Until the
   store answers, this page's base copy of them is stale — the answer is
   what updates it — so a change typed meanwhile must not be judged "the
   same as stored" against the old base and dropped. edit() and
   patchContact() keep every key for a contact in flight; takeStored()
   normalises once the confirmed record is in. Found the hard way on
   2026-09-11: a date set and cleared within a second kept the date. */
let INFLIGHT=new Set();
function inFlight(id){ return syncing && INFLIGHT.has(id); }

/* Each store as a flat key->payload map, which is what the server files
   things under. Built fresh rather than tracked incrementally so an undo
   is as visible as an edit: a merge removed here becomes a key missing
   here, and the diff turns that into a clear. */
function syncMaps(){
  const m={edit:{},deleted:{},added:{},merge:{},handled:{}};
  for(const id of Object.keys(EDITS)) m.edit[id]=EDITS[id];
  for(const id of DELETED) m.deleted[id]=true;
  for(const c of ADDED) if(c&&c.id) m.added[c.id]=c;
  for(const g of MERGES) if(g&&g.into) m.merge[g.into]=g;
  for(const id of HANDLED) m.handled[id]=true;
  return m;
}

function frozen(maps){
  const out={};
  for(const kind of Object.keys(maps)){
    out[kind]={};
    for(const k of Object.keys(maps[kind]))
      out[kind][k]=JSON.stringify(maps[kind][k]);
  }
  return out;
}

function syncChanges(maps){
  const out=[];
  for(const kind of Object.keys(maps)){
    const was=SYNCED[kind]||{}, now=maps[kind];
    for(const key of Object.keys(now)){
      if(was[key]!==JSON.stringify(now[key]))
        out.push({kind,key,payload:now[key]});
    }
    for(const key of Object.keys(was))
      if(!(key in now)) out.push({kind,key,clear:true});
  }
  return out;
}

function scheduleSync(){
  if(syncTimer) clearTimeout(syncTimer);
  syncTimer=setTimeout(flushSync,SYNC_MS);
}

function flushSync(){
  syncTimer=null;
  if(syncing){ syncDirty=true; return; }   /* one request at a time */
  const maps=syncMaps(), changes=syncChanges(maps);
  if(!changes.length) return;
  const sent=frozen(maps);
  syncing=true;
  INFLIGHT=new Set(Object.keys(maps.edit));
  fetch(SAVE_URL,{method:'POST',
                  headers:{'Content-Type':'application/json'},
                  body:JSON.stringify({changes})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{
      /* `sent`, not the live maps: anything typed while the request was
         in flight is not stored yet and must stay in the next diff. */
      SYNCED=sent;
      takeStored(j&&j.stored);
      syncRecovered();
    })
    .catch(err=>syncFailed(err))
    .then(()=>{
      syncing=false;
      INFLIGHT=new Set();
      if(syncDirty){ syncDirty=false; scheduleSync(); }
    });
}

/* The CRM save split (decided 2026-09-11): an edit to a contact that
   exists is written into the store the moment the flush lands, and the
   server hands the record back. It becomes this page's base copy, and
   the local overlay for that contact keeps only what was typed since —
   so "edited locally" means in flight, never "waiting for Apply".
   Additions, deletions and merges still wait: those are where the
   backup and the typed `delete` earn their keep. */
function takeStored(list){
  if(!Array.isArray(list)||!list.length) return;
  let touched=false;
  for(const item of list){
    if(!item||!item.contact) continue;
    const fresh=pageContact(item.contact);
    const base=DATA.contacts.find(c=>c.id===item.id);
    if(!base) continue;
    /* Keep what the build attached (last_sent) and take the rest. */
    for(const k of Object.keys(fresh)) base[k]=fresh[k];
    const mine=EDITS[item.id]||{};
    for(const k of Object.keys(mine))
      if(sameField(base[k], mine[k])) delete mine[k];
    if(!Object.keys(mine).length) delete EDITS[item.id];
    touched=true;
  }
  if(!touched) return;
  try{ localStorage.setItem(EDIT_KEY,JSON.stringify(EDITS)); }catch(e){}
  reindex();
  if(view==='crm') renderCrm();
  if(current && panelMode!=='edit') drawContact();
  if(current && panelMode==='edit') updateDrawerState();
  renderReminders();
  if(view==='pipeline') renderPipeline();
  if(view==='settings') renderSettings();
}

/* Mirrors load_contacts() in this file's Python half: the same fields,
   the same two renames, so a record straight from the store reads the
   way one baked in at build time does. */
function pageContact(c){
  const src=(c.source||{});
  return {
    id:c.id, display_name:c.display_name, job_title:c.job_title,
    email:c.email, alternate_emails:c.alternate_emails||[],
    email_tags:c.email_tags||{}, company:c.company, location:c.location||'',
    kind:c.kind, discipline:c.discipline, stage:c.stage, follow_up:c.follow_up||'',
    notes:c.notes||'', phone:c.phone||[], links:c.links||[],
    confirmed:!!c.confirmed, match_confidence:c.match_confidence,
    match_evidence:c.match_evidence||[],
    candidates:c.unconfirmed_candidates||[],
    first_seen:c.first_seen_iso, last_seen:c.last_seen_iso,
    message_count:c.message_count||0,
    same_company_others:c.same_company_others||[],
    source_rows:src.rows||[], meetings:c.meetings, whatsapp:c.whatsapp,
    profile:c.profile,
  };
}

/* One banner, sticky, until it is true again. Not a toast per keystroke,
   and never a silent fallback to localStorage — that would rebuild the
   problem this replaces and hide it somewhere less visible. */
function syncFailed(err){
  if(syncBanner) return;
  syncBanner=notify('Not saved',
    'Changes are in this browser only — nothing is answering on '
    + '<code>127.0.0.1:8765</code>. Start it with '
    + '<code>./venv/bin/python serve.py</code> and they will be stored. '
    + 'Until then, do not clear this browser.',
    {kind:'bad',sticky:true,html:true});
}

function syncRecovered(){
  if(!syncBanner) return;
  dropToast(syncBanner); syncBanner=null;
  notify('Saved','Everything typed while the store was unreachable is '
    + 'stored now.',{kind:'ok'});
}

/* The last debounce window is the one most likely to hold a half-typed
   note. sendBeacon survives the page going away, which fetch does not. */
window.addEventListener('beforeunload',()=>{
  const changes=syncChanges(syncMaps());
  if(!changes.length) return;
  try{
    navigator.sendBeacon(SAVE_URL,
      new Blob([JSON.stringify({changes})],{type:'application/json'}));
  }catch(e){}
});

/* Pull back whatever the store is holding. Server first and this browser
   second, so a collision is won by the local copy — that is the one not
   yet written anywhere, and the next flush sends it. */
function hydrate(){
  return fetch(PENDING_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(j=>{
      const p=(j&&j.pending)||{};

      /* The generation advances when apply_edits.py folds the pending set
         into contacts.json and clears it. If the server is ahead of this
         browser, everything this browser is holding as a proposal has
         already been applied: keeping it would push it all back, and after
         an apply those proposals name contacts that no longer exist, which
         stops the applier working at all.

         Handled is not touched. It is not a proposal against contacts.json
         and apply_edits.py does not clear it. */
      const serverGen=p.generation||0;
      const seenGen=loadJson(GEN_KEY,0)||0;
      if(serverGen>seenGen){
        EDITS={}; DELETED=new Set(); ADDED=[]; MERGES=[];
        saveJson(GEN_KEY,serverGen);
      }

      const server={edit:p.edits||{},deleted:{},added:{},merge:{},handled:{}};
      for(const id of (p.deleted||[])) server.deleted[id]=true;
      for(const id of (p.handled||[])) server.handled[id]=true;
      for(const c of (p.added||[])) if(c&&c.id) server.added[c.id]=c;
      for(const g of (p.merges||[])) if(g&&g.into) server.merge[g.into]=g;

      EDITS=Object.assign({},server.edit,EDITS);
      for(const id of Object.keys(server.deleted)) DELETED.add(id);
      for(const id of Object.keys(server.handled)) HANDLED.add(id);
      const haveAdded=new Set(ADDED.map(c=>c&&c.id));
      for(const id of Object.keys(server.added))
        if(!haveAdded.has(id)) ADDED.push(server.added[id]);
      const haveMerges=new Set(MERGES.map(g=>g&&g.into));
      for(const id of Object.keys(server.merge))
        if(!haveMerges.has(id)) MERGES.push(server.merge[id]);

      /* Everything the server holds is in sync — except edits. Since the
         save split an edit belongs in `contacts`, not `pending`, so any
         still parked there (written before the split, or by a browser
         running the old page) must go through on the next flush: leave
         them out of the baseline and the diff sends them. The server
         drops each from pending as it applies it. */
      SYNCED=frozen(Object.assign({}, server, {edit:{}}));
      pruneAdded();
      /* An addition that arrived from the server — another browser, or the
         phone form — is in ADDED now but not in byId, so its row drew and
         its card would not open (2026-09-23, the first form entry). */
      reindex();
      saveJson(GEN_KEY,serverGen);
      saveJson(EDIT_KEY,EDITS);
      saveJson(DEL_KEY,[...DELETED]);
      saveJson(ADD_KEY,ADDED);
      saveJson(MERGE_KEY,MERGES);
      saveJson(HANDLED_KEY,[...HANDLED]);
      render();
      /* The board may have drawn before this landed (a form project
         fetches both at once) and shown its card as "(contact gone)". */
      if(view==='pipeline') renderPipeline();
      renderHealth();
      renderReminders();
    })
    .catch(err=>syncFailed(err));
}

const NEW_ID='__new__';
let ABSORBED=new Set();

/* A hand-added contact that has since reached contacts.json arrives twice:
   once from the build, once from localStorage. Drop the local copy — the
   stored one is authoritative, and it carries whatever the pipeline has
   attached to it since (a chat, meetings, a profile) that the browser's
   copy knows nothing about.

   This is not only about the assign path creating a contact. Running
   apply_edits.py and not clearing the browser did the same thing, quietly,
   and the duplicate looked like a bug in the adding rather than in the
   bookkeeping. */
function pruneAdded(){
  const stored=new Set(DATA.contacts.map(c=>c.id));
  const keep=ADDED.filter(c=>!stored.has(c.id));
  if(keep.length===ADDED.length) return 0;
  const dropped=ADDED.length-keep.length;
  ADDED=keep;
  saveJson(ADD_KEY,ADDED);
  return dropped;
}

function baseContacts(){ return DATA.contacts.concat(ADDED); }

/* Counts as they stand now, not as they stood when the page was built.
   DATA.stats.contacts is a snapshot of contacts.json taken by build_app.py,
   so a contact added in this browser did not move it — the tab said 250
   whatever you did, which is the sort of number people stop trusting. */
function liveCounts(){
  const gone=absorbed();
  const live=baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !gone.has(c.id));
  return {
    total: live.length,
    with_email: live.filter(c=>c.email).length,
    confirmed: live.filter(c=>c.confirmed).length,
    with_candidates: live.filter(c=>openCandidates(c).length).length,
    added: live.filter(c=>c._added).length,
    stored: DATA.contacts.length,
  };
}

let byId={};
function reindex(){ byId={}; baseContacts().forEach(c=>{ byId[c.id]=c; }); }
pruneAdded();
reindex();

/* Ids absorbed by a merge. They keep existing in the store — the page
   cannot delete from contacts.json — but they stop appearing as rows. */
function absorbed(){
  const out=new Set();
  MERGES.forEach(m=>m.from.forEach(id=>out.add(id)));
  return out;
}

function isEdited(c){
  return !!(EDITS[c.id] && Object.keys(EDITS[c.id]).length)
      || !!c._added || MERGES.some(m=>m.into===c.id);
}

/* A contact as the reader should see it: stored record, local edits on
   top, then anything merged into it. */
function merged(c){
  let out=Object.assign({}, c, EDITS[c.id]||{});
  const mine=MERGES.filter(m=>m.into===c.id);
  if(mine.length){
    const others=[].concat(...mine.map(m=>m.from))
      .map(id=>byId[id]).filter(Boolean);
    out=unionInto(out, others);
  }
  return out;
}

function lower(v){ return String(v||'').toLowerCase(); }
function uniq(list){ return [...new Set(list.filter(Boolean))]; }

/* ---- merge rules ------------------------------------------------------
   Additive wherever a value could be lost. Scalars fill only empty slots
   on the primary, so merging never silently overwrites a value the reader
   chose; lists are unioned; notes are concatenated rather than picked
   between, because CRM notes are the one field where losing a sentence is
   irreversible.

   Two things are deliberately NOT inherited:
   - `confirmed`, because a merge is not a verification. The primary's flag
     stands and someone still has to confirm the combined record.
   - `email`, unless the primary has none. The rest become alternates, so
     an address is never dropped and never silently promoted.

   This runs in JS for display and again in Python in apply_edits.py for
   the write. The two must agree; the Python side is authoritative.
   ---------------------------------------------------------------------- */
function unionInto(primary, others){
  const out=Object.assign({}, primary);
  const seen=new Set([lower(out.email)].filter(Boolean));
  let alt=(out.alternate_emails||[]).slice();
  (alt||[]).forEach(a=>seen.add(lower(a)));

  others.forEach(raw=>{
    const c=Object.assign({}, raw, EDITS[raw.id]||{});
    if(!out.email && c.email){ out.email=c.email; seen.add(lower(c.email)); }
    [c.email].concat(c.alternate_emails||[]).forEach(a=>{
      if(a && !seen.has(lower(a))){ alt.push(a); seen.add(lower(a)); }
    });
    ['display_name','company','location','discipline','stage'].forEach(k=>{
      if(!out[k] && c[k]) out[k]=c[k];
    });
    if((!out.kind || out.kind==='unknown') && c.kind && c.kind!=='unknown')
      out.kind=c.kind;
    out.phone=uniq((out.phone||[]).concat(c.phone||[]));
    out.links=uniq((out.links||[]).concat(c.links||[]));
    if(c.notes && String(out.notes||'').indexOf(c.notes)===-1)
      out.notes=[out.notes,c.notes].filter(Boolean).join('\n\n---\n');
    out.match_evidence=uniq((out.match_evidence||[]).concat(c.match_evidence||[]));
    out.source_rows=(out.source_rows||[]).concat(c.source_rows||[]);
    out.message_count=(out.message_count||0)+(c.message_count||0);
    out.candidates=dedupeCandidates((out.candidates||[]).concat(c.candidates||[]));
    out.meetings=unionMeetings(out.meetings, c.meetings);
    out.first_seen=minDate(out.first_seen, c.first_seen);
    out.last_seen=maxDate(out.last_seen, c.last_seen);
  });

  /* An address that became the primary must not also sit in alternates. */
  out.alternate_emails=uniq(alt.filter(a=>lower(a)!==lower(out.email)));
  /* Labels come along, the primary's winning a collision — the same rule
     apply_edits.py uses, because the page's preview of a merge and the
     merge itself have to agree. */
  const tags={};
  others.forEach(c=>Object.assign(tags, c.email_tags||{}));
  Object.assign(tags, out.email_tags||{});
  const keep=new Set([out.email].concat(out.alternate_emails||[])
    .filter(Boolean).map(lower));
  out.email_tags={};
  Object.keys(tags).forEach(a=>{ if(keep.has(lower(a))) out.email_tags[a]=tags[a]; });
  out.merged_from=others.map(o=>o.id);
  return out;
}

function dedupeCandidates(list){
  const seen=new Set(), out=[];
  list.forEach(k=>{
    const key=lower(k && k.email);
    if(!key || seen.has(key)) return;
    seen.add(key); out.push(k);
  });
  return out;
}

function unionMeetings(a,b){
  if(!a) return b||null;
  if(!b) return a;
  const dates=uniq((a.dates||[]).concat(b.dates||[])).sort();
  return {source:a.source||b.source,
          matched_via:a.matched_via||b.matched_via,
          matched_address:a.matched_address||b.matched_address,
          count:dates.length, first:dates[0]||null,
          last:dates[dates.length-1]||null, dates:dates,
          cancelled:(a.cancelled||0)+(b.cancelled||0)};
}
function minDate(a,b){ if(!a) return b||null; if(!b) return a; return a<b?a:b; }
function maxDate(a,b){ if(!a) return b||null; if(!b) return a; return a>b?a:b; }

/* ---- tabs ---- */
const VIEWS=[['digest','Digest'],['crm','CRM'],['pipeline','Pipeline'],
             ['settings','Settings']];
let view='digest';
function renderTabs(){
  document.getElementById('tabs').innerHTML = VIEWS.map(([id,label])=>{
    const n = id==='crm' ? ` <b>${liveCounts().total}</b>`
            : id==='pipeline' && liveOpps().length
              ? ` <b>${liveOpps().length}</b>` : '';
    return `<button class="tab${view===id?' on':''}" onclick="show('${id}')">${label}${n}</button>`;
  }).join('');
}
/* The bar carries the controls of the tab you are on, and nothing on the
   tabs that have none. The CRM's search and New contact sat below two
   paragraphs of prose you had already read, which is a long way down for
   the two things you actually came to use. */
function renderHeaderSlot(){
  const slot=document.getElementById('hslot');
  if(!slot) return;
  if(view==='digest'){
    if(slot.dataset.for==='digest') return;
    slot.dataset.for='digest';
    slot.innerHTML=`<input type="search" id="mq" class="hsearch"
        placeholder="Search…" oninput="render()">
      <button class="btn" id="fetchBtn" onclick="fetchNow()"
        >Fetch new mail</button>`;
    return;
  }
  if(view==='pipeline'){
    if(slot.dataset.for==='pipeline') return;
    slot.dataset.for='pipeline';
    slot.innerHTML=`<select id="pdisc" class="hsel" onchange="renderPipeline()"
        title="Show one discipline"></select>
      <input type="search" id="pq" class="hsearch"
        placeholder="Search…" oninput="renderPipeline()">
      <button class="btn" onclick="oppDialog({})"
        title="A piece of work that might happen. It goes into Open."
        >+ New opportunity</button>`;
    return;
  }
  if(view!=='crm'){ slot.innerHTML=''; slot.dataset.for=''; return; }
  /* Rebuilt only when it is not already the CRM's, so typing in the box
     survives every redraw of the list underneath it. */
  if(slot.dataset.for==='crm') return;
  slot.dataset.for='crm';
  slot.innerHTML=`<input type="search" id="q" class="hsearch"
      placeholder="Search…" oninput="renderCrm()">
    <button class="btn" onclick="newContact()">+ New contact</button>`;
}

function show(id){
  view=id;
  VIEWS.forEach(([v])=>document.getElementById('view-'+v)
    .classList.toggle('on', v===id));
  renderHeaderSlot();
  renderTabs();
  if(id==='crm'){ syncHeaderOffset(); renderCrm(); }
  document.body.classList.toggle('boardwide', id==='pipeline');
  if(id==='pipeline') renderPipeline();
  renderReminders();
  if(id==='settings') renderSettings();
  window.scrollTo(0,0);
}

/* ---- crm list ---- */
function contactLabel(c){
  return c.display_name || c.company || '(unnamed contact)';
}
function matchesQuery(c,q){
  if(!q) return true;
  const hay=[c.display_name,c.company,c.location,c.email,c.notes,c.discipline,
             c.stage,c.follow_up]
    .concat(c.alternate_emails||[])
    .concat((c.candidates||[]).map(x=>x.email))
    .filter(Boolean).join(' ').toLowerCase();
  return hay.includes(q);
}
/* When someone added themselves on the phone form, or '' for anyone else
   (asked for 2026-09-28: "a filter of people that have been recently
   added through the iPhone"). The form stamps it on `source.at`; entries
   from before that carry it only in the note's words, so that is read
   as a fallback. */
const PHONE_DAYS=30;
/* Merged entries count too (asked for 2026-09-28: the filter is the
   list of who to follow up after an event, and merging someone into an
   existing contact does not make them met any less). A merge keeps the
   entry's note, pending or applied, so the note is read on any contact,
   and the latest date wins. */
function phoneAt(c){
  if(!c) return '';
  const src=c.source;
  let best=(src && src.import==='intake-form' && src.at) ? String(src.at) : '';
  for(const m of String(c.notes||'').matchAll(/through the intake form on (\d{4}-\d{2}-\d{2})/g)){
    const at=m[1]+'T12:00:00';
    if(at.slice(0,10)>best.slice(0,10)) best=at;
  }
  return best;
}
function passesFilter(c,f){
  if(f==='addressed')   return !!c.email;
  if(f==='unaddressed') return !c.email;
  /* Deleted rows are hidden from every other view, so a tombstone behaves
     like a deletion without being one. */
  if(f==='deleted')     return DELETED.has(c.id);
  if(DELETED.has(c.id)) return false;
  /* Absorbed by a merge: the row is gone, its content lives on the
     primary. Never listed, not even under Deleted. */
  if(ABSORBED.has(c.id)) return false;
  if(f==='added')       return !!c._added;
  if(f==='phone'){ const at=phoneAt(c);
                   return !!at && Date.now()-Date.parse(at) < PHONE_DAYS*864e5; }
  if(f==='merged')      return MERGES.some(m=>m.into===c.id);
  if(f==='candidates')  return openCandidates(c).length>0;
  if(f==='met')         return !!c.meetings;
  if(f==='chat')        return !!c.whatsapp;
  if(f==='profile')     return !!c.profile;
  if(f==='confirmed')   return !!c.confirmed;
  if(f==='edited')      return isEdited(c);
  if(f==='followup')    return !!c.follow_up;
  if(f==='due')         return isDue(c.follow_up);
  return true;
}

/* Discipline is a second, independent axis rather than more entries in the
   filter dropdown: "PR contacts I have a chat export for" is the question
   people actually ask, and one combined list cannot answer it. */
function passesDiscipline(c,d){
  if(!d) return true;
  if(d==='none') return !c.discipline;
  return discKey(c.discipline)===d;
}

function fillDisciplines(){
  const sel=document.getElementById('fdisc');
  if(!sel) return;
  /* The Settings list, in its order; then anything a contact still carries
     that is not on it, so a discipline typed by hand stays filterable.
     Values are keys, so "Music" and "music" are one entry. */
  const listed=new Set(DISC_LIST.map(d=>discKey(d.name)));
  const extra=new Map();
  baseContacts().forEach(c=>{ const v=merged(c).discipline, k=discKey(v);
    if(k && !listed.has(k) && !extra.has(k)) extra.set(k, String(v).trim()); });
  const all=DISC_LIST.map(d=>[discKey(d.name), d.name])
    .concat([...extra.entries()].sort((a,b)=>a[1].localeCompare(b[1])));
  const keep=sel.value;
  sel.innerHTML='<option value="">Any discipline</option>'
    + '<option value="none">No discipline set</option>'
    + all.map(([k,n])=>`<option value="${esc(k)}">${esc(n)}</option>`).join('');
  sel.value=keep;
  if(sel.value!==keep) sel.value='';
}
function renderCrm(){
  const live=liveCounts();
  if(!Object.keys(SHUFFLE).length) reshuffle(false);
  document.getElementById('crmLede').innerHTML =
    `<b>${live.total} contacts.</b> ${live.with_email} with an address.`;
  document.getElementById('crmSub').textContent =
    `${live.with_candidates} still carry candidate addresses to accept or reject. `
    + (live.added ? `${live.added} added by hand, in this browser only until `
                  + `you export and apply. ` : '')
    + `Click any contact to open it. Edits are stored in this browser only.`;

  renderHeaderSlot();
  const qbox=document.getElementById('q');
  const q=((qbox&&qbox.value)||'').trim().toLowerCase();
  const f=document.getElementById('filter').value;
  ABSORBED=absorbed();
  fillDisciplines();
  const d=document.getElementById('fdisc').value;
  const all=baseContacts().map(merged);
  const shown=all.filter(c=>matchesQuery(c,q) && passesFilter(c,f)
                            && passesDiscipline(c,d));

  document.getElementById('crmCount').textContent =
    (shown.length===live.total
      ? `${shown.length} shown`
      : `${shown.length} of ${live.total} shown`)
    + ` · ${live.confirmed} confirmed`;

  /* Newest first is the whole point of the phone filter. */
  if(f==='phone') shown.sort((a,b)=>phoneAt(b).localeCompare(phoneAt(a)));
  else shown.sort(sorter());
  visible = shown.map(c=>c.id);

  /* One class on the list, because the header and the rows share one
     grid definition and both have to gain the column together. */
  const rem=remindersShowing();
  document.getElementById('clist').classList.toggle('withrem', rem);
  document.getElementById('clist').innerHTML = (shown.length ? colHead() : '')
    + (shown.length
    ? shown.map(c=>`<div class="crow${current===c.id?' sel':''}${
         DELETED.has(c.id)?' gone':''}"
         onclick="rowClick(event,'${esc(c.id)}')">
        <label class="pickcell" aria-label="Select ${esc(contactLabel(c))}">
          <input type="checkbox" class="selbox" ${SELECTED.has(c.id)?'checked':''}
            onchange="pick('${esc(c.id)}',this.checked)">
        </label>
        <span class="tick${c.confirmed?'':' off'}" title="${
          c.confirmed?'Confirmed':'Not confirmed'}">&#10003;</span>
        <span class="nm">${esc(contactLabel(c))}</span>
        <span class="co">${esc(c.company||'')}</span>
        <span class="ad${c.email?'':' none'}">${esc(c.email||'no address')}</span>
        ${rem?`<span class="rm${isDue(c.follow_up)?' due':''}">${
          c.follow_up?esc(c.follow_up)+' <i>'+esc(whenText(c.follow_up))+'</i>'
                     :'—'}</span>`:''}
        <span class="st">
          ${DELETED.has(c.id)?'<span class="gone-tag">deleted</span>':''}
          ${c._added?'<span class="new-tag">new</span>':''}
          ${f==='phone'&&phoneAt(c)?`<span class="phone-tag" title="Added themselves on the phone form">${esc(fmtDay(phoneAt(c)))}</span>`:''}
          ${dupsOf(c).length?'<span class="dup-tag" title="Might already be in the CRM">duplicate?</span>':''}
          ${(c.merged_from||[]).length?`<span class="merge-tag">+${c.merged_from.length}</span>`:''}
          ${c.whatsapp?`<span class="chat-tag">chat</span>`:''}
          ${c.meetings?`<span class="met">${c.meetings.count}&times; met</span>`:''}
          ${isEdited(c)?'<span class="edited">edited</span>':''}
        </span>
      </div>`).join('')
    : '<div style="padding:18px" class="empty">Nothing matches.</div>');

  const box=document.getElementById('selAll');
  if(box) box.checked = visible.length>0 && visible.every(v=>SELECTED.has(v));
  renderBulk();
  renderReminders();
  renderTabs();
}

/* ---- selection and bulk confirm ----------------------------------------
   Selection is transient: it lives for as long as the tab is open and is
   never persisted. The *result* of a bulk action is not — it goes into
   the same localStorage store as a single-field edit, so "Export edits"
   and apply_edits.py handle it with no special case. confirmed is
   already in EDITABLE_FIELDS.
   ---------------------------------------------------------------------- */
const SELECTED=new Set();
let visible=[];

/* ---- column header, sticky and sortable -------------------------------
   The header row uses the same grid definition as the data rows, so the
   columns cannot drift apart. Headers styled as interactive have to be
   interactive, so they sort. */
/* ---- the order the CRM opens in ----------------------------------------
   Shuffled, and reshuffled on every load. Alphabetical meant the same
   forty names at the top of the list every single time and the other 180
   only ever reached by scrolling or searching — which is no way to be
   reminded of someone. A different set at the top each time you open the
   tab is the whole point: this is a list to be prompted by, not a list to
   look things up in, and looking things up is what the search box and the
   sortable columns are for.

   The order is drawn once per load and held for as long as the tab is
   open, so nothing moves under the cursor while you work. Pressing a
   column header sorts properly and leaves shuffle behind; Shuffle brings
   it back and draws again. */
let SORT={key:'shuffle',dir:1};
let SHUFFLE={};

function reshuffle(rerender){
  SHUFFLE={};
  baseContacts().forEach(c=>{ SHUFFLE[c.id]=Math.random(); });
  if(rerender){ SORT={key:'shuffle',dir:1}; renderCrm(); }
}

/* A contact added or merged since the draw has no number yet; give it one
   rather than sorting every one of them to the same place. */
function shuffleRank(c){
  if(SHUFFLE[c.id]===undefined) SHUFFLE[c.id]=Math.random();
  return SHUFFLE[c.id];
}

/* U+FFFF sorts after every real character, so rows with nothing in the
   column fall to the end instead of clustering at the top — "(unnamed
   contact)" would otherwise lead the list, because "(" precedes letters. */
const LAST='￿';
const SORT_KEYS={
  shuffle: shuffleRank,
  name:   c=>(c.display_name||c.company) ? contactLabel(c).toLowerCase() : LAST,
  co:     c=>(c.company||'￿').toLowerCase(),
  ad:     c=>(c.email||'￿').toLowerCase(),
  st:     c=>-((c.meetings||{}).count||0),
  /* Soonest first, and the ones with no date last rather than first. */
  rem:    c=>c.follow_up||'￿',
  tick:   c=>(c.confirmed?0:1),
};

function sorter(){
  const key=SORT_KEYS[SORT.key]||SORT_KEYS.name;
  const shuffled=SORT.key==='shuffle';
  return (a,b)=>{
    const x=key(a), y=key(b);
    if(x<y) return -SORT.dir;
    if(x>y) return SORT.dir;
    /* Name settles a tie in every column but this one, where two equal
       numbers do not happen and falling back to the alphabet would only
       reintroduce it. */
    return shuffled ? 0
      : SORT_KEYS.name(a).localeCompare(SORT_KEYS.name(b));
  };
}

function sortBy(key){
  SORT = (SORT.key===key) ? {key,dir:-SORT.dir} : {key,dir:1};
  renderCrm();
}

/* Filtering to reminders and then not showing the dates was asking which
   of the two questions you meant. The column appears for those two
   filters only: everywhere else it is an empty column on 200 rows. */
function remindersShowing(){
  const f=document.getElementById('filter');
  const value=f?f.value:'';
  return value==='due' || value==='followup';
}

function colHead(){
  const rem=remindersShowing();
  const th=(key,label,cls)=>{
    const on=SORT.key===key;
    return `<button class="so${on?' on':''} ${cls||''}" onclick="sortBy('${key}')"
      title="Sort by ${label.toLowerCase()}">${label}
      <span class="ar">${on?(SORT.dir>0?'&#9650;':'&#9660;'):''}</span></button>`;
  };
  return `<div class="chead">
    <!-- No checked attribute here on purpose: renderCrm() sets it from
         the visible list immediately after this html is written, the
         one place that knows what the filter is showing. An earlier
         version called a helper that does not exist, and the
         ReferenceError took the whole re-render down with it: select all
         filled SELECTED, then nothing redrew, so every row stayed
         unticked and the bulk bar never appeared. -->
    <span><input type="checkbox" class="selbox" id="selAll"
      title="Select everything the filter is showing"
      onchange="pickAll(this.checked)"></span>
    ${th('tick','&#10003;')}
    ${th('name','Name')}
    ${th('co','Company','co')}
    ${th('ad','Address')}
    ${rem?th('rem','Reminder','rm'):''}
    ${th('st','Status','st')}
  </div>`;
}

/* Back to the top, from a bucket bar 40 rows down. The bar is where you
   look when you want to know where you are, so it is also where the way
   out belongs. */
function toTop(){
  window.scrollTo({top:0,behavior:'smooth'});
}

/* A bucket bar only draws its underline once it is actually floating over
   rows. Measured against the same --hdr the CSS uses, so the two cannot
   disagree, and throttled to one check per frame — this runs on scroll,
   which is the one place where a wasted layout read is felt. */
let stuckPending=false;
function markStuck(){
  stuckPending=false;
  const offset=parseFloat(getComputedStyle(document.documentElement)
    .getPropertyValue('--hdr'))||54;
  document.querySelectorAll('#list .bhead').forEach(el=>{
    el.classList.toggle('stuck',
      el.getBoundingClientRect().top<=offset+1);
  });
}
function scheduleStuck(){
  if(stuckPending) return;
  stuckPending=true;
  requestAnimationFrame(markStuck);
}
window.addEventListener('scroll',scheduleStuck,{passive:true});
window.addEventListener('resize',scheduleStuck);

/* The page header is sticky and wraps on narrow windows, so the offset the
   column header must sit below is measured rather than assumed. */
function syncHeaderOffset(){
  const h=document.querySelector('header');
  if(h) document.documentElement.style.setProperty(
    '--hdr', h.getBoundingClientRect().height + 'px');
}
window.addEventListener('resize', syncHeaderOffset);
/* The header used to be a pixel shorter on Settings, where there is no
   search box, so --hdr was a pixel stale after a tab switch and the
   panel's header rule sat a pixel below the page header's. That is fixed
   in the stylesheet — `header` has a min-height — rather than by
   measuring more often: one height across the app is a thing you can
   read, and a measurement that has to be re-run on every tab change is a
   thing that will be forgotten on the next one. */
/* Re-measure once webfonts have settled: a font swap changes the header's
   height after first paint, and a stale offset shows as a sliver of row
   above the column header. */
window.addEventListener('load', syncHeaderOffset);
if(document.fonts && document.fonts.ready)
  document.fonts.ready.then(syncHeaderOffset);

/* The row opens the drawer, the checkbox selects. Deciding that from the
   event target is the robust way round: an inline stopPropagation on the
   input was silently losing the race, so ticking a box opened the contact
   instead of selecting it. */
function rowClick(event,id){
  if(event.target.closest('.pickcell')) return;
  guardedOpen(id);
}

function pick(id,on){
  on ? SELECTED.add(id) : SELECTED.delete(id);
  renderBulk();
  const box=document.getElementById('selAll');
  if(box) box.checked = visible.length>0 && visible.every(v=>SELECTED.has(v));
}

function pickAll(on){
  visible.forEach(id=>on?SELECTED.add(id):SELECTED.delete(id));
  renderCrm();
}

function clearPick(){ SELECTED.clear(); renderCrm(); }

function renderBulk(){
  const bar=document.getElementById('bulk');
  const n=SELECTED.size;
  bar.classList.toggle('on', n>0);
  document.body.classList.toggle('picking', n>0);
  if(!n) return;
  /* Count what would actually change, so the button never promises work
     it will not do — confirming 30 rows of which 28 are already confirmed
     is a 2-contact edit. */
  const picked=[...SELECTED].map(id=>merged(byId[id])).filter(Boolean);
  const toConfirm=picked.filter(c=>!c.confirmed).length;
  const toUnconfirm=picked.filter(c=>c.confirmed).length;
  const toDelete=picked.filter(c=>!DELETED.has(c.id)).length;
  const toRestore=picked.filter(c=>DELETED.has(c.id)).length;
  bar.innerHTML=`<span class="n">${n} selected</span>
    <button class="btn primary" onclick="bulkConfirm(true)"
      ${toConfirm?'':'disabled'}>Confirm ${toConfirm||''}</button>
    <button class="btn" onclick="bulkConfirm(false)"
      ${toUnconfirm?'':'disabled'}>Unconfirm ${toUnconfirm||''}</button>
    ${n>1?`<button class="btn" onclick="askMerge()">Merge ${n}</button>`:''}
    ${toRestore?`<button class="btn" onclick="bulkRestore()">Restore ${toRestore}</button>`:''}
    ${toDelete?`<button class="btn danger" onclick="askDelete()">Delete ${toDelete}</button>`:''}
    <span class="sp"></span>
    <button class="btn" onclick="clearPick()">Clear</button>`;
}

function askDelete(){
  const ids=[...SELECTED].filter(id=>!DELETED.has(id));
  if(!ids.length) return;
  const n=ids.length;
  const named=ids.slice(0,3)
    .map(id=>contactLabel(merged(byId[id]))).join(', ');
  const more=n>3?`, and ${n-3} more`:'';
  askModal(`Delete ${n} ${n===1?'contact':'contacts'}?`,
    `<b>${esc(named)}${esc(more)}</b>.<br><br>`
    + `This hides them in this browser and can be undone from the `
    + `<b>Deleted</b> filter. <b>contacts.json is not changed</b> until you `
    + `export and run apply_edits.py, which backs the file up first.`,
    [{label:`Delete ${n}`, cls:'danger', fn:()=>bulkDelete(ids)},
     {label:'Cancel', safe:true}]);
}

/* ---- delete from the card ----------------------------------------------
   The same deletion as the bulk bar — the id goes into DELETED, which
   syncs to `pending` and leaves the store at Apply, where the typed
   `delete` still guards it. The typed DELETE here is the page's own gate,
   asked for 2026-09-23: one press on a card-wide button is too easy to
   make by accident. */
const DELETE_WORD='DELETE';
function contactDeleteBlock(c, isNew){
  if(isNew || !c || !c.id) return '';
  if(DELETED.has(c.id))
    return `<button class="btn cundel" onclick="restoreOne('${esc(c.id)}')">Restore contact</button>`;
  return `<button class="cdel" onclick="askDeleteOne('${esc(c.id)}')"
    title="Asks you to type ${DELETE_WORD} first">Delete contact</button>`;
}
function askDeleteOne(id){
  const c=byId[id]; if(!c) return;
  const name=contactLabel(merged(c));
  askModal(`Delete ${name}?`,
    `Type <b>${DELETE_WORD}</b> to delete this contact.<br><br>`
    + `It disappears from the CRM now and leaves the store when you apply. `
    + `Until then it is under the <b>Deleted</b> filter, and the toast `
    + `after this has Undo.`
    + `<input id="mTyped" class="typed" autocomplete="off" autocapitalize="characters"
         spellcheck="false" placeholder="${DELETE_WORD}" aria-label="Type ${DELETE_WORD} to confirm">`,
    [{label:'Delete contact', cls:'danger', fn:()=>deleteOne(id)},
     {label:'Cancel', safe:true}]);
  /* The button waits for the word, and so does Enter. */
  const input=document.getElementById('mTyped');
  const btn=document.getElementById('mFoot').children[0];
  const armed=()=>input.value.trim()===DELETE_WORD;
  btn.disabled=true;
  input.addEventListener('input',()=>{ btn.disabled=!armed(); });
  input.addEventListener('keydown',e=>{
    if(e.key==='Enter' && armed()){ e.preventDefault(); modalPick(0); }
  });
  input.focus();
}
function deleteOne(id){
  const c=byId[id]; if(!c || DELETED.has(id)) return;
  const name=contactLabel(merged(c));
  DELETED.add(id);
  saveJson(DEL_KEY,[...DELETED]);
  SELECTED.delete(id);
  if(current===id){ draft={}; closeContact(); } else renderCrm();
  notify('Deleted', name+' is gone from the CRM. It leaves the store when '
    + 'you apply.',
    {kind:'ok', sticky:true, action:{label:'Undo', fn:t=>{
      dropToast(t); restoreOne(id, true);
    }}});
}
function restoreOne(id, quiet){
  if(!DELETED.delete(id)) return;
  saveJson(DEL_KEY,[...DELETED]);
  renderCrm();
  if(view!=='crm') show('crm');
  openContact(id);
  if(!quiet) notify('Restored', contactLabel(merged(byId[id]))
    + ' is back in the CRM.', {kind:'ok', sticky:true,
    action:{label:'Undo', fn:t=>{ dropToast(t); deleteOne(id); }}});
}

function bulkDelete(ids){
  ids.forEach(id=>DELETED.add(id));
  saveJson(DEL_KEY,[...DELETED]);
  SELECTED.clear();
  if(current && DELETED.has(current)) closeContact(); else renderCrm();
}

/* ---- merge -------------------------------------------------------------
   Which record survives is the whole decision, so it is asked rather than
   inferred. A default is offered — the one already carrying the most —
   but the reader picks.
   ---------------------------------------------------------------------- */
function mergeScore(c){
  return (c.email?1000:0) + ((c.meetings||{}).count||0)*10
       + (c.company?5:0) + (c.display_name?5:0)
       + String(c.notes||'').length/1000;
}

function askMerge(){
  const picked=[...SELECTED].map(id=>byId[id]).filter(Boolean);
  if(picked.length<2) return;
  const ranked=picked.map(merged).sort((a,b)=>mergeScore(b)-mergeScore(a));
  const choices=ranked.map(c=>({
    value:c.id,
    label:`<b>${esc(contactLabel(c))}</b>`
      + `<span class="cmeta">${esc(c.email||'no address')}`
      + `${c.company?' · '+esc(c.company):''}`
      + `${(c.meetings||{}).count?' · '+c.meetings.count+' met':''}</span>`}));
  askModal(`Merge ${picked.length} contacts`,
    `Everything is combined into the record you keep: addresses become `
    + `alternates, phone numbers and links are unioned, and notes are `
    + `concatenated — nothing is discarded. The others stop appearing as `
    + `rows.<br><br><b>contacts.json is not changed</b> until you export `
    + `and run apply_edits.py.<br><br>Which record do you want to keep?`,
    [{label:'Merge', cls:'primary', fn:(into)=>doMerge(into, picked)},
     {label:'Cancel', safe:true}],
    choices);
}

function doMerge(into, picked){
  if(!into) return;
  const from=picked.map(c=>c.id).filter(id=>id!==into);
  if(!from.length) return;
  /* Merging a record that had itself absorbed others rolls those in too,
     so a chain cannot leave an orphan pointing at a hidden row. */
  const carried=[];
  MERGES.filter(m=>from.indexOf(m.into)>-1).forEach(m=>{
    m.from.forEach(id=>carried.push(id));
  });
  MERGES=MERGES.filter(m=>from.indexOf(m.into)===-1);
  const existing=MERGES.find(m=>m.into===into);
  const all=uniq(from.concat(carried));
  if(existing) existing.from=uniq(existing.from.concat(all));
  else MERGES.push({into:into, from:all});
  saveJson(MERGE_KEY,MERGES);
  SELECTED.clear();
  if(current && all.indexOf(current)>-1) closeContact();
  renderCrm();
}

/* ---- the phone form (intake) ----------------------------------------
   People fill in intake/index.html on Guy's phone; the row waits in
   Supabase until something collects it. /crm/intake does that, and the
   page asks on load and whenever the tab comes back, so a person shows up
   here within a second rather than at the next scheduled refresh
   (2026-09-23: an entry at 16:51 was going to wait for the 20:00 run).
   What arrives is an ordinary hand-added contact in `pending`, waiting on
   Apply; hydrate() is what draws it. */
const INTAKE_EVERY_MS=60000;
let intakeAt=0, intakeBusy=false;
function pullIntake(){
  if(intakeBusy || Date.now()-intakeAt<INTAKE_EVERY_MS) return Promise.resolve();
  intakeBusy=true; intakeAt=Date.now();
  return fetch(INTAKE_URL,{method:'POST',cache:'no-store',
                           headers:{'Content-Type':'application/json'},body:'{}'})
    .then(r=>r.json().catch(()=>({})).then(j=>({ok:r.ok,j})))
    .then(({ok,j})=>{
      /* A failure here is quiet: the entries are safe in Supabase, and
         the next load or refresh collects them. The refresh log says so. */
      if(!ok || !j) return;
      /* A project typed on the form is already an opportunity in the
         store (intake.to_opportunity); fetch the board so it shows. */
      if(j.projects) loadPipeline();
      if(!(j.entries||[]).length) return;
      return Promise.resolve(hydrate()).then(()=>{
        for(const e of j.entries) intakeToast(e);
        checkDuplicates();
      });
    })
    .catch(()=>{})
    .then(()=>{ intakeBusy=false; });
}
/* What became of the welcome mail (Settings → Welcome mail), in the
   same toast: a mail that went on its own should never go unmentioned,
   and one that did not go should say why. Off says nothing. */
function welcomeLine(w){
  if(!w || w.status==='off') return '';
  if(w.status==='sent') return ' Welcome mail sent.';
  if(w.status==='failed') return ' The welcome mail did not go: '+(w.detail||'unknown error')+'.';
  return w.detail==='welcomed before' ? '' : ' No welcome mail: '+(w.detail||'skipped')+'.';
}
function intakeToast(e){
  const d=(e.duplicates||[])[0];
  const w=e.welcome||{};
  const body=(d
    ? 'Filled in the form on your phone. Possibly '+d.name+' already ('+d.why+') — have a look before you apply.'
    : 'Filled in the form on your phone. Waiting on Apply, like anyone added by hand.')
    + (e.project ? ' Project on the board: '+e.project.title+'.' : '')
    + welcomeLine(w);
  notify(e.name+' added themselves', body,
    {kind:(d||w.status==='failed')?'warn':'ok', action:{label:'Open', fn:t=>{
      dropToast(t); if(view!=='crm') show('crm'); openContact(e.id);
    }}});
}
document.addEventListener('visibilitychange',()=>{
  if(document.visibilityState==='visible') pullIntake();
});

/* Who a form entry might already be. Worked out when it was collected
   (intake.possible_duplicates: same email, same phone, same full name)
   and carried on the contact as `_duplicates`, which apply_edits.py
   strips. Only matches still on the page count: one since merged away or
   deleted is not a hint any more. */
function dupsOf(c){
  if(!c || !c._added) return [];
  /* Already merged into someone, or deleted: the question is answered
     (2026-09-28: Jono, merged, was asked about on every load). */
  if(DELETED.has(c.id) || absorbed().has(c.id)) return [];
  return (c._duplicates||[]).filter(d=>d && byId[d.id] && !DELETED.has(d.id)
    && !absorbed().has(d.id));
}
function dupBlock(c){
  const dups=dupsOf(c);
  if(!dups.length) return '';
  return `<div class="dupblock"><b>Might already be in your CRM</b>
    <p style="margin:4px 0 8px;font-size:13px">Worked out when the form entry
      came in. Nothing is merged unless you say so.</p>
    ${dups.map(d=>{
      const o=byId[d.id];
      return `<div class="cand"><div>${esc(contactLabel(o))}
          <div class="ce">${esc(d.why)}${o.email?' · '+esc(o.email):''}</div></div>
        <div class="dbtns">
          <button class="btn" onclick="guardedOpen('${esc(d.id)}')">Open</button>
          <button class="btn" onclick="mergeIntoDup('${esc(c.id)}','${esc(d.id)}')">Merge into them</button>
        </div></div>`;
    }).join('')}
    <button class="btn" style="margin-top:6px" onclick="notDup('${esc(c.id)}')">Not the same person</button>
  </div>`;
}
/* The same question as dupBlock, asked in the middle of the screen the
   moment the page opens (asked for 2026-09-28): a possible duplicate from
   the phone is a decision, and a tag on a row is easy not to see. One at
   a time; Later puts that one off until the next time the page opens. */
let DUP_LATER=new Set();
function checkDuplicates(){
  if(document.getElementById('modal').classList.contains('on')) return;
  const c=ADDED.map(a=>merged(byId[a.id]||a))
    .find(c=>!DUP_LATER.has(c.id) && dupsOf(c).length);
  if(!c) return;
  const d=dupsOf(c)[0], o=merged(byId[d.id]);
  const line=x=>[x.email, (x.phone||[]).join(', '), x.company]
    .filter(Boolean).map(esc).join(' · ') || 'no details';
  askModal('Already in your CRM?',
    `<p><b>${esc(contactLabel(c))}</b> filled in the form on your phone${
      phoneAt(c)?' on '+esc(fmtDay(phoneAt(c))):''}.<br>
      <span class="dupline">${line(c)}</span></p>
     <p>They look like <b>${esc(contactLabel(o))}</b>, who is in the CRM
      already — <b>${esc(d.why)}</b>.<br>
      <span class="dupline">${line(o)}</span></p>
     <p class="hint" style="display:block">Merging keeps ${esc(contactLabel(o))}
      and folds the new entry into them. It reaches the store at Apply,
      and the toast has Undo.</p>`,
    [{label:'Merge into them', cls:'primary', fn:()=>{
        if(view!=='crm') show('crm'); mergeIntoDup(c.id,d.id); setTimeout(checkDuplicates,50); }},
     {label:'Not the same person', fn:()=>{
        notDup(c.id); setTimeout(checkDuplicates,50); }},
     {label:'Open both', fn:()=>{
        DUP_LATER.add(c.id); if(view!=='crm') show('crm'); openContact(c.id); }},
     {label:'Later', safe:true, fn:()=>{
        DUP_LATER.add(c.id); setTimeout(checkDuplicates,50); }}],
    null, {wide:true});
}

/* Keeps the record already in the CRM and folds the form entry into it —
   the same merge the bulk bar makes, so Apply treats it the same way. */
function mergeIntoDup(id, into){
  const was=JSON.parse(JSON.stringify(MERGES));
  const a=byId[id], b=byId[into];
  if(!a || !b) return;
  doMerge(into, [a, b]);
  openContact(into);
  notify('Merged', contactLabel(a)+' is folded into '+contactLabel(b)
    + '. It reaches the store when you apply.',
    {kind:'ok', sticky:true, action:{label:'Undo', fn:t=>{
      dropToast(t); MERGES=was; saveJson(MERGE_KEY,MERGES);
      renderCrm(); openContact(id);
    }}});
}
function notDup(id){
  const c=byId[id]; if(!c) return;
  const was=c._duplicates||[];
  patchContact(id,{_duplicates:[]}); reindex(); drawContact(); renderCrm();
  notify('Not a duplicate', contactLabel(c)+' stays a contact of their own.',
    {kind:'ok', sticky:true, action:{label:'Undo', fn:t=>{
      dropToast(t); patchContact(id,{_duplicates:was}); reindex();
      drawContact(); renderCrm();
    }}});
}

function unmerge(id){
  const m=MERGES.find(x=>x.into===id);
  if(!m) return;
  askModal('Undo this merge?',
    `<b>${m.from.length} ${m.from.length===1?'record':'records'}</b> will `
    + `become separate rows again. Nothing was written to contacts.json, `
    + `so nothing is lost.`,
    [{label:'Undo merge', fn:()=>{
        MERGES=MERGES.filter(x=>x.into!==id);
        saveJson(MERGE_KEY,MERGES);
        renderCrm(); if(current) drawContact();
      }},
     {label:'Cancel', safe:true}]);
}

function bulkRestore(){
  [...SELECTED].forEach(id=>DELETED.delete(id));
  saveJson(DEL_KEY,[...DELETED]);
  SELECTED.clear();
  renderCrm();
}

function bulkConfirm(value){
  let changed=0;
  SELECTED.forEach(id=>{
    const base=byId[id];
    if(!base) return;
    if(!!merged(base).confirmed === value) return;   // already there
    const edits=Object.assign({}, EDITS[id]||{});
    if(!!base.confirmed === value) delete edits.confirmed;
    else edits.confirmed = value;
    if(Object.keys(edits).length) EDITS[id]=edits; else delete EDITS[id];
    changed++;
  });
  if(!changed) return;
  const ok=saveJson(EDIT_KEY,EDITS);
  SELECTED.clear();
  renderCrm();
  if(current) drawContact();
  if(!ok) askModal('Could not save',
    'This browser refused to write to localStorage, so the change is in '
    + 'memory only and will be lost on reload.',[{label:'OK', safe:true}]);
}

/* ---- drawer ---- */
let current=null;
let draft={};

/* ---- phone numbers -----------------------------------------------------
   They arrive as whatever was typed: "+351 900 000 001", "+351900000002",
   "06-12345678". One shape means they sort, dedupe and dial, and that two
   records holding the same number look like it.

   Reformatted when you leave the box, not as you type. Rewriting the field
   under someone mid-number is how you end up unable to type at all.

   A number with no country code is tidied and otherwise left alone. This
   dataset spans NL and PT, so guessing one would be wrong about half the
   time, and a wrong country code is worse than an unformatted number.
   ------------------------------------------------------------------------ */
/* Dutch numbers are not one shape. Mobiles are 06 plus eight digits and
   read 6 12 34 56 78; landlines are a two- or three-digit area code plus
   the rest, and read 20 123 4567. Grouping the whole country one way gets
   one of them visibly wrong, so the grouping is chosen per number. */
const NL_AREA2=new Set(['10','13','15','20','23','24','26','30','33','35',
                        '36','38','40','43','45','46','50','53','55','58',
                        '70','71','72','73','74','75','76','77','78','79']);
const PHONE_GROUPS={
  '351':()=>[3,3,3],
  '31': n=>n[0]==='6' ? [1,2,2,2,2]
         : (NL_AREA2.has(n.slice(0,2)) ? [2,3,4] : [3,3,3]),
  '44': ()=>[4,3,3],
  '49': ()=>[3,3,4],
  '32': ()=>[3,2,2,2],
  '33': ()=>[1,2,2,2,2],
  '34': ()=>[3,3,3],
  '1':  ()=>[3,3,4],
};
/* Longest first, so +351 is not read as +35 or +3. */
const PHONE_CC=['351','44','49','31','32','33','34','1'];

function formatPhone(raw){
  const s=String(raw==null?'':raw).trim();
  if(!s) return '';
  /* An extension is not part of the number and must not be regrouped. */
  const m=s.match(/(?:\s|^)(?:ext|x|toestel)\.?\s*(\d{1,6})\s*$/i);
  const extension=m?m[1]:'';
  let d=(m?s.slice(0,m.index):s).replace(/[^\d+]/g,'');
  if(d.slice(0,2)==='00') d='+'+d.slice(2);
  d = d[0]==='+' ? '+'+d.slice(1).replace(/\+/g,'') : d.replace(/\+/g,'');
  if(!d.replace(/\+/g,'')) return s;          /* nothing numeric: leave it */

  let out;
  if(d[0]==='+'){
    const rest=d.slice(1);
    const cc=PHONE_CC.find(c=>rest.startsWith(c));
    if(cc){
      /* A trunk 0 after a country code is always wrong: +31 06... is not
         a number anyone can dial. */
      const n=rest.slice(cc.length).replace(/^0+/,'');
      const shape=PHONE_GROUPS[cc];
      const parts=[]; let i=0;
      for(const g of (shape?shape(n):[])){
        if(i>=n.length) break;
        parts.push(n.slice(i,i+g)); i+=g;
      }
      if(i<n.length) parts.push(n.slice(i));
      out='+'+cc+' '+parts.filter(Boolean).join(' ');
    } else {
      out='+'+rest.replace(/(\d{3})(?=\d)/g,'$1 ');
    }
  } else {
    out=d.replace(/^(0\d)(\d+)$/,'$1 $2').replace(/^(\d{3,4})(\d+)$/,'$1 $2');
  }
  return (out.replace(/\s+/g,' ').trim()+(extension?' ext '+extension:''));
}

/* The box holds a comma-separated list, so each entry is formatted on its
   own and the list is rebuilt. */
function normalisePhone(el){
  const cleaned=String(el.value||'').split(',')
    .map(v=>formatPhone(v)).filter(Boolean);
  el.value=cleaned.join(', ');
  edit('phone',el.value);
}

/* ---- the panel has two modes -------------------------------------------
   'view' shows the contact. 'edit' shows the form. Opening a contact is
   nearly always to read one, and a panel that opens as a form makes you
   pick fields out of input boxes to do it — and invites a change you did
   not come to make.

   A new contact starts in 'edit', because there is nothing to read yet.
   ------------------------------------------------------------------------ */
let panelMode='view';

function enterEdit(){
  if(panelMode==='opp'){ enterOppEdit(); return; }
  panelMode='edit';
  drawContact();
  const first=document.getElementById('f_display_name');
  if(first) first.focus();
}

/* Back to view. Anything typed is kept: saveContact() has already run, or
   the caller decided there was nothing to save. */
function leaveEdit(){
  panelMode='view';
  drawContact();
}

function field(key,label,value,hint,type,extra){
  const changed = draft[key]!==undefined;
  const v = changed ? draft[key] : (value==null?'':value);
  const common=`id="f_${key}" oninput="edit('${key}',this.value)"${
    extra?' '+extra:''}`;
  const input = type==='textarea'
    ? `<textarea ${common}>${esc(v)}</textarea>`
    : `<input ${common} value="${esc(v)}">`;
  return `<div class="f${changed?' changed':''}"><label for="f_${key}">${label}</label>
    ${input}${hint?`<div class="hint">${hint}</div>`:''}</div>`;
}

function openContact(id){
  current=id; draft={}; EXTRA_ADDR=0;
  const base=byId[id];
  if(!base) return;
  panelMode='view';
  Object.assign(draft, EDITS[id]||{});
  drawContact();
  openDrawer();
  renderCrm();
}

/* On the CRM tab the drawer is the task, so it gets a scrim. Anywhere else
   it is a reference you opened while doing something else, so it docks
   beside the page and leaves that something else usable. */
function openDrawer(){
  const docked = view!=='crm';
  document.getElementById('drawer').classList.add('on');
  document.body.classList.toggle('docked', docked);
  document.getElementById('scrim').classList.toggle('on', !docked);
}

/* ---- chat-derived profile ----------------------------------------------
   Two blocks, kept apart on purpose.

   chatBlock is arithmetic: counts, dates, cadence. Computed locally by
   import_whatsapp.py, nothing left the machine to produce it.

   profileBlock is a model's reading of the conversation. It only exists
   for a contact where someone pressed the button, it says which model and
   what was redacted first, and it never merges into the stored fields —
   a reader has to be able to tell the difference between what the CRM
   recorded and what a model inferred.
   ---------------------------------------------------------------------- */
function chatBlock(c){
  const w=c.whatsapp;
  if(!w) return '';
  const months=Math.max(1,Math.round(w.span_days/30));
  const who=w.they_open+w.i_open
    ? `${Math.round(100*w.i_open/(w.they_open+w.i_open))}% opened by you`
    : '';
  const reply=w.median_reply_minutes!=null
    ? (w.median_reply_minutes<60 ? `${w.median_reply_minutes} min`
       : `${Math.round(w.median_reply_minutes/60)} h`)
    : '—';
  return `<div class="ro">
    <div class="prow"><b>WhatsApp — ${w.messages} messages</b>
      <button class="btn" onclick="fillFromChat()">Fill in details</button></div>
    <dl style="margin-top:8px">
      <dt>span</dt><dd>${esc(w.first)} → ${esc(w.last)} (${months} months)</dd>
      <dt>rate</dt><dd>${w.per_month}/month</dd>
      <dt>balance</dt><dd>${w.from_them} from them, ${w.from_me} from you${
        who?` · ${who}`:''}</dd>
      <dt>median reply</dt><dd>${esc(reply)}</dd>
      ${w.media?`<dt>media</dt><dd>${w.media} shared</dd>`:''}
      ${(w.link_domains||[]).length
        ?`<dt>links</dt><dd>${esc(w.link_domains.join(', '))}</dd>`:''}
      <dt>export</dt><dd>${esc(w.file)}</dd>
    </dl>
    ${w.dates_unambiguous?''
      :'<div class="hint" style="margin-top:6px">Dates read as day/month; '
       +'nothing in this export proved the order.</div>'}
  </div>`;
}

/* The way in for an export that is not in the folder yet. Only shown when
   the contact has no chat: a contact holds one chat block, so a second one
   is a decision (which conversation is the relationship?) and not a drop.
   Dropping on a contact that already has one still works — it asks first. */
function chatDropBlock(c){
  if(c.whatsapp) return '';
  return `<div class="chatdrop" id="chatDrop">
    <b>No WhatsApp export</b>
    Drop a chat export (.zip) anywhere on this panel to attach it to
    ${esc(contactLabel(c))}.
    <input type="file" id="chatFile" accept=".zip,application/zip"
           style="display:none" onchange="pickedChat(this)">
    <button class="btn" onclick="document.getElementById('chatFile').click()"
      >Choose a file…</button>
  </div>`;
}

function profileBlock(c){
  const p=(draft.profile!==undefined?draft.profile:c.profile);
  const hasChat=!!c.whatsapp;
  if(!p){
    if(!hasChat) return '';
    return `<div class="prof empty">
      <div class="prow"><b>No profile yet</b>
        <button class="btn" onclick="askSummarise()">Summarise chat</button></div>
      <div class="hint">Reads the ${c.whatsapp.messages} messages in
        <code class="path">${esc(c.whatsapp.file)}</code> and asks Claude who
        this is. The transcript is redacted first and sent once.</div>
    </div>`;
  }
  const meta=p._meta||{};
  const bullets=(p.profile||[]);
  const chips=[['company',p.company],['role',p.role],['location',p.location],
               ['relationship',p.relationship],['language',p.language]]
    .filter(x=>x[1]);
  return `<div class="prof">
    <div class="prow"><b>Profile</b>
      <span class="pmeta">${esc(meta.model||'model')}${
        meta.messages_read?` · ${meta.messages_read} messages read`:''}${
        meta.trimmed?' · most recent part only':''}</span>
      <button class="btn" onclick="askSummarise()">Redo</button></div>
    ${bullets.length?`<ul class="pbul">${bullets.map(b=>
      `<li>${esc(b)}</li>`).join('')}</ul>`:''}
    ${chips.length?`<div class="pchips">${chips.map(([k,v])=>
      `<span class="pchip"><i>${k}</i> ${esc(v)}</span>`).join('')}</div>`:''}
    ${(p.projects||[]).length?`<div class="pline"><i>projects</i>
      ${esc(p.projects.join(', '))}</div>`:''}
    ${(p.topics||[]).length?`<div class="pline"><i>topics</i>
      ${esc(p.topics.join(' · '))}</div>`:''}
    ${(p.open_threads||[]).length?`<div class="pline"><i>open</i>
      ${esc(p.open_threads.join('; '))}</div>`:''}
    <div class="hint" style="margin-top:8px">Written by a model from the
      chat, not by you. ${meta.redacted && Object.keys(meta.redacted).length
        ? 'Redacted before sending: '
          + esc(Object.entries(meta.redacted).map(([k,n])=>`${n} ${k}`).join(', '))
          + '.'
        : 'Nothing matched the redaction rules.'}
      ${chips.length?'Nothing here has been written into the fields above.':''}
    </div>
  </div>`;
}

/* ---- filling the stored fields from a chat -----------------------------

   Two sources, and the panel always says which is which. The export gives
   a name: WhatsApp writes the filename from the phone's address book, so
   it is what someone actually called this person, not a guess. Company and
   role come from the profile, which is a model's reading of the messages
   and only exists if someone pressed Summarise.

   Nothing here writes to the store. Each one becomes the same proposal as
   anything typed into this panel, so apply_edits.py still shows it in a
   diff before it is real — the line between what the CRM recorded and what
   was inferred stays where the rest of this page puts it.

   Only empty fields are offered. A chat is evidence, not an authority, and
   it must never quietly overwrite something you put there yourself.
   ---------------------------------------------------------------------- */
function fillable(c, w, profile){
  if(!w) return [];
  const p=profile||{};
  const value=k=>(draft[k]!==undefined?draft[k]:c[k]);
  const filled=k=>{
    const v=value(k);
    return Array.isArray(v)?v.length>0:!!String(v==null?'':v).trim();
  };
  const out=[];

  /* A 1:1 export is named after the counterpart; a group is named after
     the group, which is nobody. The stored block keeps the name in
     `title`, the drop reports it in `participants` — take either. */
  const counterpart = w.is_group ? null
    : ((w.participants||[])[0] || w.title || '');
  /* A display name that is just the address is a placeholder, and the
     chat has a better one. Anything else was chosen and is left alone. */
  const named = filled('display_name')
    && String(value('display_name')).trim().toLowerCase()
       !== String(value('email')||'').trim().toLowerCase();
  if(counterpart && !named)
    out.push({key:'display_name', label:'Name', value:counterpart,
              from:'the export'});

  if(p.company && !filled('company'))
    out.push({key:'company', label:'Company', value:p.company,
              from:'the chat profile'});
  if(p.location && !filled('location'))
    out.push({key:'location', label:'Location', value:p.location,
              from:'the chat profile'});
  if(p.role && !filled('job_title'))
    out.push({key:'job_title', label:'Job title', value:p.role,
              from:'the chat profile'});
  return out;
}

/* Offer them, then stage the ones offered. Never silent: the whole point
   of filling a field from a conversation is that you can see what it
   decided and where it got it. */
function offerFill(id, w, opts){
  opts=opts||{};
  const c=merged(byId[id]||{});
  const items=fillable(c, w, c.profile);
  if(!items.length){
    if(opts.quiet) return false;
    askModal('Nothing to fill in',
      c.profile
        ? `Everything this chat can say about the stored fields is already
           filled in — it never overwrites what is there.`
        : `The name is already set, and company, role and location come from the chat
           profile. Press <b>Summarise chat</b> and they can be filled in
           too.`,
      [{label:'OK', safe:true}]);
    return false;
  }
  askModal('Fill in from this chat',
    items.map(i=>`<b>${esc(i.label)}</b> → ${esc(String(i.value))}
      <div class="hint" style="margin-bottom:8px">from ${esc(i.from)}</div>`)
      .join('')
    + `<div class="hint">Only empty fields are offered, and these are
       proposals like any other edit here — <code class="path">apply_edits.py
       </code> still shows them in a diff before they are real.</div>`,
    [{label:`Fill ${items.length===1?'it':'them'} in`, cls:'primary',
      fn:()=>{
        const before=current;
        current=id;
        items.forEach(i=>edit(i.key, i.value));
        saveContact();
        current=before;
        if(opts.then) opts.then();
      }},
     {label:'Not now', safe:true, fn:opts.then}]);
  return true;
}

/* From the chat block, for a contact whose export is already attached. */
function fillFromChat(){
  const c=merged(byId[current]||{});
  offerFill(current, c.whatsapp);
}

function askSummarise(){
  const c=merged(byId[current]);
  askModal('Summarise this chat?',
    `The transcript of <b>${esc(c.whatsapp.file)}</b> — ${c.whatsapp.messages}
     messages — will be redacted and sent to the Anthropic API once, to
     build a profile.<br><br>This is one of two things in this tool that
     send anything off your machine; the other is <b>Draft a reply</b>, on
     a single message in the digest. It includes what
     <b>${esc(contactLabel(c))}</b> wrote, not only what you wrote.
     <br><br>Needs <code class="path">serve.py</code> running.`,
    [{label:'Summarise', cls:'primary', fn:()=>runSummarise(current)},
     {label:'Cancel', safe:true}]);
}

const SUMMARISE_URL='http://127.0.0.1:8765/crm/summarise';

function runSummarise(id){
  const body=document.getElementById('dBody');
  const note=document.createElement('div');
  note.className='prof';
  note.innerHTML='<b>Summarising…</b><div class="hint">Reading the chat and '
    + 'waiting on the model. This takes a few seconds.</div>';
  body.prepend(note);

  fetch(`${SUMMARISE_URL}?contact=${encodeURIComponent(id)}`,{cache:'no-store'})
    .then(r=>r.json().then(d=>({ok:r.ok,status:r.status,d})))
    .then(({ok,status,d})=>{
      if(!ok||!d.profile){
        const why=String((d && d.error) || `the endpoint returned ${status}`);
        askModal('Could not summarise',
          `<div style="white-space:pre-wrap;max-height:220px;overflow:auto">${
            esc(why)}</div>`
          + (status===424
             ? '<br><br>Add <code class="path">ANTHROPIC_API_KEY=…</code> to '
               + '<code class="path">.env</code> and run '
               + '<code class="path">./venv/bin/pip install anthropic</code>.'
             : ''),
          [{label:'OK', safe:true}]);
        drawContact();
        return;
      }
      /* Stored like any other field edit, so Export edits and
         apply_edits.py carry it with no special case. */
      draft.profile=d.profile;
      saveContact();
    })
    .catch(()=>{
      askModal('No local endpoint',
        'Nothing answered on 127.0.0.1:8765. Start it with '
        + '<code class="path">./venv/bin/python serve.py</code> and try again. '
        + 'Everything else on this page works without it.',
        [{label:'OK', safe:true}]);
      drawContact();
    });
}

/* Fields in the order you would ask them, not the order the schema
   happens to list them: who they are, how to reach them, how you file
   them, what you are doing about them. Grouped under headings so the
   panel reads as four short questions rather than one long column. */
function editFields(c,isNew,listField){
  const sel=(key,label,options,value)=>
    `<div class="f${draft[key]!==undefined?' changed':''}">
       <label for="f_${key}">${label}</label>
       <select id="f_${key}" onchange="edit('${key}',this.value)">
         ${options.map(v=>`<option value="${v}"${(value||'')===v?' selected':''}>${
           v||'—'}</option>`).join('')}
       </select></div>`;

  let h='<div class="fsec">Who</div>';
  h+=field('display_name','Name',c.display_name);
  h+='<div class="frow">';
  h+=field('job_title','Job title',c.job_title);
  h+=field('company','Company',c.company);
  h+='</div>';
  /* Where they are based, as typed (asked for 2026-10-02). Not where you
     met: that is the form's pin, under Links. */
  h+=field('location','Location',c.location,null,null,
    'placeholder="City, country"');
  h+='<div class="frow">';
  h+=sel('kind','Kind',['person','organisation','unknown'],c.kind);
  h+=`<div class="f${draft.discipline!==undefined?' changed':''}">
       <label for="f_discipline">Discipline</label>
       <select id="f_discipline" onchange="edit('discipline',this.value)">
         ${contactDiscOptions(c.discipline)}</select></div>`;
  h+='</div>';

  h+='<div class="fsec">How to reach them</div>';
  h+=addressField(c,isNew);
  h+=listField('phone','Phone',
    'Comma separated. Reformatted when you leave the box.',
    'onblur="normalisePhone(this)"');
  h+=listField('links','Links','Comma separated.');

  h+='<div class="fsec">Filing</div>';
  h+=field('stage','Stage',c.stage,
    'Free text from the sheet. Nothing branches on it.');
  /* A button rather than a checkbox. Confirming is an act you perform on a
     contact, and every other act in this panel is a button; the state also
     belongs on the control's face, which a 16px box beside a sentence never
     managed to say. */
  h+=`<div class="f${draft.confirmed!==undefined?' changed':''}">
    <label>Confirmed</label>
    <button type="button" class="btn${c.confirmed?' on':''}" id="f_confirmed"
      aria-pressed="${c.confirmed?'true':'false'}" onclick="toggleConfirmed()"
      >${confirmLabel(c.confirmed)}</button>
    <div class="hint" id="f_confirmed_hint">${confirmHint(c.confirmed)}</div>
    </div>`;

  h+='<div class="fsec">Notes</div>';
  h+=field('notes','Notes',c.notes,null,'textarea');
  return h;
}

/* ---- addresses ---------------------------------------------------------

   One person, several addresses, one of them the one you would use first.
   That is stored as it always was — `email` plus `alternate_emails` —
   because the matcher, the digest, crm_lookup and the CSV export all read
   those two fields, and a single list of objects would have to be taught
   to every one of them for no gain.

   The tag is a separate map, address -> label, so a label follows its
   address through being promoted, demoted, or carried into a merge. It is
   free text with suggestions rather than a fixed list: the vocabulary is
   whatever is already in use, so a new one is typed rather than declared,
   and it shows up as a suggestion everywhere from then on.
   ------------------------------------------------------------------------ */
const TAG_SEED=['personal','business'];

/* Blank rows the reader has asked for and not yet typed into. They cannot
   live in the draft: commitAddresses() drops blanks deliberately, so that
   half an address is never saved and never counted as a change. So the
   invitation to type lives here instead, for as long as the panel is
   open. */
let EXTRA_ADDR=0;

/* What the data alone would draw: one row per address, or a single empty
   row when there are none. Anything beyond that is a blank someone asked
   for, which is what EXTRA_ADDR counts. */
function syncExtra(rows){
  const real=rows.filter(r=>r.address).length;
  EXTRA_ADDR=Math.max(0, rows.length - Math.max(real,1));
}

/* Every label anyone has typed, plus the two to start from. Drawn from the
   stored contacts and from unsaved edits alike — a tag you invented a
   minute ago should suggest itself on the next contact. */
function knownTags(){
  const seen=new Set(TAG_SEED);
  const add=map=>Object.values(map||{}).forEach(t=>{ if(t) seen.add(t); });
  baseContacts().forEach(c=>{ add(c.email_tags); add((EDITS[c.id]||{}).email_tags); });
  add(draft.email_tags);
  return [...seen].sort((a,b)=>a.toLowerCase().localeCompare(b.toLowerCase()));
}

/* The rows as they should be drawn: primary first, then the alternates,
   each with whatever label it carries. */
/* One box, several addresses. Until there was a way to add a second one,
   the only way to record two was to type both into the single box, so a
   stored `email` can be "one@example.com, two@example.com". Splitting on
   the way in turns that into the two rows it always meant, and splitting
   on the way out does the same for a pasted pair. Nothing is rewritten in
   the store until the contact is saved: the panel shows what it would
   save, which is the honest order to do this in. */
function splitAddresses(value){
  return String(value==null?'':value).split(/[,;]+/)
    .map(a=>a.trim()).filter(Boolean);
}

function addressRows(c){
  /* The draft wins where it has an opinion, the same way field() reads it:
     a redraw happens after promoting or removing a row, and rebuilding
     from the stored contact would throw away the rows just edited. */
  const from=k=>draft[k]!==undefined ? draft[k] : c[k];
  const tags=from('email_tags')||{};
  const rows=[];
  const push=a=>rows.push({address:a||'', tag:tags[lower(a)]||''});
  const primary=splitAddresses(from('email'));
  if(primary.length) primary.forEach(push); else push('');
  (from('alternate_emails')||[]).forEach(a=>splitAddresses(a).forEach(push));
  /* Never draw nothing. An empty first row is the invitation to type one,
     and is also the honest picture of a contact with no address. */
  if(!rows.length) rows.push({address:'', tag:''});
  return rows;
}

/* Addresses this contact already has, the unsaved ones included: while a
   contact is open the draft is what the panel is showing, and a candidate
   accepted a second ago must not still be offered. */
function heldAddresses(c){
  const live=c.id===current;
  const from=k=>(live && draft[k]!==undefined) ? draft[k] : c[k];
  const all=splitAddresses(from('email')).slice();
  (from('alternate_emails')||[]).forEach(a=>
    splitAddresses(a).forEach(x=>all.push(x)));
  return new Set(all.map(lower).filter(Boolean));
}

/* The candidates still worth offering.

   One the contact already holds is not a proposal, it is the address
   itself — and offering it is how **Use this address** came to look
   broken: accepting set `email` to what `email` already was, edit() saw
   no change, and nothing happened because there was nothing to do. Six
   contacts in the store were showing one, three of them showing nothing
   else. Filtering here rather than at build time means a candidate
   accepted a moment ago disappears with the same press. */
function openCandidates(c){
  const held=heldAddresses(c);
  return (c.candidates||[]).filter(k=>k.email && !held.has(lower(k.email)));
}

function addressField(c,isNew){
  const rows=addressRows(c);
  for(let i=0;i<EXTRA_ADDR;i++) rows.push({address:'',tag:''});
  const changed=['email','alternate_emails','email_tags']
    .some(k=>draft[k]!==undefined);
  const only=rows.length===1;
  const hint = rows[0].address
    ? 'The primary is the address a reply goes to. Tag them anything you '
      + 'like — what you type here is suggested on every other contact.'
    : (isNew ? 'Optional, but then give it a name.'
       : (openCandidates(c).length
          ? 'Empty. Accept a candidate below, or type one.'
          : 'Empty. Type one if you know it.'));
  return `<div class="f${changed?' changed':''}" id="f_addresses">
    <label>Addresses</label>
    <div id="addrList">${rows.map((r,i)=>`
      <div class="arow">
        <input class="aaddr" type="email" value="${esc(r.address)}"
          placeholder="name@example.com" oninput="addressesChanged()">
        <input class="atag" list="tagsuggest" value="${esc(r.tag)}"
          placeholder="tag" oninput="addressesChanged()">
        <button type="button" class="amini${i===0?' on':''}"
          onclick="makePrimary(${i})" ${i===0?'disabled':''}
          title="${i===0?'This is the primary address'
                        :'Use this one first instead'}">primary</button>
        <button type="button" class="amini drop" onclick="removeAddress(${i})"
          ${only?'disabled':''}
          title="${only?'The last row stays; clear it instead'
                       :'Remove this address'}">&times;</button>
      </div>`).join('')}</div>
    <datalist id="tagsuggest">${knownTags().map(t=>
      `<option value="${esc(t)}">`).join('')}</datalist>
    <button type="button" class="btn aadd" onclick="addAddress()"
      >+ Add an address</button>
    <div class="hint">${hint}</div></div>`;
}

/* Read back from the DOM rather than keeping a parallel array: the inputs
   are the state while the panel is open, and two copies of it would be one
   copy too many. */
function readAddressRows(){
  return [...document.querySelectorAll('#addrList .arow')].map(row=>({
    address:row.querySelector('.aaddr').value.trim(),
    tag:row.querySelector('.atag').value.trim()}));
}

/* Blanks and duplicates are dropped on the way to the draft, not while
   typing: removing a row under someone's cursor because they have not
   finished the address yet is the worst thing this could do. */
function commitAddresses(rows){
  const seen=new Set(), kept=[];
  rows.forEach(r=>{
    /* A row holding two addresses becomes two, each keeping the label the
       row carried — a pasted "a@x, b@x" is two addresses filed the same
       way, which is the only reading of it that is not a guess. */
    splitAddresses(r.address).forEach(address=>{
      const key=lower(address);
      if(!key || seen.has(key)) return;
      seen.add(key); kept.push({address:address, tag:r.tag});
    });
  });
  const tags={};
  kept.forEach(r=>{ if(r.tag) tags[lower(r.address)]=r.tag; });
  edit('email', kept.length?kept[0].address:'');
  edit('alternate_emails', kept.slice(1).map(r=>r.address));
  edit('email_tags', tags);
  const box=document.getElementById('f_addresses');
  if(box) box.classList.toggle('changed',
    ['email','alternate_emails','email_tags'].some(k=>draft[k]!==undefined));
}

/* Typing changes the draft and nothing else. Redrawing on every keystroke
   would take the caret out of the box being typed into. */
function addressesChanged(){
  const rows=readAddressRows();
  syncExtra(rows);
  commitAddresses(rows);
}

function addAddress(){
  const rows=readAddressRows().concat([{address:'',tag:''}]);
  syncExtra(rows);
  commitAddresses(rows);
  drawContact();
  const boxes=document.querySelectorAll('#addrList .aaddr');
  if(boxes.length) boxes[boxes.length-1].focus();
}

function removeAddress(i){
  const rows=readAddressRows();
  if(rows.length<2) return;
  rows.splice(i,1);
  syncExtra(rows);
  commitAddresses(rows);
  drawContact();
}

function makePrimary(i){
  const rows=readAddressRows();
  if(i<=0 || i>=rows.length) return;
  rows.unshift(rows.splice(i,1)[0]);
  syncExtra(rows);
  commitAddresses(rows);
  drawContact();
}

/* Reading. Empty fields are left out entirely rather than shown as blanks
   — a column of dashes is noise, and the Edit button is where you go to
   fill one in. */
/* "lat,lon" from an intake map pin, or '' for any other link. */
function metPoint(v){
  const m=/^https:\/\/maps\.apple\.com\/\?ll=(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)/.exec(String(v||''));
  return m ? m[1]+','+m[2] : '';
}
function viewFields(c){
  const rows=[];
  const row=(label,value,cls)=>rows.push(
    `<div class="vrow${cls?' '+cls:''}"><dt>${label}</dt><dd>${value}</dd></div>`);
  const list=v=>(Array.isArray(v)?v:[v]).filter(Boolean);

  let h='';
  /* The title under the name; the company is a row of its own, like the
     address and the number (asked for 2026-09-23: folded into "X at Y"
     under the name it read as part of the title, and looked to be
     visible only in edit mode). */
  if(c.job_title) h+=`<div class="vsub">${esc(c.job_title)}</div>`;
  if(c.company) row('Company', esc(c.company));
  if(c.location) row('Location', esc(c.location));

  /* One row for all of them, primary first, each saying what it is for.
     Two rows labelled Email and Also said which was primary and nothing
     about why a contact has three. */
  const addrs=addressRows(c).filter(r=>r.address);
  if(addrs.length) row('Email', addrs.map(r=>
    `<div><a href="mailto:${esc(r.address)}">${esc(r.address)}</a>${
      r.tag?` <span class="vtag">${esc(r.tag)}</span>`:''}</div>`).join(''),
    'multi');
  const phones=list(c.phone);
  if(phones.length) row('Phone', phones.map(v=>
    `<div><a href="tel:${esc(String(v).replace(/[^\d+]/g,''))}">${
      esc(v)}</a></div>`).join(''),'multi');
  /* The intake form's map pin is a button, not an address (asked for
     2026-09-28), and it opens Google Maps at the same point. */
  const links=list(c.links);
  const pins=links.map(metPoint).filter(Boolean);
  const rest=links.filter(v=>!metPoint(v));
  if(pins.length) row('Met', pins.map(p=>
    `<div><a class="btn metbtn" href="https://www.google.com/maps/search/?api=1&query=${
      encodeURIComponent(p)}" target="_blank" rel="noopener"
      title="Where the form was filled in, in Google Maps">Where we met</a></div>`).join(''),'multi');
  if(rest.length) row('Links', rest.map(v=>
    `<div><a href="${esc(v)}" target="_blank" rel="noopener">${
      esc(String(v).replace(/^https?:\/\//,''))}</a></div>`).join(''),'multi');

  const tags=[];
  if(c.discipline) tags.push(`<span class="vtag">${esc(discLabel(c.discipline))}</span>`);
  if(c.kind&&c.kind!=='unknown')
    tags.push(`<span class="vtag">${esc(c.kind)}</span>`);
  if(c.stage) tags.push(`<span class="vtag">${esc(c.stage)}</span>`);
  if(c.confirmed) tags.push('<span class="vtag on">confirmed</span>');
  if(tags.length) row('Filed', tags.join(''));

  /* The reminder is a control here rather than a line of text, and it is
     here rather than in the form. Setting a date on a person is an act,
     like Confirmed and like Remind me on a message — pressing Edit,
     scrolling to Filing and pressing Save was four steps for a date. It
     writes straight through: there is no Save button in this mode and
     there should not need to be one. */
  row('Reminder', `<div class="vrem">
    <input type="date" id="f_follow_up" value="${esc(c.follow_up||'')}"
      onclick="openPicker(this)"
      onchange="setContactReminder(this.value)">
    ${c.follow_up?`<button class="fixb"
      onclick="setContactReminder('')">Clear</button>`:''}
    <span class="at">${esc(reminderHint(c.follow_up))}</span>
  </div>`, 'multi');
  if(c.notes) row('Notes', linkifyNotes(c.notes),'multi');

  h += rows.length ? `<dl style="margin:0">${rows.join('')}</dl>`
    : '<div class="vempty">Nothing recorded yet beyond the name. '
      + 'Press Edit to fill it in.</div>';

  /* Candidate addresses are an edit, so the button lives in edit mode; say
     they are there rather than hiding the fact. */
  const cands=openCandidates(c).length;
  if(cands && !c.email)
    h+=`<div class="vempty">${cands} candidate
      ${cands===1?'address':'addresses'} waiting — press Edit to accept one.
      </div>`;
  return h;
}

function drawContact(){
  const base=byId[current];
  if(!base) return;
  const isNew=current===NEW_ID;
  document.getElementById('dBack').style.display='none';
  if(panelMode==='opp' && !isNew){ drawOppPanel(); return; }
  const c=isNew?base:merged(base);
  document.getElementById('dTitle').textContent =
    isNew ? 'New contact' : contactLabel(c);

  const listField=(k,label,hint,extra)=>field(k,label,
    (Array.isArray(c[k])?c[k].join(', '):c[k]),hint,null,extra);

  let html='';

  /* The stored fields first — address, phone, links, how they are filed.
     That is what the panel is for and what you came to read or change.
     The profile and the chat go under them: both are derived, one of them
     by a model, and neither should push the contact's own details down
     the panel. (They sat above the fields until 2026-08-21.) */
  html += (panelMode==='edit'||isNew) ? editFields(c,isNew,listField)
                                      : viewFields(c);

  if(!isNew && panelMode!=='edit') html+=oppsBlock(c);
  if(!isNew) html+=profileBlock(c);
  if(!isNew && c.whatsapp) html+=chatBlock(c);


  const cands=openCandidates(c);
  if(cands.length && (panelMode==='edit'||isNew)){
    html+=`<div class="ro"><b>${cands.length} candidate
      ${cands.length===1?'address':'addresses'}</b>
      <p style="margin:4px 0 10px;font-size:13px">Accepting one sets the primary
      address. Nothing is sent, and the archive is unchanged.</p>`;
    cands.forEach(k=>{
      const span=(k.first_seen||k.last_seen)
        ? `${(k.first_seen||'?').slice(0,10)} → ${(k.last_seen||'?').slice(0,10)}` : '';
      html+=`<div class="cand">
        <div class="ce">${esc(k.email)}</div>
        <div style="color:var(--muted)">${esc([k.confidence,
          k.message_count?k.message_count+' msgs':'',span]
          .filter(Boolean).join(' · '))}</div>
        ${(k.evidence||[]).length?`<div style="color:var(--muted);margin-top:3px">${
          esc(k.evidence.join(' / '))}</div>`:''}
        <button onclick="acceptCandidate('${esc(k.email)}')">Use this address</button>
        <button class="cdrop" title="Not this person. Takes the card away
          and, when you apply, takes it out of the store."
          onclick="rejectCandidate('${esc(k.email)}')">Not them</button>
      </div>`;
    });
    html+='</div>';
  }

  /* Meetings are read-only: they are a fact from the calendar, not an
     opinion to edit. `matched_via` is shown because a candidate-tier
     match means the address was a guess the meeting corroborates, not a
     certainty — the distinction survives here even though the digest
     stopped hedging. */
  const mt=c.meetings;
  if(mt){
    const via={resolved:'known address',candidate:'corroborates a candidate address',
               new:'from the calendar'}[mt.matched_via]||mt.matched_via;
    html+=`<div class="ro"><b>${mt.count} Calendly
      ${mt.count===1?'meeting':'meetings'}</b>
      <dl style="margin-top:8px">
        <dt>first</dt><dd>${esc(mt.first)}</dd>
        <dt>last</dt><dd>${esc(mt.last)}</dd>
        <dt>matched</dt><dd>${esc(via)}</dd>
        ${mt.cancelled?`<dt>cancelled</dt><dd>${mt.cancelled}</dd>`:''}
      </dl>
      <div style="margin-top:9px;font-family:var(--font-mono);font-size:12px;
        line-height:1.9">${mt.dates.map(d=>esc(d)).join(' · ')}</div>
    </div>`;
  }

  /* A merge is reversible right up until apply_edits.py runs, so the panel
     says what was absorbed and offers the undo. */
  const mergedFrom=(c.merged_from||[]);
  if(mergedFrom.length){
    html+=`<div class="ro"><b>Merged from ${mergedFrom.length}
      ${mergedFrom.length===1?'record':'records'}</b>
      <p style="margin:4px 0 10px;font-size:13px">Their addresses, phone
      numbers, links and notes are all on this record. Nothing was written
      to contacts.json yet.</p>
      ${mergedFrom.map(id=>{
        const o=byId[id];
        return `<div class="cand"><div>${esc(o?contactLabel(o):id)}</div>
          <div class="ce">${esc((o&&o.email)||'no address')}</div></div>`;
      }).join('')}
      <button class="btn" onclick="unmerge('${esc(c.id)}')"
        style="margin-top:4px">Undo merge</button>
    </div>`;
  }

  if(!isNew && panelMode==='view') html=dupBlock(c)+html;

  /* A hand-added contact has no import to describe. */
  if(isNew || c._added){
    if(!isNew && panelMode==='view') html+=chatDropBlock(c);
    document.getElementById('dBody').innerHTML=html+contactDeleteBlock(c, isNew);
    updateDrawerState();
    return;
  }

  /* Opened from the board the panel is about the work, not the record:
     the import provenance and the chat drop are noise there (asked for
     2026-09-11). Both are one tab away on the CRM. */
  if(view==='pipeline'){
    document.getElementById('dBody').innerHTML=html+contactDeleteBlock(c, isNew);
    updateDrawerState();
    return;
  }

  const seen=(c.first_seen||c.last_seen)
    ? `${(c.first_seen||'?').slice(0,10)} → ${(c.last_seen||'?').slice(0,10)}` : '—';
  html+=`<div class="ro"><b>From the import</b>
    <dl style="margin-top:8px">
      <dt>id</dt><dd>${esc(c.id)}</dd>
      <dt>match</dt><dd>${esc(c.match_confidence||'none')}</dd>
      <dt>seen</dt><dd>${seen}</dd>
      <dt>messages</dt><dd>${c.message_count||0}</dd>
      <dt>alt addresses</dt><dd>${esc((c.alternate_emails||[]).join(', ')||'—')}</dd>
      <dt>sheet rows</dt><dd>${esc((c.source_rows||[])
        .map(s=>`${s.source_tab}:${s.source_row}`).join(', ')||'—')}</dd>
    </dl>`;
  if(PREFS.showEvidence && (c.match_evidence||[]).length)
    html+=`<div style="margin-top:9px">${esc(c.match_evidence.join(' / '))}</div>`;
  if((c.same_company_others||[]).length)
    html+=`<div style="margin-top:9px">Also at this company:
      ${c.same_company_others.map(o=>byId[o]
        ? `<a href="#" onclick="guardedOpen('${esc(o)}');return false;">${
            esc(contactLabel(merged(byId[o])))}</a>` : esc(o)).join(', ')}</div>`;
  html+='</div>';

  /* Last, and only in view mode. It is an action about something the
     contact does not have, so it goes below everything the contact does
     have; and in edit mode the panel is a form with unsaved work in it,
     which a rebuild and reload would take with it. */
  if(panelMode==='view') html+=chatDropBlock(c);

  document.getElementById('dBody').innerHTML=html+contactDeleteBlock(c, isNew);
  updateDrawerState();
}

/* Two values are the same field if they read the same. Objects are sorted
   before comparing because `email_tags` is rebuilt from the rows on every
   keystroke: a map with the same pairs in a different order is not a
   change, and treating it as one would leave the panel permanently
   claiming unsaved work. */
function isEmptyish(v){
  if(v==null || v==='') return true;
  if(Array.isArray(v)) return v.length===0;
  if(typeof v==='object') return Object.keys(v).length===0;
  return false;
}

function canon(v){
  if(Array.isArray(v)) return JSON.stringify(v);
  if(v && typeof v==='object')
    return JSON.stringify(Object.keys(v).sort().map(k=>[k,v[k]]));
  return null;
}

/* Does this value differ from the stored one? Structured values compare
   canonically; everything else compares as it reads, with the several
   flavours of empty treated as one. */
function sameField(original, stored){
  const structured=canon(original)!==null || canon(stored)!==null;
  return structured
    ? canon(original)===canon(stored)
      || (isEmptyish(original) && isEmptyish(stored))
    : (original||'')===(stored||'') || original===stored;
}

function edit(key,value){
  const base=byId[current];
  let stored=value;
  if(key==='phone'||key==='links')
    stored=String(value).split(',').map(s=>s.trim()).filter(Boolean);
  const same=sameField(base[key], stored) && !inFlight(current);
  if(same) delete draft[key]; else draft[key]=stored;
  const el=document.getElementById('f_'+key);
  if(el&&el.closest('.f')) el.closest('.f').classList.toggle('changed',!same);
  updateDrawerState();
}

const confirmLabel = on => on ? '&#10003; Confirmed' : 'Mark as confirmed';
const confirmHint  = on => on
  ? 'You have verified this contact. Press again to withdraw that.'
  : 'Press this once you have checked the person yourself. Never set by '
    + 'the matcher.';

/* The button carries its own state, so it redraws itself: edit() records
   the change and marks the field, and knows nothing about labels. Reading
   the state back off aria-pressed keeps one source of truth in the DOM. */
function toggleConfirmed(){
  const btn=document.getElementById('f_confirmed');
  const on=btn.getAttribute('aria-pressed')!=='true';
  edit('confirmed',on);
  btn.setAttribute('aria-pressed',on?'true':'false');
  btn.classList.toggle('on',on);
  btn.innerHTML=confirmLabel(on);
  const hint=document.getElementById('f_confirmed_hint');
  if(hint) hint.textContent=confirmHint(on);
}

/* Accepting a candidate promotes it; it does not replace what is there.
   The address that was primary is still an address this person uses, and
   losing it silently because a guess was accepted would be a bad trade. */
function acceptCandidate(address){
  const c=merged(byId[current])||{};
  const rows=addressRows(c).filter(r=>r.address
    && lower(r.address)!==lower(address));
  commitAddresses([{address:address, tag:(c.email_tags||{})[lower(address)]||''}]
    .concat(rows));
  drawContact();
}

/* Rejecting one. The matcher proposed an address and you are saying no,
   which is a fact about the contact and belongs on the contact — so it is
   an ordinary edit to the candidate list, folded into the store by
   apply_edits.py like every other one. Nothing else in the panel would
   have survived a rebuild.

   It writes through rather than waiting for Save: tidying a card is not
   something you want to have to remember to confirm, and it is undoable
   from the toast while you are still looking at it. */
function rejectCandidate(address){
  const id=current;
  const c=merged(byId[id]||{});
  const was=(c.candidates||[]).slice();
  const kept=was.filter(k=>lower(k.email)!==lower(address));
  if(kept.length===was.length) return;
  patchContact(id,{candidates:kept});
  delete draft.candidates;
  reindex(); drawContact(); renderCrm();
  notify('Candidate removed', address+'\nGone from '+contactLabel(c)
    + '. It leaves the store when you apply.',
    {kind:'ok', action:{label:'Undo', fn:t=>{
      dropToast(t);
      patchContact(id,{candidates:was});
      reindex(); drawContact(); renderCrm();
    }}});
}

function updateDrawerState(){
  const n=Object.keys(draft).length;
  const isNew=current===NEW_ID;
  const editing=panelMode==='edit'||isNew;
  const save=document.getElementById('dSave');
  const revert=document.getElementById('dRevert');
  const editBtn=document.getElementById('dEdit');

  /* Edit is the way into the form, so it is not offered while you are in
     it. A new contact has no view mode to go back to. */
  editBtn.style.display = editing ? 'none' : '';

  save.style.display   = editing ? '' : 'none';
  revert.style.display = editing ? '' : 'none';
  save.disabled = isNew ? false : n===0;
  save.textContent = isNew ? 'Create contact' : 'Save';
  revert.textContent = isNew ? 'Cancel'
    : (n ? 'Discard changes' : 'Revert to stored');

  document.getElementById('dState').textContent = isNew
    ? 'not created yet'
    : editing
      ? (n ? `${n} unsaved ${n===1?'change':'changes'}` : 'no changes yet')
      : (EDITS[current] && Object.keys(EDITS[current]).length ? 'saving…'
         : isEdited(byId[current]) ? 'edited locally, not yet applied'
                                   : 'stored');
}

/* ---- adding a contact by hand -----------------------------------------
   The drawer is reused rather than duplicated: a blank record is put in
   the index under a sentinel id, and Save turns it into a real one. Ids
   are prefixed `hand-` so provenance is obvious in the store and in any
   later diff.
   ---------------------------------------------------------------------- */
function blankContact(){
  return {id:NEW_ID, _added:true, display_name:'', job_title:'', email:'',
    alternate_emails:[], email_tags:{}, company:'', location:'', kind:'person',
    discipline:'', stage:'',
    follow_up:'',
    notes:'', phone:[], links:[], confirmed:false, confirmed_at:null,
    match_confidence:null, match_evidence:['added by hand'], candidates:[],
    first_seen:null, last_seen:null, message_count:0,
    same_company_others:[], source_rows:[], meetings:null};
}

function newContact(){
  guard(()=>{
    byId[NEW_ID]=blankContact();
    current=NEW_ID; draft={}; EXTRA_ADDR=0;
    panelMode='edit';      /* nothing to read yet */
    drawContact();
    openDrawer();
    const name=document.getElementById('f_display_name');
    if(name) name.focus();
  });
}

function hashId(text){
  let h=0;
  for(let i=0;i<text.length;i++){ h=(h*31 + text.charCodeAt(i))|0; }
  return Math.abs(h).toString(36).slice(0,6).padStart(6,'0');
}

function slugify(text){
  return String(text||'').toLowerCase()
    .normalize('NFKD').replace(/[̀-ͯ]/g,'')
    .replace(/[^a-z0-9]+/g,'-').replace(/^-|-$/g,'') || 'contact';
}

/* A hand-added contact from a set of fields: an id, a place in ADDED,
   and the index brought up to date. The panel's form and the new
   opportunity dialog both make one this way. The caller has checked
   there is a name or an address. */
function makeContact(fields){
  const c=Object.assign(blankContact(), fields);
  const label=String(c.display_name||'').trim()
    || String(c.email||'').split('@')[0];
  c.id='hand-'+slugify(label)+'-'
     +hashId(`${c.display_name}|${c.email}|${Date.now()}`);
  delete c.merged_from;
  ADDED.push(c);
  const ok=saveJson(ADD_KEY,ADDED);
  reindex();
  return {c, ok};
}

function createContact(){
  const fields=Object.assign({}, draft);
  notesToLinks(fields, {});
  if(!String(fields.display_name||'').trim() && !String(fields.email||'').trim()){
    askModal('Needs a name or an address',
      'A contact with neither cannot be told apart from any other. Fill in '
      + 'at least one.',[{label:'OK', safe:true}]);
    return;
  }
  const {c, ok}=makeContact(fields);
  delete byId[NEW_ID];
  current=c.id; draft={};
  panelMode='view';        /* there is something to read now */
  drawContact(); renderCrm();
  if(!ok) askModal('Could not save',
    'This browser refused to write to localStorage, so the new contact is '
    + 'in memory only and will be lost on reload.',[{label:'OK', safe:true}]);
}

/* A web address typed into the notes belongs in Links (asked for
   2026-09-28: "URLs added to the notes should become clickable and
   cut/pasted to links"). On save, each one moves: out of the notes, onto
   the end of the links, once. The rest of the note stays as typed. */
const NOTE_URL=/\b(?:https?:\/\/|www\.)[^\s<>"'()]+[^\s<>"'().,;:!?]/gi;
function notesToLinks(fields, base){
  if(typeof fields.notes!=='string') return;
  const found=fields.notes.match(NOTE_URL);
  if(!found) return;
  const urls=found.map(u=>/^www\./i.test(u)?'https://'+u:u);
  const had=Array.isArray(fields.links)?fields.links
    :(Array.isArray(base&&base.links)?base.links:[]);
  fields.links=uniq(had.concat(urls));
  fields.notes=fields.notes.replace(NOTE_URL,'')
    .replace(/[ \t]+\n/g,'\n').replace(/\n{3,}/g,'\n\n')
    .replace(/[ \t]{2,}/g,' ').trim();
}
/* Notes as shown: any address still in them (from before the move on
   save existed) is a link you can press. */
function linkifyNotes(text){
  return esc(text).replace(/\b(?:https?:\/\/|www\.)[^\s<>"'()]+[^\s<>"'().,;:!?]/gi,
    u=>`<a href="${/^www\./i.test(u)?'https://'+u:u}" target="_blank" rel="noopener">${u}</a>`)
    .replace(/\n/g,'<br>');
}

function saveContact(){
  if(panelMode==='opp'){ leaveOppEdit(); return; }
  if(current===NEW_ID){ createContact(); return; }
  if(!Object.keys(draft).length) return;
  notesToLinks(draft, merged(byId[current]));
  /* An added contact is stored whole, not as a diff against a build-time
     record that does not exist. */
  const existing=ADDED.find(c=>c.id===current);
  if(existing){
    Object.assign(existing, draft);
    const okAdd=saveJson(ADD_KEY,ADDED);
    reindex(); draft={}; panelMode='view'; drawContact(); renderCrm();
    if(!okAdd) askModal('Could not save',
      'This browser refused to write to localStorage.',
      [{label:'OK', safe:true}]);
    return;
  }
  EDITS[current]=Object.assign({}, EDITS[current]||{}, draft);
  const ok=saveJson(EDIT_KEY,EDITS);
  draft={};
  /* Saving is finishing, so the panel goes back to showing the contact
     rather than leaving you in a form you are done with. */
  panelMode='view';
  drawContact();
  renderCrm();
  if(!ok) notify('Could not save',
    'This browser refused to write to localStorage, so the change is in '
    + 'memory only and will be lost on reload.', {kind:'bad'});
}

function revertContact(){
  if(current===NEW_ID){          /* nothing was created; just walk away */
    draft={}; delete byId[NEW_ID]; closeContact(); return;
  }
  draft={};
  const added=ADDED.find(c=>c.id===current);
  if(added){
    /* A hand-added contact has no build-time version to revert to, so
       reverting means removing it. Asked, because it is a deletion. */
    askModal('Remove this contact?',
      `<b>${esc(contactLabel(merged(added)))}</b> was added by hand, so `
      + `there is no stored version to revert to. Reverting removes it.`,
      [{label:'Remove', cls:'danger', fn:()=>{
          ADDED=ADDED.filter(c=>c.id!==current);
          saveJson(ADD_KEY,ADDED);
          reindex(); closeContact();
        }},
       {label:'Keep it', safe:true}]);
    return;
  }
  delete EDITS[current];
  saveJson(EDIT_KEY,EDITS);
  panelMode='view';
  drawContact();
  renderCrm();
}

function closeContact(){
  current=null; draft={}; panelMode='view'; OPP_FOCUS=null; OPP_EDIT=false;
  document.getElementById('drawer').classList.remove('on');
  document.getElementById('scrim').classList.remove('on');
  document.body.classList.remove('docked');
  renderCrm();
}

/* ---- modal ------------------------------------------------------------
   Generic: a title, a line of body text, and a list of buttons. Used for
   the unsaved-changes guard and for delete confirmation, both of which
   destroy work if answered carelessly, so neither is a bare yes/no.
   ---------------------------------------------------------------------- */
let modalActions=[];

function askModal(title, body, actions, choices, opts){
  modalActions=actions;
  document.getElementById('modal').classList.toggle('wide',
    !!(opts && opts.wide));
  document.getElementById('modal').classList.toggle('roomy',
    !!(opts && opts.roomy));
  document.getElementById('mTitle').textContent=title;
  document.getElementById('mBody').innerHTML=body
    + (choices ? `<div class="choices">` + choices.map((c,i)=>
        `<label class="choice"><input type="radio" name="mchoice"
           value="${esc(c.value)}"${i===0?' checked':''}>
         <span>${c.label}</span></label>`).join('') + `</div>` : '');
  document.getElementById('mFoot').innerHTML=actions.map((a,i)=>
    `<button class="btn ${a.cls||''}" onclick="modalPick(${i})">${esc(a.label)}</button>`
  ).join('');
  document.getElementById('mscrim').classList.add('on');
  document.getElementById('modal').classList.add('on');
  /* Focus the safest option, so a stray Enter cannot destroy anything. */
  const safe=actions.findIndex(a=>a.safe);
  const buttons=document.getElementById('mFoot').children;
  if(buttons[safe>-1?safe:actions.length-1])
    buttons[safe>-1?safe:actions.length-1].focus();
}

function closeModal(){
  document.getElementById('mscrim').classList.remove('on');
  document.getElementById('modal').classList.remove('on');
  modalActions=[];
}

function modalPick(i){
  const action=modalActions[i];
  const chosen=document.querySelector('input[name=mchoice]:checked');
  const value=chosen?chosen.value:null;
  closeModal();
  if(action && action.fn) action.fn(value);
}

/* ---- unsaved-changes guard --------------------------------------------
   Every path that would throw away a draft goes through here: the close
   button, the scrim, Escape, and opening a different contact. Losing typed
   work silently is the one failure a reader cannot undo, because the draft
   was never written anywhere.
   ---------------------------------------------------------------------- */
function guard(proceed){
  const n=Object.keys(draft).length;
  if(!n){ proceed(); return; }

  /* A half-filled new contact is the one case still worth asking about.
     Everywhere else closing saves, because the edit is reversible: it
     goes to localStorage, Revert undoes it, and contacts.json is not
     touched until apply_edits.py runs. A record that does not exist yet
     has none of that — there is nothing to revert to and no row to find
     it in again, so creating one from an abandoned draft would be the
     surprising outcome, not the safe one. */
  if(current===NEW_ID){
    askModal('This contact has not been created',
      `You have filled in <b>${n} field${n===1?'':'s'}</b> but not pressed `
      + `<b>Create contact</b>. Closing now discards them.`,
      [{label:'Create it', cls:'primary', fn:()=>{ createContact(); proceed(); }},
       {label:'Discard', cls:'danger', fn:()=>{ draft={}; proceed(); }},
       {label:'Keep editing', safe:true}]);
    return;
  }

  saveContact();
  proceed();
}

function guardedClose(){ guard(closeContact); }

/* Clicking away saves and closes (asked for 2026-10-13), docked or not —
   the scrim only ever covered the CRM tab. A click that opens something
   else in the panel (another card, a name) is not "away": the state is
   compared after the page's own handlers have run, and only a click that
   left the same thing open closes it. Dialogs and toasts are not away
   either, and nor is a text selection that started inside the panel.
   The field being typed in is blurred first, so its change event — which
   is what saves an opp field — fires before the panel goes. */
let awayFrom=null;
document.addEventListener('pointerdown', e=>{
  const drawer=document.getElementById('drawer');
  awayFrom=null;
  if(!drawer.classList.contains('on')) return;
  if(e.target.closest('#drawer, #modal, #mscrim, #toasts, #scrim')) return;
  awayFrom={current, opp:OPP_FOCUS, mode:panelMode};
}, true);
document.addEventListener('click', ()=>{
  const was=awayFrom; awayFrom=null;
  if(!was) return;
  setTimeout(()=>{
    const drawer=document.getElementById('drawer');
    if(!drawer.classList.contains('on')) return;
    if(document.getElementById('modal').classList.contains('on')) return;
    if(current!==was.current || OPP_FOCUS!==was.opp) return;
    const f=document.activeElement;
    if(f && drawer.contains(f)) f.blur();
    guardedClose();
  }, 0);
});

function guardedOpen(id){
  if(id===current){ return; }
  guard(()=>openContact(id));
}

/* A reload still discards the draft — it only ever lived in memory. Only
   worth interrupting for a contact that was never created; an edit to an
   existing one is saved by closing, which is the ordinary way out. */
window.addEventListener('beforeunload', e=>{
  if(current===NEW_ID && Object.keys(draft).length){
    e.preventDefault(); e.returnValue='';
  }
});

document.addEventListener('keydown',e=>{
  if(e.key!=='Escape') return;
  if(document.getElementById('modal').classList.contains('on')){
    /* Escape out of the dialog picks the safe option, never a destructive
       one. */
    const safe=modalActions.findIndex(a=>a.safe);
    modalPick(safe>-1?safe:modalActions.length-1);
    return;
  }
  if(!current) return;
  /* One step at a time: Escape out of the form first, out of the panel
     second. Closing straight from the form would throw away the reading
     position along with it. */
  if(panelMode==='edit' && current!==NEW_ID) guard(leaveEdit);
  else guardedClose();
});

/* e to edit, from the keyboard, when the panel is showing a contact and
   the focus is not in a box where "e" is a letter. */
document.addEventListener('keydown',e=>{
  if(e.key!=='e'||e.metaKey||e.ctrlKey||e.altKey) return;
  if(!current||panelMode==='edit') return;
  const t=e.target.tagName;
  if(t==='INPUT'||t==='TEXTAREA'||t==='SELECT'||e.target.isContentEditable) return;
  e.preventDefault();
  enterEdit();
});

/* ---- dropping a chat export on the open contact ------------------------

   The folder import answers "index everything and tell me where it went".
   This answers the other question, which is the one asked far more often:
   here is this person, here is their chat, attach it. The export still
   ends up in the same folder and goes through the same import, merge and
   build — the drop replaces copying it there by hand and then finding it
   again in a review list, not the pipeline underneath.
   ---------------------------------------------------------------------- */

/* A file dropped anywhere else would navigate this tab to it, and the CRM
   holds unsaved edits that a navigation throws away. So the window eats
   every drop it is not meant to have. */
window.addEventListener('dragover', e=>{
  if(hasFiles(e)) e.preventDefault();
});
window.addEventListener('drop', e=>{
  if(hasFiles(e)) e.preventDefault();
});

function hasFiles(e){
  const t=e.dataTransfer && e.dataTransfer.types;
  return !!t && Array.prototype.indexOf.call(t,'Files')!==-1;
}

/* dragenter/dragleave fire for every child element the cursor crosses, so
   the highlight flickers unless entries are counted rather than toggled. */
let dragDepth=0;

function drawerDragging(on){
  document.getElementById('drawer').classList.toggle('dropping', on);
  if(!on) dragDepth=0;
}

(function wireDrawerDrop(){
  const drawer=document.getElementById('drawer');
  drawer.addEventListener('dragenter', e=>{
    if(!hasFiles(e)||!(dropTarget()||oppDropTarget())) return;
    e.preventDefault(); dragDepth++; drawerDragging(true);
  });
  drawer.addEventListener('dragover', e=>{
    if(!hasFiles(e)||!(dropTarget()||oppDropTarget())) return;
    e.preventDefault();
    e.dataTransfer.dropEffect='copy';
  });
  drawer.addEventListener('dragleave', e=>{
    if(!hasFiles(e)) return;
    if(--dragDepth<=0) drawerDragging(false);
  });
  drawer.addEventListener('drop', e=>{
    if(!hasFiles(e)) return;
    e.preventDefault(); e.stopPropagation();
    drawerDragging(false);
    /* With an opp open the drop is a file for it — a proposal, a deck —
       and every file dropped goes on; the chat export is the contact
       card's business. */
    const opp=oppDropTarget();
    if(opp){
      [...(e.dataTransfer.files||[])].forEach(f=>attachFile(opp,{files:[f],value:''}));
      return;
    }
    const target=dropTarget();
    if(!target) return;
    takeChat((e.dataTransfer.files||[])[0], target);
  });
})();

function oppDropTarget(){
  return (panelMode==='opp' && OPP_FOCUS && oppById(OPP_FOCUS)) ? OPP_FOCUS : null;
}

/* Which contact a drop would land on, or null if a drop makes no sense
   right now. Edit mode is deliberately excluded: the panel is a form with
   unsaved work in it, and attaching a chat rebuilds the page and reloads. */
function dropTarget(){
  if(!current || current===NEW_ID || panelMode!=='view') return null;
  return current;
}

function pickedChat(input){
  const file=(input.files||[])[0];
  input.value='';                 /* so the same file can be picked twice */
  const target=dropTarget();
  if(file && target) takeChat(file, target);
}

/* One export, checked here for the things the page can see before a byte
   is sent. The endpoint checks it properly — this only saves a pointless
   round trip and gives a faster, more specific answer. */
function takeChat(file, id){
  if(!file) return;
  if(!/\.zip$/i.test(file.name)){
    askModal('Not a chat export',
      `<b>${esc(file.name)}</b> is not a .zip. A WhatsApp export is the
       .zip that "Export chat" produces — attach it whole, without
       unpacking it.`,
      [{label:'OK', safe:true}]);
    return;
  }
  if(file.size>MAX_DROP_MB*1024*1024){
    askModal('That export is too big',
      `<b>${esc(file.name)}</b> is ${Math.round(file.size/1048576)} MB and the
       limit is ${MAX_DROP_MB} MB. Exporting the chat
       <b>without media</b> gives a file a fraction of the size, and the
       CRM reads nothing but the transcript anyway.`,
      [{label:'OK', safe:true}]);
    return;
  }

  const contact=byId[id];
  const existing=contact && merged(contact).whatsapp;
  if(existing){
    /* A contact holds one chat block. merge_whatsapp.py keeps the longer
       conversation and sends the other back for reassignment, so this is
       not destructive — but it is not what someone expects either, and
       finding out afterwards is the failure the review path exists for. */
    askModal('This contact already has a chat',
      `<b>${esc(contactLabel(merged(contact)))}</b> is already attached to
       <code class="path">${esc(existing.file)}</code>
       (${existing.messages} messages).
       <div class="hint">A contact holds one chat block. Both exports stay
       on disk and the longer conversation wins; the other is listed for
       you to point at someone else.</div>`,
      [{label:'Attach it anyway', cls:'primary',
        fn:()=>sendChat(file, id)},
       {label:'Cancel', safe:true}]);
    return;
  }
  sendChat(file, id);
}

function sendChat(file, id){
  const box=document.getElementById('chatDrop');
  if(box) box.innerHTML=`<b>Attaching ${esc(file.name)}…</b>
    Filing the export, re-running the import and rebuilding the page.`;

  readAsBase64(file)
    .then(b64=>{
      const record=ADDED.find(c=>c.id===id);
      return fetch(DROP_URL,{
        method:'POST', cache:'no-store',
        headers:{'Content-Type':'application/json'},
        body:JSON.stringify({contact:id, filename:file.name, zip_base64:b64,
                             record:record?stripLocal(record):undefined}),
      }).then(r=>r.json().then(d=>{
        if(!r.ok || !d.ok) throw new Error(d.error||'the endpoint refused it');
        return d;
      }));
    })
    .then(d=>{
      REVIEW=d.review||[];
      if(finishCreated(d.created)) return;
      chatAttached(d, id);
    })
    .catch(exc=>{
      if(box) drawContact();
      askModal('Could not attach it',
        esc(String(exc.message||exc)) + '<div class="hint">Nothing was '
        + 'changed. If nothing answered at all, check that '
        + '<code class="path">serve.py</code> is running.</div>',
        [{label:'OK', safe:true}]);
    });
}

/* Say what was actually read, not that it worked. A drop on the wrong
   contact looks exactly like a drop on the right one until someone reads
   the participants back. */
function chatAttached(d, id){
  const w=d.dropped||{};
  /* Whichever way this modal is dismissed, a reload from here should come
     back to this contact with the panel open and ready to edit — the
     export just told us something about them, and filling the rest in is
     what you are about to do. */
  resumeAfterReload(id, 'edit');
  const landed=(REVIEW||[]).find(c=>c.file===w.file);
  const settled=landed && landed.settled
                && (landed.contact_ids||[])[0]===id;
  const who=(w.participants||[]).join(', ');

  /* Plain lines rather than a <dl>: the panel's definition-list styling is
     scoped to the drawer, and the same markup in a modal comes out as an
     unstyled stack. */
  askModal(settled?'Chat attached':'Filed, but not attached',
    `<b>${esc(w.file||'the export')}</b><br>
     ${w.messages==null?'?':w.messages} messages ·
     ${esc(w.first||'?')} → ${esc(w.last||'?')}<br>
     ${w.is_group?'between':'with'} <b>${esc(who||'—')}</b><br>
     attached to <b>${esc(contactLabel(merged(byId[id]||{})))}</b>`
    + (w.dates_unambiguous===false
       ? `<div class="hint" style="margin-top:8px">Dates were read as
          day/month. Nothing in this export proved the order, so if it came
          from a US-locale phone every date above is wrong.</div>` : '')
    + (w.is_group
       ? `<div class="hint" style="margin-top:8px">This is a group chat —
          its cadence describes the group, not this person.</div>` : '')
    + (settled
       ? `<div class="hint" style="margin-top:8px">The page was rebuilt.
          <b>Reload</b> to see it on the contact.</div>`
       : `<div class="hint" style="margin-top:8px">The export is filed and
          assigned, but the import did not settle it on this contact —
          check where it went.</div>`),
    settled
      ? (fillable(merged(byId[id]||{}), w,
                  merged(byId[id]||{}).profile).length
          /* The export just told us who this is. Offering it now, while
             the reader is looking at the answer, beats making them find
             the same button again after the reload. */
          ? [{label:'Fill in details', cls:'primary',
              fn:()=>offerFill(id, w, {then:()=>location.reload()})},
             {label:'Reload', fn:()=>location.reload()},
             {label:'Later', safe:true}]
          : [{label:'Reload', cls:'primary', fn:()=>location.reload()},
             {label:'Later', safe:true}])
      : [{label:'Check the matches', cls:'primary', fn:showReview},
         {label:'Later', safe:true}]);
}

/* FileReader rather than fetch+arrayBuffer+btoa: btoa over a big binary
   string is where this falls over, and readAsDataURL hands back base64
   the browser encoded natively. */
function readAsBase64(file){
  return new Promise((resolve,reject)=>{
    const reader=new FileReader();
    reader.onerror=()=>reject(new Error('could not read that file'));
    reader.onload=()=>{
      const url=String(reader.result||'');
      const comma=url.indexOf(',');
      if(comma<0){ reject(new Error('could not read that file')); return; }
      resolve(url.slice(comma+1));
    };
    reader.readAsDataURL(file);
  });
}

/* ---- coming back to where you were ------------------------------------

   Attaching a chat rebuilds the page, so the only way to see it is a
   reload — and a reload puts you on the Digest, three clicks from the
   person you were working on. This carries the panel across it.

   A marker in localStorage rather than the URL: the page is opened as a
   file:// and a query string on it is both ugly and sticky, and this is
   meant to survive exactly one reload. It is cleared as soon as it is
   read, and ignored if it is stale, so a reload days later does not
   reopen a panel out of nowhere.
   ---------------------------------------------------------------------- */
const RESUME_KEY='mailroom.resume.v1';
const RESUME_MAX_AGE=5*60*1000;

function resumeAfterReload(id, mode){
  saveJson(RESUME_KEY,{id:id, mode:mode||'view', at:Date.now()});
}

function resumePanel(){
  const want=loadJson(RESUME_KEY,null);
  try{ localStorage.removeItem(RESUME_KEY); }catch(e){}
  if(!want||!want.id) return;
  if(!want.at || Date.now()-want.at > RESUME_MAX_AGE) return;
  if(!byId[want.id]) return;      /* merged away, or a different build */
  if(view!=='crm') show('crm');
  openContact(want.id);
  if(want.mode==='edit') enterEdit();
}

/* ---- export ---- */
function exportEdits(){
  const n=Object.keys(EDITS).length + DELETED.size
        + ADDED.length + MERGES.length;
  if(!n){ askModal('Nothing to export',
    'No local edits or deletions are stored in this browser.',
    [{label:'OK', safe:true}]); return; }
  const blob=new Blob([JSON.stringify(
    {version:1,exported_at:new Date().toISOString(),
     edits:EDITS,deleted:[...DELETED],
     added:ADDED,merges:MERGES},null,2)],
    {type:'application/json'});
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download='mailroom-edits.json';
  document.body.appendChild(a); a.click(); a.remove();
}
function clearEdits(){
  const n=Object.keys(EDITS).length, d=DELETED.size;
  if(!n && !d && !ADDED.length && !MERGES.length){ askModal('Nothing to discard',
    'This browser holds no local edits.',[{label:'OK', safe:true}]); return; }
  askModal('Discard all local changes?',
    `<b>${n} edited</b>, <b>${ADDED.length} added by hand</b>, `
    + `<b>${MERGES.length} merge${MERGES.length===1?'':'s'}</b> and `
    + `<b>${d} deletion${d===1?'':'s'}</b> will be thrown away. `
    + `contacts.json is untouched either way.`,
    [{label:'Discard all', cls:'danger', fn:()=>{
        EDITS={}; DELETED=new Set(); ADDED=[]; MERGES=[];
        saveJson(EDIT_KEY,EDITS); saveJson(DEL_KEY,[]);
        saveJson(ADD_KEY,ADDED); saveJson(MERGE_KEY,MERGES);
        reindex(); renderCrm(); renderSettings();
      }},
     {label:'Cancel', safe:true}]);
}
const IMPORT_URL='http://127.0.0.1:8765/crm/import-chats';
const LINK_URL='http://127.0.0.1:8765/crm/link-chat';
const DROP_URL='http://127.0.0.1:8765/crm/drop-chat';

/* Re-runs the import, merge and page build on the machine. The page shows
   what each step said rather than a bare tick: the merge routinely
   declines a chat it cannot safely attribute, and that is worth reading. */
/* ---- chat import review ------------------------------------------------
   The matcher works from an export filename, so every match it makes is a
   guess — a good one usually, and occasionally "Martin Michaelis" landing
   on "Martin Cowork". This shows what it decided for every chat, not just
   the ones it gave up on, and lets any of them be pointed somewhere else.

   An assignment is written to whatsapp_links.json by the endpoint and
   outranks the heuristics from then on, so it survives the next import
   rather than being re-guessed.
   ------------------------------------------------------------------------ */
let REVIEW=[];
/* Choices made in the dropdowns but not yet sent, keyed by export filename.
   The per-row Assign button applies one immediately; Confirm applies every
   staged choice at once. Both paths end in the same sendLink(). */
let STAGED={};

/* contactLabel() falls back to "(unnamed contact)", which is fine on a row
   that also shows the address and useless in a dropdown of 250 where a
   hundred of them would read the same. Anything that identifies the person
   is better than a placeholder repeated. */
function pickerLabel(c){
  const head=c.display_name || c.company || c.email || c.id;
  const tail=[c.company, c.email].filter(v=>v && v!==head)[0];
  return tail ? `${head} · ${tail}` : head;
}

function contactOptions(selected){
  const gone=absorbed();
  const list=baseContacts().map(merged)
    .filter(c=>!DELETED.has(c.id) && !gone.has(c.id))
    .sort((a,b)=>pickerLabel(a).toLowerCase()
      .localeCompare(pickerLabel(b).toLowerCase()));
  return `<option value="">— pick a contact —</option>`
    + list.map(c=>`<option value="${esc(c.id)}"${c.id===selected?' selected':''}
        >${esc(pickerLabel(c))}${c._added?'  (added here)':''}</option>`)
      .join('');
}

function reviewBody(){
  const open=REVIEW.filter(c=>!c.settled);
  /* Indexed, not keyed by filename: "WhatsApp Chat - Daniele dell'Erba.zip"
     is a real export here, and an apostrophe inside an inline onclick ends
     the string early. esc() escapes markup, not JavaScript. */
  const rows=c=>{
    const i=REVIEW.indexOf(c);
    /* An id the page knows but contacts.json does not: a contact added in
       this browser. The link is stored either way, but nothing can attach
       to it until the edits are exported and applied, so say so here
       rather than letting it look like it worked. */
    const pending=c.matched_how==='assigned, contact not saved yet';
    const label=c.contact_labels[0];
    const staged=STAGED[c.file];
    return `<div class="ch${staged?' staged':(c.settled?'':' open')}">
      <div class="ct">${esc(c.title)}</div>
      <div class="cm">${c.messages} messages · ${esc((c.first||'').slice(0,10))}
        → ${esc((c.last||'').slice(0,10))} · ${label
          ? `<b>${esc(label)}</b> (${esc(c.matched_how)})`
          : `<i>${esc(c.matched_how||'no match')}</i>`}</div>
      <div class="pickrow">
        <select id="lk_${i}" onchange="stageChat(${i},this.value)">${
          contactOptions(STAGED[c.file]||c.assigned_to||c.contact_ids[0]||'')
        }</select>
        <button class="btn" onclick="linkChat(${i})">Assign</button>
      </div>
      ${staged?`<div class="staged-note">Will be assigned to
        <b>${esc(pickerLabel(byId[staged]||{id:staged}))}</b> when you
        confirm.</div>`:''}
      ${pending?`<div class="note">Assigned to a contact that is still only
        in this browser. Export your edits and run
        <code class="path">apply_edits.py</code>, then import again and it
        will attach.</div>`:''}</div>`;
  };
  return `<p>${REVIEW.length} chat${REVIEW.length===1?'':'s'} indexed.
    ${open.length
      ? `<b>${open.length} could not be matched to one contact.</b> Pick the
         right person below — the choice is remembered.`
      : `Every chat matched a single contact. Check them anyway: the matcher
         only ever sees the export's filename.`}</p>
    <div class="rev">${open.map(rows).join('')}
      ${REVIEW.filter(c=>c.settled).map(rows).join('')}</div>`;
}

function showReview(){
  document.getElementById('modal').classList.add('wide');
  askModal('Which contact does each chat belong to?', reviewBody(), []);
  renderReviewFoot();
}

function stageChat(i,value){
  const chat=REVIEW[i];
  if(!chat) return;
  const current=chat.assigned_to||chat.contact_ids[0]||'';
  if(!value || value===current) delete STAGED[chat.file];
  else STAGED[chat.file]=value;
  redrawReview();
}

/* Re-render in place rather than reopening: askModal would reset the
   scroll position, and the list is long enough that jumping to the top
   after every choice makes staging several of them unusable. */
function redrawReview(){
  const box=document.querySelector('.rev');
  const top=box?box.scrollTop:0;
  document.getElementById('mBody').innerHTML=reviewBody();
  const again=document.querySelector('.rev');
  if(again) again.scrollTop=top;
  renderReviewFoot();
}

function renderReviewFoot(){
  const n=Object.keys(STAGED).length;
  modalActions=[
    ...(n?[{label:`Confirm ${n} assignment${n===1?'':'s'}`, cls:'primary',
           fn:()=>applyStaged(false)}]:[]),
    {label:'Reload the page', cls:n?'':'primary', fn:()=>location.reload()},
    /* Done applies anything staged rather than dropping it. Leaving by the
       obvious exit and losing the choices you just made is the failure this
       whole panel exists to stop. It says so on the button, because Escape
       picks this one. */
    {label:n?`Done — assign ${n}`:'Done', safe:true,
     fn:()=>n?applyStaged(true):closeReview()},
  ];
  document.getElementById('mFoot').innerHTML=modalActions.map((a,i)=>
    `<button class="btn ${a.cls||''}" onclick="modalPick(${i})">${esc(a.label)}</button>`
  ).join('');
}

function closeReview(){
  STAGED={};
  document.getElementById('modal').classList.remove('wide');
}

/* One assignment. Carries the whole record when the contact was added in
   this browser, because contacts.json has never seen it and the endpoint
   cannot attach a chat to a contact that is not there. */
function sendLink(file,id){
  const record=ADDED.find(c=>c.id===id);
  return fetch(LINK_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({file:file, contact:id,
      record:record?stripLocal(record):undefined}),
  }).then(r=>r.json().then(d=>{
    if(!r.ok || !d.ok) throw new Error(d.error||'the endpoint refused it');
    return d;
  }));
}

/* Page-only bookkeeping never goes to the store. */
function stripLocal(record){
  const out={};
  Object.keys(record).forEach(k=>{ if(k[0]!=='_') out[k]=record[k]; });
  return out;
}

function applyStaged(andClose){
  const jobs=Object.keys(STAGED).map(f=>[f,STAGED[f]]);
  if(!jobs.length){ if(andClose) closeReview(); return; }
  askModal('Assigning…', `Applying ${jobs.length} assignment${
    jobs.length===1?'':'s'}. Each one re-runs the import.`, []);
  /* Sequential, not parallel: every assignment re-runs the import, merge
     and page build, and two of those writing whatsapp.json at once is a
     race with a corrupted index at the end of it. */
  (async()=>{
    let last=null, created=[];
    for(const [file,id] of jobs){
      try{
        last=await sendLink(file,id);
        created=created.concat(last.created||[]);
      }
      catch(exc){
        STAGED={};
        askModal('Could not assign it', esc(String(exc.message||exc)),
          [{label:'OK', safe:true, fn:()=>{ REVIEW=(last&&last.review)||REVIEW;
                                            showReview(); }}]);
        return;
      }
    }
    STAGED={};
    REVIEW=(last&&last.review)||REVIEW;
    if(finishCreated(created)) return;
    if(andClose){ closeReview(); closeModal(); renderCrm(); }
    else showReview();
  })();
}

/* A contact the endpoint had to create is now in contacts.json and in this
   browser's added list, which is one contact too many. The page was rebuilt
   on the way, so reloading picks up the stored record and pruneAdded()
   drops the local one. Doing it here rather than leaving it to the reader
   means the duplicate never appears at all. */
function finishCreated(created){
  if(!created || !created.length) return false;
  ADDED=ADDED.filter(c=>created.indexOf(c.id)===-1);
  saveJson(ADD_KEY,ADDED);
  askModal(`${created.length===1?'Contact':'Contacts'} saved`,
    `${created.length===1?'It was':'They were'} only in this browser, so `
    + `${created.length===1?'it has':'they have'} been written to `
    + `<code class="path">contacts.json</code> and the chat attached. `
    + `Reloading to pick up the stored version.`,
    [{label:'Reload', cls:'primary', fn:()=>location.reload()}]);
  setTimeout(()=>location.reload(), 1400);
  return true;
}

function linkChat(i){
  const chat=REVIEW[i];
  const sel=document.getElementById('lk_'+i);
  if(!chat || !sel || !sel.value) return;
  sel.disabled=true;
  sendLink(chat.file, sel.value)
    .then(d=>{
      delete STAGED[chat.file];
      REVIEW=d.review||[];
      if(finishCreated(d.created)) return;
      showReview();
    })
    .catch(exc=>{
      sel.disabled=false;
      askModal('Could not assign it',
        esc(String(exc.message||exc)) + '<div class="hint">If nothing '
        + 'answered at all, check that <code class="path">serve.py</code> '
        + 'is running.</div>',
        [{label:'OK', safe:true, fn:showReview}]);
    });
}

function importChats(){
  const button=document.getElementById('impBtn');
  if(button){ button.disabled=true; button.textContent='Importing…'; }
  fetch(IMPORT_URL,{cache:'no-store'})
    .then(r=>r.json())
    .then(d=>{
      const lines=(d.steps||[]).map(st=>{
        const head=(st.output||'').split('\n').filter(x=>x.trim());
        return `<b>${esc(st.step)}</b> ${st.ok?'ok':'FAILED'}`
          + (head.length?`<div class="hint">${esc(head.slice(0,6).join(' · '))}</div>`:'')
          + (st.error?`<div class="hint">${esc(st.error)}</div>`:'');
      }).join('<br>');
      if(!d.ok){
        askModal('Import failed', lines, [{label:'OK', safe:true}]);
        return;
      }
      REVIEW=d.review||[];
      const open=REVIEW.filter(c=>!c.settled).length;
      askModal('Chats imported',
        lines + '<br><br>' + (open
          ? `<b>${open} chat${open===1?'':'s'} did not match a single `
            + `contact.</b> Check where each one went before reloading.`
          : 'Every chat matched a single contact.')
        + ' The page was rebuilt; <b>reload</b> to see the new data.',
        [{label:'Check the matches', cls:'primary', fn:showReview},
         {label:'Reload', fn:()=>location.reload()},
         {label:'Later', safe:true}]);
    })
    .catch(()=>{
      askModal('No local endpoint',
        'Nothing answered on 127.0.0.1:8765. Start it with '
        + '<code class="path">./venv/bin/python serve.py</code> and try again.',
        [{label:'OK', safe:true}]);
    })
    .finally(()=>{
      if(button){ button.disabled=false;
        button.textContent='Import chats from the folder'; }
    });
}

function setPref(key,value){
  PREFS[key]=value; saveJson(PREF_KEY,PREFS);
  document.body.style.setProperty('--row-pad',
    PREFS.density==='compact'?'8px':'15px');
  if(key==='appearance') applyAppearance();
  if(key==='showHandled') render(); else renderSettings();
}

/* ---- settings ----------------------------------------------------------

   Thirteen cards down one column, and the only way to find a control was
   to remember roughly how far down it lived. So: the list of everything
   on the left, one line each with the number that says whether it wants
   looking at, and the bodies folded on the right.

   Two gestures, and they are deliberately different. A heading folds its
   own section and leaves the rest alone, for when you want two things
   open side by side. A line in the list on the left is "take me there" —
   it opens that one and folds the others, so the overview comes back
   rather than turning into the same long column by the fourth click.

   Which sections are open is a preference like any other, kept in
   PREFS.settingsOpen. Nothing is open the first time: the point of the
   list is being able to see the whole of Settings at once.

   `sec`/`expanded`, never `open` — a class name a browser extension also
   styles is an hour of debugging a rule that is not there. The digest
   card is `expanded` for the same reason. */

function settingsSections(){
  const s=DATA.stats, m=s.contacts||{}, f=s.files||{};
  const lc=liveCounts();
  const age=fetchAgeHours();
  const edits=Object.keys(EDITS).length;
  const localWork=edits+ADDED.length+MERGES.length+DELETED.size;
  const accounts=(s.accounts||[]);
  return [
    {id:'reminders', title:'Reminders', badge:`${
       contactReminderList().length + remindWaitingList().length} waiting`, body:`
      <p>Everything you have asked to be brought back, in one place: dates
         you put on people, and mail you put off. Both are here because
         both answer the same question — <b>what have I told myself to
         come back to?</b> — and having to look in two places for that is
         how one of them gets forgotten.</p>

      <div class="remgroup">People</div>
      <p>A date on a contact. It shows as a reminder on the left on the
         day, and stays there until you press Done or set another.</p>
      ${contactRemindersHtml()}

      <div class="remgroup">Mail</div>
      <p>A message taken out of the digest until the morning it names, and
         then put back <b>where it was</b> — same bucket, same order,
         nothing bumped to the top. Nothing is sent, nothing is marked read
         and no mailbox is touched: the page simply does not draw it until
         then.</p>
      ${remindersHtml()}

      <p class="hint" style="display:block;margin-top:14px">The dates on
         people are local edits, folded into
         <code class="path">contacts.json</code> by
         <code class="path">apply_edits.py</code>. The mail ones are their
         own table in <code class="path">data/mailroom.db</code>, never
         cleared by that script and shared between machines — a message put
         off on one is put off on the next.</p>`},
    {id:'handled', title:'Handled', badge:`${HANDLED.size} of ${DATA.rows.length}`, body:`
      <p><b>Handled</b> is what you say about a message; <b>unread</b> is
         what the mailbox says. They usually agree after a Handled press,
         but a message can be read and still not dealt with, which is most
         of what makes an inbox feel full. Handled is stored here, per
         message, and never sent anywhere.</p>
      <dl class="kv">
        <dt>Handled</dt><dd>${HANDLED.size} of ${DATA.rows.length}</dd>
        <dt>Still waiting</dt><dd>${DATA.rows.length-HANDLED.size}</dd>
      </dl>
      <div style="margin-top:12px;display:flex;gap:9px;flex-wrap:wrap;
                  align-items:center">
        <button class="btn" onclick="handleAllShown()"${
          DATA.rows.length-HANDLED.size?'':' disabled'}
          >Mark everything showing handled</button>
        <button class="btn" onclick="clearHandled()"${
          HANDLED.size?'':' disabled'}>Show them all again</button>
      </div>
      <div class="opt" style="margin-top:12px">
        <input type="checkbox" id="showDone"${PREFS.showHandled?' checked':''}
          onchange="setPref('showHandled',this.checked);renderSettings()">
        <span class="t">Keep handled messages in the digest
          <span class="d">Struck through and faded, rather than gone.</span>
        </span>
      </div>`},
    {id:'archived', title:'Archived projects', badge:ARCHIVED.length ? String(ARCHIVED.length) : 'none', body:`
      <p>Projects taken off the board with <b>Archive</b>. Everything on
         them is kept; each is also on its contact's card under Archived.</p>
      ${archivedListHtml()}`},
    {id:'disciplines', title:'Disciplines', badge:`${DISC_LIST.length}`, body:`
      <p>The parts of life the pipeline is coloured by — regen, music,
         and what else you add. Each is a 2px line along the top of a
         card, and the filter on the Pipeline tab offers this list. A
         contact's discipline is the card's unless the opp says
         otherwise.</p>
      ${disciplinesHtml()}
      <p class="hint" style="display:block;margin-top:14px">Stored in
         <code class="path">data/mailroom.db</code>, so it is the same on
         every machine. Taking one off the list does not touch the cards
         or contacts that carry the word: they keep it, with a colour of
         their own.</p>`},
    {id:'phone', title:'iPhone contacts', badge:'', body:`
      <div id="phoneBox"><p class="hint" style="display:block">Asking the
        endpoint how the Contacts sync stands…</p></div>`},
    {id:'welcome', title:'Welcome mail', badge:'', body:`
      <div id="welcomeBox"><p class="hint" style="display:block">Reading
        the welcome mail from the endpoint…</p></div>`},
    {id:'display', title:'Display', badge:esc(PREFS.appearance), body:`
      <div class="opt themes">
        <span class="t">Night mode
          <span class="d">Changes the colours and nothing else — no mail,
            no contact and no other setting moves with it.</span>
          <div class="tsw">
            ${[['light','Light',
                'The design as drawn: a pale ground, white cards, one blue '
                +'for anything you can press.'],
               ['dark','Dark',
                'The same system on navy, for reading at night.'],
               ['system','Match my system',
                'Follows macOS, and follows it while the page is open — if '
                +'the Mac turns dark at sunset, so does this. Right now that '
                +'means '+(systemIsDark()?'dark':'light')+'.']]
              .map(([v,name,note])=>`
              <label class="topt${PREFS.appearance===v?' picked':''}">
                <input type="radio" name="appearance" value="${esc(v)}"
                  ${PREFS.appearance===v?'checked':''}
                  onchange="setPref('appearance',this.value)">
                <span><b>${esc(name)}</b><span class="d">${esc(note)}</span></span>
              </label>`).join('')}
          </div>
        </span>
      </div>
      <div class="opt">
        <input type="checkbox" id="p_ev" ${PREFS.showEvidence?'checked':''}
          onchange="setPref('showEvidence',this.checked)">
        <span class="t">Show match evidence in the contact panel
          <span class="d">Why the matcher proposed an address.</span></span>
      </div>
      <div class="opt">
        <input type="checkbox" id="p_open" ${PREFS.autoOpenings?'checked':''}
          onchange="setPref('autoOpenings',this.checked)">
        <span class="t">Write the four openings ahead of time
          <span class="d">For mail in <b>Needs you</b> only, one request per
            message, cached so a reload does not ask again. This is the one
            preference here that spends API credit on its own; with it off,
            the four buttons ask when you press one.</span></span>
      </div>
      <div class="opt">
        <input type="checkbox" id="p_html" ${PREFS.htmlLinks?'checked':''}
          onchange="setPref('htmlLinks',this.checked)">
        <span class="t">Clickable links in replies
          <span class="d">A reply with a link in it goes as two versions of
            the same words: plain text, and HTML where the words you linked
            are clickable. Mail apps show whichever they prefer. Both are
            built from what you typed, so they cannot say different things.
            With this off, only the plain version goes and the address
            follows the words instead.</span></span>
      </div>
      <div class="opt">
        <input type="checkbox" id="p_dense" ${PREFS.density==='compact'?'checked':''}
          onchange="setPref('density',this.checked?'compact':'comfortable')">
        <span class="t">Compact rows
          <span class="d">Tighter spacing in the message list.</span></span>
      </div>`},
    {id:'sent', title:'Sent', badge:'&nbsp;', body:`
      <p>Loading…</p>`},
    {id:'warnings', title:'Warnings', badge:healthItems().length ? `<b class="bad">${healthItems().length}</b>` : 'none', body:`
      <p>Everything the page knows is wrong, whether or not it is showing.
         Putting one away with its &times; hides the pill above the digest;
         it stays here until the thing it is about is actually fixed.</p>
      ${healthItems().length ? healthItems().map(item=>{
        const offList=PREFS.healthOff||[];
        const off=offList.indexOf(item.label)>-1;
        return `<div class="wrow${off?' off':''}">
          <div><b>${esc(item.label)}</b>${off?' <span class="wtag">put '
            + 'away</span>':''}
            ${(item.lines||[]).map(l=>`<div class="hint"
              style="display:block">${esc(l)}</div>`).join('')}</div>
          ${off?`<button class="btn" onclick="restoreHealth('${
            esc(item.label).replace(/'/g,"\\'")}')">Show again</button>`:''}
        </div>`;}).join('')
      : '<p class="hint" style="display:block">Nothing is wrong right now.</p>'}`},
    {id:'corrections', title:'Bucket corrections', badge:correctionCount() ? String(correctionCount()) : 'none', body:`
      <p>Mail that was filed in the wrong pile, and where you said it
         belongs. These are replayed <b>above every rule</b> in
         <code class="path">mailroom/classify.py</code> on the next build,
         so the classifier sorts the next fetch the way you sorted this
         one.</p>
      ${correctionsHtml()}
      <p class="hint" style="display:block;margin-top:12px">Stored in
         <code class="path">data/mailroom.db</code>, not in this browser,
         and never cleared by <code class="path">apply_edits.py</code> —
         a correction is a standing fact about sorting, not a proposal
         against a contact.</p>`},
    {id:'notinv', title:'Not invitations', badge:CAL_SKIPS.length ? String(CAL_SKIPS.length) : 'none', body:`
      <p>The Calendar button is offered on the whole <b>Events</b> pile,
         which is a rule, so it lands on mail that only mentions a date.
         Ticking <b>This is not an invitation</b> in the dialog stores that
         here — a fact you said, not something inferred, and undone with
         one press.</p>
      ${CAL_SKIPS.length ? CAL_SKIPS.map(s=>`<div class="wrow">
        <div><b>${esc(s.match)}</b> <span class="wtag">${esc(s.scope)}</span>
          ${s.subject?`<div class="hint" style="display:block">said while
            looking at &ldquo;${esc(s.subject)}&rdquo;</div>`:''}</div>
        <button class="btn" onclick="undoNotCalendar('${
          esc(s.match).replace(/'/g,"\\'")}')">Offer it again</button>
      </div>`).join('')
      : '<p class="hint" style="display:block">Nothing has been marked yet.'
        + '</p>'}`},
    {id:'edits', title:'Local edits', badge:localWork ? `${localWork} waiting` : 'none', body:`
      <p>An edit to a contact that already exists is <b>stored the moment
         it is saved</b> — a note, a discipline, a date — and needs
         nothing more. What waits here for <b>Apply</b> is the rest:
         contacts added, deleted or merged, where a diff and a typed
         confirmation are worth the step. An edit listed below is one the
         store has not confirmed yet.</p>
      <dl class="kv"><dt>Edits in flight</dt><dd>${edits}</dd>
        <dt>Added, not yet applied</dt><dd>${ADDED.length}</dd>
        <dt>Pending merges</dt><dd>${MERGES.length}</dd>
        <dt>Marked deleted</dt><dd>${DELETED.size}</dd></dl>
      <div style="margin-top:12px;display:flex;gap:9px;flex-wrap:wrap">
        <button class="btn primary" onclick="applyEdits()"
          id="applyBtn">Review and apply</button>
        <button class="btn" onclick="exportEdits()">Export edits</button>
        <button class="btn" onclick="clearEdits()">Discard all</button>
      </div>
      <p class="hint" style="display:block;margin-top:10px">Apply runs
         <code class="path">apply_edits.py</code> — the same diff, the same
         timestamped backup of
         <code class="path">${esc(f.contacts||'contacts.json')}</code>, and
         the same typed confirmation before anything is removed. The page
         is rebuilt afterwards.</p>`},
    {id:'store', title:'Contact store', badge:`${lc.total} contacts`, body:`
      <p>Imported ${esc(m.import||'—')}.</p>
      <dl class="kv">
        <dt>Contacts</dt><dd>${lc.total}${lc.total!==(m.total||0)
          ? ` <span class="hint" style="display:inline">(${m.total||0} in
            contacts.json, ${lc.added} added here, ${DELETED.size} deleted
            here)</span>` : ''}</dd>
        <dt>With an address</dt><dd>${lc.with_email}</dd>
        <dt>Confirmed</dt><dd>${lc.confirmed}</dd>
        <dt>With candidates</dt><dd>${lc.with_candidates}</dd>
        <dt>Met in person</dt><dd>${m.with_meetings||0} contacts,
          ${m.meetings_total||0} meetings</dd>
        <dt>Chat exports</dt><dd>${m.with_chat||0}</dd>
        <dt>Chat profiles</dt><dd>${m.with_profile||0}</dd>
        <dt>Senders matched</dt><dd>${s.crm_senders} of ${s.distinct_senders}
          (${s.crm_rows} of ${s.total} rows)</dd>
      </dl>`},
    {id:'current', title:'Keeping it current', badge:age===null ? '' : (age<1 ? 'under an hour ago' : Math.round(age)+' h ago'), body:`
      <p>Mail refreshes on a schedule. Chat exports are a manual step, so
         they are a button.</p>
      <dl class="kv">
        <dt>Mail fetched</dt><dd>${esc(String(s.fetched_at||'')
          .slice(0,16).replace('T',' '))}${age!==null
          ? ` · ${age<1?'under an hour':Math.round(age)+' h'} ago` : ''}</dd>
        <dt>Newest message</dt><dd>${esc(String(s.newest_message||'—')
          .slice(0,16).replace('T',' '))}</dd>
        <dt>Accounts</dt><dd>${(s.accounts_detail||[]).map(a=>
          a.ok ? esc(a.key)
          : a.pending_setup
            ? `<b style="color:var(--warn)">${esc(a.key)} not set up yet</b>`
            : `<b style="color:var(--error)">${esc(a.key)} failed</b>`
          ).join(', ')||'—'}</dd>
        <dt>Chat exports</dt><dd>${m.with_chat||0} matched</dd>
      </dl>
      <div style="margin-top:12px;display:flex;gap:9px;flex-wrap:wrap">
        <button class="btn primary" onclick="importChats()"
          id="impBtn">Import chats from the folder</button>
      </div>
      <p style="margin-top:12px">Mail runs at 08:00, 12:00, 16:00 and 20:00
        via <code class="path">launchd</code>, fetching with
        <code class="path">--no-auth</code> so it never opens a browser.
        The local endpoint runs alongside it, restarted automatically if it
        stops, so the buttons here and <b>Summarise chat</b> just work.
        Check both with <code class="path">install_agent.py --status</code>,
        stop both with <code class="path">--uninstall</code>.</p>`},
    {id:'credentials', title:'Credentials', badge:'&nbsp;', body:`
      <p>Loading…</p>`},
    {id:'source', title:'Source data', badge:`${s.total} messages`, body:`
      <p>Fixed when the page was generated. Re-run
         <code class="path">build_app.py</code> to refresh.</p>
      <dl class="kv">
        <dt>Fetched</dt><dd>${esc(String(s.fetched_at||'').slice(0,16).replace('T',' '))}</dd>
        <dt>Fetch complete</dt><dd>${s.complete
          ? ((s.accounts_detail||[]).some(a=>a.pending_setup)
             ? 'yes — every mailbox that is set up succeeded'
             : 'yes — all accounts succeeded')
          : 'NO — an account failed'}</dd>
        <dt>Accounts</dt><dd>${accounts.length||'—'}</dd>
        <dt>Messages</dt><dd>${s.total} inbox, ${s.unread} unread</dd>
        <dt>Distinct senders</dt><dd>${s.distinct_senders}</dd>
        <dt>Messages file</dt><dd><code class="path">${esc(f.messages||'')}</code></dd>
        <dt>Contacts file</dt><dd><code class="path">${esc(f.contacts||'')}</code></dd>
        <dt>Redaction</dt><dd>${s.redacted_messages
          ? `patterns matched in ${s.redacted_messages} of ${s.total}`
          : `no patterns matched in ${s.total}`} <span class="hint"
          style="display:inline">— best-effort matching, not a guarantee.
          Unlabelled secrets can pass through.</span></dd>
      </dl>`},
    {id:'what', title:'What this page can and cannot do', badge:'', body:`
      <p><b>Two things write to your mailbox, and there are no others.</b>
         Nothing here can draft into it, label, delete, trash, move or
         archive, and no code in the project does either.</p>
      <p><b>Handled</b> marks a message read — the Gmail
         <code class="path">UNREAD</code> label is removed, or IMAP
         <code class="path">\Seen</code> is set. That is the whole of it,
         and it lives in <code class="path">mailroom/mark_read.py</code>.</p>
      <p><b>Send</b> sends a reply you wrote and pressed send on, from
         <code class="path">mailroom/send_mail.py</code>. The recipient
         comes from the original message's Reply-To or From and from
         nowhere else, and the page shows you the whole message, the
         account it leaves from and the recipient first. No bulk send, no
         scheduled send, no draft saved anywhere.</p>
      <p><b>Draft a reply</b> is not one of these.</b> It writes text into
         the box on the page for you to edit; it touches no mailbox and
         saves nothing. What it does do is send that one message, redacted,
         to the Anthropic API — see below.</p>
      <p>Both writes do nothing until you grant access with
         <code class="path">authorise_write.py</code>. Take it back with
         <code class="path">authorise_write.py --revoke</code>.</p>
      <p>Fetching is still read-only and separate: it authorises with
         <code class="path">gmail.readonly</code> and IMAP EXAMINE with
         <code class="path">BODY.PEEK[]</code>, using a different token that
         cannot change anything.</p>
      <p>The page itself talks only to <code class="path">127.0.0.1:8765</code>
         on this machine. Two routes leave it, both pressed deliberately on
         one thing at a time, both redacting first: the per-contact chat
         summary, and <b>Draft a reply</b> on a single message. Each says
         what it is about to send, and what was removed, before and after.</p>`},
  ];
}

function renderSettings(){
  const sections=settingsSections();
  const shown=new Set(PREFS.settingsOpen||[]);
  document.getElementById('settings').innerHTML = `
    <div class="setwrap">
      <nav class="setnav" aria-label="Settings sections">
        <div class="setnavh">
          <span>All settings</span>
          <span class="setnavb">
            <button class="fixb" onclick="expandSettings(true)"
              title="Open every section">All</button>
            <button class="fixb" onclick="expandSettings(false)"
              title="Fold every section back up">None</button>
          </span>
        </div>
        ${sections.map(sec=>`<button class="setlink${
          shown.has(sec.id)?' on':''}" id="nav-${sec.id}"
          onclick="goSetting('${sec.id}')">${esc(sec.title)}</button>`).join('')}
      </nav>
      <div class="setmain">
        ${sections.map(sec=>`<div class="card sec${
          shown.has(sec.id)?' expanded':''}" id="sc-${sec.id}">
          <button class="sechead" onclick="flipSetting('${sec.id}')"
            aria-expanded="${shown.has(sec.id)?'true':'false'}"
            aria-controls="scb-${sec.id}">
            <h3>${esc(sec.title)}</h3>
            <span class="secbadge">${sec.badge||''}</span>
            <span class="secchev" aria-hidden="true"></span>
          </button>
          <div class="secbody" id="scb-${sec.id}">${sec.body}</div>
        </div>`).join('')}
      </div>
    </div>`;

  renderCredentials();
  renderSent();
  renderWelcome();
  renderPhoneSync();
}

/* Folding is done on the classes rather than by re-rendering: a rebuild
   here re-fetches the Sent list and the credentials, which is a lot of
   work to hide four lines. */
function flipSetting(id){
  const card=document.getElementById('sc-'+id);
  if(!card) return;
  const on=!card.classList.contains('expanded');
  setSettingOpen(id,on);
  rememberSettings();
}

function setSettingOpen(id,on){
  const card=document.getElementById('sc-'+id);
  if(card) card.classList.toggle('expanded',on);
  const head=card && card.querySelector('.sechead');
  if(head) head.setAttribute('aria-expanded',on?'true':'false');
  const link=document.getElementById('nav-'+id);
  if(link) link.classList.toggle('on',on);
}

/* "Take me there": this one open, the rest folded, and scrolled so the
   heading clears the sticky header. */
function goSetting(id){
  settingsSections().forEach(sec=>setSettingOpen(sec.id, sec.id===id));
  rememberSettings();
  const card=document.getElementById('sc-'+id);
  if(!card) return;
  const top=card.getBoundingClientRect().top + window.scrollY
            - (document.querySelector('header').offsetHeight + 12);
  /* The two-argument form, for the reason goBucket gives. */
  window.scrollTo(0, Math.max(0, top));
}

function expandSettings(all){
  settingsSections().forEach(sec=>setSettingOpen(sec.id, all));
  rememberSettings();
}

function rememberSettings(){
  PREFS.settingsOpen=[...document.querySelectorAll('.card.sec.expanded')]
    .map(card=>card.id.slice(3));
  saveJson(PREF_KEY,PREFS);
}

/* The badge on a section that is filled in after its fetch. */
function setSettingBadge(id,html){
  const card=document.getElementById('sc-'+id);
  const badge=card && card.querySelector('.secbadge');
  if(badge) badge.innerHTML=html;
}

function correctionCount(){
  let n=0;
  for(const scope of ['message','sender','domain'])
    n+=Object.keys(CORR[scope]).length;
  return n;
}


/* ---- iPhone contacts -----------------------------------------------------

   Mailroom's contacts in Contacts.app, and through iCloud on the phone
   (asked for 2026-09-29). contacts_sync.py does the work on the endpoint;
   this is the switch, the preview before the first pass, and the people
   it could not place on its own. Mailroom is the source: a card that is
   not one of these people never comes back, and nothing deletes a card. */
const PHONE_URL='http://127.0.0.1:8765/contacts/sync';
const PHONE_DECIDE_URL='http://127.0.0.1:8765/contacts/decide';
let PHONE=null, PHONE_PREVIEW=null, PHONE_BUSY='', PHONE_POLL=null;

function phoneCall(url, body){
  return fetch(url, body ? {method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)}
    : {cache:'no-store'})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status)); return j; }));
}

function renderPhoneSync(){
  const box=document.getElementById('phoneBox');
  if(!box) return;
  phoneCall(PHONE_URL)
    .then(j=>{ PHONE=j; drawPhoneSync(); phoneWatch(); })
    .catch(err=>{
      setSettingBadge('phone','—');
      box.innerHTML=`<p>Nothing answered on <code class="path">127.0.0.1:8765</code>,
        so the Contacts sync cannot be read or changed from here.</p>
        <p class="hint" style="display:block">${esc(String(err.message||err))}</p>`;
    });
}

/* While a pass runs, look again every few seconds; stop when it is done
   and say what it did. */
function phoneWatch(){
  clearTimeout(PHONE_POLL);
  if(!PHONE || !PHONE.running) return;
  PHONE_POLL=setTimeout(()=>phoneCall(PHONE_URL).then(j=>{
    const was=PHONE && PHONE.running;
    PHONE=j; drawPhoneSync(); phoneWatch();
    if(was && !j.running) phoneReport(j.settings.last);
  }).catch(()=>{}), 3000);
}

function phoneReport(last){
  if(!last) return;
  if(!last.ok){
    notify('Contacts not synced', last.error||'', {kind:'bad', sticky:true});
    return;
  }
  const n=last.counts||{};
  const bits=[];
  if(n.created) bits.push(n.created+' new cards');
  if(n.updated) bits.push(n.updated+' cards brought up to date');
  if(n.pulled) bits.push(n.pulled+' changed from your phone');
  if(n.review) bits.push(n.review+' to check');
  notify('Contacts synced', bits.join(', ')||'Everything was already in step.',
         {kind:(last.errors||[]).length?'bad':'ok'});
}

function phoneNums(p){
  const n=k=>(p[k]||[]).length;
  return `<div class="ipnums">
    <span><b>${n('created')}</b> new cards</span>
    <span><b>${n('linked')}</b> matched to a card you have</span>
    <span><b>${n('updated')}</b> cards get more from Mailroom</span>
    <span><b>${n('pulled')}</b> get more from their card</span>
    <span><b>${n('review')}</b> to check</span></div>`;
}

function drawPhoneSync(){
  const box=document.getElementById('phoneBox');
  if(!box || !PHONE) return;
  const conf=PHONE.settings||{}, last=conf.last, ask=PHONE.ask||[];
  const linked=(PHONE.counts||{}).linked||0;
  setSettingBadge('phone', ask.length ? `<b class="bad">${ask.length} to check</b>`
                                      : (conf.enabled ? 'on' : 'off'));
  const intro=`<p>Everyone in Mailroom, in Contacts on this Mac — and so,
      through iCloud, on your iPhone. Name, company, job title, emails,
      phones and links; notes and everything else stay here.</p>
    <p class="hint" style="display:block">Mailroom is the source. A card
      that already has someone's address or number is used rather than
      doubled, and gets what Mailroom knows. Where the two disagree,
      Mailroom wins — except that a change you make on the phone to one of
      these cards comes back here. Nobody else in your phone comes in, and
      nothing ever deletes a card.</p>`;
  let body='';
  if(!conf.enabled){
    const p=PHONE_PREVIEW;
    body=`${intro}
      ${p ? `<p style="margin-top:12px"><b>What the first pass would do</b></p>
        ${phoneNums(p)}
        ${(p.pulled||[]).length ? `<p class="hint" style="display:block">From
          their cards into Mailroom: ${(p.pulled||[]).map(x=>esc(x.name)
          +' ('+esc(x.fields.join(', '))+')').join('; ')}.</p>`:''}
        <p class="hint" style="display:block">A copy of what every card
          holds is kept in <code class="path">data/contacts_backup/</code>
          before anything is written. The ${(p.review||[]).length} to check
          are left alone until you say who they are, below, once it has run.</p>`
        : ''}
      <div style="margin-top:12px;display:flex;gap:9px;flex-wrap:wrap">
        ${p ? `<button class="btn primary" onclick="phoneStart()"
                 ${PHONE_BUSY?'disabled':''}>Start syncing</button>` : ''}
        <button class="btn${p?'':' primary'}" onclick="phonePreview()"
          ${PHONE_BUSY?'disabled':''}>${PHONE_BUSY==='preview'
            ? 'Reading your Contacts…' : (p ? 'Look again' : 'Show what it would do')}</button>
      </div>`;
  }else{
    const when=last ? esc(String(last.at||'').slice(0,16).replace('T',' ')) : '';
    body=`${intro}
      <p style="margin-top:12px">${PHONE.running
        ? '<b>Syncing now…</b> Reading Contacts takes about twenty seconds.'
        : `<b>On.</b> ${linked} of ${PHONE.contacts} contacts have a card.
           It runs after each change you save here and with every refresh.`}</p>
      ${last ? (last.ok
        ? `<p class="hint" style="display:block">Last pass ${when}: ${
            ['created','updated','pulled'].map(k=>((last.counts||{})[k]||0)+' '
              +({created:'made',updated:'brought up to date',pulled:'changed from your phone'})[k])
            .join(', ')}.</p>
           ${(last.pulled||[]).map(x=>`<div class="ippulled">From your phone:
             <b>${esc(x.name)}</b> — ${esc(x.fields.join(', '))}</div>`).join('')}
           ${(last.errors||[]).map(x=>`<div class="ippulled iperr">${
             esc((byId[x.id]||{}).display_name||x.id)}: ${esc(x.error)}</div>`).join('')}`
        : `<p class="hint iperr" style="display:block">Last pass ${when}
             did not finish: ${esc(last.error||'')}</p>`) : ''}
      <div style="margin-top:12px;display:flex;gap:9px;flex-wrap:wrap">
        <button class="btn primary" onclick="phoneRun()"
          ${PHONE.running?'disabled':''}>Sync now</button>
        <button class="btn" onclick="phoneOff()">Switch off</button>
      </div>`;
  }
  box.innerHTML=body+phoneAskHtml(ask);
}

function phoneAskHtml(ask){
  if(!ask.length) return '';
  return `<div class="remgroup" style="margin-top:18px">Who is this?</div>
    ${ask.map(r=>{
      const id=esc(r.contact_id);
      if(r.status==='removed') return `<div class="iprow">
        <span class="ipwho" onclick="openContact('${id}')">${esc(r.name)}</span>
        <div class="ipwhy">Their card was deleted in Contacts, so it is not
          made again unless you say so.</div>
        <button class="fixb" onclick="phoneDecide('${id}','restore')">Put it back</button>
      </div>`;
      return `<div class="iprow">
        <span class="ipwho" onclick="openContact('${id}')">${esc(r.name)}</span>
        <div class="ipwhy">${esc(r.note||'')}</div>
        ${(r.candidates||[]).map(c=>`<div class="ipcand">
          <div style="min-width:0"><b>${esc(c.name)}</b>${c.org?' · '+esc(c.org):''}
            <div class="ipd">${esc([...(c.emails||[]),...(c.phones||[])].join(' · ')
              ||'no address or number')} — ${esc(c.why)}</div></div>
          <button class="fixb" onclick="phoneDecide('${id}','same','${esc(c.id)}')">This is them</button>
        </div>`).join('')}
        <button class="fixb" onclick="phoneDecide('${id}','different')">${
          (r.candidates||[]).length ? 'Someone else — give them their own card'
                                    : 'Give them a card'}</button>
      </div>`;
    }).join('')}`;
}

function phonePreview(){
  PHONE_BUSY='preview'; drawPhoneSync();
  phoneCall(PHONE_URL, {preview:true})
    .then(j=>{ PHONE_PREVIEW=j.preview; })
    .catch(e=>notify('Could not read Contacts', String(e.message||e),
                     {kind:'bad', sticky:true}))
    .finally(()=>{ PHONE_BUSY=''; drawPhoneSync(); });
}

/* No Undo on this toast: a card, once made, is only ever edited — the
   sync cannot delete one — and Switch off is the way to stop. */
function phoneStart(){
  PHONE_BUSY='start'; drawPhoneSync();
  phoneCall(PHONE_URL, {start:true})
    .then(()=>{ notify('Syncing to Contacts',
      'Reading Contacts, then writing the cards. You can leave this page.',
      {kind:'ok'}); PHONE_PREVIEW=null; renderPhoneSync(); })
    .catch(e=>notify('Not started', String(e.message||e), {kind:'bad', sticky:true}))
    .finally(()=>{ PHONE_BUSY=''; });
}

function phoneRun(){
  phoneCall(PHONE_URL, {run:true})
    .then(j=>{ if(!j.started) notify('Already syncing', '', {kind:'ok'});
               renderPhoneSync(); })
    .catch(e=>notify('Not started', String(e.message||e), {kind:'bad', sticky:true}));
}

function phoneOff(){
  phoneCall(PHONE_URL, {enabled:false})
    .then(()=>{ renderPhoneSync();
      notify('Contacts sync off', 'The cards already made stay as they are.',
        {kind:'ok', sticky:true, action:{label:'Undo', fn:tid=>{
          dropToast(tid);
          phoneCall(PHONE_URL, {enabled:true}).then(renderPhoneSync)
            .catch(e=>notify('Still off', String(e.message||e), {kind:'bad', sticky:true}));
        }}}); })
    .catch(e=>notify('Still on', String(e.message||e), {kind:'bad', sticky:true}));
}

function phoneDecide(contactId, choice, cardId){
  phoneCall(PHONE_DECIDE_URL, {contact_id:contactId, choice, card_id:cardId||''})
    .then(j=>{
      renderPhoneSync();
      const name=(byId[contactId]||{}).display_name||'them';
      const said={same:'Linked to that card', different:'They get their own card',
                  restore:'Their card will be made again'}[choice];
      notify(said, `${name} — on the next pass, in about twenty seconds.`,
        {kind:'ok', sticky:true, action:{label:'Undo', fn:tid=>{
          dropToast(tid);
          phoneCall(PHONE_DECIDE_URL, {contact_id:contactId, choice:'undo', prior:j.prior})
            .then(renderPhoneSync)
            .catch(e=>notify('Not undone', String(e.message||e), {kind:'bad', sticky:true}));
        }}});
    })
    .catch(e=>notify('Not saved', String(e.message||e), {kind:'bad', sticky:true}));
}


/* ---- the welcome mail ---------------------------------------------------

   What someone who fills in the phone form gets back (asked for
   2026-09-25): Guy's thanks, a few words, and where else to find him.
   The template lives in the store (welcome.py, `meta` welcome_mail); this
   is only the editor. It is the one mail Mailroom sends without a press,
   so the rules it runs under are said here in words, and every welcome
   that went — or did not — is listed under the editor. */
const WELCOME_URL='http://127.0.0.1:8765/settings/welcome';
const WELCOME_TEST_URL='http://127.0.0.1:8765/settings/welcome/test';
let WELCOME=null;

function renderWelcome(){
  const box=document.getElementById('welcomeBox');
  if(!box) return;
  fetch(WELCOME_URL,{cache:'no-store'})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status)); return j; }))
    .then(j=>{ WELCOME=j; drawWelcome(); })
    .catch(err=>{
      setSettingBadge('welcome','—');
      box.innerHTML=`<p>Nothing answered on <code class="path">127.0.0.1:8765</code>,
        so the welcome mail cannot be read or changed from here.</p>
        <p class="hint" style="display:block">${esc(String(err.message||err))}</p>`;
    });
}

function drawWelcome(){
  const box=document.getElementById('welcomeBox');
  if(!box || !WELCOME) return;
  const w=WELCOME.settings, accts=WELCOME.accounts||[];
  setSettingBadge('welcome', w.enabled?'on':'off');
  box.innerHTML=`
    <p>When someone adds themselves with the form on your phone, they get
       this back from you: thanks for connecting, your words, and where
       else to find you. <code>{first_name}</code> is replaced with theirs, in the subject too — the first word of the name they typed.</p>
    <div class="opt">
      <input type="checkbox" id="wm_on" ${w.enabled?'checked':''}
        onchange="welcomeSwitch(this.checked)">
      <span class="t">Send it to everyone who fills in the form
        <span class="d">Sent from Supabase the moment they press Add, so
          your Mac can be off. If the cloud cannot send it — not set up, or
          a mailbox its token is not for — this Mac sends it when it next
          collects the entry. Once per address, ever, and at most
          ${WELCOME.daily_cap} a day: the form link is public, so anyone
          holding it could make this mail an address they type.</span>
      </span>
    </div>
    ${welcomeCloudLine(WELCOME.cloud)}
    <div class="wmgrid">
      <label for="wm_acct">From</label>
      <select id="wm_acct" oninput="welcomePreview()">${accts.map(a=>`
        <option value="${esc(a.key)}"${a.key===w.account?' selected':''}${
          a.can_send?'':' disabled'}>${esc(a.address||a.key)}${
          a.can_send?'':' — cannot send yet'}</option>`).join('')}</select>
      <label for="wm_subj">Subject</label>
      <input id="wm_subj" maxlength="150" value="${esc(w.subject)}"
        oninput="welcomePreview()">
      <label for="wm_body">Text</label>
      <textarea id="wm_body" rows="7" maxlength="4000"
        oninput="welcomePreview()">${esc(w.body)}</textarea>
      <span class="wmlbl">Links</span>
      <div id="wm_links" ondragover="wmDragOver(event)" ondrop="wmDrop(event)">${
        welcomeLinkRows(w)}
        <button class="fixb" onclick="welcomeAddLink()">+ Add a link</button>
        <p class="hint" style="display:block;margin:4px 0 0">Drag ⠿ to put
          them in the order you want them in the mail.</p>
      </div>
    </div>
    <div class="wmprev"><span class="wmlbl">What Ana would get</span>
      <pre id="wm_prev"></pre></div>
    <div style="margin-top:12px;display:flex;gap:9px;flex-wrap:wrap">
      <button class="btn primary" onclick="welcomeSave()">Save</button>
      <button class="btn" onclick="welcomeTest()">Send me a test</button>
    </div>
    ${welcomeRecentHtml(WELCOME.recent||[])}`;
  welcomePreview();
}

/* Whether Supabase holds what is on screen. Every save pushes it; a push
   that failed leaves the Mac sending on collection, and says so here. */
function welcomeCloudLine(c){
  if(!c) return `<p class="hint" style="display:block">Not yet handed to
    Supabase — press Save.</p>`;
  const when=esc(String(c.at||'').slice(0,16).replace('T',' '));
  return c.ok
    ? `<p class="hint" style="display:block">In Supabase as saved (${when}).
        The cloud's own send token is set up with
        <code class="path">authorise_welcome.py</code>.</p>`
    : `<p class="hint" style="display:block;color:var(--error)">Supabase
        does not have the latest version (${when}: ${esc(c.error||'')}).
        Until a save goes through, this Mac sends the welcome on
        collection.</p>`;
}

/* The links in the order they go out, Where we met among them at
   `met_index` (asked for 2026-09-28: drag them into order). */
function welcomeLinkRows(w){
  const rows=(w.links||[]).map(welcomeLinkRow);
  const at=Math.max(0, Math.min(rows.length, Number(w.met_index)||0));
  rows.splice(at, 0, `<div class="wmlink met" draggable="true"
      ondragstart="wmDragStart(event)" ondragend="wmDragEnd(event)">
    <span class="wmgrip" title="Drag to move">⠿</span>
    <label class="wmmet">
      <input type="checkbox" id="wm_met" ${w.met_link!==false?'checked':''}
        onchange="welcomeLinksSave()">
      <span><b>Where we met</b> — a map pin of where the form was filled
        in. Left out for an entry with no place.</span>
    </label>
  </div>`);
  return rows.join('');
}
let WM_DRAG=null;
function wmDragStart(ev){
  /* Only from the grip, so text in the boxes can still be selected. */
  if(!ev.target.closest || (ev.target.closest('input,label') && !ev.target.closest('.wmgrip'))){
    if(ev.target.tagName==='INPUT'){ ev.preventDefault(); return; }
  }
  WM_DRAG=ev.target.closest('.wmlink');
  WM_DRAG.classList.add('dragging');
  ev.dataTransfer.effectAllowed='move';
  try{ ev.dataTransfer.setData('text/plain','link'); }catch(e){}
}
function wmDragOver(ev){
  if(!WM_DRAG) return;
  ev.preventDefault();
  const box=document.getElementById('wm_links');
  const rows=[...box.querySelectorAll('.wmlink')].filter(r=>r!==WM_DRAG);
  const after=rows.find(r=>{ const b=r.getBoundingClientRect();
                             return ev.clientY < b.top+b.height/2; });
  if(after) box.insertBefore(WM_DRAG, after);
  else box.insertBefore(WM_DRAG, box.querySelector(':scope > .fixb'));
}
function wmDrop(ev){ if(WM_DRAG){ ev.preventDefault(); } }
function wmDragEnd(){
  if(!WM_DRAG) return;
  WM_DRAG.classList.remove('dragging');
  WM_DRAG=null;
  welcomeLinksSave();
}

function welcomeLinkRow(l){
  return `<div class="wmlink" draggable="true"
      ondragstart="wmDragStart(event)" ondragend="wmDragEnd(event)">
    <span class="wmgrip" title="Drag to move">⠿</span>
    <input class="wml_label" maxlength="40" placeholder="LinkedIn"
      value="${esc(l.label||'')}" oninput="welcomePreview()"
      onchange="welcomeLinksSave()">
    <input class="wml_url" maxlength="500" placeholder="https://…"
      inputmode="url" autocapitalize="off" spellcheck="false"
      value="${esc(l.url||'')}" oninput="welcomePreview()"
      onchange="welcomeLinksSave()">
    <button class="fixb" title="Take this link off"
      onclick="this.closest('.wmlink').remove();welcomeLinksSave()">×</button>
  </div>`;
}
function welcomeAddLink(){
  const box=document.getElementById('wm_links');
  box.lastElementChild.insertAdjacentHTML('beforebegin', welcomeLinkRow({}));
  box.querySelectorAll('.wml_label')[box.querySelectorAll('.wml_label').length-1].focus();
}

/* What the editor says now, in the store's shape. */
function welcomeForm(){
  const v=id=>document.getElementById(id).value;
  return {enabled:document.getElementById('wm_on').checked,
          account:v('wm_acct'), subject:v('wm_subj'), body:v('wm_body'),
          met_link:document.getElementById('wm_met').checked,
          met_index:Math.max(0,[...document.querySelectorAll('#wm_links .wmlink')]
            .filter(r=>r.classList.contains('met')||r.querySelector('.wml_url').value.trim()
                       ||r.querySelector('.wml_label').value.trim())
            .findIndex(r=>r.classList.contains('met'))),
          links:[...document.querySelectorAll('#wm_links .wmlink:not(.met)')].map(r=>({
            label:r.querySelector('.wml_label').value.trim(),
            url:r.querySelector('.wml_url').value.trim()}))
            .filter(l=>l.label||l.url)};
}

/* The plain part, through renderPlain — the same rendering the preview
   of a reply uses, so what is shown is what a plain-text reader gets.
   welcome.compose() is the server's copy of this; keep them in step. */
function welcomeText(w, name, metUrl){
  const first=(name||'').split(/\s+/)[0]||'there';
  let body=(w.body||'').split('{first_name}').join(first).split('{name}').join(name||first);
  const lines=(w.links||[]).filter(l=>l.url).map(l=>'['+(l.label||l.url)+']('+l.url+')');
  if(w.met_link!==false && metUrl)
    lines.splice(Math.min(lines.length, Number(w.met_index)||0), 0, '[Where we met]('+metUrl+')');
  if(lines.length) body+='\n\n'+lines.join('\n');
  return renderPlain(body);
}
function welcomePreview(){
  const pre=document.getElementById('wm_prev');
  if(!pre) return;
  const w=welcomeForm();
  const acct=(WELCOME.accounts||[]).find(a=>a.key===w.account)||{};
  pre.textContent='From: '+(acct.address||w.account)+'\nSubject: '
    +String(w.subject||'').split('{first_name}').join('Ana').split('{name}').join('Ana Sousa')
    +'\n\n'+welcomeText(w,'Ana Sousa',
      'https://www.google.com/maps/search/?api=1&query=38.00313,-8.55946');
}

function welcomePost(settings){
  return fetch(WELCOME_URL,{method:'POST',cache:'no-store',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({settings})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status)); return j; }));
}

/* Undo puts the saved template back as it was, through the same route. */
function welcomeSave(next, what){
  const before=WELCOME.settings;
  const wanted=next||welcomeForm();
  return welcomePost(wanted).then(j=>{
    WELCOME=j; drawWelcome();
    notify(what||'Welcome mail saved',
      j.settings.enabled ? 'On: it goes to everyone who fills in the form from now on.'
                         : 'Off: nobody gets it until you switch it on.',
      {kind:'ok', sticky:true, action:{label:'Undo', fn:t=>{
        dropToast(t);
        welcomePost(before).then(k=>{ WELCOME=k; drawWelcome(); })
          .catch(e=>notify('Not undone', String(e.message||e), {kind:'bad'}));
      }}});
  }).catch(e=>{
    notify('Not saved', String(e.message||e), {kind:'bad', sticky:true});
    /* A switch that did not take goes back to what is stored. */
    const box=document.getElementById('wm_on');
    if(box) box.checked=WELCOME.settings.enabled;
  });
}
/* Links save themselves (asked for 2026-09-28: a SoundCloud link was
   added and never saved — Save sits under the preview, out of sight).
   Like the switch, only the links and Where we met are sent; text
   half-edited in the boxes above waits for Save. A link is saved once it
   has an address; one typed without https:// gets it. A row still being
   typed (a label, no address yet) waits. */
function welcomeLinksSave(){
  document.querySelectorAll('#wm_links .wml_url').forEach(u=>{
    const v=u.value.trim();
    if(v && !/^(https?:|mailto:)/i.test(v) && /^[\w-]+(\.[\w-]+)+/.test(v)) u.value='https://'+v;
  });
  welcomePreview();
  const f=welcomeForm();
  if(f.links.some(l=>!l.url)) return;
  const was=WELCOME.settings||{};
  if(JSON.stringify(was.links||[])===JSON.stringify(f.links)
     && (was.met_link!==false)===f.met_link
     && (Number(was.met_index)||0)===f.met_index) return;
  /* The save redraws the section from the store; the subject and text
     as typed (unsaved) are put back, so they are not lost to it. */
  const keep={wm_subj:f.subject, wm_body:f.body};
  welcomeSave(Object.assign({}, was, {links:f.links, met_link:f.met_link,
                                    met_index:f.met_index}),
              'Welcome mail links saved').then(()=>{
    for(const [id,v] of Object.entries(keep)){
      const el=document.getElementById(id); if(el) el.value=v;
    }
    welcomePreview();
  });
}
/* The switch acts at once, like every other switch in Settings, and
   saves only itself: text half-edited in the boxes is not sent along. */
function welcomeSwitch(on){
  welcomeSave(Object.assign({}, WELCOME.settings, {enabled:on}),
              on?'Welcome mail switched on':'Welcome mail switched off');
}

function welcomeTest(){
  const w=welcomeForm();
  const acct=(WELCOME.accounts||[]).find(a=>a.key===w.account)||{};
  askModal('Send yourself a test?',
    `This sends the welcome as it stands in the boxes — saved or not — to
     <b>${esc(acct.address||w.account)}</b>, the mailbox it comes from, and to
     nobody else. <pre class="wmpre">${esc('Subject: '+w.subject+'\n\n'
       +welcomeText(w, 'Test'))}</pre>`,
    [{label:'Send the test', cls:'primary', fn:()=>{
      fetch(WELCOME_TEST_URL,{method:'POST',cache:'no-store',
          headers:{'Content-Type':'application/json'},
          body:JSON.stringify({confirm:true, settings:w})})
        .then(r=>r.json().catch(()=>({})).then(j=>{
          if(!r.ok) throw new Error(j.error||('HTTP '+r.status)); return j; }))
        .then(j=>notify('Test sent', 'To '+j.to+'. Look for it in that inbox.',
                        {kind:'ok'}))
        .catch(e=>notify('Test not sent', String(e.message||e), {kind:'bad', sticky:true}));
    }},{label:'Cancel'}]);
}

function welcomeRecentHtml(rows){
  if(!rows.length) return `<p class="hint" style="display:block;margin-top:14px">
    No welcome mail has gone yet.</p>`;
  const word={sent:'Sent', failed:'Not sent', skipped:'Skipped'};
  return `<div class="remgroup" style="margin-top:16px">Recent</div>
    ${rows.map(r=>`<div class="wmrow ${esc(r.status)}">
      <span class="wms">${esc(word[r.status]||r.status)}</span>
      <span class="wma" title="${esc(r.address)}">${esc(r.address)}</span>
      <span class="wmt">${esc(String(r.at||'').slice(0,16).replace('T',' '))}</span>
      ${r.detail?`<span class="wmd">${esc(r.detail)}</span>`:''}
    </div>`).join('')}`;
}


/* ---- sent, the last week of it ----------------------------------------

   "Did that actually go?" had one answer before this: the countdown toast,
   which is gone thirty seconds later. The journal always knew; this is the
   page reading it back.

   It lists what left and never what was said — data/outbox.json has never
   held a message body, deliberately, and that is what lets this list exist
   without being a second copy of your mail sitting outside the archive. */
const SENT_URL='http://127.0.0.1:8765/mail/sent';
const SENT_HIDE_URL='http://127.0.0.1:8765/mail/sent/hide';
let SENT=[];

function renderSent(){
  const card=document.getElementById('scb-sent');
  if(!card) return;
  fetch(SENT_URL,{cache:'no-store'})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{ SENT=j.sent||[]; card.innerHTML=sentHtml(j);
      setSettingBadge('sent', SENT.length?String(SENT.length):'none'); })
    .catch(err=>{
      SENT=[];
      setSettingBadge('sent','—');
      card.innerHTML=`
        <p>Nothing answered on <code class="path">127.0.0.1:8765</code>, so
           this cannot be read from here. What left is recorded in
           <code class="path">data/outbox.json</code> either way.</p>
        <p class="hint" style="display:block">${esc(String(err.message||err))}</p>`;
    });
}

function sentHtml(j){
  const days=j.days||7;
  const rows=j.sent||[];
  return `
    <p>Outgoing replies, newest first, going back ${days} days — what
       went, and what did not. One you pulled back inside its thirty
       seconds is not here; you did that on purpose. A send that failed
       <b>is</b>, because the alternative was a failure recorded on disk
       and shown nowhere.</p>
    ${rows.length ? rows.map(sentRow).join('')
      : `<p class="hint" style="display:block">Nothing has gone out in the
           last ${days} days.</p>`}
    <p class="hint" style="display:block;margin-top:12px">Read from
       <code class="path">data/outbox.json</code>, which records who a reply
       went to and when, and never a word of what it said. The &times; puts
       a line away; the record of the send itself is kept.</p>`;
}

/* Two bad outcomes, and they are emphatically not the same news.
   "Not sent" means the mail never left and the person is still waiting.
   "Not in Sent" means it DID leave — the send stands, the recipient has
   it — and only your own copy is missing. Saying the second in the words
   of the first would be the worse of the two lies, so they get different
   words and different colours.

   `filed` is undefined on every row written before filing existed. That
   is "not known", which is not "not filed", and an old good send must not
   be accused of a fault that had not been invented yet — hence === false
   rather than a falsy test. */
function sentRow(row){
  const to=(row.to||[]).join(', ')
    +((row.cc||[]).length?' + cc '+(row.cc||[]).join(', '):'');
  const who=(row.from||'')+' → '+to;
  const failed=row.status==='failed';
  const unfiled=!failed && row.filed===false;
  const flag=failed
    ? '<span class="tag red">Not sent</span>'
    : unfiled ? '<span class="tag later">Not in Sent</span>' : '';
  const why=failed
    ? 'It did not go. '+(row.error||'The mail server refused it.')
    : unfiled
      ? 'It went — the recipient has it — but no copy could be filed in '
        +'your Sent folder, so it will not appear in your mail app. '
        +(row.filing_error||'')
      : '';
  return `<div class="srow">
    ${flag}
    <span class="ssub" title="${esc(row.subject||'')}">${
      esc(row.subject||'(no subject)')}</span>
    <span class="swho" title="${esc(who)}">${esc(who)}</span>
    <span class="swhen">${esc(sentWhen(row.at))}</span>
    <button class="sdrop" title="Put this line away"
      aria-label="Put this line away"
      onclick="dropSent('${esc(String(row.id||''))}')">&times;</button>
    ${why?`<p class="swhy">${esc(why)}</p>`:''}
  </div>`;
}

/* Local time, because that is the clock you pressed send on. Written out
   rather than left to toLocaleString so the column stays one width. */
function sentWhen(iso){
  const d=new Date(iso);
  if(isNaN(d.getTime())) return String(iso||'');
  const day=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'][d.getDay()];
  const mon=['Jan','Feb','Mar','Apr','May','Jun',
             'Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()];
  return `${day} ${d.getDate()} ${mon}, ${
    String(d.getHours()).padStart(2,'0')}:${
    String(d.getMinutes()).padStart(2,'0')}`;
}

/* The x. It hides the line and nothing more — so Undo is the same call
   with the flag the other way round, and puts back the row that was
   always still there rather than a new one made to look like it. */
function dropSent(id){
  const row=SENT.find(r=>r.id===id);
  setSentHidden(id, true).then(()=>{
    renderSent();
    notify('Put away', (row&&row.subject ? row.subject+'\n' : '')
      + 'Out of the list. The send is still recorded in data/outbox.json.',
      {kind:'ok', action:{label:'Undo', fn:tid=>{
        dropToast(tid);
        setSentHidden(id, false).then(renderSent).catch(sentUnchanged);
      }}});
  }).catch(sentUnchanged);
}

function setSentHidden(id, hidden){
  return fetch(SENT_HIDE_URL,{
    method:'POST', cache:'no-store',
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({id:id, hidden:hidden}),
  }).then(r=>r.json().catch(()=>({})).then(j=>{
    if(!r.ok || !j.ok) throw new Error(j.error||('HTTP '+r.status));
    return j;
  }));
}

/* Say so and re-read, rather than leave the list showing something the
   server did not agree to. */
function sentUnchanged(err){
  notify('Sent list unchanged', String(err.message||err), {kind:'bad'});
  renderSent();
}

/* ---- corrections, listed so they can be undone ------------------------
   A correction that cannot be found again is a rule nobody can audit. */
function correctionsHtml(){
  const all=[];
  for(const scope of ['message','sender','domain'])
    for(const key of Object.keys(CORR[scope])) all.push(CORR[scope][key]);
  if(!all.length) return `<p class="hint" style="display:block">Nothing
    corrected yet. Open a message that is in the wrong pile and press
    <b>Wrong bucket?</b> under its body.</p>`;
  all.sort((a,b)=>String(b.at||'').localeCompare(String(a.at||'')));
  const words={message:'this message',sender:'sender',domain:'domain'};
  return all.map(c=>{
    const b=bucketById(c.bucket);
    const what=c.scope==='message'
      ? (c.subject||c.match) : c.match;
    return `<div class="corr">
      <span class="dot" style="background:${b.color}"></span>
      <span class="cm">${esc(String(what).slice(0,70))}</span>
      <span class="cs">&rarr; ${b.name} · ${words[c.scope]}${
        c.was?` · was ${esc(stripTags(bucketById(c.was).name))}`:''}</span>
      <button class="fixb cx" onclick="forgetCorrection('${c.scope}',
        '${esc(String(c.match)).replace(/'/g,"\\'")}')">Undo</button>
    </div>`;
  }).join('');
}

/* ---- credentials -------------------------------------------------------
   The .env file, as a form. Nothing is kept in the browser: the values go
   straight to serve.py, which writes them into .env and answers with what
   is set — never with what it says.

   A password box is always empty on load, even when one is stored. There
   is no route that could fill it in, which is deliberate: a page that can
   show you the password is a page that can leak it. An empty box means
   "leave it alone", so saving a changed host does not wipe the password
   sitting next to it. */
const CREDENTIALS_URL='http://127.0.0.1:8765/settings/credentials';
const TEST_CREDENTIALS_URL='http://127.0.0.1:8765/settings/test-credentials';
const ACCOUNTS_URL='http://127.0.0.1:8765/settings/accounts';
const AUTHORISE_URL='http://127.0.0.1:8765/settings/authorise';
let CREDS=null;

function renderCredentials(){
  const card=document.getElementById('scb-credentials');
  if(!card) return;
  fetch(CREDENTIALS_URL,{cache:'no-store'})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{ CREDS=j; card.innerHTML=credentialsHtml(j);
      setSettingBadge('credentials', credentialsBadge(j)); })
    .catch(err=>{
      setSettingBadge('credentials','—');
      card.innerHTML=`
        <p>Nothing answered on <code class="path">127.0.0.1:8765</code>, so
           the credentials cannot be read or changed from here. Start it with
           <code class="path">./venv/bin/python serve.py</code>, or edit
           <code class="path">.env</code> by hand.</p>
        <p class="hint" style="display:block">${esc(String(err.message||err))}</p>`;
    });
}

function credField(f){
  const id='cred_'+f.name;
  const state=f.secret
    ? (f.set?`<span class="cset">stored (${f.length} characters)</span>`
            :`<span class="cmiss">not set</span>`)
    : '';
  return `<div class="cf">
    <label for="${id}">${esc(f.label)}${
      f.required?'':' <span style="opacity:.6">(optional)</span>'}</label>
    <input id="${id}" type="${f.kind==='password'?'password':
                              f.kind==='number'?'text':'text'}"
      autocomplete="off" spellcheck="false"
      placeholder="${esc(f.secret&&f.set?'••••••••  (unchanged)':(f.placeholder||''))}"
      value="${f.secret?'':esc(f.value||'')}">
    <div class="cd">${state}${state&&f.hint?' — ':''}${esc(f.hint||'')}</div>
  </div>`;
}

/* Whether this mailbox works, in one word, on the closed row.

   For IMAP that is "are the required boxes filled in" — the only thing
   knowable without a login. For Gmail it is which of the two tokens is
   there, because that is what actually stops it working. */
function credState(a){
  if(a.route==='gmail'){
    const t=a.tokens||{};
    if(!t.read) return {cls:'none', word:'not authorised'};
    if(t.write==='ok') return {cls:'ready', word:'ready'};
    return {cls:'part', word:'read only'};
  }
  const required=(a.fields||[]).filter(f=>f.required);
  const missing=required.filter(f=>!f.set);
  if(!required.length) return {cls:'part', word:'no settings'};
  if(!missing.length) return {cls:'ready', word:'ready'};
  if(missing.length===required.length) return {cls:'none', word:'not set up'};
  return {cls:'part', word:`${missing.length} missing`};
}

/* The one number worth carrying up to the list on the left: how many
   accounts are actually set up. "2 of 4" is the sentence that sends you
   in here, and it is the sentence you would otherwise have to open the
   section to read. */
function credentialsBadge(j){
  const accounts=(j.accounts||[]);
  if(!accounts.length) return 'none';
  const ready=accounts.filter(a=>credState(a).cls==='ready').length;
  return ready===accounts.length ? `${ready} ready`
    : `<b class="bad">${ready}</b> of ${accounts.length}`;
}

function credentialsHtml(j){
  const accounts=(j.accounts||[]).map(a=>{
    const fields=(a.fields||[]).map(credField).join('');
    const gmail=a.route==='gmail';
    const tokens=a.tokens||{};
    const state=credState(a);
    const body=gmail
      ? `<p>Gmail has no password to type — it authorises in the browser
           and stores two tokens, granted separately because they are
           different powers.</p>
         <dl class="kv">
           <dt>Reading</dt><dd>${tokens.read
             ? '<span class="cstate ready">granted</span>'
             : '<span class="cstate none">not granted</span>'}
             <span class="ahint2">gmail.readonly — fetch and archive this
             mailbox.</span></dd>
           <dt>Sending</dt><dd>${tokens.write==='ok'
             ? '<span class="cstate ready">granted</span>'
             : `<span class="cstate ${tokens.write==='under-scoped'
                 ?'part':'none'}">${esc(tokens.write||'not granted')}</span>`}
             <span class="ahint2">gmail.modify and gmail.send — mark a
             message read, and send a reply you pressed send on.</span></dd>
         </dl>
         <div class="cactions">
           <button class="btn${tokens.read?'':' primary'}"
             onclick="authorise('${esc(a.key)}','read')">${
             tokens.read?'Re-authorise reading':'Authorise reading'}</button>
           <button class="btn" onclick="authoriseWrite('${esc(a.key)}',
             '${esc(a.address||'')}')">${
             tokens.write==='ok'?'Re-grant sending':'Allow send &amp; mark read'}</button>
         </div>`
      : `<div class="cfields">${fields}</div>`;
    /* Open when there is something to do. A mailbox that is working is a
       row you read; one that is missing a password is a form you came
       here to fill in, and making you click first would be pedantry. */
    const open=state.cls!=='ready' && !gmail;
    return `<details class="cred"${open?' open':''} data-account="${esc(a.key)}">
      <summary>
        <b>${esc(a.label)}</b>
        <span class="ca">${esc(a.address||'')}</span>
        <span class="tag acct">${esc(a.route||'')}</span>
        <span class="cstate ${state.cls}">${esc(state.word)}</span>
      </summary>
      <div class="cbody">
        ${body}
        <div class="cactions">
          ${gmail?'':`<button class="btn primary"
             onclick="saveCredentials('${esc(a.key)}')">Save</button>`}
          <button class="btn" onclick="testCredentials('${esc(a.key)}')">
            ${gmail?'Check tokens':'Test connection'}</button>
          <span class="cresult" id="cres_${esc(a.key)}"></span>
        </div>
      </div>
    </details>`;
  }).join('');

  const shared=(j.shared||[]).map(credField).join('');

  return `
    <p>Typed here, written to <code class="path">.env</code> — which is
       gitignored, mode 600, and still the only place a password is kept.
       Nothing is stored in this browser, and a stored password is never
       sent back to this page: an empty box means <b>leave it as it
       is</b>.</p>
    ${accounts}
    <button class="btn addbtn" id="addAccBtn"
      onclick="toggleAddAccount()">+ Add a mailbox</button>
    <div id="addAccount"></div>

    <details class="cred">
      <summary><b>Shared</b>
        <span class="ca">not tied to one mailbox</span></summary>
      <div class="cbody">
        <div class="cfields">${shared}</div>
        <div class="cactions">
          <button class="btn primary" onclick="saveCredentials('')">Save</button>
          <span class="cresult" id="cres_"></span>
        </div>
      </div>
    </details>
    <p class="hint" style="display:block;margin-top:14px">Changes take
       effect for the running endpoint immediately. A fetch already in
       flight keeps the settings it started with.</p>`;
}

/* ---- applying the pending set -----------------------------------------
   The one thing in this project that turned browser work into real
   contacts and had no button: apply_edits.py, left on the command line
   because it predates the write-through store, from when the page\'s work
   lived in localStorage and "export edits" produced a file you downloaded.

   Moving it here changes nothing about the gate. The endpoint runs the
   same script, which prints the same diff, takes the same backup and
   still refuses to remove a record without being told the word. What the
   page adds is that you read the diff where you did the work.

   Two calls: a preview that returns the diff as data, and an apply. The
   diff is rendered here rather than scraped out of terminal output,
   because a printed layout is not an interface and would break the first
   time someone reworded a line. */
const APPLY_URL='http://127.0.0.1:8765/crm/apply-edits';

function applyEdits(){
  const btn=document.getElementById('applyBtn');
  if(btn){ btn.disabled=true; btn.textContent='Reading the diff…'; }
  fetch(APPLY_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({preview:true})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(plan=>{
      if(plan.empty || !plan.counts ||
         !(plan.counts.added+plan.counts.changes+plan.counts.merges
           +plan.counts.removals)){
        notify('Nothing to apply',
          'The store already matches contacts.json.',{kind:'ok'});
        return;
      }
      showApplyPlan(plan);
    })
    .catch(err=>notify('Could not read the diff',
      String(err.message||err)
      + '\n\nIf nothing answered, check that serve.py is running.',
      {kind:'bad'}))
    .finally(()=>{ if(btn){ btn.disabled=false;
      btn.textContent='Review and apply'; } });
}

function applyLine(c){
  return `<div class="aline"><span class="al">${esc(c.label||c.id)}</span>
    <span class="ae">${esc(c.email||'')}</span></div>`;
}

/* The diff, and only then the confirmation. Removals are last and loudest
   because they are the part that a backup, not an undo, has to answer for. */
function showApplyPlan(plan,error){
  const c=plan.counts;
  const parts=[];
  if(c.added) parts.push(`<div class="asec"><b>${c.added} to add</b>
    ${plan.added.slice(0,40).map(applyLine).join('')}
    ${c.added>40?`<div class="amore">and ${c.added-40} more</div>`:''}</div>`);
  if(c.changes) parts.push(`<div class="asec"><b>${c.changes} field
    change${c.changes===1?'':'s'}</b>
    ${plan.changes.slice(0,25).map(ch=>`<div class="aline">
      <span class="al">${esc(ch.label)}</span>
      <span class="ae">${esc(ch.field)}: ${esc(String(ch.from).slice(0,40))}
      &rarr; ${esc(String(ch.to).slice(0,60))}</span></div>`).join('')}
    ${c.changes>25?`<div class="amore">and ${c.changes-25} more</div>`:''}</div>`);
  if(c.merges) parts.push(`<div class="asec"><b>${c.merges}
    merge${c.merges===1?'':'s'}</b>
    ${plan.merges.map(m=>`<div class="aline">
      <span class="al">${esc(m.label)}</span>
      <span class="ae">absorbs ${m.absorbs.map(a=>esc(a.label)).join(', ')}</span>
      </div>`).join('')}</div>`);
  if(c.removals) parts.push(`<div class="asec bad"><b>${c.removals} to
    DELETE</b>
    ${plan.removals.map(applyLine).join('')}
    <div class="amore">Irreversible outside the backup written first.</div>
    </div>`);

  const needs=plan.needs_confirmation;
  askModal('Apply these changes?',
    parts.join('')
    + (needs?`<div class="aconfirm">
        <label for="applyWord">Type <b>delete</b> to confirm the
          removal${c.removals===1?'':'s'}</label>
        <input id="applyWord" type="text" autocomplete="off"
          spellcheck="false" placeholder="delete">
        ${error?`<div class="aerr">${esc(error)}</div>`:''}
      </div>`:'')
    + `<div class="amore" style="margin-top:12px">A timestamped backup of
        contacts.json is written before anything changes.</div>`,
    [{label:needs?'Apply and remove':'Apply', cls:'primary', fn:()=>{
        /* The node still exists: closeModal only hides it. */
        const typed=(document.getElementById('applyWord')||{}).value||'';
        if(needs && typed.trim().toLowerCase()!=='delete'){
          showApplyPlan(plan, typed.trim()
            ? 'That is not the word. Nothing has been applied.'
            : 'Type delete to confirm, or cancel.');
          return;
        }
        runApply(needs?'delete':true);
      }},
     {label:'Cancel', safe:true, fn:()=>{}}],
    null, {wide:true});
}

function runApply(confirm){
  const id=notify('Applying…','Writing contacts.json and rebuilding the '
    + 'page.',{kind:'ok',sticky:true});
  fetch(APPLY_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({confirm:confirm})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{
      dropToast(id);
      const c=j.counts||{};
      notify('Applied',
        `${c.added||0} added, ${c.changes||0} field change(s), `
        + `${c.merges||0} merge(s), ${c.removals||0} removed. `
        + `Backup at ${esc(j.backup||'contacts.json.*.bak')}.`
        + (j.rebuilt===false?' The page could not be rebuilt — run '
          +'build_app.py.':''),
        {kind:'ok',sticky:true,
         action:{label:'Reload', fn:()=>location.reload()}});
    })
    .catch(err=>{
      dropToast(id);
      notify('Not applied',String(err.message||err),{kind:'bad'});
    });
}

/* ---- authorising a Gmail mailbox --------------------------------------
   The consent screen, opened from here rather than from a terminal.

   serve.py runs Google's own flow and opens the window; this waits for it.
   The wait is real — a minute or two of reading a Google screen, finding
   the right account and clicking through the unverified-app warning — so
   the button says what it is doing rather than looking hung.

   On success the mailbox is fetched and the page rebuilt without being
   asked, because "authorised" and "actually in the digest" are the same
   intention and making the second one a separate button was just leaving
   a job half done. */
function authorise(key,kind){
  const out=document.getElementById('cres_'+key);
  const wait=kind==='write'?'Waiting for consent…':'Waiting for the browser…';
  if(out){ out.className='cresult'; out.textContent=wait; }
  notify(kind==='write'?'Consent window opening':'Browser opening',
    'Sign in as the right account and click through the '
    + '"Google hasn\'t verified this app" warning. If you lose the window, '
    + 'press the button again — nothing is granted until you finish.',
    {kind:'ok'});
  return fetch(AUTHORISE_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({account:key, kind:kind})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{
      if(out){ out.className='cresult '+(j.ok?'ok':'bad');
               out.textContent=j.detail||''; }
      notify(j.ok?'Authorised':'Partly authorised', j.detail||'',
        {kind:j.ok?'ok':'bad'});
      renderCredentials();
      /* Reading is what puts mail in the digest, so it is what earns an
         automatic fetch. A send grant changes nothing to fetch. */
      if(j.ok && kind==='read') fetchNow();
    })
    .catch(err=>{
      if(out){ out.className='cresult bad';
               out.textContent=String(err.message||err); }
      notify('Not authorised',String(err.message||err),{kind:'bad'});
    });
}

/* Sending is asked for once, in words, before a window opens. The page
   already refuses to send anything without showing the whole message and
   the recipient; this is the same principle one step earlier — the grant
   itself is the decision, and it should not be one click away by accident. */
function authoriseWrite(key,address){
  askModal('Allow sending from ' + (address||key) + '?',
    `This grants two permissions on this mailbox, in one Google consent
     screen: <b>mark a message read</b>, and <b>send a message you have
     written and pressed send on</b>.
     <br><br>
     It does not grant drafting, labelling, deleting, trashing, moving or
     archiving, and nothing in this project does any of those. Sending
     always shows you the whole message, the account it leaves from and the
     recipient first, and the recipient comes from the original message —
     never from anything typed here.
     <br><br>
     Take it back at any time with
     <code class="path">authorise_write.py --revoke</code>, or by deleting
     <code class="path">token_write_${esc(key)}.json</code>.`,
    [{label:'Open the consent screen', cls:'primary',
      fn:()=>authorise(key,'write')},
     {label:'Cancel', safe:true, fn:()=>{}}]);
}

/* ---- adding a mailbox --------------------------------------------------
   Two steps, and the form says so: this writes the entry in
   accounts.yaml, and the credential boxes it creates are filled in and
   saved afterwards. They are kept apart because accounts.yaml must never
   hold a password — config.load_roster() rejects the whole file if one
   appears in it, so a form that posted both together would be one slip
   away from breaking every script at once. */
function toggleAddAccount(){
  const box=document.getElementById('addAccount');
  if(!box) return;
  if(box.innerHTML){ box.innerHTML=''; return; }
  box.innerHTML=`<div class="addform">
    <h4>Add a mailbox</h4>
    <p class="ahint">Writes an entry to
      <code class="path">accounts.yaml</code>. Its password is a separate
      step, in the boxes that appear afterwards — the roster file never
      holds one.</p>
    <div class="cfields">
      <div class="cf">
        <label for="na_addr">Address</label>
        <input id="na_addr" type="email" autocomplete="off" spellcheck="false"
          placeholder="you@example.com" oninput="suggestAccountKey()">
        <div class="cd">The mailbox this account reads.</div>
      </div>
      <div class="cf">
        <label for="na_label">Name</label>
        <input id="na_label" type="text" autocomplete="off"
          placeholder="Business (IMAP)">
        <div class="cd">How it is named in summaries. Optional.</div>
      </div>
      <div class="cf">
        <label for="na_key">Key</label>
        <input id="na_key" type="text" autocomplete="off" spellcheck="false"
          placeholder="business" oninput="this.dataset.touched='1'">
        <div class="cd">Lowercase, no spaces. Becomes
          <code class="path">token_&lt;key&gt;.json</code> and the
          <code class="path">MAILROOM_IMAP_&lt;KEY&gt;_*</code> names.</div>
      </div>
      <div class="cf">
        <label>Type</label>
        <div class="rgroup">
          <label><input type="radio" name="na_route" value="imap" checked>
            IMAP</label>
          <label><input type="radio" name="na_route" value="gmail">
            Gmail</label>
        </div>
        <div class="cd">Gmail authorises in a browser and needs no
          password here.</div>
      </div>
    </div>
    <div class="cactions">
      <button class="btn primary" onclick="addAccount()">Add mailbox</button>
      <button class="btn" onclick="toggleAddAccount()">Cancel</button>
      <span class="cresult" id="na_result"></span>
    </div>
  </div>`;
  const addr=document.getElementById('na_addr');
  if(addr) addr.focus();
}

/* The key the reader would have typed, offered so they do not have to.
   Only while the box is untouched: overwriting something typed by hand
   would be the form arguing with them. */
function suggestAccountKey(){
  const key=document.getElementById('na_key');
  if(!key || key.dataset.touched==='1') return;
  const addr=(document.getElementById('na_addr')||{}).value||'';
  const taken=new Set(((CREDS||{}).accounts||[]).map(a=>a.key));
  let base=addr.split('@')[0].toLowerCase()
    .replace(/[^a-z0-9_]+/g,'_').replace(/^_+|_+$/g,'').slice(0,24);
  if(!base) { key.value=''; return; }
  if(!/^[a-z]/.test(base)) base='a'+base;
  let candidate=base, n=2;
  while(taken.has(candidate)) candidate=base+(n++);
  key.value=candidate;
}

function addAccount(){
  const val=id=>((document.getElementById(id)||{}).value||'').trim();
  const out=document.getElementById('na_result');
  const route=(document.querySelector('input[name="na_route"]:checked')
               ||{}).value||'imap';
  const body={address:val('na_addr'), label:val('na_label'),
              key:val('na_key'), route:route};
  if(!body.address){
    if(out){ out.className='cresult bad'; out.textContent='An address is required.'; }
    return;
  }
  if(out){ out.className='cresult'; out.textContent='Adding…'; }
  fetch(ACCOUNTS_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body)})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{
      notify('Mailbox added', (j.next_step||''), {kind:'ok'});
      const box=document.getElementById('addAccount');
      if(box) box.innerHTML='';
      renderCredentials();
    })
    .catch(err=>{
      if(out){ out.className='cresult bad';
               out.textContent=String(err.message||err); }
    });
}

/* Which boxes belong to which account, without trusting the DOM order. */
function credFieldsFor(key){
  if(!CREDS) return [];
  if(!key) return CREDS.shared||[];
  const account=(CREDS.accounts||[]).find(a=>a.key===key);
  return account?(account.fields||[]):[];
}

/* What is in the boxes for one account, as Save and Test both send it. */
function typedCredentials(key){
  const values={};
  credFieldsFor(key).forEach(f=>{
    const el=document.getElementById('cred_'+f.name);
    if(!el) return;
    const typed=el.value;
    /* An untouched password box is empty and means nothing: sending "" for
       it would clear a working password because the reader changed the
       port. Only a box with something in it is a change. */
    if(f.secret && typed==='') return;
    values[f.name]=typed;
  });
  return values;
}

function saveCredentials(key){
  const values=typedCredentials(key);
  const out=document.getElementById('cres_'+key);
  if(!Object.keys(values).length){
    if(out){ out.className='cresult'; out.textContent='Nothing to save.'; }
    return;
  }
  if(out){ out.className='cresult'; out.textContent='Saving…'; }
  fetch(CREDENTIALS_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      body:JSON.stringify({values:values})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{
      notify('Saved to .env',
        (j.saved||[]).length
          ? (j.saved||[]).length+' setting'+((j.saved||[]).length===1?'':'s')
            +' written. Press Test connection to try them.'
          : 'Nothing had changed.',
        {kind:'ok'});
      renderCredentials();      /* re-read: the boxes now show what is set */
    })
    .catch(err=>{
      if(out){ out.className='cresult bad';
               out.textContent=String(err.message||err); }
    });
}

function testCredentials(key){
  const out=document.getElementById('cres_'+key);
  if(out){ out.className='cresult'; out.textContent='Connecting…'; }
  fetch(TEST_CREDENTIALS_URL,{method:'POST',
      headers:{'Content-Type':'application/json'},
      /* What is typed, saved or not (2026-10-14): a new password can be
         tried before it is kept. The server lays it over .env for this
         one login and writes it nowhere. */
      body:JSON.stringify({account:key, values:typedCredentials(key)})})
    .then(r=>r.json().catch(()=>({})).then(j=>{
      if(!r.ok) throw new Error(j.error||('HTTP '+r.status));
      return j;
    }))
    .then(j=>{
      if(!out) return;
      const unsaved=(j.unsaved||[]).length;
      out.className='cresult '+(j.ok?'ok':'bad');
      out.textContent=(j.detail||(j.ok?'Connected.':'Refused.'))
        +(unsaved?(j.ok?' Tested as typed — not saved yet, press Save to keep it.'
                       :' Tested as typed; nothing was saved.'):'');
    })
    .catch(err=>{
      if(out){ out.className='cresult bad';
               out.textContent=String(err.message||err); }
    });
}

/* Corrections, in the order they can be trusted.

   The build-time set is what r.bucket already reflects. This browser's
   cache goes on top, because it may hold one made while serve.py was down
   and never stored. The store is asked last and wins outright when it
   answers: it is the only copy shared between browsers, and it is the copy
   the next build will read. */
CORR=indexCorrections(
  (DATA.corrections||[]).concat(loadJson(CORR_KEY,[])||[]));

function hydrateCorrections(){
  return fetch(CORRECTIONS_URL,{cache:'no-store'})
    .then(r=>r.ok?r.json():Promise.reject(new Error('HTTP '+r.status)))
    .then(j=>{
      if(!j||!j.corrections) return;
      CORR=indexCorrections(j.corrections);
      saveCorrections();
      render();
      if(document.getElementById('view-settings').classList.contains('on'))
        renderSettings();
    })
    .catch(()=>{});   /* the page works from its own copy; the banner that
                         matters is the one /crm/save already raises */
}

renderTabs();
renderHealth();
renderReminders();
syncHeaderOffset();
document.body.style.setProperty('--row-pad',
  PREFS.density==='compact'?'8px':'15px');
render();
/* Last, and after the first paint: the page is usable from the build
   immediately, and stored work folds in when the store answers. */
/* resumePanel runs after hydrate either way: a contact should reopen even
   when the endpoint is down, and opening it before the stored edits land
   would show values that change under the reader a moment later. */
Promise.resolve(hydrate()).catch(()=>{}).then(resumePanel)
  .then(retryUnmarked).then(loadCalendarState).then(loadReminders)
  .then(loadPipeline).then(loadDisciplines).then(checkStrandedSends)
  .then(checkDuplicates).then(pullIntake);
hydrateCorrections();
</script>
__DEV_RELOAD__
</body>
</html>
"""

# Emitted only into a page built in dev, so a page someone is *using*
# never polls anything. It watches what the rebuild watches: the endpoint
# answers with the newest mtime across the build's inputs, so a number
# that moved means a reload will produce a different page.
#
# A poll rather than a websocket, and no watcher process: one stat sweep a
# second against a server already running is cheaper than a second process
# to keep alive, and it recovers from the endpoint restarting by doing
# nothing special.
DEV_RELOAD_SCRIPT = """<script>
/* Dev only. Saving a file reloads this page about a second later. */
(() => {
  /* Ask the server that served this page, so a dev run on another port
     watches itself rather than whatever is on the default one. Opened as
     a file there is no such server, so fall back to where it lives. */
  const base = location.protocol.indexOf('http') === 0
    ? location.origin : 'http://127.0.0.1:8765';
  let seen = null;
  setInterval(async () => {
    try {
      const r = await fetch(base + '/__dev/version', {cache:'no-store'});
      if(!r.ok) return;                       /* built in dev, served not */
      const {v} = await r.json();
      if(seen === null){ seen = v; return; }  /* first answer is the baseline */
      if(v !== seen) location.reload();
    } catch (e) { /* endpoint restarting; the next tick will find it */ }
  }, 1000);
})();
</script>"""


if __name__ == "__main__":
    build()
