"""The try-it demo (slice 21).

A visitor presses "Try the demo" and gets their own throw-away account with
three made-up mailboxes, made-up conversations, contacts (CRM) and projects (Pipeline). Everything here is invented
(example.* addresses, no real people or companies). A demo account:

- has no password and no sign-in link; the visitor holds only a session;
- is never read by the worker, never mailed, never counted on the admin page;
- cannot connect a mailbox, send mail (a reply "goes nowhere"), change settings,
  export, or ask the AI; the app refuses those routes for demo users;
- is deleted every night (and each press of the button makes a fresh one).

Mail bodies are shown from the text below, never fetched from any server.
"""

import json
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select

from . import conversations, projects as pj, tags as tg
from .models import (Board, BoardEdit, BoardOutcome, BoardStage, IntakeEntry, UserPref, Tag, TagEdit, ContactField, ContactFieldValue, Category, CategoryEdit, CategoryRule, Contact, ContactEdit, ContactEmail, ContactMerge, Project, ProjectEdit, ProjectThread, ConversationRule, Mailbox, Message, Outbox, PileRule, Reminder,
                     SenderRule, Session, User, UserDay)

DEMO_DOMAIN = "demo.invalid"
RESET_HOUR_UTC = 3
HOSTS = "demo.invalid"

# (label, address)
MAILBOXES = [("Studio", "you@studio.example"), ("Consulting", "you@consulting.example"),
             ("Personal", "you@home.example")]

# mailbox index, key, direction, days ago, hours, from (name, addr), subject, text,
# in_reply_to key, bulk, unread
_C = [
    (0, "q1", "inbox", 3, 2, ("Marta Keller", "marta@brightpath.example"),
     "Quote for the spring brochure",
     "Hi, could you send me a quote for the spring brochure? Twelve pages, two rounds of "
     "changes. We would like to start in March, so a rough price by Friday would help a lot.\n\nThanks, Marta",
     None, False, True),
    (0, "q2", "inbox", 6, 4, ("Tom Vermeer", "tom@vermeer-bikes.example"),
     "Logo files",
     "Hello! Could you send the logo files again, the vector ones? The printer is asking.\n\nTom",
     None, False, True),
    (0, "q3a", "inbox", 9, 1, ("Priya Nair", "priya@northwind.example"),
     "Workshop in April?",
     "Are you free for a half-day workshop on 16 April? Happy to work around your calendar.\n\nPriya",
     None, False, False),
    (0, "q3b", "sent", 8, 3, ("You", "you@studio.example"),
     "Re: Workshop in April?",
     "Yes, the 16th works. Mornings are best for me.\n\nSpeak soon",
     "q3a", False, False),
    (0, "inv", "inbox", 2, 5, ("Billing", "billing@cloudhost.example"),
     "Invoice 2026-1187 is ready",
     "Your invoice for EUR 24.00 is ready. Payment is taken automatically on the 1st.",
     None, False, True),
    (0, "news1", "inbox", 1, 3, ("Design Weekly", "hello@designweekly.example"),
     "This week: five tools worth a look",
     "Five tools worth a look this week, a short read on type scales and a link round-up.",
     None, True, True),
    (1, "c1", "inbox", 5, 3, ("Jonas Albrecht", "jonas@harbourlogistics.example"),
     "Contract: one question before I sign",
     "Thanks for the draft. One question before I sign: can the notice period be 30 days "
     "instead of 60? Everything else looks fine to me.\n\nJonas",
     None, False, True),
    (1, "c2", "inbox", 12, 2, ("Elena Rossi", "elena@rossi-partners.example"),
     "Intro call?",
     "A friend suggested we talk about a project for the autumn. Do you have 20 minutes next week?\n\nElena",
     None, False, False),
    (1, "sec", "inbox", 1, 6, ("Security", "no-reply@accounts.example"),
     "New sign-in to your account",
     "We noticed a new sign-in to your account from a laptop. If this was you, no action is needed.",
     None, False, True),
    (1, "ev", "inbox", 4, 2, ("Meetup Team", "events@founders-meetup.example"),
     "Invitation: Founders meetup on 3 December",
     "You are invited to the Founders meetup on 3 December at 18:00. Come for the talks, stay for the snacks.",
     None, False, False),
    (2, "p1", "inbox", 2, 1, ("Sam", "sam@family.example"),
     "Sunday lunch?",
     "Are you coming on Sunday? Mum is cooking and wants to know how many we are.\n\nSam",
     None, False, True),
    (2, "p2", "inbox", 14, 1, ("Library", "no-reply@library.example"),
     "Your books are due soon",
     "Two books are due back on 2 December. You can renew them online.",
     None, False, False),
]

