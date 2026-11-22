"""Sync API (slice 33): contacts and opportunities pushed by an outside source (the Mac app's
connector) and the web-side changes handed back. Tenant-scoped: every function takes a
TenantScope and touches only that user's rows.

Conflict rule: a record edited on the web after its last push keeps the web version; the
pushed version waits in `sync_conflicts` with both shown under Settings > Connected apps.
Nothing is ever silently lost.
"""

import json
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from . import crypto
from . import contacts as contacts_mod, projects as projects_mod
from fastapi import HTTPException
from .models import Contact, ContactEmail, Project, SyncConflict, utcnow

MAX_BODY = 5 * 1024 * 1024
MAX_ROWS = 2000
RATE_PER_MINUTE = 60
SOURCE_RE = r"^[a-z0-9_]{1,32}$"
Short = Field(default="", max_length=320)


class ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(min_length=1, max_length=100)
    name: str = Short
    kind: Literal["person", "organisation", "unknown"] = "unknown"
    email: str = Short
    other_emails: list[str] = Field(default_factory=list, max_length=20)
    organisation: str = Short
    job_title: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=100)
    links: list[str] = Field(default_factory=list, max_length=20)
    location: str = Field(default="", max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=30)
    notes: str = Field(default="", max_length=10000)
    follow_up: str = Field(default="", max_length=2000)
    first_contact: str | None = Field(default=None, max_length=40)
    last_contact: str | None = Field(default=None, max_length=40)


class OpportunityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(min_length=1, max_length=100)
    contact_external_id: str | None = Field(default=None, max_length=100)
    title: str = Field(min_length=1, max_length=300)
    organisation: str = Short
    notes: str = Field(default="", max_length=10000)
    next_step: str = Field(default="", max_length=500)
    due: str = Field(default="", max_length=10)
    stage: Literal["open", "talking", "waiting", "active", "closed"] = "open"
    outcome: Literal["", "won", "lost", "not_now"] = ""
    rank: float | None = Field(default=None, allow_inf_nan=False, ge=-1e12, le=1e12)
    archived: bool = False
    closed: str | None = Field(default=None, max_length=40)


class PushIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str = Field(pattern=SOURCE_RE)
    contacts: list[ContactIn] = Field(default_factory=list, max_length=MAX_ROWS)
    opportunities: list[OpportunityIn] = Field(default_factory=list, max_length=MAX_ROWS)


