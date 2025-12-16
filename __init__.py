"""
Bitcoin Challenges Plugin for CTFd

This plugin adds Bitcoin-based challenge types with real Bitcoin rewards
for solving challenges. It integrates with the Bitcoin network to
manage balances and payouts.
"""

import json
import os

from flask import Blueprint, request, jsonify, current_app
from functools import wraps
import time
import re
from datetime import datetime, timedelta
from urllib.parse import urlparse

from CTFd.exceptions.challenges import (
    ChallengeCreateException,
    ChallengeUpdateException,
)
from CTFd.models import Challenges, db, Users
from CTFd.plugins import register_plugin_assets_directory
from CTFd.plugins.challenges import CHALLENGE_CLASSES, BaseChallenge
from CTFd.plugins.migrations import upgrade
from CTFd.utils.decorators import admins_only, authed_only, require_verified_emails
from CTFd.utils.user import get_current_user
from CTFd.utils import get_config

# Import plugin modules
from CTFd.plugins.bitcoin_challenges.models import BitcoinBalance, BitcoinReward, BitcoinWithdrawal, BitcoinAdminTransaction
from CTFd.plugins.bitcoin_challenges.balances import (
    add_reward, get_user_balance_satoshi, create_withdrawal as payments_create_withdrawal,
    get_balance_formatted, process_successful_withdrawal,
    calculate_user_stats, get_user_withdrawals
)
PAYMENTS_IMPORT_ERROR = None
try:
    from CTFd.plugins.bitcoin_challenges.payments import bitcoin_payouts
except Exception as e:
    PAYMENTS_IMPORT_ERROR = e

    class _UnavailablePayouts:
        is_initialized = False

        def __getattr__(self, item):
            raise RuntimeError(f"Bitcoin payouts unavailable: {PAYMENTS_IMPORT_ERROR}")

    bitcoin_payouts = _UnavailablePayouts()
from CTFd.plugins.bitcoin_challenges.errors import (
    handle_bitcoin_errors,
    log_bitcoin_operation,
    setup_request_context,
    BitcoinValidationError,
    BitcoinInsufficientBalanceError,
    validate_bitcoin_address
)
from CTFd.plugins.bitcoin_challenges.logging_config import (
    initialize_logging,
    log_critical_operation,
    safe_log as log
)
from CTFd.models import db


class BitcoinChallenge(Challenges):
    """
    Bitcoin Challenge model extending the base Challenges model.

    Stores Bitcoin-specific challenge configuration including reward amounts
    and payout settings.
    """
    __mapper_args__ = {"polymorphic_identity": "bitcoin"}
    id = db.Column(
        db.Integer, db.ForeignKey("challenges.id", ondelete="CASCADE"), primary_key=True
    )

    # Bitcoin-specific fields
    bitcoin_reward_satoshi = db.Column(db.Integer, default=0)  # Reward amount in satoshis
    bitcoin_withdrawal_threshold = db.Column(db.Integer, default=0)  # Minimum balance for withdrawal (0 = no limit)
    bitcoin_withdrawal_address = db.Column(db.String(255), nullable=True)  # User's Bitcoin address
    bitcoin_is_active = db.Column(db.Boolean, default=True)  # Whether Bitcoin rewards are enabled

    @property
    def reward_satoshi(self):
        """Get the reward amount in satoshis."""
        return self.bitcoin_reward_satoshi

    @reward_satoshi.setter
    def reward_satoshi(self, reward_value):
        """Set the reward amount in satoshis."""
        self.bitcoin_reward_satoshi = reward_value

    @property
    def withdrawal_threshold(self):
        """Get the withdrawal threshold in satoshis."""
        return self.bitcoin_withdrawal_threshold

    @withdrawal_threshold.setter
    def withdrawal_threshold(self, threshold_value):
        """Set the withdrawal threshold in satoshis."""
        self.bitcoin_withdrawal_threshold = threshold_value

    @property
    def withdrawal_address(self):
        """Get the withdrawal Bitcoin address."""
        return self.bitcoin_withdrawal_address

    @withdrawal_address.setter
    def withdrawal_address(self, address_value):
        """Set the withdrawal Bitcoin address."""
        self.bitcoin_withdrawal_address = address_value

    @property
    def is_active(self):
        """Check if Bitcoin rewards are active for this challenge."""
        return self.bitcoin_is_active

    @is_active.setter
    def is_active(self, active_value):
        """Set whether Bitcoin rewards are active."""
        self.bitcoin_is_active = active_value

    def __init__(self, *args, **kwargs):
        super(BitcoinChallenge, self).__init__(**kwargs)
        # Set default values if not provided
        if "bitcoin_reward_satoshi" not in kwargs:
            self.bitcoin_reward_satoshi = 0  # No default - admin must set reward
        if "bitcoin_withdrawal_threshold" not in kwargs:
            self.bitcoin_withdrawal_threshold = 0  # No withdrawal threshold

    def to_json(self, admin_view=False):
        """
        Convert Bitcoin challenge to JSON format.

        :param admin_view: Whether to include admin-specific fields
        :return: Dictionary representation of the challenge
        """
        data = {
            'id': self.id,
            'name': self.name,
            'category': self.category,
            'description': self.description,
            'value': self.value,
            'state': self.state,
            'type': 'bitcoin',
            'max_attempts': self.max_attempts,
            'type_data': {
                'reward_satoshi': self.reward_satoshi,
                'reward_btc': self.reward_satoshi / 100000000,
                'withdrawal_threshold': self.withdrawal_threshold,
                'withdrawal_threshold_btc': self.withdrawal_threshold / 100000000,
                'withdrawal_address': self.withdrawal_address,
                'is_active': self.is_active
            }
        }

        # Add admin-only fields
        if admin_view:
            # Get statistics for this challenge
            from CTFd.plugins.bitcoin_challenges.models import BitcoinReward
            total_rewards = BitcoinReward.query.filter_by(challenge_id=self.id).count()
            total_sats_awarded = db.session.query(
                db.func.sum(BitcoinReward.amount_satoshi)
            ).filter_by(challenge_id=self.id).scalar() or 0

            data['type_data'].update({
                'total_rewards_count': total_rewards,
                'total_satoshi_awarded': total_sats_awarded,
                'total_btc_awarded': total_sats_awarded / 100000000
            })

        return data

    def __repr__(self):
        return f"<BitcoinChallenge(id={self.id}, name='{self.name}', reward={self.reward_satoshi} sats)>"


