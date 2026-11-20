"""Your own pipelines for TenantScope (slice 45). A board is a named list of stages (2-12, the last one is the final
stage where finished work goes) and the outcomes of that final stage (1-6). Every query carries user_id, existence
checks included; someone else's board is a 404. Nothing here reads or writes a mailbox or sends mail, and nothing is
logged. Every change records what it touched so it can be undone; an undo goes through the same checks as the
change itself, so it can never strand a card in a stage that is gone."""

import json
import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update

from . import projects as pj
from .models import Board, BoardEdit, BoardOutcome, BoardStage, Project, utcnow

MAX_BOARDS = 10
MIN_STAGES, MAX_STAGES = 2, 12
MIN_OUTCOMES, MAX_OUTCOMES = 1, 6
NAME_MAX, BOARD_NAME_MAX = 40, 60
NEW_BOARD_STAGES = ("New", "In progress", "Closed")


def clean_name(text, limit):
    return " ".join((text or "").split())[:limit]


def _nkey(text):
    import unicodedata
    return unicodedata.normalize("NFKC", text or "").casefold()


class BoardMixin:
    # --- reading ---------------------------------------------------------------------
    def _board_rows(self, deleted=False) -> list:
        return list(self.db.scalars(select(Board).where(Board.user_id == self.user.id, Board.deleted.is_(deleted))
                                    .order_by(Board.position, Board.id)))

    def _make_board(self, name, stages, outcomes, position) -> Board:
        """stages: [(key, name)] last one final; outcomes: [(key, name)]."""
        b = Board(user_id=self.user.id, name=name, position=position, created_at=utcnow())
        self.db.add(b)
        self.db.flush()
        for i, (k, n) in enumerate(stages):
            self.db.add(BoardStage(user_id=self.user.id, board_id=b.id, key=k, name=n, position=i,
                                   is_final=i == len(stages) - 1))
        for i, (k, n) in enumerate(outcomes):
            self.db.add(BoardOutcome(user_id=self.user.id, board_id=b.id, key=k, name=n, position=i))
        return b

    def boards(self) -> list:
        """The user's live boards in order. The first one is made on first use from the fixed stages
        (so a user who never opens this has today's pipeline) and adopts every project that has no board."""
        rows = self._board_rows()
        if not rows and not self._board_rows(deleted=True):
            self._make_board("Pipeline", pj.STAGES, pj.OUTCOMES, 0)
            self.db.commit()
            rows = self._board_rows()
        if rows:
            self.db.execute(update(Project).where(Project.user_id == self.user.id, Project.board_id.is_(None))
                            .values(board_id=rows[0].id))
            self.db.commit()
        return rows

    def board(self, board_id) -> Board:
        try:
            bid = int(board_id)
        except (TypeError, ValueError):
            raise HTTPException(404, "Not found")
        b = self.db.scalar(select(Board).where(Board.id == bid, Board.user_id == self.user.id,
                                               Board.deleted.is_(False)))
        if b is None:
            raise HTTPException(404, "Not found")
        return b

    def board_def(self, board_id=None) -> dict:
        """{id, name, stages: [{key, name, final}], outcomes: [{key, name}], final, keys}. None = the first board."""
        b = self.board(board_id) if board_id not in (None, "") else self.boards()[0]
        stages = list(self.db.scalars(select(BoardStage).where(
            BoardStage.user_id == self.user.id, BoardStage.board_id == b.id).order_by(BoardStage.position, BoardStage.id)))
        outs = list(self.db.scalars(select(BoardOutcome).where(
            BoardOutcome.user_id == self.user.id, BoardOutcome.board_id == b.id).order_by(BoardOutcome.position, BoardOutcome.id)))
        sl = [{"key": s.key, "name": s.name, "final": bool(s.is_final)} for s in stages]
        final = next((s["key"] for s in sl if s["final"]), sl[-1]["key"] if sl else "")
        return {"id": b.id, "name": b.name, "stages": sl, "final": final,
                "outcomes": [{"key": o.key, "name": o.name} for o in outs], "keys": {s["key"] for s in sl}}

    def board_defs(self) -> list:
        self.boards()
        return [self.board_def(b.id) for b in self._board_rows()]

    def final_keys(self) -> set:
        return {d["final"] for d in self.board_defs()}

    def board_counts(self) -> dict:
        """{board id: live projects on it} (not archived, deleted or in the final stage)."""
        finals = {d["id"]: d["final"] for d in self.board_defs()}
        out = {i: 0 for i in finals}
        for bid, stage in self.db.execute(select(Project.board_id, Project.stage).where(
                Project.user_id == self.user.id, Project.deleted.is_(False), Project.archived.is_(False))):
            if bid in out and stage != finals[bid]:
                out[bid] += 1
        return out

    def fit_stage(self, bdef, stage, outcome=""):
        """A stage key from outside (the sync API, an import, the old fixed names) fitted to this board: a key it has
        stays; the old 'closed' becomes its final stage; anything else lands in its first stage."""
        if stage in bdef["keys"]:
            key = stage
        elif stage == "closed":
            key = bdef["final"]
        elif stage in pj.STAGE_KEYS:                       # the Mac's fixed stages map back by position
            key = bdef["stages"][min(pj.STAGE_KEYS.index(stage), len(bdef["stages"]) - 2)]["key"]
        else:
            key = bdef["stages"][0]["key"]
        if key == bdef["final"] and outcome in pj.OUTCOME_NAMES and outcome not in {o["key"] for o in bdef["outcomes"]}:
            outcome = bdef["outcomes"][min([k for k, _ in pj.OUTCOMES].index(outcome), len(bdef["outcomes"]) - 1)]["key"]
        return key, self.fix_outcome(bdef, key, outcome)

    @staticmethod
    def fix_outcome(bdef, stage, outcome):
        """An outcome only exists on the final stage, and only one this board has (matched by key or by name)."""
        if stage != bdef["final"]:
            return ""
        for o in bdef["outcomes"]:
            if outcome == o["key"] or (outcome and _nkey(outcome) == _nkey(o["name"])):
                return o["key"]
        return ""

    # --- journal ---------------------------------------------------------------------
    def _prune_boards(self):
        cutoff = utcnow() - timedelta(days=pj.UNDO_KEEP_DAYS)
        self.db.execute(delete(BoardEdit).where(BoardEdit.user_id == self.user.id, BoardEdit.created_at < cutoff))

    def _snap_board(self, bdef) -> dict:
        return {"name": bdef["name"], "stages": [[s["key"], s["name"]] for s in bdef["stages"]],
                "outcomes": [[o["key"], o["name"]] for o in bdef["outcomes"]]}

    def _journal(self, board_id, kind, before) -> BoardEdit:
        self._prune_boards()
        e = BoardEdit(user_id=self.user.id, board_id=board_id, kind=kind, before_json=json.dumps(before),
                      created_at=utcnow())
        self.db.add(e)
        return e

    def board_edit(self, edit_id):
        e = self.db.scalar(select(BoardEdit).where(BoardEdit.id == edit_id, BoardEdit.user_id == self.user.id))
        if e is None or e.undone:
            raise HTTPException(404, "Not found")
        return e

    # --- writing ---------------------------------------------------------------------
    def _uses(self, board_id, field, key) -> int:
        col = Project.stage if field == "stage" else Project.outcome
        return self.db.scalar(select(func.count()).select_from(Project).where(
            Project.user_id == self.user.id, Project.board_id == board_id, col == key)) or 0

    def create_board(self, name, stages=None, outcomes=None) -> tuple:
        name = clean_name(name, BOARD_NAME_MAX)
        if not name:
            raise HTTPException(400, "A board needs a name.")
        rows = self.boards()
        if len(rows) >= MAX_BOARDS:
            raise HTTPException(409, f"You can have {MAX_BOARDS} boards.")
        if any(_nkey(b.name) == _nkey(name) for b in rows):
            raise HTTPException(409, "You already have a board with that name.")
        stg = [(pj.new_key("s"), clean_name(n, NAME_MAX)) for n in (stages or NEW_BOARD_STAGES)]
        out = [(pj.new_key("o"), clean_name(n, NAME_MAX)) for n in (outcomes or [o for _, o in pj.OUTCOMES])]
        b = self._make_board(name, stg, out, max([r.position for r in rows] + [0]) + 1)
        e = self._journal(b.id, "create", {})
        self.db.commit()
        return b, e

    def save_board(self, board_id, name, stages, outcomes, kind="def", journal=True):
        """Replace a board's name, stages and outcomes. stages/outcomes: [(key or "", name)] in order; the last stage
        is the final one. Cards never lose their stage: removing a stage or outcome that is in use is a 409."""
        b = self.board(board_id)
        old = self.board_def(b.id)
        name = clean_name(name, BOARD_NAME_MAX)
        if not name:
            raise HTTPException(400, "A board needs a name.")
        if any(r.id != b.id and _nkey(r.name) == _nkey(name) for r in self.boards()):
            raise HTTPException(409, "You already have a board with that name.")
        stages = [((k or "").strip(), clean_name(n, NAME_MAX)) for k, n in stages if (k or "").strip() or (n or "").strip()]
        outcomes = [((k or "").strip(), clean_name(n, NAME_MAX)) for k, n in outcomes if (k or "").strip() or (n or "").strip()]
        if not MIN_STAGES <= len(stages) <= MAX_STAGES:
            raise HTTPException(400, f"A board has {MIN_STAGES} to {MAX_STAGES} stages.")
        if not MIN_OUTCOMES <= len(outcomes) <= MAX_OUTCOMES:
            raise HTTPException(400, f"The last stage has {MIN_OUTCOMES} to {MAX_OUTCOMES} outcomes.")
        for label, rows in (("stage", stages), ("outcome", outcomes)):
            names = [_nkey(n) for _, n in rows]
            if any(not n for n in names):
                raise HTTPException(400, f"Every {label} needs a name.")
            if len(set(names)) != len(names):
                raise HTTPException(400, f"Two {label}s have the same name.")
        old_stage, old_out = {s["key"] for s in old["stages"]}, {o["key"] for o in old["outcomes"]}
        for k, _ in stages:
            if k and k not in old_stage and journal:        # an undo puts back keys the journal remembers
                raise HTTPException(400, "Unknown stage.")
        for k, _ in outcomes:
            if k and k not in old_out and journal:
                raise HTTPException(400, "Unknown outcome.")
        if len({k for k, _ in stages if k}) != len([k for k, _ in stages if k]) or \
                len({k for k, _ in outcomes if k}) != len([k for k, _ in outcomes if k]):
            raise HTTPException(400, "A stage or outcome was sent twice.")
        stages = [(k or pj.new_key("s"), n) for k, n in stages]
        outcomes = [(k or pj.new_key("o"), n) for k, n in outcomes]
        keep_s, keep_o = {k for k, _ in stages}, {k for k, _ in outcomes}
        new_final = stages[-1][0]
        by_name = {s["key"]: s["name"] for s in old["stages"]}
        for k in old_stage - keep_s:
            if self._uses(b.id, "stage", k):
                raise HTTPException(409, f"Move the cards out of “{by_name[k]}” first.")
        if new_final != old["final"] and (self._uses(b.id, "stage", new_final) or self._uses(b.id, "stage", old["final"])):
            raise HTTPException(409, "Finished work lives in the last stage. Empty it, and the stage that would "
                                     "become last, before changing which one is last.")
        oname = {o["key"]: o["name"] for o in old["outcomes"]}
        for k in old_out - keep_o:
            if self._uses(b.id, "outcome", k):
                raise HTTPException(409, f"Some finished work is marked “{oname[k]}”. Change those first.")
        before = self._snap_board(old)
        if journal:
            e = self._journal(b.id, kind, before)
        else:
            e = None
        b.name = name
        self.db.execute(delete(BoardStage).where(BoardStage.user_id == self.user.id, BoardStage.board_id == b.id))
        self.db.execute(delete(BoardOutcome).where(BoardOutcome.user_id == self.user.id, BoardOutcome.board_id == b.id))
        self.db.flush()
        for i, (k, n) in enumerate(stages):
            self.db.add(BoardStage(user_id=self.user.id, board_id=b.id, key=k, name=n, position=i,
                                   is_final=i == len(stages) - 1))
        for i, (k, n) in enumerate(outcomes):
            self.db.add(BoardOutcome(user_id=self.user.id, board_id=b.id, key=k, name=n, position=i))
        self.db.commit()
        return e

    def delete_board(self, board_id) -> BoardEdit:
        """Only an empty board (no cards, archived ones included) can go, and never the last one."""
        b = self.board(board_id)
        if len(self.boards()) < 2:
            raise HTTPException(409, "You need at least one board.")
        if self.db.scalar(select(func.count()).select_from(Project).where(
                Project.user_id == self.user.id, Project.board_id == b.id)):      # a deleted card can still be undone
            raise HTTPException(409, "Move or remove the cards on this board first (a card deleted today still counts).")
        e = self._journal(b.id, "delete", {})
        b.deleted = True
        self.db.commit()
        return e

    def undo_board_edit(self, edit_id):
        e = self.board_edit(edit_id)
        if e.kind == "delete":
            b = self.db.scalar(select(Board).where(Board.id == e.board_id, Board.user_id == self.user.id))
            if b is None:
                raise HTTPException(404, "Not found")
            if any(_nkey(r.name) == _nkey(b.name) for r in self.boards()) or len(self.boards()) >= MAX_BOARDS:
                raise HTTPException(409, "That board's name is taken or you have too many boards.")
            b.deleted = False
        elif e.kind == "create":
            self.delete_board(e.board_id)            # same checks as any delete (empty, not the last)
        else:
            before = json.loads(e.before_json)
            self.save_board(e.board_id, before["name"], before["stages"], before["outcomes"], journal=False)
        e.undone = True
        self.db.commit()

    # --- moving cards ------------------------------------------------------------------
    def move_project_to_board(self, project_id, board_id, to_stage=None):
        """Move a card to another board, mapping its stage by position (the final stage maps to the final stage and
        keeps the outcome by position). Undoable like any project change."""
        p = self.project(project_id)
        target = self.board_def(board_id)
        src = self.board_def(p.board_id) if p.board_id else self.board_def()
        if src["id"] == target["id"]:
            raise HTTPException(400, "It is already on that board.")
        e = self._record_project(p, {"board_id", "stage", "outcome", "rank", "closed_at"})
        sk = [s["key"] for s in src["stages"]]
        was_final = p.stage == src["final"]
        if to_stage:
            if to_stage not in target["keys"]:
                raise HTTPException(404, "Not found")
            stage = to_stage
        elif was_final:
            stage = target["final"]
        else:
            idx = sk.index(p.stage) if p.stage in sk else 0
            stage = target["stages"][min(idx, len(target["stages"]) - 2)]["key"]
        outcome = ""
        if stage == target["final"]:
            names = [o["key"] for o in src["outcomes"]]
            i = names.index(p.outcome) if p.outcome in names else None
            if i is not None:
                outcome = target["outcomes"][min(i, len(target["outcomes"]) - 1)]["key"]
        top = self.db.scalar(select(func.max(Project.rank)).where(
            Project.user_id == self.user.id, Project.board_id == target["id"], Project.stage == stage))
        p.board_id, p.stage, p.outcome, p.rank = target["id"], stage, outcome, (top or 0.0) + 1.0
        if stage == target["final"]:
            p.closed_at = p.closed_at if was_final and p.closed_at else utcnow()
        else:
            p.closed_at = None
        p.updated_at = utcnow()
        self.db.commit()
        return e
