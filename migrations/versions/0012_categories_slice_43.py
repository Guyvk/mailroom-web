"""your own categories: categories, rules, undo journal; today's six piles seeded for everyone (slice 43)

Revision ID: 0012
Revises: 0011
"""
from alembic import op
import sqlalchemy as sa
import mailroom_web.db


revision = '0012'
down_revision = '0011'
branch_labels = None
depends_on = None

# (key, name, colour, note, kind, smart detector): the starter set, frozen here so this migration never
# changes when the app's own starter set does. Same as mailroom_web.categories.STARTER.
_NEEDS = "Not list mail, and from an address you have written to before — or a thread you named by hand."
_STARTER = (
    ("needsyou", "Needs you", "#00e599", _NEEDS, "needs_you", None),
    ("money", "Money & admin", "#f5c563", "The subject or body mentions a payment, an invoice, or a tax or benefits body.", "normal", "money"),
    ("security", "Security & account alerts", "#a78bfa", "Logins, two-factor changes and account alerts, matched ahead of money so a card warning lands here rather than there.", "normal", "security"),
    ("events", "Events & invitations", "#6366f1", "An invitation, or mail from an event platform — everything here has a date that expires.", "normal", "events"),
    ("people", "People", "#94a3b8", "Mail from people that does not wait on a reply.", "normal", "people"),
    ("newsletters", "Newsletters & reading", "#86efac", "A subscribed newsletter, or list mail the sender declared with no better home to go to.", "normal", "newsletters"),
    ("other", "Not classified", "#6b7280", "No rule matched and the sender declared nothing, listed so the gap is visible rather than hidden in a wrong pile.", "catch_all", None),
)
_LEGACY = ("people", "money", "security", "events", "newsletters", "other")


def upgrade():
    op.create_table('categories',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=16), nullable=True),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('color', sa.String(length=7), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=False),
    sa.Column('hidden', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.Column('kind', sa.String(length=12), server_default='normal', nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'key')
    )
    with op.batch_alter_table('categories', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_categories_user_id'), ['user_id'], unique=False)
    op.create_table('category_rules',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('field', sa.String(length=24), nullable=False),
    sa.Column('value', sa.String(length=200), nullable=False),
    sa.ForeignKeyConstraint(['category_id'], ['categories.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('category_rules', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_category_rules_category_id'), ['category_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_category_rules_user_id'), ['user_id'], unique=False)
    op.create_table('category_edits',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('action', sa.String(length=24), nullable=False),
    sa.Column('target_id', sa.Integer(), nullable=False),
    sa.Column('before_json', sa.Text(), nullable=False),
    sa.Column('created_at', mailroom_web.db.UTCDateTime(timezone=True), nullable=False),
    sa.Column('undone', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('category_edits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_category_edits_user_id'), ['user_id'], unique=False)

    # Everyone who exists today gets the six piles (plus Needs you) as their starter set: nothing changes.
    bind = op.get_bind()
    cats = sa.table('categories', sa.column('id', sa.Integer), sa.column('user_id', sa.Integer), sa.column('key', sa.String),
                    sa.column('name', sa.String), sa.column('color', sa.String), sa.column('position', sa.Integer),
                    sa.column('note', sa.String), sa.column('hidden', sa.Boolean), sa.column('kind', sa.String))
    rules = sa.table('category_rules', sa.column('user_id', sa.Integer), sa.column('category_id', sa.Integer),
                     sa.column('position', sa.Integer), sa.column('field', sa.String), sa.column('value', sa.String))
    users = sa.table('users', sa.column('id', sa.Integer))
    for (uid,) in list(bind.execute(sa.select(users.c.id))):
        for pos, (key, name, color, note, kind, smart) in enumerate(_STARTER):
            bind.execute(cats.insert().values(user_id=uid, key=key, name=name, color=color, position=pos,
                                              note=note, hidden=False, kind=kind))
            if smart:
                cid = bind.execute(sa.select(cats.c.id).where(cats.c.user_id == uid, cats.c.key == key)).scalar()
                bind.execute(rules.insert().values(user_id=uid, category_id=cid, position=0, field='smart', value=smart))


def downgrade():
    # Corrections that point at a custom category go back to "other" (the old table only knows six piles).
    bind = op.get_bind()
    piles = sa.table('pile_rules', sa.column('pile', sa.String))
    bind.execute(piles.update().where(sa.not_(piles.c.pile.in_(_LEGACY))).values(pile='other'))
    with op.batch_alter_table('category_edits', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_category_edits_user_id'))
    op.drop_table('category_edits')
    with op.batch_alter_table('category_rules', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_category_rules_user_id'))
        batch_op.drop_index(batch_op.f('ix_category_rules_category_id'))
    op.drop_table('category_rules')
    with op.batch_alter_table('categories', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_categories_user_id'))
    op.drop_table('categories')
