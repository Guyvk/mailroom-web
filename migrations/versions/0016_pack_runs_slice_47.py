"""pack_runs: starter packs applied, undoable in one step (slice 47).

Revision ID: 0016
Revises: 0015
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('pack_runs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('pack_ids', sa.String(length=200), nullable=False),
        sa.Column('journal', sa.Text(), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('undone_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_pack_runs_user_id', 'pack_runs', ['user_id'])


def downgrade():
    op.drop_table('pack_runs')
