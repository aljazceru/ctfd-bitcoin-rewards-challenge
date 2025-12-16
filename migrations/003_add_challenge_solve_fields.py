"""Add challenge and solve references to BitcoinWithdrawal

Revision ID: 003_add_challenge_solve_fields
Revises: 002_add_bitcoin_challenge_table
Create Date: 2025-01-01 12:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '003_add_challenge_solve_fields'
down_revision = '002_add_bitcoin_challenge_table'
branch_labels = None
depends_on = None


def upgrade(op):
    # Add columns to bitcoin_withdrawals table
    op.add_column('bitcoin_withdrawals', sa.Column('challenge_id', sa.Integer(), nullable=True))
    op.add_column('bitcoin_withdrawals', sa.Column('solve_id', sa.Integer(), nullable=True))

    # Create foreign key constraints
    op.create_foreign_key(
        'fk_bitcoin_withdrawals_challenge_id',
        'bitcoin_withdrawals',
        'challenges',
        ['challenge_id'],
        ['id'],
        ondelete='CASCADE'
    )

    op.create_foreign_key(
        'fk_bitcoin_withdrawals_solve_id',
        'bitcoin_withdrawals',
        'solves',
        ['solve_id'],
        ['id'],
        ondelete='CASCADE'
    )

    # Create indexes for performance
    op.create_index(
        'idx_bitcoin_withdrawals_challenge_id',
        'bitcoin_withdrawals',
        ['challenge_id']
    )

    op.create_index(
        'idx_bitcoin_withdrawals_user_challenge',
        'bitcoin_withdrawals',
        ['user_id', 'challenge_id', 'solve_id']
    )


def downgrade(op):
    # Remove indexes
    op.drop_index('idx_bitcoin_withdrawals_user_challenge', table_name='bitcoin_withdrawals')
    op.drop_index('idx_bitcoin_withdrawals_challenge_id', table_name='bitcoin_withdrawals')

    # Remove constraints
    op.drop_constraint('fk_bitcoin_withdrawals_solve_id', table_name='bitcoin_withdrawals', type_='foreignkey')
    op.drop_constraint('fk_bitcoin_withdrawals_challenge_id', table_name='bitcoin_withdrawals', type_='foreignkey')

    # Remove columns
    op.drop_column('bitcoin_withdrawals', 'solve_id')
    op.drop_column('bitcoin_withdrawals', 'challenge_id')