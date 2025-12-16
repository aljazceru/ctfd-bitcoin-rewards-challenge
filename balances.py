"""
Bitcoin Balance Management

This module provides functions for managing Bitcoin balances, rewards,
and withdrawal operations for the Bitcoin challenges plugin.
"""

import json
import logging
from typing import Optional, Dict, Any, List
from decimal import Decimal
from datetime import datetime

from CTFd.models import db, Users
from CTFd.plugins.bitcoin_challenges.models import (
    BitcoinBalance, BitcoinReward, BitcoinWithdrawal
)
from CTFd.plugins.bitcoin_challenges.errors import (
    BitcoinError,
    BitcoinValidationError,
    BitcoinInsufficientBalanceError,
    BitcoinBalanceError,
    log_bitcoin_operation,
    sanitize_error_context,
    setup_request_context
)

# Configure logging
log = logging.getLogger(__name__)
bitcoin_log = logging.getLogger('bitcoin_challenges.balances')

# Bitcoin conversion constants
SATOSHI_TO_BTC = Decimal('0.00000001')
BTC_TO_SATOSHI = 100000000

# Legacy compatibility - redirect to new error classes
class InsufficientBalanceError(BitcoinInsufficientBalanceError):
    """Legacy compatibility wrapper."""
    pass

class InvalidAmountError(BitcoinValidationError):
    """Legacy compatibility wrapper."""
    pass

class BalanceNotFoundError(BitcoinBalanceError):
    """Legacy compatibility wrapper."""
    pass


def add_reward(user_id: int, challenge_id: int, amount_satoshi: int) -> BitcoinReward:
    """
    Add a Bitcoin reward to a user's balance for solving a challenge.

    This function uses a database transaction to ensure atomicity:
    - Creates the reward record
    - Gets or creates the user's balance record
    - Updates both current balance and total earned

    :param user_id: The ID of the user receiving the reward
    :param challenge_id: The ID of the challenge that was solved
    :param amount_satoshi: The reward amount in satoshis
    :return: The created BitcoinReward object
    :raises InvalidAmountError: If amount is invalid
    :raises ValueError: If user or challenge doesn't exist
    """
    setup_request_context()

    # Enhanced validation
    if amount_satoshi <= 0:
        error = BitcoinValidationError(
            f"Invalid reward amount: {amount_satoshi} (must be positive)",
            field="amount_satoshi",
            value=amount_satoshi,
            context={
                'operation': 'add_reward',
                'user_id': user_id,
                'challenge_id': challenge_id,
                'min_amount': 1,
                'max_amount': 2**31 - 1
            }
        )
        error.log()
        raise error

    if amount_satoshi > 2**31 - 1:  # Prevent integer overflow
        error = BitcoinValidationError(
            f"Reward amount too large: {amount_satoshi}",
            field="amount_satoshi",
            value=amount_satoshi,
            context={
                'operation': 'add_reward',
                'user_id': user_id,
                'challenge_id': challenge_id,
                'max_allowed': 2**31 - 1
            }
        )
        error.log()
        raise error

    try:
        # Validate user exists
        user = Users.query.get(user_id)
        if not user:
            error = BitcoinValidationError(
                f"User {user_id} not found",
                context={
                    'operation': 'add_reward',
                    'user_id': user_id,
                    'challenge_id': challenge_id
                }
            )
            error.log()
            raise error

        log_bitcoin_operation(
            f"Adding reward to user {user_id}",
            "info",
            user_id=user_id,
            challenge_id=challenge_id,
            amount_satoshi=amount_satoshi,
            operation_type="reward_addition"
        )

        # Use database transaction for atomicity
        with db.session.begin_nested():
            # Create the reward record
            reward = BitcoinReward(
                user_id=user_id,
                challenge_id=challenge_id,
                amount_satoshi=amount_satoshi
            )
            db.session.add(reward)

            # Get or create user's balance (with lock to prevent race conditions)
            balance = BitcoinBalance.query.filter_by(user_id=user_id).with_for_update().first()
            if not balance:
                balance = BitcoinBalance(user_id=user_id)
                db.session.add(balance)
                log_bitcoin_operation(
                    f"Created new balance for user {user_id}",
                    "info",
                    user_id=user_id,
                    initial_amount=amount_satoshi
                )

            # Check for potential overflow
            new_balance = balance.balance_satoshi + amount_satoshi
            new_total = balance.total_earned_satoshi + amount_satoshi

            if new_balance > 2**63 - 1 or new_total > 2**63 - 1:
                error = BitcoinValidationError(
                    "Balance would overflow maximum value",
                    context={
                        'operation': 'add_reward',
                        'user_id': user_id,
                        'challenge_id': challenge_id,
                        'amount_satoshi': amount_satoshi,
                        'current_balance': balance.balance_satoshi,
                        'current_total': balance.total_earned_satoshi,
                        'max_value': 2**63 - 1
                    }
                )
                error.log()
                raise error

            # Update balance
            old_balance = balance.balance_satoshi
            old_total = balance.total_earned_satoshi
            balance.balance_satoshi = new_balance
            balance.total_earned_satoshi = new_total

            log_bitcoin_operation(
                f"Successfully added reward to user {user_id}",
                "info",
                user_id=user_id,
                challenge_id=challenge_id,
                amount_satoshi=amount_satoshi,
                old_balance=old_balance,
                new_balance=new_balance,
                reward_id=reward.id
            )

        db.session.commit()
        return reward

    except BitcoinError:
        # Re-raise Bitcoin errors without wrapping
        raise
    except Exception as e:
        db.session.rollback()
        error = BitcoinBalanceError(
            f"Failed to add reward for user {user_id}, challenge {challenge_id}: {str(e)}",
            user_id=user_id,
            context={
                'operation': 'add_reward',
                'user_id': user_id,
                'challenge_id': challenge_id,
                'amount_satoshi': amount_satoshi,
                'original_error': str(e),
                'traceback': sanitize_error_context({'error': str(e)})
            }
        )
        error.log()
        raise error


