"""JSON behind the carbon-copy CRM (/m/crm). Reads through TenantScope only; no mail text, nothing logged."""

import re

from . import contacts as contacts_mod, projects as projects_mod, tags as tags_mod, timeago
from .carbon import initials


_PHONE_NOTE = re.compile(r"through Let's stay in contact on (\d{4}-\d{2}-\d{2})")


def phone_at(c):
    """The day this person filled in the "Let's stay in contact" form (the Mac's `phoneAt`): the newest date named in
    the note the Add action writes (a merge keeps it too), else the day an intake contact was made. "" if none."""
    best = max(_PHONE_NOTE.findall(c.notes or ""), default="")
    if not best and c.source == "intake" and c.created_at:
        best = c.created_at.date().isoformat()
    return best


def _row(c, emails, now, names, hidden=False, cols=None):
    return {"id": c.id, "name": c.name or "", "email": c.email, "emails": ([c.email] if c.email in (emails or []) else []) + [a for a in (emails or []) if a != c.email] if emails else ([c.email] if c.email else []),
            "company": c.org_name, "job_title": c.job_title, "kind": c.kind, "location": c.location,
            "tags": [n for n in dict.fromkeys(names.get(tags_mod.norm(t), t) for t in tags_mod.split(c.tags))], "confirmed": bool(c.confirmed), "follow_up": c.follow_up, "hidden": hidden,
            "notes": (c.notes or "")[:5000], "imported": bool(c.imported_from), "phone_at": phone_at(c),
            "last": c.last_contact.isoformat() if c.last_contact else "",
            "ago": timeago.ago(c.last_contact, now) if c.last_contact else "",
            "msg_in": c.msg_in, "msg_out": c.msg_out, "initials": initials(c.name or c.email),
            "cols": {str(k): v for k, v in (cols or {}).get(c.id, {}).items()}}


def statuses(rows, merged, now):
    """The Mac's Status column, in its words: new, duplicate?, +N merged, edited. Fills row["status"] and
    row["st_rank"] (how many marks, the Mac's sort: most first). Names only, no mail text."""
    seen = {}
    for c, r in rows:
        key = " ".join((c.name or "").lower().split())
        if len(key.split()) >= 2:
            seen.setdefault(key, []).append(r)
    for c, r in rows:
        key = " ".join((c.name or "").lower().split())
        st = []
        if c.created_at and (now - c.created_at).days < 7:
            st.append({"k": "new", "t": "new"})
        if len(seen.get(key, [])) > 1:
            st.append({"k": "dup", "t": "duplicate?"})
        if merged.get(c.id):
            st.append({"k": "merge", "t": "+%d" % merged[c.id]})
        if c.updated_at and c.created_at and (c.updated_at - c.created_at).total_seconds() > 60:
            st.append({"k": "edited", "t": "edited"})
        r["status"] = st
        r["st_rank"] = len(st)


def list_json(scope, now):
    """Every visible contact plus the "Not a contact" ones (restorable), so the page filters and sorts
    in the browser like the Mac page does."""
    emails = scope.contact_email_map()
    names, cols = scope.tag_name_map(), scope.column_values()
    cs = scope.contacts_list(sort="name")
    rows = [_row(c, emails.get(c.id), now, names, cols=cols) for c in cs]
    statuses(list(zip(cs, rows)), scope.merged_counts(), now)
    gone = [_row(c, emails.get(c.id), now, names, hidden=True, cols=cols) for c in scope.hidden_contacts()]
    return {"demo": bool(scope.user.is_demo), "contacts": rows, "hidden": gone,
            "tags": scope.tag_names(), "tag_list": scope.tags_json(), "fields": scope.fields_json(),
            "kinds": list(contacts_mod.KINDS), "people": scope.new_people()}


def _names(scope):
    defs = scope.board_defs()
    return ({s["key"]: s["name"] for d in defs for s in d["stages"]},
            {o["key"]: o["name"] for d in defs for o in d["outcomes"]}, {d["final"] for d in defs})


def _project(p, names):
    sn, on, finals = names
    return {"id": p.id, "title": p.title, "stage": p.stage, "stage_name": sn.get(p.stage, p.stage),
            "outcome": p.outcome, "outcome_name": on.get(p.outcome, ""),
            "board_id": p.board_id, "final": p.stage in finals,
            "next_step": p.next_step, "due": p.due, "archived": bool(p.archived)}


def detail_json(scope, contact_id, now):
    """One contact for the panel: its own fields, addresses, projects (oppLine data) and conversation
    headers. Someone else's id is a 404 (scope.contact)."""
    c = scope.contact(contact_id, hidden_ok=True)
    emails = scope.contact_emails(c.id)
    waiting, recent = scope.contact_conversations(c.id, now) if not c.hidden else ([], [])
    org = None
    if c.org_contact_id:
        try:
            o = scope.contact(c.org_contact_id)
            org = {"id": o.id, "name": o.name or o.email}
        except Exception:
            org = None                                  # a hidden organisation is not linked
    out = _row(c, emails, now, scope.tag_name_map(), hidden=bool(c.hidden))
    values = scope.field_values(c.id)
    out["cf"] = [dict(f, value=values.get(f["id"], "")) for f in scope.fields_json()]
    out.update({
        "notes": c.notes, "links": c.links.splitlines(), "phone": c.phone, "org": org,
        "first": c.first_contact.isoformat() if c.first_contact else "",
        "imported_from": c.imported_from,
        "merged_from": scope.merged_from(c.id, now),
        "projects": [_project(p, _names(scope)) for p in scope.contact_projects(c.id)],
        "archived_projects": [_project(p, _names(scope)) for p in scope.contact_projects(c.id, archived=True)],
        "waiting": [{"id": w.message.id, "subject": w.message.subject, "date": w.message.date.isoformat() if w.message.date else ""}
                    for w in waiting],
        "recent": [{"id": m.id, "subject": m.subject, "direction": m.direction,
                    "date": (m.date or m.fetched_at).isoformat()} for m in recent],
    })
    return out
