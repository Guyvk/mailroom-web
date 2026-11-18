"""beta kit: feedback table and check-in flags (slice 24)

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('checkin7_sent', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('checkin21_sent', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('checkin_optout', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table('feedback',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    sa.Column('screen', sa.String(length=200), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('shot_type', sa.String(length=16), nullable=False),
    sa.Column('shot', sa.LargeBinary(), nullable=True),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('feedback', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_feedback_user_id'), ['user_id'], unique=False)


def downgrade():
    op.drop_table('feedback')
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('checkin_optout')
        batch_op.drop_column('checkin21_sent')
        batch_op.drop_column('checkin7_sent')