def get_balance(user_id: int) -> Optional[BitcoinBalance]:
    """
    Get the Bitcoin balance for a user.

    :param user_id: The ID of the user
    :return: The BitcoinBalance object, or None if no balance exists
    """
    try:
        balance = BitcoinBalance.query.filter_by(user_id=user_id).first()
        if balance:
            bitcoin_log.debug(f"Retrieved balance for user {user_id}: {balance.balance_satoshi} sats")
            log_bitcoin_operation(
                f"Retrieved balance for user {user_id}",
                "debug",
                user_id=user_id,
                balance_satoshi=balance.balance_satoshi,
                operation_type="balance_retrieval"
            )
        else:
            log_bitcoin_operation(
                f"No balance found for user {user_id}",
                "debug",
                user_id=user_id,
                operation_type="balance_retrieval"
            )
        return balance
    except Exception as e:
        error = BitcoinBalanceError(
            f"Error retrieving balance for user {user_id}: {str(e)}",
            user_id=user_id,
            context={
                'operation': 'get_balance',
                'user_id': user_id,
                'original_error': str(e)
            }
        )
        error.log()
        return None


def get_balance_formatted(user_id: int) -> Dict[str, Any]:
    """
    Get the Bitcoin balance for a user with formatted data including USD conversion.

    :param user_id: The ID of the user
    :return: Dictionary with balance information in both BTC and USD
    """
    try:
        balance = get_balance(user_id)

        if not balance:
            return {
                'balance_satoshi': 0,
                'balance_btc': 0.0,
                'balance_usd': 0.0,
                'total_earned_satoshi': 0,
                'total_earned_btc': 0.0,
                'total_earned_usd': 0.0,
                'total_withdrawn_satoshi': 0,
                'total_withdrawn_btc': 0.0,
                'total_withdrawn_usd': 0.0,
                'lightning_address': None,
                'auto_withdraw': False,
                'exists': False
            }

        # Get current BTC price (simplified - in production, use a price API)
        btc_price_usd = get_btc_price_usd()

        return {
            'balance_satoshi': balance.balance_satoshi,
            'balance_btc': float(Decimal(balance.balance_satoshi) * SATOSHI_TO_BTC),
            'balance_usd': float(Decimal(balance.balance_satoshi) * SATOSHI_TO_BTC * Decimal(str(btc_price_usd))),
            'total_earned_satoshi': balance.total_earned_satoshi,
            'total_earned_btc': float(Decimal(balance.total_earned_satoshi) * SATOSHI_TO_BTC),
            'total_earned_usd': float(Decimal(balance.total_earned_satoshi) * SATOSHI_TO_BTC * Decimal(str(btc_price_usd))),
            'total_withdrawn_satoshi': balance.total_withdrawn_satoshi,
            'total_withdrawn_btc': float(Decimal(balance.total_withdrawn_satoshi) * SATOSHI_TO_BTC),
            'total_withdrawn_usd': float(Decimal(balance.total_withdrawn_satoshi) * SATOSHI_TO_BTC * Decimal(str(btc_price_usd))),
            'lightning_address': balance.lightning_address,
            'auto_withdraw': balance.auto_withdraw,
            'exists': True,
            'created_at': balance.created_at.isoformat() if balance.created_at else None,
            'updated_at': balance.updated_at.isoformat() if balance.updated_at else None
        }

    except Exception as e:
        log.error(f"Error formatting balance for user {user_id}: {str(e)}")
        return {
            'balance_satoshi': 0,
            'balance_btc': 0.0,
            'balance_usd': 0.0,
            'total_earned_satoshi': 0,
            'total_earned_btc': 0.0,
            'total_earned_usd': 0.0,
            'total_withdrawn_satoshi': 0,
            'total_withdrawn_btc': 0.0,
            'total_withdrawn_usd': 0.0,
            'lightning_address': None,
            'auto_withdraw': False,
            'exists': False,
            'error': str(e)
        }