class BitcoinValueChallenge(BaseChallenge):
    """
    Bitcoin challenge type handler for CTFd.

    Manages Bitcoin reward challenges with real Bitcoin payouts
    integrated with the Bitcoin network.
    """
    id = "bitcoin"  # Unique identifier used to register challenges
    name = "bitcoin"  # Name of a challenge type
    templates = {
        "create": "/plugins/bitcoin_challenges/assets/create.html",
        "update": "/plugins/bitcoin_challenges/assets/update.html",
        "view": "/plugins/bitcoin_challenges/assets/view.html",
    }
    scripts = {
        "create": "/plugins/bitcoin_challenges/assets/create.js",
        "update": "/plugins/bitcoin_challenges/assets/update.js",
        "view": "/plugins/bitcoin_challenges/assets/view.js",
    }
    # Route at which files are accessible
    route = "/plugins/bitcoin_challenges/assets/"
    # Blueprint used to access the static_folder directory
    blueprint = Blueprint(
        "bitcoin_challenges",
        __name__,
        template_folder="templates",  # Standard CTFd pattern
        static_folder="assets",
    )
    challenge_model = BitcoinChallenge

    @classmethod
    def calculate_value(cls, challenge):
        """
        Calculate the current value of a Bitcoin challenge.

        For Bitcoin challenges, we maintain the base point value while
        also managing Bitcoin rewards separately.
        """
        # For now, maintain the original challenge value
        # Bitcoin rewards are handled separately through the balance system
        db.session.commit()
        return challenge

    @classmethod
    def read(cls, challenge):
        """
        Read Bitcoin challenge data for front-end processing.

        :param challenge: The Bitcoin challenge object
        :return: Challenge object and data dictionary for the user
        """
        challenge = BitcoinChallenge.query.filter_by(id=challenge.id).first()
        data = super().read(challenge)
        data.update({
            "reward_satoshi": challenge.reward_satoshi,
            "withdrawal_threshold": challenge.withdrawal_threshold,
            "withdrawal_address": challenge.withdrawal_address,
            "is_active": challenge.is_active,
        })
        return data

    @classmethod
    def update(cls, challenge, request):
        """
        Update Bitcoin challenge information.

        :param challenge: The Bitcoin challenge to update
        :param request: The request object containing update data
        :return: Updated challenge object
        """
        data = request.form or request.get_json()

        for attr, value in data.items():
            # Convert numeric fields
            if attr in ("reward_satoshi", "withdrawal_threshold"):
                try:
                    value = int(value)
                except (ValueError, TypeError):
                    raise ChallengeUpdateException(f"Invalid input for '{attr}'")
            elif attr == "is_active":
                # Handle both string and boolean inputs
                if isinstance(value, str):
                    value = value.lower() in ("true", "1", "yes", "on")
                # If it's already a boolean, use it directly

            setattr(challenge, attr, value)

        return cls.calculate_value(challenge)


    @classmethod
    def solve(cls, user, team, challenge, request):
        """
        Handle Bitcoin challenge solve event.

        Processes the challenge solve and awards Bitcoin rewards
        to the user's balance.
        """
        # Process the standard challenge solve first
        super().solve(user, team, challenge, request)

        # Award Bitcoin rewards if enabled
        if challenge.is_active and challenge.reward_satoshi > 0:
            try:
                # Calculate and validate the reward amount
                reward_amount = cls._calculate_bitcoin_reward(challenge)
                if not cls._validate_reward_amount(reward_amount):
                    current_app.logger.warning(
                        f"Invalid reward amount {reward_amount} for challenge {challenge.id}"
                    )
                    return

                # Add reward to user's balance
                reward = add_reward(
                    user_id=user.id,
                    challenge_id=challenge.id,
                    amount_satoshi=reward_amount
                )

                # Log the reward transaction
                cls._log_reward_transaction(user, challenge, reward_amount, reward)

                current_app.logger.info(
                    f"Successfully awarded {reward_amount} satoshis to user {user.id} for solving challenge {challenge.id}"
                )

                # Check for auto-withdraw
                cls._process_auto_withdraw(user, reward_amount, challenge.id)

            except Exception as e:
                # Log error but don't fail the challenge solve
                current_app.logger.error(
                    f"Error awarding Bitcoin reward for user {user.id}, challenge {challenge.id}: {str(e)}"
                )
                # Continue with normal flow - Bitcoin reward failure shouldn't break challenge solving
                pass

        cls.calculate_value(challenge)

    @classmethod
    def _calculate_bitcoin_reward(cls, challenge):
        """
        Calculate the Bitcoin reward amount for a challenge.

        :param challenge: The Bitcoin challenge object
        :return: Reward amount in satoshis
        """
        try:
            # Get the base reward from the challenge
            base_reward = challenge.reward_satoshi

            # Ensure minimum reward (to prevent zero/negative rewards)
            min_reward = 1  # 1 satoshi minimum
            reward = max(base_reward, min_reward)

            # Apply any reward multipliers or limits here if needed
            # For now, just return the base reward with minimum validation

            return reward

        except Exception as e:
            current_app.logger.error(f"Error calculating Bitcoin reward for challenge {challenge.id}: {str(e)}")
            return 0

    @classmethod
    def _validate_reward_amount(cls, amount):
        """
        Validate that a reward amount is within acceptable limits.

        :param amount: The reward amount in satoshis
        :return: True if valid, False otherwise
        """
        try:
            # Check for positive amount
            if amount <= 0:
                return False

            # Check for reasonable maximum (prevent programming errors)
            max_reasonable_reward = 100000000  # 1 BTC maximum per challenge
            if amount > max_reasonable_reward:
                current_app.logger.warning(
                    f"Reward amount {amount} exceeds maximum reasonable limit of {max_reasonable_reward}"
                )
                return False

            # Check for integer values (satoshis must be whole numbers)
            if not isinstance(amount, int):
                return False

            return True

        except Exception as e:
            current_app.logger.error(f"Error validating reward amount {amount}: {str(e)}")
            return False

    @classmethod
    def _log_reward_transaction(cls, user, challenge, amount, reward):
        """
        Log a Bitcoin reward transaction for auditing purposes.

        :param user: The user object
        :param challenge: The challenge object
        :param amount: The reward amount in satoshis
        :param reward: The reward object created
        """
        try:
            # Log to CTFd's logging system
            log(
                'challenge_solve_bitcoin',
                user=user.id,
                challenge=challenge.id,
                reward_satoshi=amount,
                reward_id=reward.id,
                challenge_name=challenge.name,
                user_name=user.name
            )

            # Additional detailed logging for audit purposes
            current_app.logger.info(
                f"Bitcoin reward transaction: User {user.id} ({user.name}) earned {amount} sats "
                f"for solving challenge {challenge.id} ('{challenge.name}') - Reward ID: {reward.id}"
            )

        except Exception as e:
            # Don't let logging errors break the solve process
            current_app.logger.error(f"Error logging Bitcoin reward transaction: {str(e)}")

    @classmethod
    def _process_auto_withdraw(cls, user, amount_satoshi, challenge_id):
        """
        Process auto-withdrawal if user has it enabled.

        :param user: The user object
        :param amount_satoshi: The reward amount in satoshis
        :param challenge_id: The challenge ID
        """
        try:
            # Check if user has auto-withdraw enabled
            balance = BitcoinBalance.query.filter_by(user_id=user.id).first()
            if not balance or not balance.auto_withdraw or not balance.lightning_address:
                return

            lightning_address = balance.lightning_address
            current_app.logger.info(
                f"Auto-withdraw triggered for user {user.id}: {amount_satoshi} sats to {lightning_address}"
            )

            # Check if SDK is available
            if not bitcoin_payouts.is_initialized:
                current_app.logger.warning(
                    f"Auto-withdraw skipped for user {user.id}: SDK not initialized"
                )
                return

            # Create withdrawal record
            withdrawal = payments_create_withdrawal(
                user.id,
                amount_satoshi,
                withdrawal_address=lightning_address,
                challenge_id=challenge_id
            )

            if not withdrawal:
                current_app.logger.error(
                    f"Auto-withdraw failed for user {user.id}: Could not create withdrawal record"
                )
                return

            # Process the Lightning payment
            payment_result = bitcoin_payouts.pay_lightning_address(
                lightning_address=lightning_address,
                amount_satoshi=amount_satoshi
            )

            if payment_result.get('success'):
                # Process the successful withdrawal (deducts balance and updates status)
                payment_hash = payment_result.get('payment_hash', '')
                if process_successful_withdrawal(withdrawal.id, payment_hash):
                    current_app.logger.info(
                        f"Auto-withdraw completed for user {user.id}: {amount_satoshi} sats sent to {lightning_address}"
                    )
                else:
                    current_app.logger.error(
                        f"Auto-withdraw balance deduction failed for user {user.id}"
                    )
            else:
                # Mark withdrawal as failed
                withdrawal.status = 'failed'
                withdrawal.error_message = payment_result.get('error', 'Unknown error')
                db.session.commit()
                current_app.logger.error(
                    f"Auto-withdraw payment failed for user {user.id}: {payment_result.get('error')}"
                )

        except Exception as e:
            # Don't let auto-withdraw errors break the solve process
            current_app.logger.error(f"Error processing auto-withdraw for user {user.id}: {str(e)}")


# API Blueprint
bitcoin_api = Blueprint(
    'bitcoin_api',
    __name__,
    url_prefix='/api/v1/bitcoin'
)




@bitcoin_api.route('/balance', methods=['GET'])
@authed_only
@handle_bitcoin_errors
def get_user_balance():
    """
    Get current user's Bitcoin balance with formatted data.
    """
    setup_request_context()
    user = get_current_user()

    log_bitcoin_operation(
        f"Retrieving balance for user {user.id}",
        "info",
        user_id=user.id,
        operation_type="balance_request"
    )

    balance_data = get_balance_formatted(user.id)

    # Add service status information
    balance_data['service_status'] = {
        'is_available': bitcoin_payouts.is_initialized,
        'service_type': 'lightning' if bitcoin_payouts.is_initialized else None,
        'message': 'Lightning withdrawals available' if bitcoin_payouts.is_initialized else 'Bitcoin withdrawals are currently unavailable'
    }
    balance_data['service_unavailable'] = not bitcoin_payouts.is_initialized

    log_bitcoin_operation(
        f"Successfully retrieved balance for user {user.id}",
        "info",
        user_id=user.id,
        balance_satoshi=balance_data.get('balance_satoshi', 0),
        operation_type="balance_retrieved"
    )

    return jsonify({
        'success': True,
        'data': balance_data
    })


