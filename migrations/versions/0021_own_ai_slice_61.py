"""Bring your own AI (slice 61): one encrypted provider key per user.

Revision ID: 0021
Revises: 0020
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0021'
down_revision = '0020'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'ai_keys',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('provider', sa.String(12), nullable=False),
        sa.Column('key_enc', sa.Text(), nullable=False, server_default=''),
        sa.Column('last4', sa.String(4), nullable=False, server_default=''),
        sa.Column('model', sa.String(100), nullable=False, server_default=''),
        sa.Column('models_json', sa.Text(), nullable=False, server_default='[]'),
        sa.Column('active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('updated_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table('ai_keys')
