"""JSON behind the carbon-copy Pipeline (/m/pipeline). Reads through TenantScope only; it carries what the
user typed (titles, next steps, notes) plus mail headers of linked and put-off conversations, never mail
text, and nothing is logged."""

from .models import utcnow
from fastapi import HTTPException

from . import projects as projects_mod, tags as tags_mod
from .carbon import initials


def _contact(c, names, hidden=False):
    return {"id": c.id, "name": c.name or "", "email": c.email or "", "company": c.org_name or "",
            "tags": [n for n in dict.fromkeys(names.get(tags_mod.norm(t), t) for t in tags_mod.split(c.tags))], "follow_up": c.follow_up or "", "hidden": hidden,
            "initials": initials(c.name or c.email)}


def project_json(p, mail_ids=None, names=None):
    """names = ({stage key: name}, {outcome key: name}) over all the user's boards; fixed names when not given."""
    sn, on = names or (projects_mod.STAGE_NAMES, projects_mod.OUTCOME_NAMES)
    return {"id": p.id, "title": p.title, "contact_id": p.contact_id, "org": p.org_name or "",
            "notes": p.notes or "", "next_step": p.next_step or "", "due": p.due or "",
            "stage": p.stage, "board_id": p.board_id, "discipline": p.discipline or "",
            "stage_name": sn.get(p.stage, p.stage),
            "outcome": p.outcome or "", "outcome_name": on.get(p.outcome, ""),
            "archived": bool(p.archived),
            "created": p.created_at.isoformat() if p.created_at else "",
            "closed": p.closed_at.isoformat() if p.closed_at else "",
            "closed_at": p.closed_at.isoformat() if p.closed_at else "",
            "mail_id": (mail_ids or {}).get(p.id)}


def board_json(scope, now, board_id=None, opp_id=None):
    """Everything the board draws: live and archived opportunities, the contacts they are with, the
    Reminders column (contacts' follow-up dates and conversations put off with Later)."""
    names = scope.tag_name_map()
    contacts = [_contact(c, names) for c in scope.contacts_list(sort="name")]
    seen = {c["id"] for c in contacts}
    for c in scope.hidden_contacts():                       # a project can still be with a removed contact
        if c.id not in seen:
            contacts.append(_contact(c, names, hidden=True))
    defs = scope.board_defs()
    if board_id in (None, "") and opp_id:                    # a link to a card opens the board it is on
        try:
            board_id = scope.project(int(opp_id)).board_id
        except (HTTPException, ValueError):
            board_id = None
    bdef = scope.board_def(board_id)
    names = ({s["key"]: s["name"] for d in defs for s in d["stages"]},
             {o["key"]: o["name"] for d in defs for o in d["outcomes"]})
    board = scope.projects_board(board_id=bdef["id"])
    mail_ids = scope.project_mail_ids()
    live = [project_json(p, mail_ids, names) for s in bdef["stages"] for p in board.get(s["key"], [])]
    archived = [project_json(p, mail_ids, names) for p in scope.archived_projects()]
    counts = scope.board_counts()
    cids = scope.contact_ids_by_email()
    later = []
    now = utcnow()
    for r, m in scope.later_reminders():
        if r.remind_on <= now:                       # the Mac lists only mail still waiting; a landed one is back in the digest
            continue
        addr = (m.from_addr or "").lower()
        later.append({"message_id": m.id, "subject": m.subject or "", "sender": m.from_name or m.from_addr or "",
                      "addr": addr, "contact_id": cids.get(addr), "date": r.remind_on.date().isoformat()})
    return {"demo": bool(scope.user.is_demo), "stages": [[x["key"], x["name"]] for x in bdef["stages"]], "final": bdef["final"],
            "outcomes": [[x["key"], x["name"]] for x in bdef["outcomes"]],
            "board": bdef["id"], "board_name": bdef["name"],
            "boards": [{"id": d["id"], "name": d["name"], "count": counts.get(d["id"], 0),
                        "stages": [[x["key"], x["name"]] for x in d["stages"]]} for d in defs],
            "names": {"stages": names[0], "outcomes": names[1]}, "finals": [d["final"] for d in defs],
            "disc_colors": {p["discipline"].lower(): tags_mod.default_color(p["discipline"])
                            for p in live + archived if p["discipline"]},    # the Mac rule: an unknown word keeps a hashed colour
            "projects": live, "archived": archived, "contacts": contacts, "tag_list": scope.tags_json(),
            "reminders": {"contacts": [c["id"] for c in contacts if c["follow_up"] and not c["hidden"]],
                          "last_sent": {str(cid): {"id": m.id, "date": (m.date or m.fetched_at).isoformat()}
                                        for cid, m in scope.last_sent_to_contacts().items()
                                        if cid in {c["id"] for c in contacts if c["follow_up"]}},
                          "mails": later}}


def detail_json(scope, project_id):
    """One opportunity for the panel, with linked conversations as headers. Someone else's id is a 404."""
    p = scope.project(project_id)
    defs = scope.board_defs()
    out = project_json(p, scope.project_mail_ids(), ({s["key"]: s["name"] for d in defs for s in d["stages"]},
                                                      {o["key"]: o["name"] for d in defs for o in d["outcomes"]}))
    out["conversations"] = [{"id": c["message"].id, "subject": c["message"].subject or "", "count": c["count"],
                             "date": (c["message"].date or c["message"].fetched_at).isoformat()}
                            for c in scope.project_conversations(p.id)]
    return out