@bitcoin_api.route('/stats', methods=['GET'])
@authed_only
def get_user_statistics():
    """
    Get current user's Bitcoin activity statistics.
    """
    try:
        user = get_current_user()
        stats = calculate_user_stats(user.id)

        return jsonify({
            'success': True,
            'data': stats
        })

    except Exception as e:
        current_app.logger.error(f"Error getting user statistics: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve statistics'
        }), 500


@bitcoin_api.route('/settings', methods=['GET'])
@authed_only
def get_bitcoin_settings():
    """
    Get current user's Bitcoin settings (lightning address, auto-withdraw).
    """
    try:
        user = get_current_user()
        balance = BitcoinBalance.query.filter_by(user_id=user.id).first()

        return jsonify({
            'success': True,
            'data': {
                'lightning_address': balance.lightning_address if balance else None,
                'auto_withdraw': balance.auto_withdraw if balance else False
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting user bitcoin settings: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve settings'
        }), 500


@bitcoin_api.route('/settings', methods=['POST'])
@authed_only
def save_bitcoin_settings():
    """
    Save user's Bitcoin settings (lightning address, auto-withdraw preference).
    """
    try:
        user = get_current_user()
        data = request.get_json()

        if not data:
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        lightning_address = data.get('lightning_address', '').strip()
        auto_withdraw = data.get('auto_withdraw', False)

        # Validate lightning address format if provided
        if lightning_address:
            if '@' not in lightning_address or lightning_address.startswith('@') or lightning_address.endswith('@'):
                return jsonify({
                    'success': False,
                    'message': 'Invalid Lightning address format. Use format: user@domain.com'
                }), 400

        # Get or create balance record
        balance = BitcoinBalance.query.filter_by(user_id=user.id).first()
        if not balance:
            balance = BitcoinBalance(user_id=user.id, balance_satoshi=0)
            db.session.add(balance)

        # Update settings
        balance.lightning_address = lightning_address if lightning_address else None
        balance.auto_withdraw = bool(auto_withdraw)
        db.session.commit()

        current_app.logger.info(f"User {user.id} updated bitcoin settings: lightning_address={lightning_address}, auto_withdraw={auto_withdraw}")

        return jsonify({
            'success': True,
            'message': 'Settings saved successfully',
            'data': {
                'lightning_address': balance.lightning_address,
                'auto_withdraw': balance.auto_withdraw
            }
        })

    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error saving user bitcoin settings: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to save settings'
        }), 500


