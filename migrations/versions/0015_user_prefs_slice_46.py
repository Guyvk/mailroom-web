"""user_prefs: your own words, tabs and rhythm (slice 46).

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('user_prefs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('data', sa.Text(), nullable=False),
        sa.Column('updated_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('user_id'))


def downgrade():
    op.drop_table('user_prefs')