# Tags (disciplines) with their colours.
TAGS = [("Design", "#38bdf8"), ("Consulting", "#a78bfa"), ("Workshop", "#f59e0b"), ("Print", "#34d399")]

# key: name, address, company, what they do, place, phone, tags, confirmed, follow-up in days (None = no reminder), notes.
# Phone numbers come from the ranges Ofcom keeps free for fiction.
PEOPLE = {
    "marta": ("Marta Keller", "marta@brightpath.example", "Brightpath", "Marketing lead", "Berlin", "+44 20 7946 0101",
              "Design, Print", True, 2, "Met at the spring fair. Likes short mails and clear prices."),
    "tom": ("Tom Vermeer", "tom@vermeer-bikes.example", "Vermeer Bikes", "Owner", "Utrecht", "+44 20 7946 0102",
            "Design", True, None, "Made the logo for the shop last year."),
    "priya": ("Priya Nair", "priya@northwind.example", "Northwind", "Head of learning", "London", "+44 20 7946 0103",
              "Workshop", True, 5, "Books two workshops a year. Mornings work best."),
    "jonas": ("Jonas Albrecht", "jonas@harbourlogistics.example", "Harbour Logistics", "Operations director", "Hamburg",
              "+44 20 7946 0104", "Consulting", True, 1, "Wants a 30 day notice period in the contract."),
    "elena": ("Elena Rossi", "elena@rossi-partners.example", "Rossi & Partners", "Partner", "Milan", "",
              "Consulting", False, None, "Came through a friend. Planning something for the autumn."),
    "sam": ("Sam", "sam@family.example", "", "", "", "", "", True, None, "Sunday lunch, usually at one."),
    "lucia": ("Lucia Ferro", "lucia@atelier-ferro.example", "Atelier Ferro", "Photographer", "Lisbon", "+44 20 7946 0105",
              "Design", True, None, "Good eye for product photos. Ask two weeks ahead."),
    "owen": ("Owen Clarke", "owen@papermill.example", "Papermill", "Print production", "Leeds", "+44 20 7946 0106",
             "Print", True, None, "Prints on recycled stock. Files as PDF, bleed 3 mm."),
    "ingrid": ("Ingrid Solberg", "ingrid@fjordfoods.example", "Fjord Foods", "Brand manager", "Oslo", "",
               "Design, Workshop", True, 9, "Happy with the packaging. New range next year."),
    "mateo": ("Mateo Cruz", "mateo@cruz-coffee.example", "Cruz Coffee", "Founder", "Madrid", "", "Design", False, None, ""),
    "hanna": ("Hanna Lindqvist", "hanna@civichall.example", "Civic Hall", "Events", "Stockholm", "", "Workshop", True, None,
              "Runs the autumn talks."),
    "papermill": ("Papermill", "hello@papermill.example", "Papermill", "", "Leeds", "+44 20 7946 0107", "Print", True, None,
                  "Opening hours 8 to 16."),
}