@bitcoin_api.route('/rewards', methods=['GET'])
@authed_only
def get_user_rewards():
    """
    Get current user's Bitcoin rewards.
    """
    try:
        user = get_current_user()
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 100)

        rewards_query = BitcoinReward.query.filter_by(user_id=user.id).order_by(
            BitcoinReward.awarded_at.desc()
        )

        total = rewards_query.count()
        rewards = rewards_query.offset((page - 1) * per_page).limit(per_page).all()

        return jsonify({
            'success': True,
            'data': {
                'rewards': [
                    {
                        'id': reward.id,
                        'challenge_id': reward.challenge_id,
                        'challenge_name': reward.challenge.name if reward.challenge else 'Unknown',
                        'amount_satoshi': reward.amount_satoshi,
                        'amount_btc': reward.amount_satoshi / 100000000,
                        'awarded_at': reward.awarded_at.isoformat(),
                        'is_paid': reward.is_paid,
                        'transaction_hash': reward.transaction_hash
                    }
                    for reward in rewards
                ],
                'pagination': {
                    'page': page,
                    'per_page': per_page,
                    'total': total,
                    'pages': (total + per_page - 1) // per_page
                }
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting user rewards: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve rewards'
        }), 500


# Rate limiting and security constants
WITHDRAWAL_RATE_LIMITS = {
    'max_daily_withdrawals': int(os.environ.get('BITCOIN_MAX_DAILY_WITHDRAWALS', '10')),  # Default 10 per day for dev
    'max_hourly_withdrawals': int(os.environ.get('BITCOIN_MAX_HOURLY_WITHDRAWALS', '5')),  # Default 5 per hour for dev
    'max_address_length': 255
    # Note: min/max withdrawal amounts are determined by the Spark SDK
}

# In-memory rate limiting store (in production, use Redis or database)
withdrawal_rate_limits = {}

def check_withdrawal_rate_limit(user_id: int, amount_satoshi: int) -> tuple:
    """
    Check if user is within withdrawal rate limits.

    :param user_id: The ID of the user
    :param amount_satoshi: The withdrawal amount in satoshis
    :return: Tuple of (is_allowed, error_message)
    """
    now = datetime.utcnow()
    user_key = str(user_id)

    # Initialize user rate limit data if not exists
    if user_key not in withdrawal_rate_limits:
        withdrawal_rate_limits[user_key] = {
            'daily_withdrawals': [],
            'hourly_withdrawals': [],
            'last_withdrawal': None
        }

    user_limits = withdrawal_rate_limits[user_key]

    # Check withdrawal amount is positive
    if amount_satoshi <= 0:
        return False, "Withdrawal amount must be positive"

    # Clean old withdrawals from tracking
    user_limits['daily_withdrawals'] = [
        ts for ts in user_limits['daily_withdrawals']
        if now - ts < timedelta(hours=24)
    ]
    user_limits['hourly_withdrawals'] = [
        ts for ts in user_limits['hourly_withdrawals']
        if now - ts < timedelta(hours=1)
    ]

    # Check daily limit
    if len(user_limits['daily_withdrawals']) >= WITHDRAWAL_RATE_LIMITS['max_daily_withdrawals']:
        return False, f"Maximum {WITHDRAWAL_RATE_LIMITS['max_daily_withdrawals']} withdrawals per day allowed"

    # Check hourly limit
    if len(user_limits['hourly_withdrawals']) >= WITHDRAWAL_RATE_LIMITS['max_hourly_withdrawals']:
        return False, f"Maximum {WITHDRAWAL_RATE_LIMITS['max_hourly_withdrawals']} withdrawals per hour allowed"

    return True, None

def record_withdrawal_attempt(user_id: int):
    """
    Record a withdrawal attempt for rate limiting.

    :param user_id: The ID of the user
    """
    user_key = str(user_id)
    now = datetime.utcnow()

    if user_key not in withdrawal_rate_limits:
        withdrawal_rate_limits[user_key] = {
            'daily_withdrawals': [],
            'hourly_withdrawals': [],
            'last_withdrawal': None
        }

    withdrawal_rate_limits[user_key]['daily_withdrawals'].append(now)
    withdrawal_rate_limits[user_key]['hourly_withdrawals'].append(now)
    withdrawal_rate_limits[user_key]['last_withdrawal'] = now

# Legacy compatibility - use enhanced validation from errors module
def validate_bitcoin_address_legacy(address: str) -> tuple:
    """
    Legacy Bitcoin address validation (deprecated - use validate_bitcoin_address from errors module).

    :param address: The Bitcoin address to validate
    :return: Tuple of (is_valid, error_message)
    """
    return validate_bitcoin_address(address)

@bitcoin_api.route('/withdraw', methods=['POST'])
@authed_only
@require_verified_emails
@handle_bitcoin_errors
def create_withdrawal():
    """
    Create a Bitcoin withdrawal request with enhanced security and validation.
    Supports both Lightning (LNURL) and on-chain withdrawals.
    """
    setup_request_context()
    user = get_current_user()

    try:
        data = request.get_json()

        if not data:
            raise BitcoinValidationError(
                "Invalid request data - JSON body required",
                context={
                    'operation': 'create_withdrawal',
                    'user_id': user.id,
                    'content_type': request.content_type if request else None
                }
            )

        amount_satoshi = data.get('amount_satoshi')
        withdrawal_type = data.get('type', 'lightning')  # Default to Lightning
        withdrawal_address = data.get('withdrawal_address', '')
        description = data.get('description', f"CTFd Bitcoin Withdrawal - {user.name}")

        # Enhanced input validation
        if not amount_satoshi:
            return jsonify({
                'success': False,
                'message': 'Withdrawal amount is required'
            }), 400

        try:
            amount_satoshi = int(amount_satoshi)
        except (ValueError, TypeError):
            return jsonify({
                'success': False,
                'message': 'Withdrawal amount must be a valid integer'
            }), 400

        # Check rate limits and amount constraints
        is_allowed, error_message = check_withdrawal_rate_limit(user.id, amount_satoshi)
        if not is_allowed:
            return jsonify({
                'success': False,
                'message': error_message
            }), 429  # Too Many Requests

        # Check if user has sufficient balance
        current_balance = get_user_balance_satoshi(user.id)
        if amount_satoshi > current_balance:
            return jsonify({
                'success': False,
                'message': f'Insufficient balance. Available: {current_balance:,} sats, Requested: {amount_satoshi:,} sats'
            }), 400

        # Auto-detect address type if withdrawal_type not specified
        if not withdrawal_address:
            return jsonify({
                'success': False,
                'message': 'Lightning address or Bitcoin address is required'
            }), 400

        # Detect if it's a Lightning address
        if '@' in withdrawal_address:
            withdrawal_type = 'lightning'
            address_type = 'Lightning address'
        elif withdrawal_address.startswith(('lnbc', 'lntb', 'lnurl')):
            withdrawal_type = 'lightning'
            address_type = 'Lightning invoice'
        else:
            withdrawal_type = 'onchain'
            address_type = 'Bitcoin address'

            # Validate Bitcoin address format for on-chain
            is_valid, error_message = validate_bitcoin_address(withdrawal_address)
            if not is_valid:
                return jsonify({
                    'success': False,
                    'message': f'Invalid {address_type}: {error_message}'
                }), 400

        # Record the withdrawal attempt for rate limiting
        record_withdrawal_attempt(user.id)

        # Create withdrawal based on type
        if withdrawal_type == 'lightning':
            # Check if it's a Lightning address (user@domain.com)
            if '@' in withdrawal_address:
                # Pay to Lightning address directly
                if not bitcoin_payouts.is_initialized:
                    return jsonify({
                        'success': False,
                        'message': 'Lightning payments are not available at the moment.'
                    }), 503

                # Create withdrawal record first
                withdrawal = payments_create_withdrawal(
                    user.id,
                    amount_satoshi,
                    withdrawal_address
                )

                try:
                    # Attempt to pay the Lightning address
                    payment_result = bitcoin_payouts.pay_lightning_address(
                        withdrawal_address,
                        amount_satoshi
                    )

                    if payment_result.get('success'):
                        # Process the successful withdrawal (deducts balance and updates status)
                        payment_hash = payment_result.get('payment_hash', '')
                        if not process_successful_withdrawal(withdrawal.id, payment_hash):
                            # Critical: payment sent but balance not deducted
                            # Log this for manual intervention but still return success to user
                            current_app.logger.critical(
                                f"CRITICAL: Lightning payment sent but balance not deducted! "
                                f"withdrawal_id={withdrawal.id}, user={user.id}, amount={amount_satoshi}, "
                                f"payment_hash={payment_hash}"
                            )

                        # Refresh withdrawal from DB to get updated status
                        db.session.refresh(withdrawal)

                        log(
                            'bitcoin_lightning_payment_successful',
                            user=user.id,
                            amount_satoshi=amount_satoshi,
                            withdrawal_address=withdrawal_address,
                            payment_hash=payment_hash
                        )

                        return jsonify({
                            'success': True,
                            'data': {
                                'withdrawal_id': withdrawal.id,
                                'amount_satoshi': withdrawal.amount_satoshi,
                                'amount_btc': withdrawal.amount_satoshi / 100000000,
                                'withdrawal_address': withdrawal.withdrawal_address,
                                'withdrawal_type': 'lightning',
                                'status': withdrawal.status,
                                'transaction_hash': payment_hash,
                                'processed_at': withdrawal.processed_at.isoformat() if withdrawal.processed_at else datetime.utcnow().isoformat(),
                                'fee_satoshi': 0,
                                'message': f'Lightning payment sent successfully to {withdrawal_address}!'
                            }
                        })
                    else:
                        # Payment failed
                        withdrawal.status = 'failed'
                        withdrawal.error_message = payment_result.get('error', 'Unknown error')
                        db.session.commit()

                        return jsonify({
                            'success': False,
                            'message': f'Lightning payment failed: {payment_result.get("error")}'
                        }), 400

                except Exception as e:
                    # Handle payment errors
                    withdrawal.status = 'failed'
                    withdrawal.error_message = str(e)
                    db.session.commit()

                    current_app.logger.error(f"Lightning payment error: {str(e)}")
                    return jsonify({
                        'success': False,
                        'message': f'Lightning payment failed: {str(e)}'
                    }), 500

            else:
                # It's a Lightning invoice - create LNURL withdraw for user to claim
                if not bitcoin_payouts.is_initialized:
                    return jsonify({
                        'success': False,
                        'message': 'Lightning withdrawals not available. Please provide a Lightning address instead.'
                    }), 503

                lnurl_result = bitcoin_payouts.create_lnurl_withdraw_link(
                    amount_satoshi=amount_satoshi,
                    description=description
                )

                if not lnurl_result:
                    return jsonify({
                        'success': False,
                        'message': 'Failed to create Lightning withdrawal. Please try again.'
                    }), 500

                # Create withdrawal record with Lightning data
                withdrawal = payments_create_withdrawal(
                    user.id,
                    amount_satoshi,
                    withdrawal_address=f"lnurl-withdraw:{lnurl_result.get('withdrawal_id', '')}",
                    lightning_data=lnurl_result
                )

                log(
                    'bitcoin_lightning_withdrawal_created',
                    user=user.id,
                    amount_satoshi=amount_satoshi,
                    withdrawal_id=withdrawal.id,
                    lnurl_withdraw_id=lnurl_result.get('withdrawal_id'),
                    lightning_payment_hash=lnurl_result.get('payment_hash')
                )

                return jsonify({
                    'success': True,
                    'data': {
                        'withdrawal_id': withdrawal.id,
                        'amount_satoshi': withdrawal.amount_satoshi,
                        'amount_btc': withdrawal.amount_satoshi / 100000000,
                        'withdrawal_type': 'lightning',
                        'status': withdrawal.status,
                        'created_at': withdrawal.created_at.isoformat(),
                        'lnurl': lnurl_result.get('lnurl'),
                        'lnurl_withdraw_url': lnurl_result.get('lnurl_withdraw_url'),
                        'qr_code_url': lnurl_result.get('qr_code_url'),
                        'expires_at': lnurl_result.get('expires_at'),
                        'fee_satoshi': lnurl_result.get('fee_sats', 0),
                        'message': 'Lightning withdrawal created. Scan QR code or click LNURL link to claim.'
                    }
                })

        elif withdrawal_type == 'onchain':
            # Calculate network fees for on-chain withdrawal
            fee_estimate = bitcoin_payouts.estimate_network_fee(withdrawal_address, amount_satoshi) if bitcoin_payouts.is_initialized else 0

            # Create traditional on-chain withdrawal record
            withdrawal = payments_create_withdrawal(user.id, amount_satoshi, withdrawal_address)

            # Update fee information
            withdrawal.fee_satoshi = fee_estimate
            db.session.commit()

            log(
                'bitcoin_onchain_withdrawal_created',
                user=user.id,
                amount_satoshi=amount_satoshi,
                withdrawal_address=withdrawal_address,
                withdrawal_id=withdrawal.id,
                fee_estimate=fee_estimate
            )

            return jsonify({
                'success': True,
                'data': {
                    'withdrawal_id': withdrawal.id,
                    'amount_satoshi': withdrawal.amount_satoshi,
                    'amount_btc': withdrawal.amount_satoshi / 100000000,
                    'withdrawal_address': withdrawal.withdrawal_address,
                    'withdrawal_type': 'onchain',
                    'status': withdrawal.status,
                    'created_at': withdrawal.created_at.isoformat(),
                    'fee_satoshi': withdrawal.fee_satoshi,
                    'fee_btc': withdrawal.fee_satoshi / 100000000,
                    'estimated_confirmation_time': '30-60 minutes',
                    'message': 'On-chain withdrawal created. Processing will begin shortly.'
                }
            })

        else:
            return jsonify({
                'success': False,
                'message': 'Invalid withdrawal type.'
            }), 400

    except ValueError as e:
        return jsonify({
            'success': False,
            'message': str(e)
        }), 400
    except Exception as e:
        current_app.logger.error(f"Error creating withdrawal: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to create withdrawal. Please try again later.'
        }), 500


