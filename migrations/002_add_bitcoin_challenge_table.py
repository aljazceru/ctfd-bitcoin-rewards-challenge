"""Bitcoin Challenges Plugin - Add bitcoin_challenge table

This migration creates the bitcoin_challenge table to extend the base challenges table
with Bitcoin-specific configuration.
"""

from alembic import op
import sqlalchemy as sa

# Revision identifier
revision = '002_add_bitcoin_challenge_table'
down_revision = '001_initial'
branch_labels = None
depends_on = None


def upgrade(op):
    """Create bitcoin_challenge table to extend challenges table."""

    # Create bitcoin_challenge table
    op.create_table(
        'bitcoin_challenge',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('bitcoin_reward_satoshi', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('bitcoin_withdrawal_threshold', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('bitcoin_withdrawal_address', sa.String(length=255), nullable=True),
        sa.Column('bitcoin_is_active', sa.Boolean(), nullable=False, server_default='1'),
        sa.ForeignKeyConstraint(['id'], ['challenges.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )


def downgrade(op):
    """Remove bitcoin_challenge table."""
    op.drop_table('bitcoin_challenge')