def _when(text):
    """An ISO date or datetime as an aware UTC datetime, or None if it is not one."""
    if not text:
        return None
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
        d = (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        return None
    return d if 1971 <= d.year <= 2200 else None


def _edited_on_web(rec):
    return rec.updated_at > (rec.synced_at or rec.created_at)


def _contact_values(c: dict) -> dict:
    return {"name": c["name"], "kind": c["kind"], "org_name": c["organisation"],
            "job_title": c["job_title"], "phone": c["phone"], "location": c["location"],
            "notes": c["notes"], "follow_up": c["follow_up"],
            "links": contacts_mod.clean_links("\n".join(c["links"])),
            "tags": contacts_mod.clean_tags(", ".join(c["tags"]))}


def _follow(scope, rec):
    """A contact that was merged into another stands for the one it was merged into."""
    seen = 0
    while rec is not None and rec.merged_into is not None and seen < 10:
        rec = scope.db.scalar(select(Contact).where(Contact.id == rec.merged_into,
                                                    Contact.user_id == scope.user.id))
        seen += 1
    return rec


def _contact_by_ext(scope, source, ext):
    return _follow(scope, scope.db.scalar(select(Contact).where(
        Contact.user_id == scope.user.id, Contact.source == source, Contact.external_id == ext)))


def _apply_contact(scope, rec, c: dict, now, fill_only=False):
    """fill_only (invariant 32): the contact was made or edited by the user (a web, imported or intake contact that the
    pushed record matched by email): only EMPTY fields are filled, nothing the user set is replaced, and the
    record counts as edited on the web afterwards, so later pushes wait as conflicts instead of overwriting."""
    for k, v in _contact_values(c).items():
        if fill_only and getattr(rec, k, None) not in ("", None):
            continue
        setattr(rec, k, scope.fit_tags(v) if k == "tags" else v)      # one list of tags: new names only while there is room
    emails = [e.strip().lower()[:320] for e in [c["email"]] + list(c["other_emails"]) if e and "@" in e]
    for e in emails:
        owner = scope.db.scalar(select(ContactEmail).where(ContactEmail.user_id == scope.user.id,
                                                           ContactEmail.email_bidx == _email_bidx(scope, e)))
        if owner is None:
            scope.db.add(ContactEmail(user_id=scope.user.id, contact_id=rec.id, email=e))
    if emails and not rec.email:
        rec.email = emails[0]
    first, last = _when(c.get("first_contact")), _when(c.get("last_contact"))
    if first and (rec.first_contact is None or first < rec.first_contact):
        rec.first_contact = first
    if last and (rec.last_contact is None or last > rec.last_contact):
        rec.last_contact = last
    rec.updated_at = now
    if not fill_only:
        rec.synced_at = now


def _find_contact(scope, source, c):
    """(contact, by_external_id). A contact matched by email may adopt the external id; one reached
    through its external id (possibly after a merge) never has another id stamped on it."""
    rec = _contact_by_ext(scope, source, c["external_id"])
    if rec is not None:
        return rec, True
    emails = [e.strip().lower() for e in [c["email"]] + list(c["other_emails"]) if e and "@" in e]
    for e in emails:
        row = scope.db.scalar(select(ContactEmail).where(ContactEmail.user_id == scope.user.id,
                                                         ContactEmail.email_bidx == _email_bidx(scope, e)))
        if row is not None:
            rec = _follow(scope, scope.db.get(Contact, row.contact_id))
            if rec is not None and rec.user_id == scope.user.id and rec.external_id is None:
                return rec, False                    # an auto-built or web contact: no duplicate
    return None, False


def _email_bidx(scope, e):
    return crypto.bidx(scope.db, scope.user.id, "contact_emails.email", e)


def _dump(incoming: dict) -> str:
    return json.dumps(incoming, sort_keys=True)


def _already_settled(scope, kind, rec, incoming: dict) -> bool:
    """The user already chose the web version over exactly this pushed version: do not ask again."""
    want = _dump(incoming)        # sealed in the database (slice 67), so compared here, among this record's own rows
    return any(r.incoming_json == want for r in scope.db.scalars(select(SyncConflict).where(
        SyncConflict.user_id == scope.user.id, SyncConflict.kind == kind, SyncConflict.record_id == rec.id,
        SyncConflict.resolved.is_(True))))


def _conflict(scope, kind, rec, source, incoming: dict, now):
    scope.db.execute(delete(SyncConflict).where(
        SyncConflict.user_id == scope.user.id, SyncConflict.kind == kind,
        SyncConflict.record_id == rec.id, SyncConflict.resolved.is_(False)))
    scope.db.add(SyncConflict(user_id=scope.user.id, kind=kind, record_id=rec.id, source=source,
                              incoming_json=_dump(incoming), created_at=now))


def _apply_project(scope, rec, o: dict, now):
    cid = None
    if o.get("contact_external_id"):
        ct = _contact_by_ext(scope, o["_source"], o["contact_external_id"])
        cid = ct.id if ct else None
    rec.title, rec.org_name, rec.notes, rec.next_step = o["title"], o["organisation"], o["notes"], o["next_step"]
    rec.due = projects_mod.clean_due(o["due"])
    rec.contact_id = cid
    bdef = _board_or_first(scope, rec.board_id)
    rec.board_id = bdef["id"]
    was_closed = rec.stage == bdef["final"]
    rec.stage, rec.outcome = scope.fit_stage(bdef, o["stage"], o["outcome"])
    rec.archived = bool(o["archived"])
    if o.get("rank") is not None:
        rec.rank = float(o["rank"])
    if rec.stage == bdef["final"]:
        rec.closed_at = _when(o.get("closed")) or (rec.closed_at if was_closed else now)
    else:
        rec.closed_at = None
    rec.updated_at = rec.synced_at = now


def apply_push(scope, data: PushIn, now=None) -> dict:
    now = now or utcnow()
    n = {"contacts_created": 0, "contacts_updated": 0, "contacts_conflicts": 0,
         "opportunities_created": 0, "opportunities_updated": 0, "opportunities_conflicts": 0}
    src = data.source
    for item in data.contacts:
        c = item.model_dump()
        rec, by_ext = _find_contact(scope, src, c)
        if rec is None:
            rec = Contact(user_id=scope.user.id, source=src, external_id=c["external_id"], email="",
                          created_at=now, updated_at=now)
            scope.db.add(rec)
            scope.db.flush()
            _apply_contact(scope, rec, c, now)
            n["contacts_created"] += 1
            continue
        user_made = not by_ext and rec.source != "mail"       # an auto-built contact (source "mail") holds nothing the user typed
        if not by_ext and rec.external_id is None:
            rec.source, rec.external_id = src, c["external_id"]
        if user_made:
            _apply_contact(scope, rec, c, now, fill_only=True)
            n["contacts_updated"] += 1
        elif _edited_on_web(rec):
            if _already_settled(scope, "contact", rec, c):
                continue
            _conflict(scope, "contact", rec, src, c, now)
            n["contacts_conflicts"] += 1
        else:
            _apply_contact(scope, rec, c, now)
            n["contacts_updated"] += 1
    scope.db.flush()
    for item in data.opportunities:
        o = item.model_dump()
        o["_source"] = src
        rec = scope.db.scalar(select(Project).where(
            Project.user_id == scope.user.id, Project.source == src, Project.external_id == o["external_id"]))
        if rec is None:
            rec = Project(user_id=scope.user.id, source=src, external_id=o["external_id"], title=o["title"],
                          rank=scope._end_rank(o["stage"]), created_at=now, updated_at=now)
            scope.db.add(rec)
            scope.db.flush()
            _apply_project(scope, rec, o, now)
            n["opportunities_created"] += 1
        elif rec.deleted or _edited_on_web(rec):
            if rec.deleted:
                continue                             # deleted on the web: stays deleted
            if _already_settled(scope, "project", rec, o):
                continue
            _conflict(scope, "project", rec, src, o, now)
            n["opportunities_conflicts"] += 1
        else:
            _apply_project(scope, rec, o, now)
            n["opportunities_updated"] += 1
    scope.db.commit()
    return n


def _contact_out(scope, c):
    return {"external_id": c.external_id, "id": c.id, "source": c.source, "name": c.name, "kind": c.kind,
            "email": c.email, "other_emails": [e for e in scope.contact_emails(c.id) if e != c.email],
            "organisation": c.org_name, "job_title": c.job_title, "phone": c.phone,
            "links": c.links.splitlines(), "location": c.location, "tags": contacts_mod.tag_list(c.tags),
            "notes": c.notes, "follow_up": c.follow_up, "hidden": c.hidden,
            "updated": c.updated_at.isoformat()}


def changes(scope, source: str, since: str | None) -> dict:
    """Records edited on the web after their last push (or made on the web), newer than the cursor."""
    after = _when(since) or datetime(1970, 1, 1, tzinfo=timezone.utc)
    mine = lambda m: ((m.source == source) | m.external_id.is_(None))        # noqa: E731
    contacts = [c for c in scope.db.scalars(select(Contact).where(
        Contact.user_id == scope.user.id, Contact.merged_into.is_(None), Contact.updated_at > after, mine(Contact)))
        if _edited_on_web(c)]
    projects = [p for p in scope.db.scalars(select(Project).where(
        Project.user_id == scope.user.id, Project.updated_at > after, mine(Project)))
        if p.external_id is None or _edited_on_web(p)]
    names = {c.id: c.external_id for c in scope.db.scalars(select(Contact).where(Contact.user_id == scope.user.id))}
    stamps = [c.updated_at for c in contacts] + [p.updated_at for p in projects]
    return {"cursor": (max(stamps) if stamps else after).isoformat(),
            "contacts": [_contact_out(scope, c) for c in sorted(contacts, key=lambda c: c.updated_at)],
            "opportunities": [{"external_id": p.external_id, "id": p.id, "source": p.source,
                               "contact_external_id": names.get(p.contact_id), "contact_id": p.contact_id,
                               "title": p.title, "organisation": p.org_name, "notes": p.notes,
                               "next_step": p.next_step, "due": p.due, "stage": _legacy(scope, p)[0], "outcome": _legacy(scope, p)[1],
                               "rank": p.rank, "archived": p.archived, "deleted": p.deleted,
                               "updated": p.updated_at.isoformat()}
                              for p in sorted(projects, key=lambda p: p.updated_at)]}


def _board_or_first(scope, board_id):
    try:
        return scope.board_def(board_id)
    except HTTPException:                          # a board that is gone never breaks the feed
        return scope.board_def(None)


def _legacy(scope, p):
    """The Mac knows five fixed stages and three outcomes: a card on any board is told to it by position."""
    bdef = _board_or_first(scope, p.board_id)
    keys = [x["key"] for x in bdef["stages"]]
    if p.stage == bdef["final"]:
        names = [o["key"] for o in bdef["outcomes"]]
        i = names.index(p.outcome) if p.outcome in names else None
        return "closed", (projects_mod.OUTCOMES[min(i, 2)][0] if i is not None else "")
    i = keys.index(p.stage) if p.stage in keys else 0
    return projects_mod.STAGES[min(i, 3)][0], ""


def open_conflicts(scope) -> list:
    """Unresolved conflicts, each with the web version and the pushed version side by side."""
    out = []
    for row in scope.db.scalars(select(SyncConflict).where(
            SyncConflict.user_id == scope.user.id, SyncConflict.resolved.is_(False)).order_by(SyncConflict.id)):
        inc = json.loads(row.incoming_json)
        if row.kind == "contact":
            rec = scope.db.scalar(select(Contact).where(Contact.id == row.record_id, Contact.user_id == scope.user.id))
            if rec is None:
                continue
            web = {"name": rec.name, "kind": rec.kind, "organisation": rec.org_name, "job title": rec.job_title,
                   "phone": rec.phone, "place": rec.location, "tags": rec.tags, "notes": rec.notes,
                   "follow up": rec.follow_up}
            new = {"name": inc["name"], "kind": inc["kind"], "organisation": inc["organisation"],
                   "job title": inc["job_title"], "phone": inc["phone"], "place": inc["location"],
                   "tags": contacts_mod.clean_tags(", ".join(inc["tags"])), "notes": inc["notes"],
                   "follow up": inc["follow_up"]}
            title = rec.name or rec.email
        else:
            rec = scope.db.scalar(select(Project).where(Project.id == row.record_id, Project.user_id == scope.user.id))
            if rec is None:
                continue
            lstage, lout = _legacy(scope, rec)
            web = {"title": rec.title, "organisation": rec.org_name, "stage": projects_mod.STAGE_NAMES[lstage],
                   "outcome": projects_mod.OUTCOME_NAMES.get(lout, ""), "next step": rec.next_step,
                   "due": rec.due, "notes": rec.notes}
            new = {"title": inc["title"], "organisation": inc["organisation"],
                   "stage": projects_mod.STAGE_NAMES.get(inc["stage"], inc["stage"]),
                   "outcome": projects_mod.OUTCOME_NAMES.get(inc["outcome"], ""), "next step": inc["next_step"],
                   "due": inc["due"], "notes": inc["notes"]}
            title = rec.title
        rows = [(k, web[k], new[k]) for k in web if web[k] != new[k]]
        out.append({"id": row.id, "kind": row.kind, "title": title, "source": row.source, "rows": rows})
    return out


def resolve_conflict(scope, conflict_id: int, which: str, now=None):
    from fastapi import HTTPException
    now = now or utcnow()
    row = scope.db.scalar(select(SyncConflict).where(
        SyncConflict.id == conflict_id, SyncConflict.user_id == scope.user.id, SyncConflict.resolved.is_(False)))
    if row is None or which not in ("web", "incoming"):
        raise HTTPException(404, "Not found")
    inc = json.loads(row.incoming_json)
    model = Contact if row.kind == "contact" else Project
    rec = scope.db.scalar(select(model).where(model.id == row.record_id, model.user_id == scope.user.id))
    if rec is None:
        raise HTTPException(404, "Not found")
    if which == "incoming":
        if row.kind == "contact":
            _apply_contact(scope, rec, inc, now)
        else:
            inc["_source"] = row.source
            _apply_project(scope, rec, inc, now)
    else:
        pass                                        # the web version stands; this exact pushed version is not asked again
    row.resolved = True
    scope.db.commit()
