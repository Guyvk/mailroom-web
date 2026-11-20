"""New people from "Let's stay in contact" (slice 58): auto_add setting and the entry's duplicate/collect columns.

Revision ID: 0019
Revises: 0018
"""
from alembic import op
import sqlalchemy as sa

revision = '0019'
down_revision = '0018'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('intake_settings') as b:
        b.add_column(sa.Column('auto_add', sa.Boolean(), server_default=sa.false(), nullable=False))
    with op.batch_alter_table('intake_entries') as b:
        b.add_column(sa.Column('dup_contact_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('not_same_of', sa.Integer(), nullable=True))
        b.add_column(sa.Column('contact_id', sa.Integer(), nullable=True))
        b.add_column(sa.Column('undo_json', sa.Text(), server_default='', nullable=False))


def downgrade():
    with op.batch_alter_table('intake_entries') as b:
        for c in ('undo_json', 'contact_id', 'not_same_of', 'dup_contact_id'):
            b.drop_column(c)
    with op.batch_alter_table('intake_settings') as b:
        b.drop_column('auto_add')
