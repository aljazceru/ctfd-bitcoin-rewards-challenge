"""
Bitcoin Challenge Models

This module defines the data models for Bitcoin balance and reward management
in the Bitcoin challenges plugin.
"""

from CTFd.models import db, Users, Challenges
from datetime import datetime
from typing import Optional, Dict, Any


class BitcoinBalance(db.Model):
    """
    Bitcoin balance model for tracking user Bitcoin rewards.

    Stores the accumulated Bitcoin rewards for each user in satoshis.
    """
    __tablename__ = "bitcoin_balances"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    balance_satoshi = db.Column(db.BigInteger, default=0, nullable=False)
    total_earned_satoshi = db.Column(db.BigInteger, default=0, nullable=False)
    total_withdrawn_satoshi = db.Column(db.BigInteger, default=0, nullable=False)
    lightning_address = db.Column(db.String(255), nullable=True)  # User's preferred Lightning address for withdrawals
    auto_withdraw = db.Column(db.Boolean, default=False, nullable=False)  # Auto-withdraw to lightning_address on reward
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)
    updated_at = db.Column(db.DateTime, server_default=db.func.now(), onupdate=db.func.now(), nullable=False)

    # Relationships
    user = db.relationship("Users", backref=db.backref("bitcoin_balance", uselist=False, lazy="select"))

    def __repr__(self):
        return f"<BitcoinBalance(user_id={self.user_id}, balance={self.balance_satoshi} sats)>"

    def to_json(self):
        """
        Convert Bitcoin balance to JSON format.

        :return: Dictionary representation of the balance
        """
        return {
            'id': self.id,
            'user_id': self.user_id,
            'balance_satoshi': self.balance_satoshi,
            'balance_btc': self.balance_satoshi / 100000000,
            'total_earned_satoshi': self.total_earned_satoshi,
            'total_earned_btc': self.total_earned_satoshi / 100000000,
            'total_withdrawn_satoshi': self.total_withdrawn_satoshi,
            'total_withdrawn_btc': self.total_withdrawn_satoshi / 100000000,
            'lightning_address': self.lightning_address,
            'auto_withdraw': self.auto_withdraw,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class BitcoinReward(db.Model):
    """
    Bitcoin reward model for tracking individual reward transactions.

    Records each Bitcoin reward earned by solving challenges.
    """
    __tablename__ = "bitcoin_rewards"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    challenge_id = db.Column(
        db.Integer, db.ForeignKey("challenges.id", ondelete="CASCADE"), nullable=False
    )
    amount_satoshi = db.Column(db.Integer, nullable=False)
    awarded_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)
    transaction_hash = db.Column(db.String(255), nullable=True)  # Bitcoin transaction hash when paid out
    is_paid = db.Column(db.Boolean, default=False, nullable=False)
    paid_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    user = db.relationship("Users", backref=db.backref("bitcoin_rewards", lazy="dynamic"))
    challenge = db.relationship("Challenges", backref=db.backref("bitcoin_rewards", lazy="dynamic"))

    def __repr__(self):
        return f"<BitcoinReward(user_id={self.user_id}, amount={self.amount_satoshi} sats, paid={self.is_paid})>"

    def to_json(self, include_challenge_info=True):
        """
        Convert Bitcoin reward to JSON format.

        :param include_challenge_info: Whether to include challenge details
        :return: Dictionary representation of the reward
        """
        data = {
            'id': self.id,
            'user_id': self.user_id,
            'challenge_id': self.challenge_id,
            'amount_satoshi': self.amount_satoshi,
            'amount_btc': self.amount_satoshi / 100000000,
            'awarded_at': self.awarded_at.isoformat() if self.awarded_at else None,
            'is_paid': self.is_paid,
            'transaction_hash': self.transaction_hash,
            'paid_at': self.paid_at.isoformat() if self.paid_at else None
        }

        # Add challenge information if requested and available
        if include_challenge_info and self.challenge:
            data['challenge_name'] = self.challenge.name
            data['challenge_category'] = self.challenge.category

        return data


