"""projects.discipline: the tag an opportunity belongs to (slice 56).

Existing opportunities get the first tag of their contact that is in the user's tag list, else none.

Revision ID: 0017
Revises: 0016
"""
from alembic import op
import sqlalchemy as sa
import unicodedata

revision = '0017'
down_revision = '0016'
branch_labels = None
depends_on = None


def _norm(t):
    return unicodedata.normalize("NFKC", t or "").strip().casefold()


def upgrade():
    op.add_column('projects', sa.Column('discipline', sa.String(length=40), nullable=False, server_default=''))
    bind = op.get_bind()
    tags = {}
    for uid, name in bind.execute(sa.text("select user_id, name from tags")):
        tags.setdefault(uid, {})[_norm(name)] = name
    ctags = {cid: t for cid, t in bind.execute(sa.text("select id, tags from contacts where tags is not null and tags != ''"))}
    rows = bind.execute(sa.text("select id, user_id, contact_id from projects where contact_id is not null")).fetchall()
    for pid, uid, cid in rows:
        names = tags.get(uid) or {}
        for t in (ctags.get(cid) or "").split(","):
            if _norm(t) in names:
                bind.execute(sa.text("update projects set discipline = :d where id = :i"), {"d": names[_norm(t)], "i": pid})
                break


def downgrade():
    op.drop_column('projects', 'discipline')
