"""Bitcoin Challenges Plugin - Initial Migration

This migration creates the necessary database tables for the Bitcoin challenges plugin
to manage user balances, rewards, and withdrawals.
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

# Revision identifier
revision = '001_initial'
down_revision = None
branch_labels = None
depends_on = None


def table_exists(op, table_name):
    """Check if a table exists."""
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    return table_name in inspector.get_table_names()


def upgrade(op):
    """Create initial tables for Bitcoin challenges plugin."""

    # Create bitcoin_balances table
    if not table_exists(op, 'bitcoin_balances'):

        op.create_table(
            'bitcoin_balances',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('balance_satoshi', sa.BigInteger(), nullable=False, default=0),
        sa.Column('total_earned_satoshi', sa.BigInteger(), nullable=False, default=0),
        sa.Column('total_withdrawn_satoshi', sa.BigInteger(), nullable=False, default=0),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('NOW()')),
        sa.Column('updated_at', sa.DateTime(), nullable=False, server_default=sa.text('NOW() ON UPDATE NOW()')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('user_id'),
        )

    # Create bitcoin_rewards table
    if not table_exists(op, 'bitcoin_rewards'):
        op.create_table(
            'bitcoin_rewards',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('challenge_id', sa.Integer(), nullable=False),
        sa.Column('amount_satoshi', sa.Integer(), nullable=False),
        sa.Column('awarded_at', sa.DateTime(), nullable=False, server_default=sa.text('NOW()')),
        sa.Column('transaction_hash', sa.String(length=255), nullable=True),
        sa.Column('is_paid', sa.Boolean(), nullable=False, default=False),
        sa.Column('paid_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.ForeignKeyConstraint(['challenge_id'], ['challenges.id'], ),
        sa.PrimaryKeyConstraint('id'),
        )

    # Create bitcoin_withdrawals table
    if not table_exists(op, 'bitcoin_withdrawals'):
        op.create_table(
            'bitcoin_withdrawals',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('amount_satoshi', sa.Integer(), nullable=False),
        sa.Column('withdrawal_address', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False, default='pending'),
        sa.Column('transaction_hash', sa.String(length=255), nullable=True),
        sa.Column('fee_satoshi', sa.Integer(), nullable=False, default=0),
        sa.Column('created_at', sa.DateTime(), nullable=False, server_default=sa.text('NOW()')),
        sa.Column('processed_at', sa.DateTime(), nullable=True),
        sa.Column('error_message', sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )

    # Create indexes for better performance
    op.create_index('ix_bitcoin_balances_user_id', 'bitcoin_balances', ['user_id'])
    op.create_index('ix_bitcoin_rewards_user_id', 'bitcoin_rewards', ['user_id'])
    op.create_index('ix_bitcoin_rewards_challenge_id', 'bitcoin_rewards', ['challenge_id'])
    op.create_index('ix_bitcoin_withdrawals_user_id', 'bitcoin_withdrawals', ['user_id'])
    op.create_index('ix_bitcoin_withdrawals_status', 'bitcoin_withdrawals', ['status'])


def downgrade(op):
    """Remove Bitcoin plugin tables."""
    op.drop_index('ix_bitcoin_withdrawals_status', 'bitcoin_withdrawals')
    op.drop_index('ix_bitcoin_withdrawals_user_id', 'bitcoin_withdrawals')
    op.drop_index('ix_bitcoin_rewards_challenge_id', 'bitcoin_rewards')
    op.drop_index('ix_bitcoin_rewards_user_id', 'bitcoin_rewards')
    op.drop_index('ix_bitcoin_balances_user_id', 'bitcoin_balances')
    op.drop_table('bitcoin_withdrawals')
    op.drop_table('bitcoin_rewards')
    op.drop_table('bitcoin_balances')