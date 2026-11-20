"""your own pipelines: boards, board_stages, board_outcomes, board_edits, projects.board_id (slice 45).
Projects with no board belong to the user's first board, which is made on first use from the five fixed
stages, so nothing is lost and nothing needs copying here.

Revision ID: 0014
Revises: 0013
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db


revision = '0014'
down_revision = '0013'
branch_labels = None
depends_on = None


def _user_cols():
    return [sa.Column('id', sa.Integer(), nullable=False), sa.Column('user_id', sa.Integer(), nullable=False)]


def upgrade():
    op.create_table('boards', *_user_cols(),
        sa.Column('name', sa.String(length=60), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('deleted', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_boards_user_id', 'boards', ['user_id'])
    op.create_table('board_stages', *_user_cols(),
        sa.Column('board_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=12), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('is_final', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['board_id'], ['boards.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('board_id', 'key'))
    op.create_index('ix_board_stages_user_id', 'board_stages', ['user_id'])
    op.create_index('ix_board_stages_board_id', 'board_stages', ['board_id'])
    op.create_table('board_outcomes', *_user_cols(),
        sa.Column('board_id', sa.Integer(), nullable=False),
        sa.Column('key', sa.String(length=8), nullable=False),
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['board_id'], ['boards.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('board_id', 'key'))
    op.create_index('ix_board_outcomes_user_id', 'board_outcomes', ['user_id'])
    op.create_index('ix_board_outcomes_board_id', 'board_outcomes', ['board_id'])
    op.create_table('board_edits', *_user_cols(),
        sa.Column('board_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=8), nullable=False),
        sa.Column('before_json', sa.Text(), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('undone', sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_board_edits_user_id', 'board_edits', ['user_id'])
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.add_column(sa.Column('board_id', sa.Integer(), nullable=True))
        batch_op.create_index('ix_projects_board_id', ['board_id'], unique=False)


def downgrade():
    with op.batch_alter_table('projects', schema=None) as batch_op:
        batch_op.drop_index('ix_projects_board_id')
        batch_op.drop_column('board_id')
    for t in ('board_edits', 'board_outcomes', 'board_stages', 'boards'):
        op.drop_table(t)
