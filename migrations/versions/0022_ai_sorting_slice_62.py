"""AI sorting (slice 62): per-user switch and allowance, and one plain category assignment per message.

Revision ID: 0022
Revises: 0021
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0022'
down_revision = '0021'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users') as b:
        b.add_column(sa.Column('ai_sort_enabled', sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column('ai_sort_month', sa.String(7), nullable=True))
        b.add_column(sa.Column('ai_sort_count', sa.Integer(), nullable=False, server_default='0'))
        b.add_column(sa.Column('ai_sort_pause_until', mailroom_web.db.UTCDateTime(timezone=True), nullable=True))
    op.create_table(
        'ai_sorts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('message_id', sa.Integer(), sa.ForeignKey('messages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('pile', sa.String(16), nullable=False, server_default=''),
        sa.Column('asked', sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('user_id', 'message_id'),
    )


def downgrade():
    op.drop_table('ai_sorts')
    with op.batch_alter_table('users') as b:
        b.drop_column('ai_sort_pause_until')
        b.drop_column('ai_sort_count')
        b.drop_column('ai_sort_month')
        b.drop_column('ai_sort_enabled')