# title, person, stage, outcome, next step, due in days (None = no date), discipline, linked conversation, notes
PROJECTS = [
    ("Spring brochure", "marta", "open", "", "Send the quote", 1, "Print", "q1", "Twelve pages, two rounds of changes. Start in March."),
    ("Autumn project", "elena", "open", "", "Plan a call of 20 minutes", 4, "Consulting", "c2", ""),
    ("New logo for the coffee bags", "mateo", "open", "", "", None, "Design", None, "Saw the work for Vermeer Bikes."),
    ("Half-day workshop in April", "priya", "talking", "", "Send the programme", 6, "Workshop", "q3a", "16 April, in the morning."),
    ("Talk at the autumn series", "hanna", "talking", "", "Suggest two subjects", 12, "Workshop", None, ""),
    ("Harbour Logistics: yearly contract", "jonas", "waiting", "", "Answer on the notice period", 2, "Consulting", "c1",
     "Everything agreed except the notice period."),
    ("Packaging, new range", "ingrid", "active", "", "First sketches", 8, "Design", None, "Four products."),
    ("Bike shop window", "tom", "active", "", "Send the vector files", 3, "Design", "q2", ""),
    ("Product photos", "lucia", "closed", "won", "", None, "Design", None, "Delivered and paid."),
    ("Trade fair stand", "ingrid", "closed", "not_now", "", None, "Design", None, "Back on the table next year."),
]


def _mid(key, user_id):
    return f"<{key}.{user_id}@{DEMO_DOMAIN}>"


def full_text(msg):
    """The made-up body for a demo message (its preview if none is known)."""
    for item in _C:
        if (msg.message_id_raw or "").startswith(f"<{item[1]}."):
            return item[7]
    return msg.preview


def active_count(db):
    return db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))) or 0


def create(db, now: datetime | None = None, limit: int = 200):
    """Make a fresh demo user with seeded mailboxes. Returns the user, or None
    when too many demos exist right now."""
    now = now or datetime.now(timezone.utc)
    if active_count(db) >= limit:
        return None
    user = User(email=f"demo-{secrets.token_hex(6)}@{DEMO_DOMAIN}", is_demo=True,
                morning_enabled=False, created_at=now)
    db.add(user)
    db.flush()
    boxes = []
    for label, addr in MAILBOXES:
        mb = Mailbox(user_id=user.id, label=label, imap_host=HOSTS, imap_port=993,
                     username=addr, password_enc="", password_len=0, smtp_host=HOSTS,
                     smtp_port=587, sent_folder="Sent", inbox_uidvalidity="1",
                     sent_uidvalidity="1", last_attempt_at=now,
                     last_sync_at=now - timedelta(minutes=2), months_read=12)
        db.add(mb)
        boxes.append(mb)
    db.flush()
    uid = 0
    ids, seeded = {}, {}
    for (bi, key, direction, days, hours, (name, addr), subject, text,
         parent, bulk, unread) in _C:
        uid += 1
        mb = boxes[bi]
        mine = MAILBOXES[bi][1]
        when = now - timedelta(days=days, hours=hours)
        mid = _mid(key, user.id)
        ids[key] = mid
        to = [{"name": "You", "email": mine}] if direction == "inbox" else \
             [{"name": "Priya Nair", "email": "priya@northwind.example"}]
        seeded[key] = Message(
            user_id=user.id, mailbox_id=mb.id, direction=direction, uid=uid,
            message_id_raw=mid, in_reply_to=ids.get(parent) if parent else None,
            references=ids.get(parent) if parent else None,
            thread_id=ids.get(parent, mid) if parent else mid,
            from_addr=addr, from_name=name,
            to_json=json.dumps(to), subject=subject, date=when,
            preview=text[:200], unread=unread, bulk=bulk, fetched_at=when)
        db.add(seeded[key])
    # Needs you is the Mac's: mail from people you have written to. The demo has written to its regular correspondents.
    for who, addr in (("Marta Keller", "marta@brightpath.example"), ("Tom Vermeer", "tom@vermeer-bikes.example"),
                      ("Jonas Albrecht", "jonas@harbourlogistics.example"), ("Sam", "sam@family.example")):
        uid += 1
        when = now - timedelta(days=90)
        db.add(Message(
            user_id=user.id, mailbox_id=boxes[0].id, direction="sent", uid=uid, message_id_raw=_mid(f"old{uid}", user.id),
            thread_id=_mid(f"old{uid}", user.id), from_addr=MAILBOXES[0][1], from_name="You",
            to_json=json.dumps([{"name": who, "email": addr}]), subject="Earlier", date=when,
            preview="", unread=False, bulk=False, fetched_at=when))
    _seed_crm(db, user, now, seeded)
    db.commit()
    return user


