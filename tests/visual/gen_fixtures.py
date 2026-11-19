"""Writes fixtures.json: made-up people and mail in the shape of the Mac page's DATA
(docs/mac-mailroom/reference/data-shape.json). Deterministic. Run: python -m tests.visual.gen_fixtures"""
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
SHAPE = HERE.parents[1] / "docs/mac-mailroom/reference/data-shape.json"
NOW = "2026-11-19T10:00:00"

FIRST = ["Ana", "Tom", "Mia", "Leo", "Ines", "Paul", "Sara", "Nico", "Eva", "Jonas", "Rita", "Hugo", "Lena",
         "Marco", "Nora", "Felix", "Clara", "Omar", "Tessa", "Ivo", "Greta", "Dina", "Luka", "Vera", "Axel"]
LAST = ["Lopes", "Becker", "Jansen", "Costa", "Moreau", "Weber", "Silva", "Rossi", "Berg", "Novak", "Faria",
        "Klein", "Duarte", "Ferri", "Haas", "Roth", "Pinto", "Amin", "Ward", "Moura", "Lund", "Neves", "Vidal",
        "Stein", "Cruz"]
COMPANIES = ["Studio Norte", "Becker Bau", "Jansen Audio", "Costa Films", "Atelier Moreau", "Weber Press"]
DISCIPLINES = [{"name": "Film", "color": "#7cc4ff"}, {"name": "Music", "color": "#c3a6ff"},
               {"name": "Press", "color": "#f0c36d"}]
STAGES = ["open", "talking", "waiting", "active", "closed"]
BUCKETS_IN_ORDER = ["needsyou", "money", "security", "events", "music", "product", "reading", "unsorted"]
ACCOUNTS = [("work", "me@example.com", "Work"), ("home", "me@home.example", "Home")]
SUBJECTS = {
    "needsyou": ["Quote for the spring catalogue", "Photos for Thursday", "Question about the schedule",
                 "Can we move the call?", "Draft contract attached", "Lunch next week?"],
    "money": ["Invoice 0001 question", "Payment received", "Tax office: notice", "Receipt for your order"],
    "security": ["New sign-in to your account", "Your code has changed"],
    "events": ["Invitation: launch night", "Your booking is confirmed", "Workshop on Friday"],
    "music": ["New promo from the label", "Venue availability in March", "Release plan"],
    "product": ["Your plan renews soon", "What is new this month"],
    "reading": ["This week in paper and print", "The Sunday read", "Ten links worth your time"],
    "unsorted": ["Hello", "Following up"],
}


def people():
    out = []
    for i, (f, l) in enumerate(zip(FIRST, LAST)):
        out.append({"name": f"{f} {l}", "email": f"{f}.{l}".lower() + "@" + COMPANIES[i % 6].lower().replace(" ", "-") + ".example",
                    "company": COMPANIES[i % 6]})
    return out


