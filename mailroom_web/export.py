"""Your data: one zip with everything Mailroom keeps about you, in plain files.

Contents: contacts (vCard and CSV), reminders, corrections, "needs no reply"
rules, and the conversation list (headers only, as CSV and JSON). Mail text is
not stored here, so it cannot be in the export. Built in memory per request;
nothing is written to disk and nothing is logged.
"""

import csv
import hmac
import io
import json
import zipfile
from datetime import timedelta

from .security import derive_key

LINK_DAYS = 7


def _safe_cell(value):
    """A cell that starts like a formula would run in Excel: defuse it with a quote."""
    text = "" if value is None else str(value) if not isinstance(value, str) else value
    if text[:1] in ("=", "+", "-", "@", "\t", "\r", "\n"):
        return "'" + text
    return text


def _csv(rows, header):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    for r in rows:
        w.writerow([_safe_cell(v) for v in r])
    return out.getvalue()


def _vcard_escape(text):
    text = (text or "").replace("\r", " ").replace("\n", " ")
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,")


def contacts_vcf(book) -> str:
    """The address book as vCard 3.0 (one card per contact)."""
    cards = []
    for c in book:
        lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{_vcard_escape(c['name'] or c['email'])}"]
        if c["kind"] == "organisation":
            lines.append(f"ORG:{_vcard_escape(c['name'])}")
        elif c["organisation"]:
            lines.append(f"ORG:{_vcard_escape(c['organisation'])}")
        for e in [c["email"]] + list(c["other_emails"]):
            if e:
                lines.append(f"EMAIL:{_vcard_escape(e)}")
        if c["job_title"]:
            lines.append(f"TITLE:{_vcard_escape(c['job_title'])}")
        if c["phone"]:
            lines.append(f"TEL:{_vcard_escape(c['phone'])}")
        for link in c["links"]:
            lines.append(f"URL:{_vcard_escape(link)}")
        if c["location"]:
            lines.append(f"ADR:;;{_vcard_escape(c['location'])};;;;")
        if c["tags"]:
            lines.append(f"CATEGORIES:{','.join(_vcard_escape(t) for t in c['tags'])}")
        if c["notes"]:
            lines.append(f"NOTE:{_vcard_escape(c['notes'])}")
        cards.append("\r\n".join(lines) + "\r\nEND:VCARD\r\n")
    return "".join(cards)


CONTACT_CSV_HEADER = ["hidden", "name", "kind", "email", "other_emails", "organisation", "job_title", "phone",
                      "links", "location", "tags", "notes", "follow_up", "first_contact", "last_contact",
                      "messages_from_them", "messages_to_them"]


def contacts_csv(book) -> str:
    return _csv([("yes" if c.get("hidden") else "", c["name"], c["kind"], c["email"],
                  "; ".join(c["other_emails"]), c["organisation"], c["job_title"], c["phone"],
                  " ".join(c["links"]), c["location"], ", ".join(c["tags"]), c["notes"], c["follow_up"],
                  c["first_contact"], c["last_contact"], c["messages_from_them"], c["messages_to_them"])
                 for c in book], CONTACT_CSV_HEADER)