def get_user_balance_satoshi(user_id: int) -> int:
    """
    Get the current Bitcoin balance in satoshis for a user.

    :param user_id: The ID of the user
    :return: The current balance in satoshis (0 if no balance exists)
    """
    try:
        balance = get_balance(user_id)
        result = balance.balance_satoshi if balance else 0
        log.debug(f"User {user_id} balance: {result} sats")
        return result
    except Exception as e:
        log.error(f"Error getting balance for user {user_id}: {str(e)}")
        return 0


def create_withdrawal(user_id: int, amount_satoshi: int, withdrawal_address: str = None, lightning_data: Dict[str, Any] = None) -> BitcoinWithdrawal:
    """
    Create a withdrawal request for a user's Bitcoin balance.

    This function creates a withdrawal record but does NOT deduct from the user's balance.
    The balance is only deducted after successful withdrawal processing.

    :param user_id: The ID of the user requesting withdrawal
    :param amount_satoshi: The amount to withdraw in satoshis
    :param withdrawal_address: The Bitcoin address to withdraw to (optional for LNURL/Lightning)
    :param lightning_data: Optional Lightning payment data (invoice, QR code, etc.)
    :return: The created BitcoinWithdrawal object
    :raises InsufficientBalanceError: If user has insufficient balance
    :raises InvalidAmountError: If amount is invalid
    :raises ValueError: If user doesn't exist
    """
    setup_request_context()

    # Enhanced validation
    if amount_satoshi <= 0:
        error = BitcoinValidationError(
            f"Invalid withdrawal amount: {amount_satoshi} (must be positive)",
            field="amount_satoshi",
            value=amount_satoshi,
            context={
                'operation': 'create_withdrawal',
                'user_id': user_id,
                'min_amount': 1
            }
        )
        error.log()
        raise error

    # Validate user exists
    user = Users.query.get(user_id)
    if not user:
        error = BitcoinValidationError(
            f"User {user_id} not found",
            context={
                'operation': 'create_withdrawal',
                'user_id': user_id,
                'amount_satoshi': amount_satoshi
            }
        )
        error.log()
        raise error

    # Check if user has sufficient balance
    current_balance = get_user_balance_satoshi(user_id)
    if amount_satoshi > current_balance:
        error = BitcoinInsufficientBalanceError(
            user_id=user_id,
            requested=amount_satoshi,
            available=current_balance
        )
        error.log()
        raise error

    try:
        log_bitcoin_operation(
            f"Creating withdrawal request for user {user_id}",
            "info",
            user_id=user_id,
            amount_satoshi=amount_satoshi,
            withdrawal_address=withdrawal_address,
            has_lightning_data=bool(lightning_data),
            operation_type="withdrawal_creation"
        )

        # Determine withdrawal type and address
        if lightning_data:
            # Lightning withdrawal
            address = withdrawal_address or lightning_data.get('payment_request', 'lightning_invoice')[:255]  # Truncate if too long
            status = "pending"
            fee_satoshi = lightning_data.get('fee_sats', 0)
            transaction_hash = lightning_data.get('payment_hash')
            withdrawal_type = "lightning"
        else:
            # Traditional Bitcoin withdrawal
            address = withdrawal_address or ""
            status = "pending"
            fee_satoshi = 0
            transaction_hash = None
            withdrawal_type = "bitcoin"

        # Validate withdrawal address if provided (skip for Lightning addresses)
        is_lightning_address = (
            withdrawal_address and
            ('@' in withdrawal_address or
             withdrawal_address.startswith(('lnbc', 'lntb', 'lnurl', 'lightning:')))
        )

        if withdrawal_address and not lightning_data and not is_lightning_address:
            from CTFd.plugins.bitcoin_challenges.errors import validate_bitcoin_address
            is_valid, error_msg = validate_bitcoin_address(withdrawal_address)
            if not is_valid:
                error = BitcoinValidationError(
                    f"Invalid withdrawal address: {error_msg}",
                    field="withdrawal_address",
                    value=withdrawal_address,
                    context={
                        'operation': 'create_withdrawal',
                        'user_id': user_id,
                        'amount_satoshi': amount_satoshi,
                        'validation_error': error_msg
                    }
                )
                error.log()
                raise error

        # Create withdrawal record (don't deduct from balance yet)
        withdrawal = BitcoinWithdrawal(
            user_id=user_id,
            amount_satoshi=amount_satoshi,
            withdrawal_address=address,
            status=status,
            fee_satoshi=fee_satoshi,
            transaction_hash=transaction_hash
        )
        db.session.add(withdrawal)
        db.session.flush()  # Get the ID without committing

        # Store Lightning data as a JSON field in error_message (temporary solution)
        # In a production environment, you might want to add a proper JSON column to the model
        if lightning_data:
            lightning_info = {
                'type': 'lightning',
                'withdrawal_id': lightning_data.get('withdrawal_id'),
                'payment_request': lightning_data.get('payment_request'),
                'qr_code_url': lightning_data.get('qr_code_url'),
                'expires_at': lightning_data.get('expires_at')
            }
            # Store as JSON string in error_message field for now
            withdrawal.error_message = json.dumps(lightning_info)

        db.session.commit()

        log_bitcoin_operation(
            f"Successfully created {withdrawal_type} withdrawal request for user {user_id}",
            "info",
            user_id=user_id,
            withdrawal_id=withdrawal.id,
            amount_satoshi=amount_satoshi,
            withdrawal_type=withdrawal_type,
            fee_satoshi=fee_satoshi,
            operation_type="withdrawal_created"
        )
        return withdrawal

    except BitcoinError:
        # Re-raise Bitcoin errors without wrapping
        raise
    except Exception as e:
        db.session.rollback()
        error = BitcoinBalanceError(
            f"Failed to create withdrawal for user {user_id}: {str(e)}",
            user_id=user_id,
            context={
                'operation': 'create_withdrawal',
                'user_id': user_id,
                'amount_satoshi': amount_satoshi,
                'withdrawal_address': withdrawal_address,
                'original_error': str(e),
                'has_lightning_data': bool(lightning_data)
            }
        )
        error.log()
        raise error


