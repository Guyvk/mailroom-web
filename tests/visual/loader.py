"""Puts tests/visual/fixtures.json into the web app's database for one tenant (test-only).

Rows go in through the models directly (the real app never does this); the user is an ordinary,
non-demo user so every /m/ view is reachable. Mail text is not stored (store-less): only headers
and a preview, as sync would have stored them."""
import json
import pathlib
from datetime import datetime, timezone

from sqlalchemy import select

from mailroom_web.models import Contact, ContactEmail, Message, Project, User
from mailroom_web.tenant import TenantScope

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures.json"
STAGE_ORDER = {"open": 0, "talking": 1, "waiting": 2, "active": 3, "closed": 4}


def load_fixtures():
    return json.loads(FIXTURES.read_text())


def _dt(date, time="09:00"):
    return datetime.fromisoformat(f"{date}T{time}").replace(tzinfo=timezone.utc)


def load_into(factory, settings, box, email="visual@example.com", fx=None):
    """Returns the user id. Safe to call once per fresh database."""
    fx = fx or load_fixtures()
    with factory() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email)
            db.add(user)
            db.commit()
        scope = TenantScope(db, user, settings, box)
        boxes = {}
        for acc in fx["stats"]["accounts"]:
            label = "Work" if acc["key"] == "work" else "Home"
            boxes[acc["address"]] = scope.create_mailbox(
                label=label, imap_host="imap.example.com", imap_port=993, username=acc["address"],
                password="made-up-password", smtp_host="", smtp_port=587).id
        for i, r in enumerate(fx["rows"], start=1):
            db.add(Message(user_id=user.id, mailbox_id=boxes[r["account_address"]], direction="inbox", uid=i,
                           message_id_raw=r["mail_id"], thread_id=r["thread_id"], from_addr=r["email"], from_name=r["from"],
                           to_json=json.dumps(r["recipients"]["to"]), subject=r["subject"], date=_dt(r["date"], r["time"]),
                           preview=r["snippet"][:200], unread=r["unread"], bulk=r["bulk"]))
        # Mac bucket -> this app's pile; everything that is not "needsyou" must not wait on a reply
        pile = {"money": "money", "security": "security", "events": "events", "reading": "newsletters",
                "unsorted": "other", "music": "people", "product": "people"}
        seen = set()
        for r in fx["rows"]:
            if r["bucket"] != "needsyou" and r["email"] not in seen:
                seen.add(r["email"])
                m = next(x for x in db.scalars(select(Message).where(Message.user_id == user.id)) if x.message_id_raw == r["mail_id"])
                scope.never_reply_sender(m.id)
                scope.set_pile(m.id, pile[r["bucket"]])
        for rem in fx.get("reminders", []):
            m = next((x for x in db.scalars(select(Message).where(Message.user_id == user.id))
                      if x.message_id_raw == f"<{rem['message_id']}@x.example>"), None)
            if m is not None:
                scope.set_reminder(m.id, _dt(rem["due"], "09:00"))
        cids = {}
        for c in fx["contacts"]:
            row = Contact(user_id=user.id, name=c["display_name"], kind=c["kind"], email=c["email"], org_name=c["company"],
                          notes=c["notes"], follow_up=c["follow_up"], tags=c["discipline"], confirmed=bool(c.get("confirmed")), source="visual",
                          external_id=c["id"], first_contact=_dt(c["first_seen"]), last_contact=_dt(c["last_seen"]),
                          msg_in=c["message_count"], msg_out=c["message_count"] // 2)
            db.add(row)
            db.flush()
            db.add(ContactEmail(user_id=user.id, contact_id=row.id, email=c["email"]))
            cids[c["id"]] = row.id
        for o in fx["opportunities"]:
            db.add(Project(user_id=user.id, title=o["title"], contact_id=cids.get(o["contact_id"]), org_name=o["organisation"],
                           notes=o["notes"], next_step=o["next_step"], due=o["due"], stage=o["stage"], outcome=o["outcome"],
                           rank=o["rank"], source="visual", external_id=o["id"],
                           created_at=_dt(o["created_at"][:10]), updated_at=_dt(o["updated_at"][:10]),
                           closed_at=_dt(o["closed_at"][:10]) if o["closed_at"] else None))
        db.commit()
        return user.id
