"""Optional account password: one nullable column on users (a salted scrypt hash). Additive; NULL = no password set.

Revision ID: 0029
Revises: 0028
"""
from alembic import op
import sqlalchemy as sa

revision = '0029'
down_revision = '0028'
branch_labels = None
depends_on = None


def upgrade():
    if not any(c["name"] == "password_hash" for c in sa.inspect(op.get_bind()).get_columns("users")):
        with op.batch_alter_table("users") as b:
            b.add_column(sa.Column("password_hash", sa.String(200), nullable=True))


def downgrade():
    with op.batch_alter_table("users") as b:
        b.drop_column("password_hash")
