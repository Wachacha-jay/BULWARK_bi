"""add vat cashback and previous debt fields

Revision ID: 0002
Revises: 0001
"""
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('opening_debt', sa.Numeric(precision=18, scale=2), server_default='0', nullable=False))

    with op.batch_alter_table('sale_lines', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cashback_coupons', sa.Integer(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('cashback_amount', sa.Numeric(precision=18, scale=2), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('vat_amount', sa.Numeric(precision=18, scale=2), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('net_amount', sa.Numeric(precision=18, scale=2), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('previous_debt', sa.Numeric(precision=18, scale=2), server_default='0', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('sale_lines', schema=None) as batch_op:
        batch_op.drop_column('previous_debt')
        batch_op.drop_column('net_amount')
        batch_op.drop_column('vat_amount')
        batch_op.drop_column('cashback_amount')
        batch_op.drop_column('cashback_coupons')

    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.drop_column('opening_debt')