def get_user_rewards(user_id: int, limit: int = None) -> list:
    """
    Get all Bitcoin rewards for a user.

    :param user_id: The ID of the user
    :param limit: Maximum number of rewards to return (optional)
    :return: List of BitcoinReward objects
    """
    query = BitcoinReward.query.filter_by(user_id=user_id).order_by(BitcoinReward.awarded_at.desc())
    if limit:
        query = query.limit(limit)
    return query.all()


def get_unpaid_rewards() -> list:
    """
    Get all unpaid Bitcoin rewards.

    :return: List of unpaid BitcoinReward objects
    """
    return BitcoinReward.query.filter_by(is_paid=False).all()


def mark_reward_paid(reward_id: int, transaction_hash: str) -> bool:
    """
    Mark a Bitcoin reward as paid.

    :param reward_id: The ID of the reward to mark as paid
    :param transaction_hash: The Bitcoin transaction hash
    :return: True if successful, False if reward not found
    """
    try:
        reward = BitcoinReward.query.get(reward_id)
        if not reward:
            log.warning(f"Reward {reward_id} not found")
            return False

        reward.is_paid = True
        reward.transaction_hash = transaction_hash
        reward.paid_at = datetime.utcnow()

        db.session.commit()
        log.info(f"Marked reward {reward_id} as paid with tx {transaction_hash}")
        return True

    except Exception as e:
        db.session.rollback()
        log.error(f"Failed to mark reward {reward_id} as paid: {str(e)}")
        return False


