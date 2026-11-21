"""Confirm page asks for the invite code (slice 68): invite tickets and the invited address on a code.

Revision ID: 0023
Revises: 0022
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0023'
down_revision = '0022'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('invite_codes') as b:
        b.add_column(sa.Column('invited_email_hash', sa.String(64), nullable=True))
        b.create_index('ix_invite_codes_invited_email_hash', ['invited_email_hash'])
    op.create_table(
        'invite_tickets',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('token_hash', sa.String(64), nullable=False, unique=True),
        sa.Column('email', sa.String(320), nullable=False, index=True),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('expires_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('used_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
    )


def downgrade():
    op.drop_table('invite_tickets')
    with op.batch_alter_table('invite_codes') as b:
        b.drop_index('ix_invite_codes_invited_email_hash')
        b.drop_column('invited_email_hash')
