"""Sign in with Google for Gmail mailboxes (23 Dec 2026). Additive.

users.google_mail          who is offered the button; NULL = never set (on for ADMIN_EMAILS only)
invite_codes.google_mail   the code was made by the private friends link (default false)
oauth_states.kind          which flow may spend a pending sign-in ("" = Microsoft / Google Contacts, as before)
oauth_states.data_enc      what that flow remembers, encrypted
google_seats               keyed hashes of Google addresses that granted mail access (Google's cap of 100)

No user-made value is touched (invariant 32): every column and the table are new.

Revision ID: 0032
Revises: 0031
"""
from alembic import op
import sqlalchemy as sa

import mailroom_web.db

revision = '0032'
down_revision = '0031'
branch_labels = None
depends_on = None


def _have(table):
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade():
    if "google_mail" not in _have("users"):
        with op.batch_alter_table("users") as b:
            b.add_column(sa.Column("google_mail", sa.Boolean(), nullable=True))
    if "google_mail" not in _have("invite_codes"):
        with op.batch_alter_table("invite_codes") as b:
            b.add_column(sa.Column("google_mail", sa.Boolean(), nullable=False, server_default=sa.false()))
    have = _have("oauth_states")
    with op.batch_alter_table("oauth_states") as b:
        if "kind" not in have:
            b.add_column(sa.Column("kind", sa.String(16), nullable=False, server_default=""))
        if "data_enc" not in have:
            b.add_column(sa.Column("data_enc", sa.Text(), nullable=True))
    if "google_seats" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "google_seats",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("address_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("created_at", mailroom_web.db.UTCDateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("google_seats")
    with op.batch_alter_table("oauth_states") as b:
        b.drop_column("data_enc")
        b.drop_column("kind")
    with op.batch_alter_table("invite_codes") as b:
        b.drop_column("google_mail")
    with op.batch_alter_table("users") as b:
        b.drop_column("google_mail")