def create_or_update_balance(user_id: int) -> BitcoinBalance:
    """
    Create or update a user's Bitcoin balance.

    :param user_id: The ID of the user
    :return: The BitcoinBalance object
    """
    try:
        balance = BitcoinBalance.query.filter_by(user_id=user_id).first()
        if not balance:
            balance = BitcoinBalance(user_id=user_id)
            db.session.add(balance)
            db.session.commit()
            log.info(f"Created new balance for user {user_id}")
        return balance
    except Exception as e:
        db.session.rollback()
        log.error(f"Failed to create/update balance for user {user_id}: {str(e)}")


def get_btc_price_usd() -> float:
    """
    Get the current Bitcoin price in USD.
    In production, this should fetch from a real price API like CoinGecko, CoinMarketCap, etc.

    :return: Current BTC price in USD
    """
    try:
        # For now, return a mock price - in production, integrate with a price API
        # This should be replaced with actual API calls
        fallback_price = 45000.0  # $45,000 USD fallback price

        # Try to get price from the payment system if available
        try:
            from CTFd.plugins.bitcoin_challenges.payments import bitcoin_payouts
            if bitcoin_payouts.is_initialized:
                price_info = bitcoin_payouts.get_bitcoin_price()
                if isinstance(price_info, dict) and 'price_usd' in price_info:
                    return float(price_info['price_usd'])
        except Exception:
            pass

        # Fallback price
        return fallback_price

    except Exception as e:
        log.error(f"Error getting BTC price: {str(e)}")
        return 45000.0  # Fallback price


def calculate_user_stats(user_id: int) -> Dict[str, Any]:
    """
    Calculate comprehensive Bitcoin statistics for a user.

    :param user_id: The ID of the user
    :return: Dictionary containing user statistics
    """
    try:
        balance = get_balance(user_id)

        # Get rewards count and total
        rewards_count = BitcoinReward.query.filter_by(user_id=user_id).count()
        rewards = BitcoinReward.query.filter_by(user_id=user_id).all()

        total_rewards_sats = sum(reward.amount_satoshi for reward in rewards)

        # Get withdrawals count and total
        withdrawals_count = BitcoinWithdrawal.query.filter_by(user_id=user_id).count()
        withdrawals = BitcoinWithdrawal.query.filter_by(user_id=user_id).all()

        total_withdrawn_sats = sum(w.amount_satoshi for w in withdrawals if w.status == 'completed')

        # Get current BTC price
        btc_price_usd = get_btc_price_usd()

        return {
            'total_earned': total_rewards_sats,
            'total_withdrawn': total_withdrawn_sats,
            'current_balance': balance.balance_satoshi if balance else 0,
            'rewards_count': rewards_count,
            'withdrawals_count': withdrawals_count,
            'completed_withdrawals_count': BitcoinWithdrawal.query.filter_by(
                user_id=user_id, status='completed'
            ).count(),
            'pending_withdrawals_count': BitcoinWithdrawal.query.filter_by(
                user_id=user_id, status='pending'
            ).count(),
            'total_earned_usd': float(Decimal(total_rewards_sats) * SATOSHI_TO_BTC * Decimal(str(btc_price_usd))),
            'current_balance_usd': float(Decimal(balance.balance_satoshi if balance else 0) * SATOSHI_TO_BTC * Decimal(str(btc_price_usd))),
            'total_withdrawn_usd': float(Decimal(total_withdrawn_sats) * SATOSHI_TO_BTC * Decimal(str(btc_price_usd)))
        }

    except Exception as e:
        log.error(f"Error calculating user stats for user {user_id}: {str(e)}")
        return {
            'total_earned': 0,
            'total_withdrawn': 0,
            'current_balance': 0,
            'rewards_count': 0,
            'withdrawals_count': 0,
            'completed_withdrawals_count': 0,
            'pending_withdrawals_count': 0,
            'total_earned_usd': 0.0,
            'current_balance_usd': 0.0,
            'total_withdrawn_usd': 0.0
        }


def get_total_platform_earnings() -> int:
    """
    Get the total Bitcoin earnings for the entire platform.

    :return: Total earnings in satoshis
    """
    try:
        result = db.session.query(db.func.sum(BitcoinBalance.total_earned_satoshi)).scalar()
        total = result or 0
        log.debug(f"Total platform earnings: {total} sats")
        return total
    except Exception as e:
        log.error(f"Error calculating total platform earnings: {str(e)}")
        return 0


