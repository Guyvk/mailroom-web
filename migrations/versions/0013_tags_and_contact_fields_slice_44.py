"""your own tags and contact fields: tags, contact_fields, contact_field_values, tag_edits; existing free-text tags
become managed tags per user, losslessly (slice 44)

Revision ID: 0013
Revises: 0012
"""
import unicodedata

from alembic import op
import sqlalchemy as sa
import mailroom_web.db


revision = '0013'
down_revision = '0012'
branch_labels = None
depends_on = None

_MAX_TAGS = 100        # frozen copies of mailroom_web.tags (this migration must never change when the app does)
_TAG_MAX = 40
_KEY_MAX = 160


def _key(text):
    return unicodedata.normalize("NFKC", text or "").strip().casefold()


def _color(name):
    """The colour the Pipeline always gave a discipline: hsl(hash(name) 55% 55%), as #rrggbb."""
    h = 0
    data = name.encode("utf-16-le")
    for i in range(0, len(data), 2):
        h = (h * 31 + int.from_bytes(data[i:i + 2], "little")) % 360
    h, s, l = h / 360.0, 0.55, 0.55
    q = l * (1 + s) if l < 0.5 else l + s - l * s
    p = 2 * l - q

    def chan(t):
        t %= 1.0
        if t < 1 / 6:
            v = p + (q - p) * 6 * t
        elif t < 1 / 2:
            v = q
        elif t < 2 / 3:
            v = p + (q - p) * (2 / 3 - t) * 6
        else:
            v = p
        return round(v * 255)
    return "#%02x%02x%02x" % (chan(h + 1 / 3), chan(h), chan(h - 1 / 3))


def upgrade():
    op.create_table('tags',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=40), nullable=False),
    sa.Column('name_key', sa.String(length=160), nullable=False),
    sa.Column('color', sa.String(length=7), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'name_key')
    )
    with op.batch_alter_table('tags', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tags_user_id'), ['user_id'], unique=False)
    op.create_table('contact_fields',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('label', sa.String(length=40), nullable=False),
    sa.Column('label_key', sa.String(length=160), nullable=False),
    sa.Column('type', sa.String(length=8), nullable=False),
    sa.Column('choices_json', sa.Text(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('show_column', sa.Boolean(), server_default=sa.false(), nullable=False),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('contact_fields', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_contact_fields_user_id'), ['user_id'], unique=False)
    op.create_table('contact_field_values',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('contact_id', sa.Integer(), nullable=False),
    sa.Column('field_id', sa.Integer(), nullable=False),
    sa.Column('value', sa.String(length=500), nullable=False),
    sa.ForeignKeyConstraint(['contact_id'], ['contacts.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['field_id'], ['contact_fields.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('contact_id', 'field_id')
    )
    with op.batch_alter_table('contact_field_values', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_contact_field_values_contact_id'), ['contact_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_contact_field_values_field_id'), ['field_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_contact_field_values_user_id'), ['user_id'], unique=False)
    op.create_table('tag_edits',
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
    with op.batch_alter_table('tag_edits', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_tag_edits_user_id'), ['user_id'], unique=False)

    # The tags people already typed on their contacts (and named in category rules) become their managed tags.
    # The contacts keep their text, so nothing is lost; the order is alphabetical, which is how the filter listed them.
    bind = op.get_bind()
    contacts = sa.table('contacts', sa.column('user_id', sa.Integer), sa.column('tags', sa.String))
    rules = sa.table('category_rules', sa.column('user_id', sa.Integer), sa.column('field', sa.String),
                     sa.column('value', sa.String))
    tags = sa.table('tags', sa.column('user_id', sa.Integer), sa.column('name', sa.String), sa.column('name_key', sa.String),
                    sa.column('color', sa.String), sa.column('position', sa.Integer))
    found = {}                                     # user id -> {key: name}
    for uid, text in bind.execute(sa.select(contacts.c.user_id, contacts.c.tags).where(contacts.c.tags != "")):
        for raw in (text or "").split(","):
            name = " ".join(raw.split())
            key = _key(name)
            if name and len(name) <= _TAG_MAX and len(key) <= _KEY_MAX:
                found.setdefault(uid, {}).setdefault(key, name)
    for uid, value in bind.execute(sa.select(rules.c.user_id, rules.c.value).where(rules.c.field == "contact_tag")):
        name = " ".join((value or "").replace(";", " ").replace(",", " ").split())
        key = _key(name)
        if name and len(name) <= _TAG_MAX and len(key) <= _KEY_MAX:
            found.setdefault(uid, {}).setdefault(key, name)
    for uid, names in found.items():
        for pos, key in enumerate(sorted(names)[:_MAX_TAGS], 1):
            bind.execute(tags.insert().values(user_id=uid, name=names[key], name_key=key,
                                              color=_color(names[key]), position=pos))


def downgrade():
    # The contacts still hold their tags as text, so dropping the managed list loses nothing but colours and order.
    with op.batch_alter_table('tag_edits', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tag_edits_user_id'))
    op.drop_table('tag_edits')
    with op.batch_alter_table('contact_field_values', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_contact_field_values_user_id'))
        batch_op.drop_index(batch_op.f('ix_contact_field_values_field_id'))
        batch_op.drop_index(batch_op.f('ix_contact_field_values_contact_id'))
    op.drop_table('contact_field_values')
    with op.batch_alter_table('contact_fields', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_contact_fields_user_id'))
    op.drop_table('contact_fields')
    with op.batch_alter_table('tags', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_tags_user_id'))
    op.drop_table('tags')
