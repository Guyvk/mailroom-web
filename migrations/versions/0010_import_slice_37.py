"""import contacts and projects (slice 37)

Revision ID: 0010
Revises: 0009
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('contacts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('imported_from', sa.String(length=300), server_default='', nullable=False))
    op.create_table('import_drafts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('token_hash', sa.String(length=64), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('source_label', sa.String(length=200), nullable=False),
    sa.Column('stage', sa.String(length=8), nullable=False),
    sa.Column('headers_json', sa.Text(), nullable=False),
    sa.Column('rows_json', sa.Text(), nullable=False),
    sa.Column('mapping_json', sa.Text(), nullable=False),
    sa.Column('records_json', sa.Text(), nullable=False),
    sa.Column('no_replace', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('token_hash')
    )
    with op.batch_alter_table('import_drafts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_import_drafts_user_id'), ['user_id'], unique=False)
    op.create_table('import_runs',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('source_label', sa.String(length=200), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    sa.Column('undone_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=True),
    sa.Column('created_contacts_json', sa.Text(), nullable=False),
    sa.Column('created_projects_json', sa.Text(), nullable=False),
    sa.Column('fills_json', sa.Text(), nullable=False),
    sa.Column('kept_json', sa.Text(), nullable=False),
    sa.Column('n_new', sa.Integer(), nullable=False),
    sa.Column('n_filled', sa.Integer(), nullable=False),
    sa.Column('n_skipped', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('import_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_import_runs_user_id'), ['user_id'], unique=False)
    op.create_table('contact_accounts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=100), nullable=False),
    sa.Column('url', sa.String(length=300), nullable=False),
    sa.Column('username', sa.String(length=320), nullable=False),
    sa.Column('password_enc', sa.Text(), nullable=False),
    sa.Column('password_len', sa.Integer(), nullable=False),
    sa.Column('last_import_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.String(length=300), nullable=True),
    sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('contact_accounts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_contact_accounts_user_id'), ['user_id'], unique=False)


def downgrade():
    op.drop_table('contact_accounts')
    op.drop_table('import_runs')
    op.drop_table('import_drafts')
    with op.batch_alter_table('contacts', schema=None) as batch_op:
        batch_op.drop_column('imported_from')
