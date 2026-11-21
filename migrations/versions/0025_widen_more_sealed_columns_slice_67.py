"""Slice 67 fix pass: two more columns are sealed (projects.discipline, intake_entries.catch_up_on), so they become
TEXT like the other sealed columns. Idempotent: a database where they are TEXT already (a development database that
ran an early copy of the encryption migration) is left as it is.

Revision ID: 0025
Revises: 0024
"""
from alembic import op
import sqlalchemy as sa

revision = '0025'
down_revision = '0024'
branch_labels = None
depends_on = None

COLUMNS = [('projects', 'discipline', 40), ('intake_entries', 'catch_up_on', 10)]


def _is_text(table, col):
    for c in sa.inspect(op.get_bind()).get_columns(table):
        if c["name"] == col:
            return isinstance(c["type"], sa.Text) or (getattr(c["type"], "length", None) is None
                                                      and isinstance(c["type"], sa.String))
    return False


def upgrade():
    for table, col, length in COLUMNS:
        if not _is_text(table, col):
            with op.batch_alter_table(table) as b:
                b.alter_column(col, existing_type=sa.String(length), type_=sa.Text(), existing_nullable=False)


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM user_keys")).scalar():
        raise RuntimeError("Refusing to downgrade: data keys exist, so data is sealed. Run "
                           "`python -m mailroom_web.encrypt_existing --rollback` first.")
    for table, col, length in COLUMNS:
        if _is_text(table, col):
            with op.batch_alter_table(table) as b:
                b.alter_column(col, existing_type=sa.Text(), type_=sa.String(length), existing_nullable=False)
