"""The welcome mail (slice 59): settings, the hashed once-only log, outbox kind, entry mark.

Revision ID: 0020
Revises: 0019
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0020'
down_revision = '0019'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('outbox') as b:
        b.add_column(sa.Column('kind', sa.String(10), server_default='reply', nullable=False))
        b.add_column(sa.Column('entry_id', sa.Integer(), nullable=True))
    with op.batch_alter_table('intake_entries') as b:
        b.add_column(sa.Column('welcome', sa.String(12), server_default='', nullable=False))
    op.create_table(
        'welcome_settings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('enabled', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('mailbox_id', sa.Integer(), nullable=True),
        sa.Column('subject', sa.String(150), nullable=False, server_default=''),
        sa.Column('body', sa.Text(), nullable=False, server_default=''),
        sa.Column('updated_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'welcome_log',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('addr_hash', sa.String(64), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('outbox_id', sa.Integer(), nullable=True),
        sa.UniqueConstraint('user_id', 'addr_hash'),
    )
    op.create_index('ix_welcome_log_user_id', 'welcome_log', ['user_id'])


def downgrade():
    op.drop_index('ix_welcome_log_user_id', table_name='welcome_log')
    op.drop_table('welcome_log')
    op.drop_table('welcome_settings')
    with op.batch_alter_table('intake_entries') as b:
        b.drop_column('welcome')
    with op.batch_alter_table('outbox') as b:
        b.drop_column('entry_id')
        b.drop_column('kind')
