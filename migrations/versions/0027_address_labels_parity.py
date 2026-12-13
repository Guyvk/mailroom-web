"""Parity: a free-text label per contact address (the Mac's `email_tags`: personal / business / anything typed).
Storage only: existing addresses keep their values and read as "no label" (invariant 32). The column is sealed with
the user's data key like the address itself (invariant 30); `encrypt_existing` seals a plaintext "" like any other.

Revision ID: 0027
Revises: 0025
"""
from alembic import op
import sqlalchemy as sa

revision = '0027'
down_revision = '0026'
branch_labels = None
depends_on = None


def upgrade():
    cols = [c["name"] for c in sa.inspect(op.get_bind()).get_columns("contact_emails")]
    if "label" not in cols:
        with op.batch_alter_table("contact_emails") as b:
            b.add_column(sa.Column("label", sa.Text(), nullable=False, server_default=""))


def downgrade():
    with op.batch_alter_table("contact_emails") as b:
        b.drop_column("label")
