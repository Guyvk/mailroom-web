"""Handled covers the messages stored when it was pressed (Mac parity): two nullable columns on conversation_rules.
Storage-only and additive (invariant 32 c): every existing row keeps every value; a NULL through_id means "what was fetched
up to created_at".

Revision ID: 0026h
Revises: 0025
"""
from alembic import op
import sqlalchemy as sa

revision = '0026h'
down_revision = '0025'
branch_labels = None
depends_on = None


def _have(col):
    return any(c["name"] == col for c in sa.inspect(op.get_bind()).get_columns("conversation_rules"))


def upgrade():
    with op.batch_alter_table("conversation_rules") as b:
        for col in ("through_id", "outbox_id"):
            if not _have(col):
                b.add_column(sa.Column(col, sa.Integer(), nullable=True))


def downgrade():
    with op.batch_alter_table("conversation_rules") as b:
        b.drop_column("outbox_id")
        b.drop_column("through_id")
