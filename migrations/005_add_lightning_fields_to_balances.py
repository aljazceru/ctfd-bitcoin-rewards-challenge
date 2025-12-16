"""Add lightning_address and auto_withdraw columns to bitcoin_balances table

Revision ID: 005_add_lightning_fields_to_balances
Revises: 003_add_challenge_solve_fields
Create Date: 2025-12-15 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '005_add_lightning_fields_to_balances'
down_revision = '003_add_challenge_solve_fields'
branch_labels = None
depends_on = None


def upgrade(op):
    """Add lightning_address and auto_withdraw columns to bitcoin_balances table"""
    # Add lightning_address column
    op.add_column('bitcoin_balances', sa.Column('lightning_address', sa.String(length=255), nullable=True))

    # Add auto_withdraw boolean column
    op.add_column('bitcoin_balances', sa.Column('auto_withdraw', sa.Boolean(), nullable=False, server_default='false'))


def downgrade(op):
    """Remove lightning_address and auto_withdraw columns from bitcoin_balances table"""
    # Remove auto_withdraw column
    op.drop_column('bitcoin_balances', 'auto_withdraw')

    # Remove lightning_address column
    op.drop_column('bitcoin_balances', 'lightning_address')