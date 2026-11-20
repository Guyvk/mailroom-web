"""Encryption at rest (slice 67): wrapped per-user data keys, blind index columns, the staff access log,
support access, and content columns widened to TEXT (a sealed value is longer than its plaintext).

This changes the schema only. Sealing the existing rows is a separate, batched, resumable step with a dry
run and a rollback: `python -m mailroom_web.encrypt_existing` (deploy/update.sh runs it after this).
Downgrading needs `python -m mailroom_web.encrypt_existing --rollback` FIRST (sealed values do not fit the
old column lengths).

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

# (table, column, old VARCHAR length, nullable): these become TEXT.
WIDEN = [('mailboxes', 'label', 100, False), ('mailboxes', 'username', 320, False),
         ('messages', 'message_id_raw', 998, True), ('messages', 'thread_id', 998, True),
         ('messages', 'from_addr', 320, False), ('messages', 'from_name', 320, False),
         ('messages', 'preview', 200, False), ('sender_rules', 'address', 320, False),
         ('pile_rules', 'address', 320, False), ('categories', 'name', 60, False),
         ('categories', 'note', 200, False), ('category_rules', 'value', 200, False), ('tags', 'name', 40, False),
         ('contact_field_values', 'value', 500, False), ('contacts', 'name', 320, False),
         ('contacts', 'email', 320, False), ('contacts', 'org_name', 320, False),
         ('contacts', 'job_title', 200, False), ('contacts', 'phone', 100, False),
         ('contacts', 'location', 200, False), ('contacts', 'tags', 500, False),
         ('contacts', 'imported_from', 300, False), ('contact_emails', 'email', 320, False),
         ('projects', 'title', 300, False), ('projects', 'org_name', 320, False),
         ('projects', 'next_step', 500, False), ('import_drafts', 'source_label', 200, False),
         ('import_runs', 'source_label', 200, False), ('contact_accounts', 'label', 100, False),
         ('contact_accounts', 'url', 300, False), ('contact_accounts', 'username', 320, False),
         ('intake_settings', 'display_name', 60, False), ('intake_settings', 'intro', 200, False),
         ('intake_entries', 'name', 100, False), ('intake_entries', 'email', 254, False),
         ('intake_entries', 'phone', 20, False), ('intake_entries', 'company', 100, False),
         ('intake_entries', 'role', 100, False), ('welcome_settings', 'subject', 150, False),
         ('projects', 'discipline', 40, False), ('intake_entries', 'catch_up_on', 10, False)]

BLIND = [('sender_rules', 'address_bidx', 'uq_sender_rules_user_bidx', False),
         ('pile_rules', 'address_bidx', 'uq_pile_rules_user_bidx', False),
         ('contact_emails', 'email_bidx', 'uq_contact_emails_user_bidx', False),
         ('contacts', 'email_bidx', None, True)]


def upgrade():
    op.create_table(
        'user_keys',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True),
        sa.Column('wrapped', sa.Text(), nullable=False),
        sa.Column('kek_id', sa.String(16), nullable=False),
        sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'access_log',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=True),
        sa.Column('at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
        sa.Column('actor', sa.String(12), nullable=False),
        sa.Column('actor_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(40), nullable=False),
    )
    with op.batch_alter_table('access_log') as b:
        b.create_index('ix_access_log_user_id', ['user_id'], unique=False)
    with op.batch_alter_table('users') as b:
        b.add_column(sa.Column('support_until', mailroom_web.db.UTCDateTime(timezone=True), nullable=True))
        b.add_column(sa.Column('waiting_days_measure', sa.Integer(), nullable=True))
        b.add_column(sa.Column('measured_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=True))
    tables = sorted({t for t, *_ in WIDEN} | {t for t, *_ in BLIND})
    for table in tables:
        with op.batch_alter_table(table) as b:
            for t, col, length, nullable in WIDEN:
                if t == table:
                    b.alter_column(col, existing_type=sa.String(length), type_=sa.Text(),
                                   existing_nullable=nullable)
            for t, col, uq, index in BLIND:
                if t == table:
                    b.add_column(sa.Column(col, sa.String(64), nullable=True))
                    if uq:
                        b.create_unique_constraint(uq, ['user_id', col])
                    if index:
                        b.create_index(f'ix_{table}_{col}', [col], unique=False)


def _refuse_while_sealed():
    """A downgrade would leave sealed data that the older version cannot read: refuse while any remains."""
    conn = op.get_bind()
    if conn.execute(sa.text("SELECT count(*) FROM user_keys")).scalar():
        raise RuntimeError("Refusing to downgrade: data keys exist. Stop Mailroom, take a backup, run "
                           "`python -m mailroom_web.encrypt_existing --rollback`, then downgrade.")
    from mailroom_web import crypto, models  # noqa: F401  (the list of sealed columns)
    for spec in crypto.SPECS.values():
        for col in spec.text:
            n = conn.execute(sa.text(f'SELECT count(*) FROM {spec.table} WHERE "{col}" LIKE :p'),
                             {"p": crypto.PREFIX + "%"}).scalar()
            if n:
                raise RuntimeError(f"Refusing to downgrade: {spec.table} still holds sealed values. "
                                   "Run `python -m mailroom_web.encrypt_existing --rollback` first.")
        for col in spec.binary:
            for (v,) in conn.execute(sa.text(f'SELECT "{col}" FROM {spec.table} WHERE "{col}" IS NOT NULL')):
                if crypto.is_sealed_bytes(v):
                    raise RuntimeError(f"Refusing to downgrade: {spec.table} still holds sealed values. "
                                       "Run `python -m mailroom_web.encrypt_existing --rollback` first.")


def downgrade():
    _refuse_while_sealed()
    tables = sorted({t for t, *_ in WIDEN} | {t for t, *_ in BLIND})
    for table in tables:
        with op.batch_alter_table(table) as b:
            for t, col, uq, index in BLIND:
                if t == table:
                    if index:
                        b.drop_index(f'ix_{table}_{col}')
                    if uq:
                        b.drop_constraint(uq, type_='unique')
                    b.drop_column(col)
            for t, col, length, nullable in WIDEN:
                if t == table:
                    b.alter_column(col, existing_type=sa.Text(), type_=sa.String(length),
                                   existing_nullable=nullable)
    with op.batch_alter_table('users') as b:
        b.drop_column('measured_at')
        b.drop_column('waiting_days_measure')
        b.drop_column('support_until')
    op.drop_table('access_log')
    op.drop_table('user_keys')