@bitcoin_api.route('/withdrawals', methods=['GET'])
@authed_only
def get_user_withdrawals():
    """
    Get current user's withdrawal history.
    """
    try:
        user = get_current_user()
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 20, type=int), 100)

        withdrawals_query = BitcoinWithdrawal.query.filter_by(user_id=user.id).order_by(
            BitcoinWithdrawal.created_at.desc()
        )

        total = withdrawals_query.count()
        withdrawals = withdrawals_query.offset((page - 1) * per_page).limit(per_page).all()

        return jsonify({
            'success': True,
            'data': {
                'withdrawals': [
                    {
                        'id': withdrawal.id,
                        'amount_satoshi': withdrawal.amount_satoshi,
                        'amount_btc': withdrawal.amount_satoshi / 100000000,
                        'withdrawal_address': withdrawal.withdrawal_address,
                        'status': withdrawal.status,
                        'transaction_hash': withdrawal.transaction_hash,
                        'fee_satoshi': withdrawal.fee_satoshi,
                        'created_at': withdrawal.created_at.isoformat(),
                        'processed_at': withdrawal.processed_at.isoformat() if withdrawal.processed_at else None,
                        'error_message': withdrawal.error_message
                    }
                    for withdrawal in withdrawals
                ],
                'pagination': {
                    'page': page,
                    'per_page': per_page,
                    'total': total,
                    'pages': (total + per_page - 1) // per_page
                }
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting user withdrawals: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve withdrawals'
        }), 500


@bitcoin_api.route('/admin/stats', methods=['GET'])
@admins_only
def get_admin_stats():
    """
    Get Bitcoin plugin statistics for admins.
    """
    try:
        from CTFd.plugins.bitcoin_challenges.balances import (
            get_total_platform_earnings,
            get_total_platform_paid
        )

        total_earned = get_total_platform_earnings()
        total_paid = get_total_platform_paid()
        total_pending_withdrawals = BitcoinWithdrawal.query.filter_by(status='pending').count()

        active_bitcoin_challenges = BitcoinChallenge.query.filter_by(
            bitcoin_is_active=True
        ).count()

        # Get wallet balance if available
        if bitcoin_payouts.is_initialized:
            wallet_balance_info = bitcoin_payouts.get_wallet_balance()
            wallet_balance = wallet_balance_info.get('balance_sats', 0) if isinstance(wallet_balance_info, dict) else 0
        else:
            wallet_balance = 0

        return jsonify({
            'success': True,
            'data': {
                'total_earned_satoshi': total_earned,
                'total_paid_satoshi': total_paid,
                'total_pending_withdrawals': total_pending_withdrawals,
                'active_bitcoin_challenges': active_bitcoin_challenges,
                'wallet_balance_satoshi': wallet_balance,
                'total_earned_btc': total_earned / 100000000,
                'total_paid_btc': total_paid / 100000000,
                'wallet_balance_btc': wallet_balance / 100000000
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting admin stats: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve statistics'
        }), 500


@bitcoin_api.route('/withdraw/lnurl', methods=['POST'])
@authed_only
@require_verified_emails
def create_lnurl_withdrawal():
    """
    Create an LNURL-withdraw link for users to claim funds via Lightning.
    Enhanced with 24-hour expiration and proper K1 parameter handling.
    """
    try:
        user = get_current_user()
        data = request.get_json()

        if not data:
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        amount_satoshi = data.get('amount_satoshi')
        description = data.get('description', f"CTFd Bitcoin Withdrawal - {user.name}")
        callback_url = data.get('callback_url', request.url_root.rstrip('/') + f'/api/v1/bitcoin/lnurl/callback')

        # Enhanced input validation
        if not amount_satoshi:
            return jsonify({
                'success': False,
                'message': 'Withdrawal amount is required'
            }), 400

        try:
            amount_satoshi = int(amount_satoshi)
        except (ValueError, TypeError):
            return jsonify({
                'success': False,
                'message': 'Withdrawal amount must be a valid integer'
            }), 400

        # Check rate limits and amount constraints
        is_allowed, error_message = check_withdrawal_rate_limit(user.id, amount_satoshi)
        if not is_allowed:
            return jsonify({
                'success': False,
                'message': error_message
            }), 429

        # Check if user has sufficient balance
        current_balance = get_user_balance_satoshi(user.id)
        if amount_satoshi > current_balance:
            return jsonify({
                'success': False,
                'message': f'Insufficient balance. Available: {current_balance:,} sats'
            }), 400

        # Create LNURL-withdraw link with enhanced parameters
        if bitcoin_payouts.is_initialized:
            # Generate unique K1 parameter for this withdrawal
            import uuid
            k1_parameter = str(uuid.uuid4())

            lnurl_result = bitcoin_payouts.create_lnurl_withdraw_link(
                amount_satoshi=amount_satoshi,
                description=description,
                callback_url=callback_url,
                k1_parameter=k1_parameter,
                expires_in_hours=24  # 24-hour expiration
            )

            if not lnurl_result:
                return jsonify({
                    'success': False,
                    'message': 'Failed to create LNURL-withdraw link'
                }), 500

            # Record the withdrawal attempt for rate limiting
            record_withdrawal_attempt(user.id)

            # Create withdrawal record with enhanced Lightning data
            withdrawal = payments_create_withdrawal(
                user.id,
                amount_satoshi,
                withdrawal_address=f"lnurl-withdraw:{lnurl_result.get('withdrawal_id', '')}",
                lightning_data={**lnurl_result, 'k1_parameter': k1_parameter}
            )

            log(
                'bitcoin_lnurl_withdrawal_created',
                user=user.id,
                amount_satoshi=amount_satoshi,
                withdrawal_id=withdrawal.id,
                lnurl_withdraw_id=lnurl_result.get('withdrawal_id'),
                k1_parameter=k1_parameter,
                expires_at=lnurl_result.get('expires_at')
            )

            return jsonify({
                'success': True,
                'data': {
                    'withdrawal_id': withdrawal.id,
                    'lnurl_withdraw_id': lnurl_result.get('withdrawal_id'),
                    'amount_satoshi': amount_satoshi,
                    'amount_btc': amount_satoshi / 100000000,
                    'lnurl': lnurl_result.get('lnurl'),
                    'lnurl_withdraw_url': lnurl_result.get('lnurl_withdraw_url'),
                    'qr_code_url': lnurl_result.get('qr_code_url'),
                    'callback_url': callback_url,
                    'k1_parameter': k1_parameter,
                    'expires_at': lnurl_result.get('expires_at'),
                    'expires_in_hours': 24,
                    'status': withdrawal.status,
                    'created_at': withdrawal.created_at.isoformat(),
                    'fee_satoshi': lnurl_result.get('fee_sats', 0),
                    'message': 'LNURL withdrawal created. Show this QR code to a Lightning wallet to claim.'
                }
            })

        else:
            return jsonify({
                'success': False,
                'message': 'Lightning withdrawals not available at this time'
            }), 503

    except Exception as e:
        current_app.logger.error(f"Error creating LNURL withdrawal: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to create LNURL withdrawal'
        }), 500


@bitcoin_api.route('/withdraw/onchain', methods=['POST'])
@authed_only
@require_verified_emails
def create_onchain_withdrawal():
    """
    Create an on-chain Bitcoin withdrawal with fee estimation and validation.
    """
    try:
        user = get_current_user()
        data = request.get_json()

        if not data:
            return jsonify({
                'success': False,
                'message': 'Invalid request data'
            }), 400

        amount_satoshi = data.get('amount_satoshi')
        withdrawal_address = data.get('withdrawal_address')
        fee_rate = data.get('fee_rate', 'normal')  # 'slow', 'normal', 'fast'

        # Enhanced input validation
        if not amount_satoshi:
            return jsonify({
                'success': False,
                'message': 'Withdrawal amount is required'
            }), 400

        if not withdrawal_address:
            return jsonify({
                'success': False,
                'message': 'Bitcoin address is required'
            }), 400

        try:
            amount_satoshi = int(amount_satoshi)
        except (ValueError, TypeError):
            return jsonify({
                'success': False,
                'message': 'Withdrawal amount must be a valid integer'
            }), 400

        # Validate fee rate
        if fee_rate not in ['slow', 'normal', 'fast']:
            fee_rate = 'normal'

        # Check rate limits and amount constraints
        is_allowed, error_message = check_withdrawal_rate_limit(user.id, amount_satoshi)
        if not is_allowed:
            return jsonify({
                'success': False,
                'message': error_message
            }), 429

        # Validate Bitcoin address format
        is_valid, error_message = validate_bitcoin_address(withdrawal_address)
        if not is_valid:
            return jsonify({
                'success': False,
                'message': f'Invalid Bitcoin address: {error_message}'
            }), 400

        # Check if user has sufficient balance
        current_balance = get_user_balance_satoshi(user.id)
        if amount_satoshi > current_balance:
            return jsonify({
                'success': False,
                'message': f'Insufficient balance. Available: {current_balance:,} sats'
            }), 400

        # Calculate network fees
        fee_satoshi = 0
        if bitcoin_payouts.is_initialized:
            fee_satoshi = bitcoin_payouts.estimate_network_fee(withdrawal_address, amount_satoshi, fee_rate)
        else:
            # Fallback fee estimation (simplified)
            # Typical transaction size: ~250 bytes, fee rate: 10 sat/byte for normal
            fee_rates = {'slow': 5, 'normal': 10, 'fast': 20}
            fee_satoshi = 250 * fee_rates.get(fee_rate, 10)

        # Record the withdrawal attempt for rate limiting
        record_withdrawal_attempt(user.id)

        # Create on-chain withdrawal record
        withdrawal = payments_create_withdrawal(user.id, amount_satoshi, withdrawal_address)
        withdrawal.fee_satoshi = fee_satoshi
        db.session.commit()

        log(
            'bitcoin_onchain_withdrawal_created',
            user=user.id,
            amount_satoshi=amount_satoshi,
            withdrawal_address=withdrawal_address,
            withdrawal_id=withdrawal.id,
            fee_satoshi=fee_satoshi,
            fee_rate=fee_rate
        )

        # Estimate confirmation time based on fee rate
        confirmation_times = {
            'slow': '1-3 hours',
            'normal': '30-60 minutes',
            'fast': '10-30 minutes'
        }

        return jsonify({
            'success': True,
            'data': {
                'withdrawal_id': withdrawal.id,
                'amount_satoshi': withdrawal.amount_satoshi,
                'amount_btc': withdrawal.amount_satoshi / 100000000,
                'withdrawal_address': withdrawal.withdrawal_address,
                'withdrawal_type': 'onchain',
                'status': withdrawal.status,
                'created_at': withdrawal.created_at.isoformat(),
                'fee_satoshi': withdrawal.fee_satoshi,
                'fee_btc': withdrawal.fee_satoshi / 100000000,
                'fee_rate': fee_rate,
                'total_cost_satoshi': amount_satoshi + fee_satoshi,
                'total_cost_btc': (amount_satoshi + fee_satoshi) / 100000000,
                'estimated_confirmation_time': confirmation_times[fee_rate],
                'message': f'On-chain withdrawal created with {fee_rate} fee rate. Transaction will be broadcast shortly.'
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error creating on-chain withdrawal: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to create on-chain withdrawal'
        }), 500


@bitcoin_api.route('/settings-bitcoin-tab.js')
def settings_bitcoin_tab_script():
    """Serve the Bitcoin settings tab injection script"""
    from flask import send_from_directory
    import os
    return send_from_directory(
        os.path.join(os.path.dirname(__file__), 'assets'),
        'settings_bitcoin_tab.js',
        mimetype='application/javascript'
    )


@bitcoin_api.route('/withdrawal/<int:withdrawal_id>/status', methods=['GET'])
@authed_only
def get_withdrawal_status(withdrawal_id: int):
    """
    Get the detailed status of a specific withdrawal including Lightning payment monitoring.
    """
    try:
        user = get_current_user()

        # Get withdrawal record with authorization check
        withdrawal = BitcoinWithdrawal.query.filter_by(
            id=withdrawal_id,
            user_id=user.id
        ).first()

        if not withdrawal:
            return jsonify({
                'success': False,
                'message': 'Withdrawal not found or access denied'
            }), 404

        # Base response data
        response_data = {
            'success': True,
            'data': {
                'withdrawal_id': withdrawal.id,
                'amount_satoshi': withdrawal.amount_satoshi,
                'amount_btc': withdrawal.amount_satoshi / 100000000,
                'withdrawal_address': withdrawal.withdrawal_address,
                'status': withdrawal.status,
                'transaction_hash': withdrawal.transaction_hash,
                'fee_satoshi': withdrawal.fee_satoshi,
                'fee_btc': withdrawal.fee_satoshi / 100000000,
                'created_at': withdrawal.created_at.isoformat(),
                'processed_at': withdrawal.processed_at.isoformat() if withdrawal.processed_at else None,
                'error_message': withdrawal.error_message
            }
        }

        # Determine withdrawal type and get additional status
        withdrawal_type = 'lightning' if withdrawal.withdrawal_address.startswith('lnurl-withdraw:') else 'onchain'
        response_data['data']['withdrawal_type'] = withdrawal_type

        if withdrawal_type == 'lightning':
            # Parse Lightning data if stored in error_message
            lightning_info = None
            lightning_status = None

        if withdrawal.error_message:
            try:
                lightning_info = json.loads(withdrawal.error_message)
                if lightning_info.get('type') == 'lightning':
                        # Check if expired
                        if 'expires_at' in lightning_info:
                            expires_at = datetime.fromisoformat(lightning_info['expires_at'].replace('Z', '+00:00'))
                            if datetime.utcnow() > expires_at:
                                response_data['data']['status'] = 'expired'
                                response_data['data']['expires_at'] = lightning_info['expires_at']
                                response_data['data']['is_expired'] = True
                            else:
                                response_data['data']['expires_at'] = lightning_info['expires_at']
                                response_data['data']['is_expired'] = False
                                response_data['data']['time_until_expiry'] = str(expires_at - datetime.utcnow()).split('.')[0]

                        # Get Lightning payment status if available
                        if bitcoin_payouts.is_initialized and lightning_info.get('withdrawal_id'):
                            lightning_status = bitcoin_payouts.check_payment_status(
                                lightning_info.get('withdrawal_id')
                            )
                            if lightning_status:
                                response_data['data']['lightning_status'] = lightning_status
                                # Update withdrawal status based on Lightning status
                                if lightning_status.get('status') == 'complete':
                                    response_data['data']['status'] = 'claimed'
                                elif lightning_status.get('status') == 'failed':
                                    response_data['data']['status'] = 'failed'
                                    response_data['data']['error_message'] = lightning_status.get('error', 'Lightning payment failed')

                        response_data['data']['lightning_info'] = {
                            'lnurl': lightning_info.get('lnurl'),
                            'qr_code_url': lightning_info.get('qr_code_url'),
                            'payment_request': lightning_info.get('payment_request')
                        }

            except (json.JSONDecodeError, TypeError, ValueError) as e:
                current_app.logger.warning(f"Failed to parse Lightning info for withdrawal {withdrawal_id}: {e}")

        elif withdrawal_type == 'onchain':
            # For on-chain withdrawals, check transaction status
            if withdrawal.transaction_hash and bitcoin_payouts.is_initialized:
                try:
                    tx_status = bitcoin_payouts.check_transaction_status(withdrawal.transaction_hash)
                    if tx_status:
                        response_data['data']['transaction_status'] = tx_status
                        response_data['data']['confirmations'] = tx_status.get('confirmations', 0)
                        response_data['data']['block_height'] = tx_status.get('block_height')
                        response_data['data']['is_confirmed'] = tx_status.get('confirmations', 0) > 0
                except Exception as e:
                    current_app.logger.warning(f"Failed to check transaction status for withdrawal {withdrawal_id}: {e}")

            # Add time in queue for pending withdrawals
            if withdrawal.status == 'pending':
                time_in_queue = datetime.utcnow() - withdrawal.created_at
                response_data['data']['time_in_queue_seconds'] = int(time_in_queue.total_seconds())
                response_data['data']['time_in_queue_formatted'] = str(time_in_queue).split('.')[0]

        return jsonify(response_data)

    except Exception as e:
        current_app.logger.error(f"Error getting withdrawal status: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to get withdrawal status'
        }), 500


@bitcoin_api.route('/lnurl/callback', methods=['GET'])
@bitcoin_api.route('/lnurl/callback/<string:withdrawal_id>', methods=['GET'])
def lnurl_withdrawal_callback(withdrawal_id: str = None):
    """
    Enhanced LNURL-withdraw callback endpoint with proper K1 validation and withdrawal processing.
    This is called by LNURL wallets to get the invoice for withdrawal and to process the claim.
    """
    try:
        k1 = request.args.get('k1')
        if not k1:
            current_app.logger.warning(f"LNURL callback missing k1 parameter for withdrawal_id: {withdrawal_id}")
            return jsonify({
                'status': 'ERROR',
                'reason': 'Missing k1 parameter'
            }), 400

        # Check if Bitcoin payouts are available
        if not bitcoin_payouts.is_initialized:
            current_app.logger.error("Bitcoin payouts not initialized for LNURL callback")
            return jsonify({
                'status': 'ERROR',
                'reason': 'Lightning withdrawals not available'
            }), 503

        # Find the withdrawal record in our database
        withdrawal = None
        try:
            # First try to find by withdrawal_id as integer (database ID)
            if withdrawal_id.isdigit():
                withdrawal = BitcoinWithdrawal.query.filter_by(
                    id=int(withdrawal_id)
                ).first()
            else:
                # Try to find by Lightning withdrawal ID in the error_message field
                withdrawal = BitcoinWithdrawal.query.filter(
                    BitcoinWithdrawal.error_message.like(f'%"withdrawal_id": "{withdrawal_id}"%')
                ).first()
        except Exception as e:
            current_app.logger.error(f"Error finding withdrawal record for ID {withdrawal_id}: {e}")

        if not withdrawal:
            current_app.logger.warning(f"Withdrawal not found for LNURL callback: {withdrawal_id}")
            return jsonify({
                'status': 'ERROR',
                'reason': 'Withdrawal not found or expired'
            }), 404

        # Parse Lightning data to validate K1 parameter
        lightning_info = None
        try:
            if withdrawal.error_message:
                lightning_info = json.loads(withdrawal.error_message)
                if lightning_info.get('k1_parameter') != k1:
                    current_app.logger.warning(f"Invalid K1 parameter for withdrawal {withdrawal.id}")
                    return jsonify({
                        'status': 'ERROR',
                        'reason': 'Invalid k1 parameter'
                    }), 400
        except (json.JSONDecodeError, TypeError) as e:
            current_app.logger.error(f"Error parsing Lightning data for withdrawal {withdrawal.id}: {e}")
            return jsonify({
                'status': 'ERROR',
                'reason': 'Invalid withdrawal data'
            }), 400

        # Check if withdrawal is already used/completed
        if withdrawal.status in ['claimed', 'completed', 'used']:
            current_app.logger.info(f"Withdrawal {withdrawal.id} already claimed/used")
            return jsonify({
                'status': 'ERROR',
                'reason': 'Withdrawal already claimed'
            }), 400

        # Check if withdrawal has expired
        if lightning_info and 'expires_at' in lightning_info:
            try:
                expires_at = datetime.fromisoformat(lightning_info['expires_at'].replace('Z', '+00:00'))
                if datetime.utcnow() > expires_at:
                    # Update withdrawal status to expired
                    withdrawal.status = 'expired'
                    db.session.commit()
                    current_app.logger.info(f"Withdrawal {withdrawal.id} has expired")
                    return jsonify({
                        'status': 'ERROR',
                        'reason': 'Withdrawal expired'
                    }), 410  # Gone
            except ValueError as e:
                current_app.logger.error(f"Error parsing expiration for withdrawal {withdrawal.id}: {e}")

        # Get the invoice from Lightning data
        invoice = lightning_info.get('payment_request')
        if not invoice:
            current_app.logger.error(f"No payment request available for withdrawal {withdrawal.id}")
            return jsonify({
                'status': 'ERROR',
                'reason': 'Invoice not available'
            }), 500

        # Check if this is a payment notification (when pr parameter is present)
        payment_hash = request.args.get('payment_hash')
        if payment_hash:
            # This is a payment completion callback
            current_app.logger.info(f"LNURL payment completed for withdrawal {withdrawal.id}, payment_hash: {payment_hash}")

            # Update withdrawal record
            withdrawal.status = 'claimed'
            withdrawal.transaction_hash = payment_hash
            withdrawal.processed_at = datetime.utcnow()

            # Deduct from user's balance
            try:
                from CTFd.plugins.bitcoin_challenges.balances import process_successful_withdrawal
                process_successful_withdrawal(withdrawal.id)
            except Exception as e:
                current_app.logger.error(f"Error processing successful withdrawal {withdrawal.id}: {e}")
                # Don't fail the response, but log the error

            db.session.commit()

            log(
                'bitcoin_lnurl_withdrawal_claimed',
                user=withdrawal.user_id,
                amount_satoshi=withdrawal.amount_satoshi,
                withdrawal_id=withdrawal.id,
                payment_hash=payment_hash
            )

            return jsonify({
                'status': 'OK',
                'message': 'Payment successful!'
            })

        # Return the invoice for wallet to pay
        current_app.logger.info(f"Returning invoice for withdrawal {withdrawal.id} to LNURL wallet")

        return jsonify({
            'status': 'OK',
            'pr': invoice,
            'successAction': {
                'tag': 'message',
                'message': f'Bitcoin withdrawal of {withdrawal.amount_satoshi:,} sats initiated! ({withdrawal.amount_satoshi / 100000000:.8f} BTC)'
            },
            'routes': []  # No private routes needed
        })

    except Exception as e:
        current_app.logger.error(f"Error in LNURL callback for withdrawal_id {withdrawal_id}: {str(e)}")
        return jsonify({
            'status': 'ERROR',
            'reason': 'Internal server error'
        }), 500


@bitcoin_api.route('/admin/wallet/info', methods=['GET'])
@admins_only
def get_wallet_info():
    """
    Get Lightning wallet information for admins.
    """
    try:
        if not bitcoin_payouts.is_initialized:
            return jsonify({
                'success': False,
                'message': 'Bitcoin wallet not initialized'
            }), 503

        wallet_info = bitcoin_payouts.get_wallet_balance()
        pending_withdrawals_count = len(bitcoin_payouts.pending_withdrawals)

        # Clean up expired withdrawals
        expired_count = bitcoin_payouts.cleanup_expired_withdrawals()

        return jsonify({
            'success': True,
            'data': {
                'wallet_balance': wallet_info,
                'pending_withdrawals_count': pending_withdrawals_count,
                'expired_withdrawals_cleaned': expired_count,
                'pending_withdrawals': list(bitcoin_payouts.pending_withdrawals.keys())
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting wallet info: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to get wallet information'
        }), 500


        @bitcoin_api.route('/price', methods=['GET'])
        def get_bitcoin_price():
            """
            Get current Bitcoin price in USD.
            """
    try:
        # For now, return a mock price or use the payments module if available
        if bitcoin_payouts.is_initialized:
            # Try to get price from the payment system if available
            try:
                price_info = bitcoin_payouts.get_bitcoin_price()
                if isinstance(price_info, dict) and 'price_usd' in price_info:
                    return jsonify({
                        'success': True,
                        'price_usd': price_info['price_usd']
                    })
            except Exception:
                pass

        # Fallback price - in production, this should fetch from a real price API
        fallback_price = 45000  # $45,000 USD
        return jsonify({
            'success': True,
            'price_usd': fallback_price
        })

    except Exception as e:
        current_app.logger.error(f"Error getting Bitcoin price: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to get Bitcoin price'
        }), 500


@bitcoin_api.route('/profile/stats', methods=['GET'])
@authed_only
@handle_bitcoin_errors
def get_profile_stats():
    """
    Get Bitcoin profile statistics for the current user.
    """
    setup_request_context()
    user = get_current_user()

    # Calculate total earned from rewards
    from CTFd.plugins.bitcoin_challenges.balances import calculate_user_stats
    stats = calculate_user_stats(user.id)

    # Get last withdrawal
    last_withdrawal = BitcoinWithdrawal.query.filter_by(
        user_id=user.id,
        status='completed'
    ).order_by(BitcoinWithdrawal.processed_at.desc()).first()

    return jsonify({
        'success': True,
        'total_earned': stats.get('total_earned', 0),
        'total_withdrawn': stats.get('total_withdrawn', 0),
        'last_withdrawal': last_withdrawal.processed_at.isoformat() if last_withdrawal and last_withdrawal.processed_at else None
    })


@bitcoin_api.route('/challenge/<int:challenge_id>/withdraw', methods=['POST'])
@authed_only
@require_verified_emails
@handle_bitcoin_errors
def create_challenge_withdrawal(challenge_id: int):
    """
    Create an instant LNURL withdrawal for a solved Bitcoin challenge.
    This endpoint is called after a user successfully solves a challenge.
    """
    setup_request_context()
    user = get_current_user()

    try:
        # Verify this is a Bitcoin challenge
        challenge = BitcoinChallenge.query.filter_by(id=challenge_id).first()
        if not challenge:
            return jsonify({
                'success': False,
                'message': 'Challenge not found'
            }), 404

        # Verify the challenge is active and has a reward
        if not challenge.is_active or challenge.reward_satoshi <= 0:
            return jsonify({
                'success': False,
                'message': 'This challenge does not have Bitcoin rewards enabled'
            }), 400

        # Check if user has already solved this challenge
        from CTFd.models import Solves
        existing_solve = Solves.query.filter_by(
            user_id=user.id,
            challenge_id=challenge_id
        ).first()

        if not existing_solve:
            return jsonify({
                'success': False,
                'message': 'You must solve this challenge first before withdrawing'
            }), 400

        # Check if user has already created a withdrawal for this challenge solve
        existing_withdrawal = BitcoinWithdrawal.query.filter_by(
            user_id=user.id,
            challenge_id=challenge_id,
            solve_id=existing_solve.id
        ).first()

        if existing_withdrawal:
            # Return existing withdrawal if it's still valid
            if existing_withdrawal.status == 'pending':
                # Try to get Lightning data from the withdrawal
                try:
                    lightning_data = json.loads(existing_withdrawal.error_message) if existing_withdrawal.error_message else {}
                    return jsonify({
                        'success': True,
                        'data': {
                            'withdrawal_id': existing_withdrawal.id,
                            'amount_satoshi': existing_withdrawal.amount_satoshi,
                            'amount_btc': existing_withdrawal.amount_satoshi / 100000000,
                            'lnurl': lightning_data.get('lnurl'),
                            'qr_code_url': lightning_data.get('qr_code_url'),
                            'expires_at': lightning_data.get('expires_at'),
                            'status': existing_withdrawal.status,
                            'message': 'Existing withdrawal QR code generated. Please claim it.'
                        }
                    })
                except (json.JSONDecodeError, TypeError):
                    pass
            else:
                return jsonify({
                    'success': False,
                    'message': 'You have already claimed the reward for this challenge'
                }), 400

        # Check rate limits
        is_allowed, error_message = check_withdrawal_rate_limit(user.id, challenge.reward_satoshi)
        if not is_allowed:
            return jsonify({
                'success': False,
                'message': error_message
            }), 429

        # Check if user has sufficient balance (should have from the solve reward)
        current_balance = get_user_balance_satoshi(user.id)
        if challenge.reward_satoshi > current_balance:
            return jsonify({
                'success': False,
                'message': f'Insufficient balance. Available: {current_balance:,} sats'
            }), 400

        # Create LNURL withdrawal for the challenge reward
        if bitcoin_payouts.is_initialized:
            # Generate unique K1 parameter
            import uuid
            k1_parameter = str(uuid.uuid4())

            description = f"CTFd Challenge Reward - {challenge.name}"
            callback_url = request.url_root.rstrip('/') + f'/api/v1/bitcoin/lnurl/callback/{challenge_id}'

            lnurl_result = bitcoin_payouts.create_lnurl_withdraw_link(
                amount_satoshi=challenge.reward_satoshi,
                description=description,
                callback_url=callback_url,
                k1_parameter=k1_parameter,
                expires_in_hours=24  # 24-hour expiration
            )

            if not lnurl_result:
                return jsonify({
                    'success': False,
                    'message': 'Failed to generate withdrawal QR code. Please try again.'
                }), 500

            # Record the withdrawal attempt for rate limiting
            record_withdrawal_attempt(user.id)

            # Create withdrawal record with reference to the solve
            withdrawal = payments_create_withdrawal(
                user.id,
                challenge.reward_satoshi,
                withdrawal_address=f"lnurl-withdraw:{lnurl_result.get('withdrawal_id', '')}",
                lightning_data={**lnurl_result, 'k1_parameter': k1_parameter}
            )

            # Link withdrawal to the challenge and solve
            withdrawal.challenge_id = challenge_id
            withdrawal.solve_id = existing_solve.id
            db.session.commit()

            log(
                'bitcoin_challenge_withdrawal_created',
                user=user.id,
                challenge_id=challenge_id,
                solve_id=existing_solve.id,
                amount_satoshi=challenge.reward_satoshi,
                withdrawal_id=withdrawal.id,
                lnurl_withdraw_id=lnurl_result.get('withdrawal_id')
            )

            return jsonify({
                'success': True,
                'data': {
                    'withdrawal_id': withdrawal.id,
                    'challenge_id': challenge_id,
                    'challenge_name': challenge.name,
                    'amount_satoshi': challenge.reward_satoshi,
                    'amount_btc': challenge.reward_satoshi / 100000000,
                    'lnurl': lnurl_result.get('lnurl'),
                    'lnurl_withdraw_url': lnurl_result.get('lnurl_withdraw_url'),
                    'qr_code_url': lnurl_result.get('qr_code_url'),
                    'expires_at': lnurl_result.get('expires_at'),
                    'expires_in_hours': 24,
                    'status': withdrawal.status,
                    'created_at': withdrawal.created_at.isoformat(),
                    'fee_satoshi': lnurl_result.get('fee_sats', 0),
                    'message': f'Congratulations! Scan this QR code with your Lightning wallet to claim your {challenge.reward_satoshi} satoshi reward!'
                }
            })
        else:
            return jsonify({
                'success': False,
                'message': 'Lightning withdrawals not available at this time'
            }), 503

    except Exception as e:
        current_app.logger.error(f"Error creating challenge withdrawal: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to create withdrawal. Please try again later.'
        }), 500




