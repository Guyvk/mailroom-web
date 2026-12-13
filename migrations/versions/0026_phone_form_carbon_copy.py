"""The phone form is a carbon copy of the Mac's: where they are based and a project (sealed text columns on
intake_entries), and the welcome mail's links (sealed text on welcome_settings). All nullable-in-effect (empty default).

Revision ID: 0026
Revises: 0025
"""
from alembic import op
import sqlalchemy as sa

revision = '0026'
down_revision = '0025'
branch_labels = None
depends_on = None

ENTRY_COLUMNS = ('location', 'project_title', 'project_org', 'project_discipline', 'project_next_step',
                 'project_due', 'project_notes')


def _have(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    """Idempotent (a database stamped back and upgraded again, or built from the models, already has them)."""
    have = _have('intake_entries')
    todo = [c for c in ENTRY_COLUMNS if c not in have]
    if todo:
        with op.batch_alter_table('intake_entries') as b:
            for col in todo:
                b.add_column(sa.Column(col, sa.Text(), nullable=False, server_default=''))
    if 'links_json' not in _have('welcome_settings'):
        with op.batch_alter_table('welcome_settings') as b:
            b.add_column(sa.Column('links_json', sa.Text(), nullable=False, server_default=''))


def downgrade():
    if op.get_bind().execute(sa.text("SELECT count(*) FROM user_keys")).scalar():
        raise RuntimeError("Refusing to downgrade: data keys exist, so data is sealed. Run "
                           "`python -m mailroom_web.encrypt_existing --rollback` first.")
    with op.batch_alter_table('welcome_settings') as b:
        b.drop_column('links_json')
    with op.batch_alter_table('intake_entries') as b:
        for col in ENTRY_COLUMNS:
            b.drop_column(col)
