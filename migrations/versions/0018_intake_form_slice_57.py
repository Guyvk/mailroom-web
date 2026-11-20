"""intake_settings and intake_entries: the "Let's stay in contact" form (slice 57).

Revision ID: 0018
Revises: 0017
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0018'
down_revision = '0017'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('intake_settings',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('enabled', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('token_enc', sa.Text(), nullable=False),
        sa.Column('display_name', sa.String(length=60), nullable=False),
        sa.Column('intro', sa.String(length=200), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('updated_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
        sa.UniqueConstraint('token_hash'))
    op.create_table('intake_entries',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('email', sa.String(length=254), nullable=False),
        sa.Column('phone', sa.String(length=20), nullable=False),
        sa.Column('company', sa.String(length=100), nullable=False),
        sa.Column('role', sa.String(length=100), nullable=False),
        sa.Column('note', sa.Text(), nullable=False),
        sa.Column('catch_up_on', sa.String(length=10), nullable=False),
        sa.Column('collected_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_intake_entries_user_id', 'intake_entries', ['user_id'])


def downgrade():
    op.drop_table('intake_entries')
    op.drop_table('intake_settings')