def make_zip(data) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        contacts = data["contacts"]
        z.writestr("contacts.csv", _csv(
            [(c["name"], c["email"], c["received"], c["sent"], c["last"]) for c in contacts],
            ["name", "email", "messages_from_them", "messages_to_them", "last_contact"]))
        book = data.get("contact_book", [])
        cards = []
        z.writestr("address_book.vcf", contacts_vcf(book))
        cards = []
        for c in contacts:
            cards.append("BEGIN:VCARD\r\nVERSION:3.0\r\n"
                         f"FN:{_vcard_escape(c['name'] or c['email'])}\r\n"
                         f"EMAIL:{_vcard_escape(c['email'])}\r\nEND:VCARD\r\n")
        z.writestr("contacts.vcf", "".join(cards))
        z.writestr("address_book.csv", contacts_csv(book))
        z.writestr("address_book.json", json.dumps(book, indent=1, ensure_ascii=False))
        projects = data.get("project_book", [])
        z.writestr("projects.csv", _csv(
            [(r["title"], r["contact"], r["organisation"], r["board"], r["stage"], r["outcome"], r["next_step"], r["due"],
              r["notes"], "yes" if r["archived"] else "", r["created"], r["closed"], r.get("discipline", "")) for r in projects],
            ["title", "contact", "organisation", "board", "stage", "outcome", "next_step", "due", "notes", "archived",
             "created", "closed", "discipline"]))
        z.writestr("preferences.json", json.dumps({**data.get("preferences", {}), "usage": data.get("usage", {})}, indent=1, ensure_ascii=False))
        z.writestr("boards.json", json.dumps(data.get("boards", []), indent=1, ensure_ascii=False))
        z.writestr("projects.json", json.dumps(projects, indent=1, ensure_ascii=False))
        z.writestr("reminders.csv", _csv(
            [(r["conversation"], r["remind_on"], r["created"]) for r in data["reminders"]],
            ["conversation", "comes_back_on", "created"]))
        z.writestr("corrections.csv", _csv(
            [(r["address"], r["pile"], r["created"]) for r in data["corrections"]],
            ["sender", "goes_in", "created"]))
        cats = data.get("categories", [])
        z.writestr("categories.csv", _csv(
            [(c["name"], c["kind"], c["color"], "yes" if c["hidden"] else "", c["note"],
              "; ".join(r["text"] for r in c["rules"])) for c in cats],
            ["name", "kind", "colour", "hidden", "note", "rules"]))
        z.writestr("categories.json", json.dumps(cats, indent=1, ensure_ascii=False))
        z.writestr("tags.csv", _csv(
            [(t["name"], t["color"], t["count"]) for t in data.get("tags", [])], ["tag", "colour", "contacts"]))
        z.writestr("contact_fields.csv", _csv(
            [(f["label"], f["type"], "; ".join(f["choices"]), "yes" if f["column"] else "")
             for f in data.get("contact_fields", [])], ["label", "type", "choices", "shown_as_column"]))
        z.writestr("needs_no_reply.csv", _csv(
            [(r["kind"], r["what"], r["created"]) for r in data["rules"]],
            ["kind", "conversation_or_sender", "created"]))
        z.writestr("intake.csv", _csv(
            [(r["created"], r["name"], r["email"], r["phone"], r["company"], r["role"], r["note"], r["catch_up_on"],
              r["collected"]) for r in data.get("intake", [])],
            ["created", "name", "email", "phone", "company", "role", "note", "catch_up_on", "collected"]))
        z.writestr("feedback.csv", _csv(
            [(r["created"], r["screen"], r["text"]) for r in data.get("feedback", [])],
            ["created", "screen", "text"]))
        z.writestr("unsent_replies.csv", _csv(          # owner decision 18 Dec 2026: the person's own words, while kept (7 days)
            [(r["failed"], "; ".join(r["to"]), "; ".join(r["cc"]), r["subject"], r["text"])
             for r in data.get("failed_replies", [])], ["failed", "to", "cc", "subject", "text"]))
        conv = data["conversations"]
        z.writestr("conversations.csv", _csv(
            [(c["date"], c["direction"], c["mailbox"], c["from"], c["to"], c["cc"], c["subject"],
              c["conversation"]) for c in conv],
            ["date", "direction", "mailbox", "from", "to", "cc", "subject", "conversation"]))
        z.writestr("conversations.json", json.dumps(conv, indent=1, ensure_ascii=False))
        z.writestr("README.txt",
                   "Everything Mailroom keeps about you. Message text is not stored by Mailroom, "
                   "so it is not here; your mail stays in your own mailbox. The one exception is a reply of "
                   "yours that could not be sent: your own words are kept for 7 days and are in unsent_replies.csv.\n")
    return buf.getvalue()


def link_token(secret_key, user_id, expires) -> str:
    key = derive_key(secret_key, "export-link")
    return hmac.new(key, f"user:{user_id}:{expires}".encode(), "sha256").hexdigest()


def link_ok(secret_key, user_id, expires, token, now) -> bool:
    expires = str(expires)
    if not token or not token.isascii() or not (expires.isascii() and expires.isdecimal()) or len(expires) > 12:
        return False
    if int(expires) < int(now.timestamp()):
        return False
    return hmac.compare_digest(link_token(secret_key, user_id, expires), token)


def download_url(settings, user_id, now) -> str:
    expires = int((now + timedelta(days=LINK_DAYS)).timestamp())
    return (f"{settings.base_url}/data/download?e={expires}"
            f"&t={link_token(settings.secret_key, user_id, expires)}")