class BitcoinWithdrawal(db.Model):
    """
    Bitcoin withdrawal model for tracking withdrawal requests.

    Records withdrawal requests from users for their Bitcoin rewards.
    """
    __tablename__ = "bitcoin_withdrawals"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    challenge_id = db.Column(
        db.Integer, db.ForeignKey("challenges.id", ondelete="CASCADE"), nullable=True
    )
    solve_id = db.Column(
        db.Integer, db.ForeignKey("solves.id", ondelete="CASCADE"), nullable=True
    )
    amount_satoshi = db.Column(db.Integer, nullable=False)
    withdrawal_address = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(20), default="pending", nullable=False)  # pending, processing, completed, failed
    transaction_hash = db.Column(db.String(255), nullable=True)
    fee_satoshi = db.Column(db.Integer, default=0, nullable=False)
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)
    processed_at = db.Column(db.DateTime, nullable=True)
    error_message = db.Column(db.Text, nullable=True)

    # Relationships
    user = db.relationship("Users", backref=db.backref("bitcoin_withdrawals", lazy="dynamic"))
    challenge = db.relationship("Challenges", backref=db.backref("bitcoin_withdrawals", lazy="dynamic"))

    def __repr__(self):
        return f"<BitcoinWithdrawal(user_id={self.user_id}, amount={self.amount_satoshi} sats, status={self.status})>"

    def to_json(self):
        """
        Convert Bitcoin withdrawal to JSON format.

        :return: Dictionary representation of the withdrawal
        """
        return {
            'id': self.id,
            'user_id': self.user_id,
            'amount_satoshi': self.amount_satoshi,
            'amount_btc': self.amount_satoshi / 100000000,
            'withdrawal_address': self.withdrawal_address,
            'status': self.status,
            'transaction_hash': self.transaction_hash,
            'fee_satoshi': self.fee_satoshi,
            'fee_btc': self.fee_satoshi / 100000000,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'processed_at': self.processed_at.isoformat() if self.processed_at else None,
            'error_message': self.error_message
        }


