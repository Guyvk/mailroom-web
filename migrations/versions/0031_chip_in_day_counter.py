"""Chip-in note (21 Dec 2026): three columns on users. Additive.

active_days        count of the days the user opened Mailroom (one per local calendar day); default 0
active_last_day    the local date (YYYY-MM-DD) of the last counted day; NULL = none yet
donate_hide_until  until when the chip-in note stays hidden after "Not now" or "Chip in"; NULL = not hidden

Used only to decide when to show the chip-in note to a free (friend) account. No user-made value is touched
(invariant 32): the columns are new, every row starts at 0 / NULL.

Revision ID: 0031
Revises: 0030
"""
from alembic import op
import sqlalchemy as sa

import mailroom_web.db

revision = '0031'
down_revision = '0030'
branch_labels = None
depends_on = None


def _have():
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}


def upgrade():
    have = _have()
    with op.batch_alter_table("users") as b:
        if "active_days" not in have:
            b.add_column(sa.Column("active_days", sa.Integer(), nullable=False, server_default="0"))
        if "active_last_day" not in have:
            b.add_column(sa.Column("active_last_day", sa.String(10), nullable=True))
        if "donate_hide_until" not in have:
            b.add_column(sa.Column("donate_hide_until", mailroom_web.db.UTCDateTime(timezone=True), nullable=True))


def downgrade():
    with op.batch_alter_table("users") as b:
        b.drop_column("donate_hide_until")
        b.drop_column("active_last_day")
        b.drop_column("active_days")