def _seed_crm(db, user, now, seeded):
    """The made-up people, projects and one new person of this demo. `seeded` = {key: Message} of the conversations."""
    def day(n):
        return (now + timedelta(days=n)).date().isoformat() if n is not None else ""

    for i, (name, color) in enumerate(TAGS):
        db.add(Tag(user_id=user.id, name=name, name_key=tg.norm(name), color=color, position=i + 1))
    made = now - timedelta(days=60)
    people = {}
    for key, (name, addr, org, job, place, phone, tags, confirmed, follow, notes) in PEOPLE.items():
        c = Contact(user_id=user.id, name=name, email=addr, org_name=org, job_title=job, location=place, phone=phone,
                    tags=tags, notes=notes, confirmed=confirmed, follow_up=day(follow), source="manual",
                    kind="organisation" if name == org else "person", created_at=made, updated_at=made)
        db.add(c)
        db.flush()
        db.add(ContactEmail(user_id=user.id, contact_id=c.id, email=addr))
        people[key] = c.id
    board = Board(user_id=user.id, name="Pipeline", position=0, created_at=made)
    db.add(board)
    db.flush()
    for i, (key, name) in enumerate(pj.STAGES):
        db.add(BoardStage(user_id=user.id, board_id=board.id, key=key, name=name, position=i,
                          is_final=i == len(pj.STAGES) - 1))
    for i, (key, name) in enumerate(pj.OUTCOMES):
        db.add(BoardOutcome(user_id=user.id, board_id=board.id, key=key, name=name, position=i))
    threads = conversations.thread_keys(list(seeded.values()), {a for _, a in MAILBOXES})
    for i, (title, who, stage, outcome, step, due, discipline, mail, notes) in enumerate(PROJECTS):
        p = Project(user_id=user.id, title=title, contact_id=people[who], org_name=PEOPLE[who][2], notes=notes,
                    next_step=step, due=day(due), stage=stage, outcome=outcome, rank=float(i + 1), board_id=board.id,
                    discipline=discipline, created_at=now - timedelta(days=30 - i), updated_at=now - timedelta(days=3),
                    closed_at=now - timedelta(days=10) if stage == "closed" else None)
        db.add(p)
        db.flush()
        if mail:
            m = seeded[mail]
            db.add(ProjectThread(user_id=user.id, project_id=p.id, thread_key=threads[m.id], message_id=m.id))
    db.add(IntakeEntry(user_id=user.id, created_at=now - timedelta(hours=5), name="Noor Haddad",
                       email="noor@lanternfilms.example", company="Lantern Films", role="Producer", location="Antwerp",
                       note="We talked after the meetup. Let's plan the titles for the new film.", catch_up_on=day(10)))


def last_reset(now: datetime) -> datetime:
    t = now.replace(hour=RESET_HOUR_UTC, minute=0, second=0, microsecond=0)
    return t if t <= now else t - timedelta(days=1)


def purge(db, now: datetime | None = None) -> int:
    """The nightly reset: delete every demo account made before the last
    reset time. Returns how many were removed."""
    now = now or datetime.now(timezone.utc)
    ids = list(db.scalars(select(User.id).where(User.is_demo.is_(True),
                                                User.created_at < last_reset(now))))
    for uid in ids:
        for model in (IntakeEntry, UserPref, BoardEdit, BoardOutcome, BoardStage, Board, TagEdit, ContactFieldValue, ContactField, Tag, CategoryEdit, CategoryRule, Category, ProjectEdit, ProjectThread, Project, ContactMerge, ContactEdit, ContactEmail, Contact,
                      UserDay, Outbox, Reminder, PileRule, ConversationRule, SenderRule,
                      Message, Mailbox, Session):
            db.execute(delete(model).where(model.user_id == uid))
        db.execute(delete(User).where(User.id == uid, User.is_demo.is_(True)))
    db.commit()
    return len(ids)