def get_total_platform_paid() -> int:
    """
    Get the total Bitcoin paid out by the platform.

    :return: Total amount paid in satoshis
    """
    try:
        result = db.session.query(db.func.sum(BitcoinBalance.total_withdrawn_satoshi)).scalar()
        total = result or 0
        log.debug(f"Total platform paid: {total} sats")
        return total
    except Exception as e:
        log.error(f"Error calculating total platform paid: {str(e)}")
        return 0


# New helper functions as requested

def process_successful_withdrawal(withdrawal_id: int, transaction_hash: str) -> bool:
    """
    Process a successful withdrawal by updating the withdrawal status and deducting from balance.

    This function should be called after a withdrawal has been successfully processed
    on the Bitcoin network/Lightning Network.

    :param withdrawal_id: The ID of the withdrawal to process
    :param transaction_hash: The transaction hash of the successful withdrawal
    :return: True if successful, False otherwise
    """
    try:
        with db.session.begin_nested():
            # Get withdrawal with lock
            withdrawal = BitcoinWithdrawal.query.filter_by(id=withdrawal_id).with_for_update().first()
            if not withdrawal:
                log.error(f"Withdrawal {withdrawal_id} not found")
                return False

            if withdrawal.status != "pending":
                log.warning(f"Withdrawal {withdrawal_id} is not pending (status: {withdrawal.status})")
                return False

            # Update withdrawal status
            withdrawal.status = "completed"
            withdrawal.transaction_hash = transaction_hash
            withdrawal.processed_at = datetime.utcnow()

            # Get user balance with lock and deduct the amount
            balance = BitcoinBalance.query.filter_by(user_id=withdrawal.user_id).with_for_update().first()
            if balance and balance.balance_satoshi >= withdrawal.amount_satoshi:
                balance.balance_satoshi -= withdrawal.amount_satoshi
                balance.total_withdrawn_satoshi += withdrawal.amount_satoshi
            else:
                raise ValueError(f"Insufficient balance for withdrawal {withdrawal_id}")

        db.session.commit()
        log.info(f"Successfully processed withdrawal {withdrawal_id} for {withdrawal.amount_satoshi} sats")
        return True

    except Exception as e:
        db.session.rollback()
        log.error(f"Failed to process withdrawal {withdrawal_id}: {str(e)}")
        return False


def get_user_withdrawals(user_id: int, limit: int = None, status: str = None) -> List[BitcoinWithdrawal]:
    """
    Get all Bitcoin withdrawals for a user.

    :param user_id: The ID of the user
    :param limit: Maximum number of withdrawals to return (optional)
    :param status: Filter by status (optional: 'pending', 'processing', 'completed', 'failed')
    :return: List of BitcoinWithdrawal objects
    """
    try:
        query = BitcoinWithdrawal.query.filter_by(user_id=user_id).order_by(BitcoinWithdrawal.created_at.desc())

        if status:
            query = query.filter_by(status=status)

        if limit:
            query = query.limit(limit)

        return query.all()
    except Exception as e:
        log.error(f"Error getting withdrawals for user {user_id}: {str(e)}")
        return []