class BitcoinAdminTransaction(db.Model):
    """
    Bitcoin admin transaction model for tracking admin wallet operations.

    Records all administrative Bitcoin transactions including funding,
    withdrawals, fee payments, and other wallet management operations.
    """
    __tablename__ = "bitcoin_admin_transactions"

    id = db.Column(db.Integer, primary_key=True)
    admin_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    transaction_type = db.Column(db.String(50), nullable=False)  # funding, withdrawal, fee, refund, adjustment
    amount_satoshi = db.Column(db.BigInteger, nullable=False)  # Can be negative for refunds/adjustments
    transaction_hash = db.Column(db.String(255), nullable=True)  # Bitcoin transaction hash for on-chain transactions
    lightning_payment_hash = db.Column(db.String(255), nullable=True)  # Lightning payment hash
    bolt11_invoice = db.Column(db.Text, nullable=True)  # BOLT11 invoice (encrypted storage)
    recipient_address = db.Column(db.String(255), nullable=True)  # Destination address for withdrawals
    description = db.Column(db.Text, nullable=False)  # Human-readable description
    metadata_json = db.Column(
        'metadata', db.Text, nullable=True, key='metadata_json'
    )  # Additional metadata as JSON (column name preserved)
    status = db.Column(db.String(20), default="pending", nullable=False)  # pending, confirmed, failed, cancelled
    fee_satoshi = db.Column(db.Integer, default=0, nullable=False)  # Network fee paid
    confirmations = db.Column(db.Integer, default=0, nullable=False)  # Number of confirmations for on-chain tx
    created_at = db.Column(db.DateTime, server_default=db.func.now(), nullable=False)
    confirmed_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)  # For invoice expiration
    error_message = db.Column(db.Text, nullable=True)

    # Relationships
    admin_user = db.relationship("Users", backref=db.backref("bitcoin_admin_transactions", lazy="dynamic"))

    # Constraints
    __table_args__ = (
        db.CheckConstraint('transaction_type IN (\'funding\', \'withdrawal\', \'fee\', \'refund\', \'adjustment\')',
                          name='check_transaction_type'),
        db.CheckConstraint('status IN (\'pending\', \'confirmed\', \'failed\', \'cancelled\')',
                          name='check_transaction_status'),
        db.Index('idx_admin_transaction_type', 'transaction_type'),
        db.Index('idx_admin_transaction_status', 'status'),
        db.Index('idx_admin_transaction_created', 'created_at'),
    )

    def __repr__(self):
        return f"<BitcoinAdminTransaction(id={self.id}, type={self.transaction_type}, amount={self.amount_satoshi} sats, status={self.status})>"

    def to_json(self, include_sensitive_data: bool = False) -> Dict[str, Any]:
        """
        Convert Bitcoin admin transaction to JSON format.

        :param include_sensitive_data: Whether to include sensitive data like invoices
        :return: Dictionary representation of the transaction
        """
        data = {
            'id': self.id,
            'admin_user_id': self.admin_user_id,
            'admin_username': self.admin_user.name if self.admin_user else None,
            'transaction_type': self.transaction_type,
            'amount_satoshi': self.amount_satoshi,
            'amount_btc': self.amount_satoshi / 100000000,
            'status': self.status,
            'fee_satoshi': self.fee_satoshi,
            'fee_btc': self.fee_satoshi / 100000000,
            'description': self.description,
            'confirmations': self.confirmations,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'confirmed_at': self.confirmed_at.isoformat() if self.confirmed_at else None,
            'expires_at': self.expires_at.isoformat() if self.expires_at else None,
            'error_message': self.error_message
        }

        # Include transaction-specific identifiers
        if self.transaction_hash:
            data['transaction_hash'] = self.transaction_hash
        if self.lightning_payment_hash:
            data['lightning_payment_hash'] = self.lightning_payment_hash
        if self.recipient_address:
            data['recipient_address'] = self.recipient_address

        # Include sensitive data only if authorized
        if include_sensitive_data:
            if self.bolt11_invoice:
                data['bolt11_invoice'] = self.bolt11_invoice
        if self.metadata_json:
            try:
                import json
                data['metadata'] = json.loads(self.metadata_json)
            except (json.JSONDecodeError, TypeError):
                data['metadata'] = self.metadata_json

        return data

    @classmethod
    def create_funding_transaction(cls, admin_user_id: int, amount_satoshi: int,
                                 transaction_hash: Optional[str] = None,
                                 bolt11_invoice: Optional[str] = None,
                                 description: str = "Admin wallet funding") -> 'BitcoinAdminTransaction':
        """
        Create a funding transaction for the admin wallet.

        :param admin_user_id: ID of the admin performing the operation
        :param amount_satoshi: Amount being added to the wallet (positive)
        :param transaction_hash: Bitcoin transaction hash for on-chain funding
        :param bolt11_invoice: BOLT11 invoice for Lightning funding
        :param description: Description of the funding operation
        :return: Created transaction object
        """
        transaction = cls(
            admin_user_id=admin_user_id,
            transaction_type='funding',
            amount_satoshi=amount_satoshi,
            transaction_hash=transaction_hash,
            bolt11_invoice=bolt11_invoice,
            description=description,
            status='confirmed' if transaction_hash else 'pending'
        )

        db.session.add(transaction)
        db.session.commit()
        return transaction

    @classmethod
    def create_withdrawal_transaction(cls, admin_user_id: int, amount_satoshi: int,
                                    recipient_address: str, fee_satoshi: int = 0,
                                    description: str = "Admin wallet withdrawal") -> 'BitcoinAdminTransaction':
        """
        Create a withdrawal transaction from the admin wallet.

        :param admin_user_id: ID of the admin performing the operation
        :param amount_satoshi: Amount being withdrawn (positive)
        :param recipient_address: Destination Bitcoin address
        :param fee_satoshi: Network fee for the withdrawal
        :param description: Description of the withdrawal operation
        :return: Created transaction object
        """
        transaction = cls(
            admin_user_id=admin_user_id,
            transaction_type='withdrawal',
            amount_satoshi=amount_satoshi,
            recipient_address=recipient_address,
            fee_satoshi=fee_satoshi,
            description=description,
            status='pending'
        )

        db.session.add(transaction)
        db.session.commit()
        return transaction

    def mark_as_confirmed(self, transaction_hash: Optional[str] = None,
                         lightning_payment_hash: Optional[str] = None) -> None:
        """
        Mark the transaction as confirmed.

        :param transaction_hash: Bitcoin transaction hash (for on-chain)
        :param lightning_payment_hash: Lightning payment hash
        """
        self.status = 'confirmed'
        self.confirmed_at = datetime.utcnow()
        if transaction_hash:
            self.transaction_hash = transaction_hash
        if lightning_payment_hash:
            self.lightning_payment_hash = lightning_payment_hash
        db.session.commit()

    def mark_as_failed(self, error_message: str) -> None:
        """
        Mark the transaction as failed.

        :param error_message: Error message describing the failure
        """
        self.status = 'failed'
        self.error_message = error_message
        db.session.commit()

    def update_confirmations(self, confirmations: int) -> None:
        """
        Update the number of confirmations for the transaction.

        :param confirmations: Number of confirmations
        """
        self.confirmations = confirmations
        if confirmations > 0 and self.status == 'pending':
            self.status = 'confirmed'
            self.confirmed_at = datetime.utcnow()
        db.session.commit()

    @classmethod
    def get_pending_transactions(cls) -> list['BitcoinAdminTransaction']:
        """
        Get all pending admin transactions.

        :return: List of pending transactions
        """
        return cls.query.filter_by(status='pending').order_by(cls.created_at.desc()).all()

    @classmethod
    def get_transaction_summary(cls) -> Dict[str, Any]:
        """
        Get a summary of admin transactions by type and status.

        :return: Dictionary containing transaction summary
        """
        from sqlalchemy import func

        # Get counts by type and status
        type_counts = db.session.query(
            cls.transaction_type,
            func.count(cls.id).label('count'),
            func.sum(cls.amount_satoshi).label('total_amount')
        ).group_by(cls.transaction_type).all()

        status_counts = db.session.query(
            cls.status,
            func.count(cls.id).label('count')
        ).group_by(cls.status).all()

        # Convert to dictionaries
        summary = {
            'by_type': {
                row.transaction_type: {
                    'count': row.count,
                    'total_amount_satoshi': row.total_amount or 0,
                    'total_amount_btc': (row.total_amount or 0) / 100000000
                } for row in type_counts
            },
            'by_status': {
                row.status: row.count for row in status_counts
            }
        }

        return summary
