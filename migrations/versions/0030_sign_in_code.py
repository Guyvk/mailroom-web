"""Sign-in code (simple start a8): three nullable/defaulted columns on login_tokens. Additive.

code_hash   keyed hash of the 6-digit code mailed with the link (NULL = no code)
browser_hash  hash of the random cookie of the browser that asked (the code works only there)
code_tries  wrong or right tries so far (5 at most)

No user-made value is touched (invariant 32): login_tokens holds short-lived sign-in links only.

Revision ID: 0030
Revises: 0029
"""
from alembic import op
import sqlalchemy as sa

revision = '0030'
down_revision = '0029'
branch_labels = None
depends_on = None


def _have():
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns("login_tokens")}


def upgrade():
    have = _have()
    with op.batch_alter_table("login_tokens") as b:
        if "code_hash" not in have:
            b.add_column(sa.Column("code_hash", sa.String(64), nullable=True))
        if "browser_hash" not in have:
            b.add_column(sa.Column("browser_hash", sa.String(64), nullable=True))
        if "code_tries" not in have:
            b.add_column(sa.Column("code_tries", sa.Integer(), nullable=False, server_default="0"))
    if "ix_login_tokens_browser_hash" not in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes("login_tokens")}:
        op.create_index("ix_login_tokens_browser_hash", "login_tokens", ["browser_hash"])


def downgrade():
    op.drop_index("ix_login_tokens_browser_hash", table_name="login_tokens")
    with op.batch_alter_table("login_tokens") as b:
        b.drop_column("code_tries")
        b.drop_column("browser_hash")
        b.drop_column("code_hash")