def calculate_user_stats(user_id: int) -> Dict[str, Any]:
    """
    Calculate comprehensive statistics for a user's Bitcoin activity.

    :param user_id: The ID of the user
    :return: Dictionary with user statistics
    """
    try:
        # Get balance info
        balance = get_balance(user_id)

        # Get reward statistics
        total_rewards = db.session.query(db.func.count(BitcoinReward.id)).filter_by(user_id=user_id).scalar() or 0
        total_reward_amount = db.session.query(db.func.sum(BitcoinReward.amount_satoshi)).filter_by(user_id=user_id).scalar() or 0
        paid_rewards = db.session.query(db.func.count(BitcoinReward.id)).filter_by(user_id=user_id, is_paid=True).scalar() or 0

        # Get withdrawal statistics
        withdrawal_stats = db.session.query(
            db.func.count(BitcoinWithdrawal.id),
            db.func.sum(BitcoinWithdrawal.amount_satoshi)
        ).filter_by(user_id=user_id).first() or (0, 0)

        total_withdrawals = withdrawal_stats[0] if withdrawal_stats else 0
        total_withdrawn_amount = withdrawal_stats[1] if withdrawal_stats else 0

        completed_withdrawals = db.session.query(db.func.count(BitcoinWithdrawal.id)).filter_by(
            user_id=user_id, status="completed"
        ).scalar() or 0

        pending_withdrawals = db.session.query(db.func.count(BitcoinWithdrawal.id)).filter_by(
            user_id=user_id, status="pending"
        ).scalar() or 0

        # Calculate average reward and withdrawal amounts
        avg_reward = total_reward_amount / total_rewards if total_rewards > 0 else 0
        avg_withdrawal = total_withdrawn_amount / completed_withdrawals if completed_withdrawals > 0 else 0

        return {
            'user_id': user_id,
            'current_balance_satoshi': balance.balance_satoshi if balance else 0,
            'current_balance_btc': float(Decimal(balance.balance_satoshi if balance else 0) * SATOSHI_TO_BTC),
            'total_earned_satoshi': balance.total_earned_satoshi if balance else 0,
            'total_withdrawn_satoshi': balance.total_withdrawn_satoshi if balance else 0,
            'total_rewards_count': total_rewards,
            'total_rewards_amount': total_reward_amount,
            'paid_rewards_count': paid_rewards,
            'unpaid_rewards_count': total_rewards - paid_rewards,
            'total_withdrawals_count': total_withdrawals,
            'total_withdrawn_amount': total_withdrawn_amount,
            'completed_withdrawals_count': completed_withdrawals,
            'pending_withdrawals_count': pending_withdrawals,
            'average_reward_amount': avg_reward,
            'average_withdrawal_amount': avg_withdrawal,
            'first_reward_date': get_first_reward_date(user_id),
            'last_activity_date': get_last_activity_date(user_id)
        }

    except Exception as e:
        log.error(f"Error calculating stats for user {user_id}: {str(e)}")
        return {
            'user_id': user_id,
            'error': str(e)
        }


def get_btc_price_usd() -> float:
    """
    Get current BTC price in USD.

    In a production environment, this should integrate with a price API like:
    - CoinGecko API
    - CoinMarketCap API
    - Binance API
    - Or a caching layer with periodic updates

    :return: Current BTC price in USD (default: 45000.0)
    """
    # TODO: Implement actual price API integration
    # For now, return a reasonable default
    return 45000.0


def get_first_reward_date(user_id: int) -> Optional[str]:
    """
    Get the date of the user's first reward.

    :param user_id: The ID of the user
    :return: ISO string of first reward date, or None if no rewards
    """
    try:
        first_reward = BitcoinReward.query.filter_by(user_id=user_id).order_by(BitcoinReward.awarded_at.asc()).first()
        return first_reward.awarded_at.isoformat() if first_reward else None
    except Exception as e:
        log.error(f"Error getting first reward date for user {user_id}: {str(e)}")
        return None


def get_last_activity_date(user_id: int) -> Optional[str]:
    """
    Get the date of the user's last Bitcoin-related activity.

    :param user_id: The ID of the user
    :return: ISO string of last activity date, or None if no activity
    """
    try:
        # Get last reward date
        last_reward = BitcoinReward.query.filter_by(user_id=user_id).order_by(BitcoinReward.awarded_at.desc()).first()
        reward_date = last_reward.awarded_at if last_reward else None

        # Get last withdrawal date
        last_withdrawal = BitcoinWithdrawal.query.filter_by(user_id=user_id).order_by(BitcoinWithdrawal.created_at.desc()).first()
        withdrawal_date = last_withdrawal.created_at if last_withdrawal else None

        # Return the most recent date
        if reward_date and withdrawal_date:
            return max(reward_date, withdrawal_date).isoformat()
        elif reward_date:
            return reward_date.isoformat()
        elif withdrawal_date:
            return withdrawal_date.isoformat()
        else:
            return None

    except Exception as e:
        log.error(f"Error getting last activity date for user {user_id}: {str(e)}")
        return None


def validate_withdrawal_amount(user_id: int, amount_satoshi: int) -> bool:
    """
    Validate if a withdrawal amount is valid for the user.

    :param user_id: The ID of the user
    :param amount_satoshi: The amount to validate
    :return: True if valid, False otherwise
    """
    try:
        if amount_satoshi <= 0:
            return False

        # Get current balance
        current_balance = get_user_balance_satoshi(user_id)

        return amount_satoshi <= current_balance

    except Exception as e:
        log.error(f"Error validating withdrawal amount for user {user_id}: {str(e)}")
        return False