def build():
    ppl = people()
    rows, n = [], 0
    need_emails = set()
    for bi, b in enumerate(BUCKETS_IN_ORDER):
        count = {"needsyou": 9, "money": 5, "security": 3, "events": 4, "music": 4, "product": 4, "reading": 6, "unsorted": 5}[b]
        for k in range(count):
            n += 1
            j = n * 3
            while b != "needsyou" and ppl[j % len(ppl)]["email"] in need_emails:
                j += 1                                   # people who wait on you stay in Needs you
            p = ppl[j % len(ppl)]
            acc = ACCOUNTS[n % 2]
            subj = SUBJECTS[b][k % len(SUBJECTS[b])]
            day = 1 + (n * 2) % 19
            # the first needsyou conversation has three messages: the folded thread
            thread = "t-folded" if b == "needsyou" and k < 3 else f"t{n}"
            if thread == "t-folded":
                p, subj = ppl[0], SUBJECTS["needsyou"][0]
            bulk = b in ("reading", "product")
            if b == "needsyou":
                need_emails.add(p["email"])
            rows.append({
                "id": f"m{n:03d}", "bucket": b, "reason": "", "thread": None,
                "from": ("News" if bulk else p["name"]), "email": ("news@" + p["email"].split("@")[1] if bulk else p["email"]),
                "initials": "".join(w[0] for w in p["name"].split()[:2]), "account": acc[2], "account_address": acc[1],
                "date": f"2026-11-{day:02d}", "time": f"{8 + n % 10:02d}:{(n * 7) % 60:02d}", "unread": n % 3 == 0,
                "subject": subj, "snippet": f"{subj}. A short made-up preview of the message, about one line long.",
                "body": f"Hello,\n\n{subj}. This is made-up text for the picture comparison.\n\nBest,\n{p['name'].split()[0]}",
                "redacted": {}, "cc": [], "recipients": {"to": [{"name": "Me", "email": acc[1]}], "cc": []},
                "crm": None, "bulk": bulk, "domain": p["email"].split("@")[1], "thread_id": thread, "mail_id": f"<m{n:03d}@x.example>"})
    order = {b: i for i, b in enumerate(BUCKETS_IN_ORDER)}
    rows.sort(key=lambda r: (r["date"], r["time"]), reverse=True)        # the Mac page lists newest first
    rows.sort(key=lambda r: order[r["bucket"]])
    contacts = []
    for i, p in enumerate(ppl):
        contacts.append({
            "id": f"c{i + 1:03d}", "display_name": p["name"], "email": p["email"], "alternate_emails": [], "email_tags": {},
            "company": p["company"], "kind": "person", "discipline": DISCIPLINES[i % 3]["name"] if i % 4 else "",
            "stage": "", "follow_up": ("2026-11-21 call about the catalogue" if i % 6 == 0 else ""),
            "notes": ("Met at the spring fair." if i % 3 == 0 else ""), "phone": [], "links": [],
            "confirmed": i % 2 == 0, "match_confidence": "high", "match_evidence": [], "candidates": [],
            "first_seen": f"2026-0{1 + i % 9}-10", "last_seen": f"2026-11-{1 + i % 18:02d}", "message_count": 3 + i,
            "same_company_others": [], "source_rows": [], "meetings": None, "whatsapp": None, "profile": None, "last_sent": None})
    opps = []
    for j in range(12):
        st = STAGES[j % 5]
        opps.append({
            "id": f"o{j + 1:03d}", "contact_id": f"c{j + 1:03d}", "title": f"{COMPANIES[j % 6]}: {['catalogue', 'film score', 'press kit', 'workshop'][j % 4]}",
            "notes": "", "next_step": ("Send the quote" if j % 2 == 0 else ""), "due": (f"2026-11-{20 + j % 8:02d}" if j % 3 == 0 else ""),
            "stage": st, "outcome": (["won", "lost", "not_now"][j % 3] if st == "closed" else ""), "message_id": "",
            "created_at": "2026-11-01T09:00:00", "updated_at": "2026-11-10T09:00:00", "closed_at": ("2026-11-12T09:00:00" if st == "closed" else ""),
            "organisation": COMPANIES[j % 6], "rank": float(j), "discipline": DISCIPLINES[j % 3]["name"], "archived_at": "", "attachments": []})
    reminders = [{"message_id": "m005", "date": "2026-11-19", "due": "2026-11-19", "subject": SUBJECTS["needsyou"][1],
                  "sender": ppl[3]["name"], "at": "2026-11-17T09:00:00"},
                 {"message_id": "m004", "date": "2026-11-22", "due": "2026-11-22", "subject": SUBJECTS["money"][0],
                  "sender": ppl[5]["name"], "at": "2026-11-17T09:00:00"}]
    corrections = [{"scope": "sender", "match": "news@" + COMPANIES[0].lower().replace(" ", "-") + ".example", "bucket": "reading",
                    "was": "unsorted", "subject": "The Sunday read", "at": "2026-11-15T09:00:00"}]
    shape = json.loads(SHAPE.read_text())
    buckets = [dict(b) for b in shape["buckets"]]
    accounts = [{"key": k, "address": a, "route": "imap", "ok": True, "error": "", "pending_setup": False, "warnings": [],
                 "count": sum(1 for r in rows if r["account_address"] == a), "from_previous_run": None} for k, a, _ in ACCOUNTS]
    stats = {"total": len(rows), "unread": sum(r["unread"] for r in rows), "accounts": accounts, "complete": True,
             "fetched_at": NOW, "redaction": {}, "redacted_messages": 0, "accounts_detail": accounts, "newest_message": NOW,
             "distinct_senders": len(ppl), "crm_senders": len(ppl), "crm_rows": len(contacts), "corrections": len(corrections),
             "contacts": {"present": True, "total": len(contacts), "with_email": len(contacts), "confirmed": 13, "with_candidates": 0,
                          "with_meetings": 0, "with_chat": 0, "with_profile": 0, "meetings_total": 0, "import": "", "built_at": NOW},
             "editable_fields": [], "files": {"messages": "", "contacts": "", "output": ""}}
    return {"rows": rows, "buckets": buckets, "stats": stats, "contacts": contacts, "corrections": corrections,
            "reminders": reminders, "opportunities": opps, "disciplines": DISCIPLINES}


if __name__ == "__main__":
    (HERE / "fixtures.json").write_text(json.dumps(build(), indent=1, ensure_ascii=False) + "\n")