def load(app):
    """
    Load the Bitcoin challenges plugin.

    Registers the plugin with CTFd and sets up necessary
    database migrations, asset directories, and API routes.
    """
    # Initialize Bitcoin logging system
    initialize_logging()
    from CTFd.plugins.bitcoin_challenges.logging_config import get_logger
    bitcoin_logger = get_logger('plugin')
    bitcoin_logger.info(
        "Loading Bitcoin challenges plugin",
        extra={'operation': 'plugin_load', 'version': '1.0.0'}
    )

    # Run database migrations (non-fatal)
    try:
        upgrade(plugin_name="bitcoin_challenges")
    except Exception as e:
        current_app.logger.error(f"Bitcoin plugin migration failed (continuing): {e}")

    # Register the challenge class
    CHALLENGE_CLASSES["bitcoin"] = BitcoinValueChallenge

    # Register plugin assets directory
    register_plugin_assets_directory(app, base_path="/plugins/bitcoin_challenges/assets/")

    # Register API blueprint
    app.register_blueprint(bitcoin_api)

    # Register admin blueprints (API + UI)
    from CTFd.plugins.bitcoin_challenges.admin import admin_bp, admin_ui_bp
    app.register_blueprint(admin_bp)
    app.register_blueprint(admin_ui_bp)

    # Add explicit routes for the admin dashboard to avoid config/menu routing quirks
    from CTFd.plugins.bitcoin_challenges.admin.routes import wallet_dashboard
    app.add_url_rule('/admin/bitcoin', view_func=wallet_dashboard)
    app.add_url_rule('/admin/bitcoin/', view_func=wallet_dashboard)
    app.add_url_rule('/admin/bitcoin/dashboard', view_func=wallet_dashboard)

    # Register Bitcoin settings tab script
    from CTFd.utils.plugins import register_script
    register_script("/plugins/bitcoin_challenges/assets/settings_bitcoin_tab.js")

    # Register Bitcoin challenge success UI script (for withdrawal on solve)
    register_script("/plugins/bitcoin_challenges/assets/bitcoin-challenge-success.js")

    # Initialize Bitcoin payouts with configuration (optional)
    bitcoin_config = {
        'breez_api_key': os.environ.get('BREEZ_API_KEY'),
        'wallet_mnemonic': os.environ.get('WALLET_MNEMONIC'),
        'storage_dir': os.environ.get('BITCOIN_DATA_DIR', './data/bitcoin_wallet')
    }

    if PAYMENTS_IMPORT_ERROR:
        current_app.logger.warning(f"Bitcoin payouts disabled (import error): {PAYMENTS_IMPORT_ERROR}")
    elif bitcoin_config['breez_api_key'] and bitcoin_config['wallet_mnemonic']:
        try:
            bitcoin_payouts.initialize(bitcoin_config)
            current_app.logger.info("Testing Bitcoin SDK connection...")
            if bitcoin_payouts._ensure_sdk_connected():
                current_app.logger.info("Bitcoin SDK connection test successful")
            else:
                current_app.logger.error("Bitcoin SDK connection test failed")
        except Exception as e:
            current_app.logger.error(f"Failed to initialize Bitcoin payouts: {str(e)}")

    # Set default plugin configuration
    if get_config('bitcoin_plugin_enabled') is None:
        from CTFd.utils import set_config
        set_config('bitcoin_plugin_enabled', 'true')

    # Clean up expired withdrawals if Bitcoin payouts are initialized
    if getattr(bitcoin_payouts, 'is_initialized', False):
        try:
            bitcoin_payouts.cleanup_expired_withdrawals()
        except Exception:
            pass

    # Ensure admin transactions table exists even if past migrations failed
    try:
        from sqlalchemy import inspect
        inspector = inspect(db.engine)
        if not inspector.has_table('bitcoin_admin_transactions'):
            current_app.logger.warning("bitcoin_admin_transactions table missing; creating it now.")
            BitcoinAdminTransaction.__table__.create(bind=db.engine, checkfirst=True)
    except Exception as e:
        current_app.logger.error(f"Failed to ensure bitcoin_admin_transactions table exists: {e}")

    bitcoin_logger.info("Bitcoin challenges plugin loaded successfully")
