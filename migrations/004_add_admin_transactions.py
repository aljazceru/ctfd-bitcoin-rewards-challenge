"""
Add Bitcoin Admin Transactions Table Migration

This migration creates the bitcoin_admin_transactions table for tracking
administrative Bitcoin wallet operations including funding, withdrawals,
fees, and other wallet management activities.
"""

from alembic import op
import sqlalchemy as sa
from datetime import datetime

# Revision identifiers, used by Alembic.
revision = '004_add_admin_transactions'
down_revision = '003_add_challenge_solve_fields'
branch_labels = None
depends_on = None


def upgrade(op):
    """Create the bitcoin_admin_transactions table with proper constraints."""

    # Check if table already exists
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = inspector.get_table_names()

    if 'bitcoin_admin_transactions' not in tables:
        # Create bitcoin_admin_transactions table
        op.create_table(
            'bitcoin_admin_transactions',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('admin_user_id', sa.Integer(), nullable=False),
            sa.Column('transaction_type', sa.String(length=50), nullable=False),
            sa.Column('amount_satoshi', sa.BigInteger(), nullable=False),
            sa.Column('transaction_hash', sa.String(length=255), nullable=True),
            sa.Column('lightning_payment_hash', sa.String(length=255), nullable=True),
            sa.Column('bolt11_invoice', sa.Text(), nullable=True),
            sa.Column('recipient_address', sa.String(length=255), nullable=True),
            sa.Column('description', sa.Text(), nullable=False),
            sa.Column('metadata', sa.Text(), nullable=True),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='pending'),
            sa.Column('fee_satoshi', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('confirmations', sa.Integer(), nullable=False, server_default='0'),
            sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
            sa.Column('confirmed_at', sa.DateTime(), nullable=True),
            sa.Column('expires_at', sa.DateTime(), nullable=True),
            sa.Column('error_message', sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(['admin_user_id'], ['users.id'], ondelete='CASCADE'),
            sa.PrimaryKeyConstraint('id'),
            sa.CheckConstraint(
                "transaction_type IN ('funding', 'withdrawal', 'fee', 'refund', 'adjustment')",
                name='check_transaction_type'
            ),
            sa.CheckConstraint(
                "status IN ('pending', 'confirmed', 'failed', 'cancelled')",
                name='check_transaction_status'
            )
        )

        # Create indexes for performance
        op.create_index('idx_admin_transaction_type', 'bitcoin_admin_transactions', ['transaction_type'])
        op.create_index('idx_admin_transaction_status', 'bitcoin_admin_transactions', ['status'])
        op.create_index('idx_admin_transaction_created', 'bitcoin_admin_transactions', ['created_at'])
    op.create_index('idx_admin_transaction_admin_user', 'bitcoin_admin_transactions', ['admin_user_id'])


def downgrade(op):
    """Remove the bitcoin_admin_transactions table."""

    # Drop indexes
    op.drop_index('idx_admin_transaction_admin_user', table_name='bitcoin_admin_transactions')
    op.drop_index('idx_admin_transaction_created', table_name='bitcoin_admin_transactions')
    op.drop_index('idx_admin_transaction_status', table_name='bitcoin_admin_transactions')
    op.drop_index('idx_admin_transaction_type', table_name='bitcoin_admin_transactions')

    # Drop the table
    op.drop_table('bitcoin_admin_transactions')
