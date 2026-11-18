"""invite-only sign-up: invite code hash on sign-in links (slice 27)

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('login_tokens', schema=None) as batch_op:
        batch_op.add_column(sa.Column('invite_hash', sa.String(length=64), nullable=True))


def downgrade():
    with op.batch_alter_table('login_tokens', schema=None) as batch_op:
        batch_op.drop_column('invite_hash')
