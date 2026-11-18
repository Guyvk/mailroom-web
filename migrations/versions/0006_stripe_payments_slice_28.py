"""Stripe: payment intent reference on orders, for refunds (slice 28). Old rows are kept.

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.alter_column('order_id', existing_type=sa.String(length=64), type_=sa.String(length=100), existing_nullable=False)
        batch_op.add_column(sa.Column('payment_ref', sa.String(length=80), nullable=True))
        batch_op.create_index(batch_op.f('ix_payments_payment_ref'), ['payment_ref'], unique=False)


def downgrade():
    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_payments_payment_ref'))
        batch_op.drop_column('payment_ref')
        batch_op.alter_column('order_id', existing_type=sa.String(length=100), type_=sa.String(length=64), existing_nullable=False)
