"""
Bitcoin Admin Wallet Management Routes

This module provides Flask routes for administrative Bitcoin wallet management
including funding, withdrawals, transaction monitoring, and wallet operations.
"""

import json
import os
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Tuple
from urllib.parse import urlparse

from flask import Blueprint, request, jsonify, current_app, render_template
from sqlalchemy import func, desc, inspect

from CTFd.models import db, Users
from CTFd.utils.decorators import admins_only
from CTFd.utils.user import get_current_user

from CTFd.plugins.bitcoin_challenges.models import (
    BitcoinBalance, BitcoinWithdrawal, BitcoinReward, BitcoinAdminTransaction
)
# Import Challenges for stats
from CTFd.models import Challenges
# Corrected import path
from CTFd.plugins.bitcoin_challenges.balances import get_user_balance_satoshi
from CTFd.plugins.bitcoin_challenges.payments import bitcoin_payouts
from CTFd.plugins.bitcoin_challenges.errors import (
    handle_bitcoin_errors,
    log_bitcoin_operation,
    setup_request_context,
    BitcoinValidationError,
    BitcoinInsufficientBalanceError,
    validate_bitcoin_address
)
from CTFd.plugins.bitcoin_challenges.logging_config import (
    get_logger,
    log_critical_operation,
    safe_log as log
)
from .security import (
    validate_admin_session,
    require_admin_session,
    require_csrf,
    sanitize_bitcoin_address,
    validate_bolt11_invoice,
    check_admin_rate_limit,
    record_admin_operation,
    encrypt_sensitive_data,
    log_admin_operation,
    validate_transaction_integrity,
    generate_csrf_token,
    validate_csrf_token,
    sanitize_transaction_data,
    security_audit,
    BitcoinAdminSecurityError
)


admin_bp = Blueprint(
    'bitcoin_admin',
    __name__,
    url_prefix='/api/v1/bitcoin/admin'
)

# Simple admin UI blueprint so admins can use a page instead of raw APIs
admin_ui_bp = Blueprint(
    'bitcoin_admin_ui',
    __name__,
    url_prefix='/admin/bitcoin',
    template_folder='templates',
    static_folder='static'
)


@admin_ui_bp.route('', methods=['GET'])
@admin_ui_bp.route('/', methods=['GET'])
@admin_ui_bp.route('/dashboard', methods=['GET'])
@admins_only
@require_admin_session()
def wallet_dashboard():
    """
    Render the Bitcoin admin wallet dashboard.
    """
    return render_template('admin/dashboard.html')


@admin_bp.route('/wallet/fund', methods=['POST'])
@admins_only
@require_admin_session()
@require_csrf()
@handle_bitcoin_errors
def fund_wallet():
    """
    Fund the admin Bitcoin wallet via BOLT11 invoice or on-chain transaction.

    This endpoint allows administrators to add funds to the Bitcoin wallet
    by generating a BOLT11 invoice for Lightning payments or recording
    on-chain transactions.
    """
    setup_request_context()
    admin_user = get_current_user()
    logger = get_logger('admin_wallet')

    try:
        data = request.get_json()
        if not data:
            raise BitcoinValidationError(
                "Invalid request data - JSON body required",
                context={'operation': 'fund_wallet', 'admin_user_id': admin_user.id}
            )

        # Sanitize and validate input data
        sanitized_data = sanitize_transaction_data(data)
        funding_method = sanitized_data.get('method', 'lightning')  # lightning or onchain
        amount_satoshi = sanitized_data.get('amount_satoshi')
        description = sanitized_data.get('description', 'Admin wallet funding')

        # Validate transaction integrity
        is_valid, error_msg = validate_transaction_integrity({
            'amount_satoshi': amount_satoshi,
            'operation': 'funding',
            'description': description
        })
        if not is_valid:
            security_audit.record_suspicious_activity(
                admin_user.id,
                'invalid_transaction_data',
                {'error': error_msg, 'data': sanitized_data}
            )
            return jsonify({
                'success': False,
                'message': error_msg
            }), 400

        # Validate amount
        if not amount_satoshi or not isinstance(amount_satoshi, int) or amount_satoshi <= 0:
            return jsonify({
                'success': False,
                'message': 'Valid positive amount in satoshis is required'
            }), 400

        # Validate funding method
        if funding_method not in ['lightning', 'onchain']:
            return jsonify({
                'success': False,
                'message': 'Invalid funding method. Must be lightning or onchain'
            }), 400

        # Check admin rate limits
        is_allowed, limit_error = check_admin_rate_limit(admin_user.id, 'funding', amount_satoshi)
        if not is_allowed:
            security_audit.record_suspicious_activity(
                admin_user.id,
                'rate_limit_exceeded',
                {'operation': 'funding', 'amount': amount_satoshi, 'error': limit_error}
            )
            return jsonify({
                'success': False,
                'message': limit_error
            }), 429

        log_bitcoin_operation(
            f"Admin {admin_user.name} initiating wallet funding: {amount_satoshi} sats via {funding_method}",
            "info",
            admin_user_id=admin_user.id,
            operation_type="wallet_funding",
            amount_satoshi=amount_satoshi,
            funding_method=funding_method
        )

        if funding_method == 'lightning':
            # Generate BOLT11 invoice for Lightning funding
            if not bitcoin_payouts.is_initialized:
                return jsonify({
                    'success': False,
                    'message': 'Lightning wallet not initialized. Cannot generate invoice.'
                }), 503

            # Create Lightning invoice for receiving funds
            invoice_result = bitcoin_payouts.create_lightning_invoice(
                amount_satoshi=amount_satoshi,
                description=description,
                expiry_hours=24  # 24 hour expiration
            )

            if not invoice_result:
                return jsonify({
                    'success': False,
                    'message': 'Failed to generate Lightning invoice'
                }), 500

            # Encrypt sensitive invoice data
            encrypted_invoice = encrypt_sensitive_data(invoice_result.get('bolt11_invoice'))

            # Create admin transaction record
            transaction = BitcoinAdminTransaction.create_funding_transaction(
                admin_user_id=admin_user.id,
                amount_satoshi=amount_satoshi,
                bolt11_invoice=encrypted_invoice,
                description=description
            )

            # Record the operation for rate limiting
            record_admin_operation(admin_user.id, 'funding', amount_satoshi)

            # Store invoice metadata
            metadata = {
                'payment_request': invoice_result.get('payment_request'),
                'payment_hash': invoice_result.get('payment_hash'),
                'expires_at': invoice_result.get('expires_at')
            }
            transaction.metadata_json = json.dumps(metadata)
            transaction.expires_at = datetime.fromisoformat(
                invoice_result['expires_at'].replace('Z', '+00:00')
            )
            db.session.commit()

            log(
                'bitcoin_admin_invoice_created',
                user=admin_user.id,
                amount_satoshi=amount_satoshi,
                transaction_id=transaction.id,
                payment_hash=invoice_result.get('payment_hash')
            )

            # Log admin operation for audit
            log_admin_operation(admin_user.id, 'wallet_funding_lightning', {
                'transaction_id': transaction.id,
                'amount_satoshi': amount_satoshi,
                'funding_method': 'lightning',
                'payment_hash': invoice_result.get('payment_hash'),
                'expires_at': invoice_result.get('expires_at')
            })

            return jsonify({
                'success': True,
                'data': {
                    'transaction_id': transaction.id,
                    'funding_method': 'lightning',
                    'amount_satoshi': amount_satoshi,
                    'amount_btc': amount_satoshi / 100000000,
                    'bolt11_invoice': invoice_result.get('bolt11_invoice'),
                    'payment_hash': invoice_result.get('payment_hash'),
                    'expires_at': invoice_result.get('expires_at'),
                    'qr_code_url': invoice_result.get('qr_code_url'),
                    'description': description,
                    'message': 'Lightning invoice generated. Pay to fund the wallet.'
                }
            })

        else:  # onchain
            # For on-chain funding, record the transaction details
            transaction_hash = data.get('transaction_hash')

            if not transaction_hash:
                return jsonify({
                    'success': False,
                    'message': 'Transaction hash is required for on-chain funding'
                }), 400

            # Validate transaction hash format (basic)
            if not (len(transaction_hash) == 64 and all(c in '0123456789abcdefABCDEF' for c in transaction_hash)):
                return jsonify({
                    'success': False,
                    'message': 'Invalid transaction hash format'
                }), 400

            # Create admin transaction record
            transaction = BitcoinAdminTransaction.create_funding_transaction(
                admin_user_id=admin_user.id,
                amount_satoshi=amount_satoshi,
                transaction_hash=transaction_hash,
                description=description
            )

            # Store metadata for on-chain transaction
            metadata = {
                'funding_method': 'onchain',
                'requires_confirmation': True
            }
            transaction.metadata_json = json.dumps(metadata)
            db.session.commit()

            log(
                'bitcoin_admin_onchain_funding_recorded',
                user=admin_user.id,
                amount_satoshi=amount_satoshi,
                transaction_id=transaction.id,
                transaction_hash=transaction_hash
            )

            return jsonify({
                'success': True,
                'data': {
                    'transaction_id': transaction.id,
                    'funding_method': 'onchain',
                    'amount_satoshi': amount_satoshi,
                    'amount_btc': amount_satoshi / 100000000,
                    'transaction_hash': transaction_hash,
                    'description': description,
                    'status': 'pending_confirmation',
                    'message': 'On-chain transaction recorded. Awaiting confirmations.'
                }
            })

    except BitcoinValidationError as e:
        logger.warning(f"Bitcoin validation error in fund_wallet: {e}")
        return jsonify({
            'success': False,
            'message': str(e)
        }), 400

    except Exception as e:
        logger.error(f"Unexpected error in fund_wallet: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Internal server error'
        }), 500


@admin_bp.route('/wallet/withdraw', methods=['POST'])
@admins_only
@require_admin_session()
@require_csrf()
@handle_bitcoin_errors
def withdraw_from_wallet():
    """
    Withdraw funds from the admin Bitcoin wallet.

    This endpoint allows administrators to withdraw funds to an external
    Bitcoin address via Lightning or on-chain transaction.
    """
    setup_request_context()
    admin_user = get_current_user()
    logger = get_logger('admin_wallet')

    try:
        data = request.get_json()
        if not data:
            raise BitcoinValidationError(
                "Invalid request data - JSON body required",
                context={'operation': 'withdraw_wallet', 'admin_user_id': admin_user.id}
            )

        withdrawal_method = data.get('method', 'onchain')  # lightning or onchain
        amount_satoshi = data.get('amount_satoshi')
        recipient_address = data.get('recipient_address')
        description = data.get('description', 'Admin wallet withdrawal')

        # Validate amount
        if not amount_satoshi or not isinstance(amount_satoshi, int) or amount_satoshi <= 0:
            return jsonify({
                'success': False,
                'message': 'Valid positive amount in satoshis is required'
            }), 400

        # Validate recipient address
        if not recipient_address:
            return jsonify({
                'success': False,
                'message': 'Recipient address is required'
            }), 400

        # Validate withdrawal method
        if withdrawal_method not in ['lightning', 'onchain']:
            return jsonify({
                'success': False,
                'message': 'Invalid withdrawal method. Must be lightning or onchain'
            }), 400

        # Enforce admin rate limits
        is_allowed, limit_error = check_admin_rate_limit(admin_user.id, 'withdrawal', amount_satoshi)
        if not is_allowed:
            security_audit.record_suspicious_activity(
                admin_user.id,
                'rate_limit_exceeded',
                {'operation': 'withdrawal', 'amount': amount_satoshi, 'error': limit_error}
            )
            return jsonify({
                'success': False,
                'message': limit_error
            }), 429

        log_bitcoin_operation(
            f"Admin {admin_user.name} initiating withdrawal: {amount_satoshi} sats to {recipient_address[:20]}...",
            "info",
            admin_user_id=admin_user.id,
            operation_type="wallet_withdrawal",
            amount_satoshi=amount_satoshi,
            withdrawal_method=withdrawal_method,
            recipient_address=recipient_address[:20] + "..."
        )

        # Check wallet balance
        if not bitcoin_payouts.is_initialized:
            return jsonify({
                'success': False,
                'message': 'Bitcoin wallet not initialized'
            }), 503

        wallet_balance_info = bitcoin_payouts.get_wallet_balance()
        current_balance = wallet_balance_info.get('balance_sats', 0) if isinstance(wallet_balance_info, dict) else 0

        if current_balance < amount_satoshi:
            return jsonify({
                'success': False,
                'message': f'Insufficient wallet balance. Available: {current_balance:,} sats, Requested: {amount_satoshi:,} sats'
            }), 400

        if withdrawal_method == 'lightning':
            # Lightning withdrawal - pay to Lightning address or invoice
            if recipient_address.startswith(('lnbc', 'lntb')):
                # It's a BOLT11 invoice; pass amount for zero-amount invoices
                payment_result = bitcoin_payouts.pay_lightning_invoice(recipient_address, amount_satoshi=amount_satoshi)
            elif '@' in recipient_address:
                # It's a Lightning address
                payment_result = bitcoin_payouts.pay_lightning_address(recipient_address, amount_satoshi)
            else:
                return jsonify({
                    'success': False,
                    'message': 'Invalid Lightning invoice or address format'
                }), 400

            # Create transaction record first
            transaction = BitcoinAdminTransaction.create_withdrawal_transaction(
                admin_user_id=admin_user.id,
                amount_satoshi=amount_satoshi,
                recipient_address=recipient_address[:100],  # Truncate for storage
                description=description
            )
            record_admin_operation(admin_user.id, 'withdrawal', amount_satoshi)

            if payment_result.get('success'):
                # Payment successful
                transaction.mark_as_confirmed(
                    lightning_payment_hash=payment_result.get('payment_hash')
                )

                # Store payment metadata
                metadata = {
                    'withdrawal_method': 'lightning',
                    'payment_result': payment_result,
                    'fee_sats': payment_result.get('fee_sats', 0)
                }
                transaction.metadata_json = json.dumps(metadata)
                transaction.fee_satoshi = payment_result.get('fee_sats', 0)
                db.session.commit()

                log(
                    'bitcoin_admin_lightning_withdrawal_success',
                    user=admin_user.id,
                    amount_satoshi=amount_satoshi,
                    transaction_id=transaction.id,
                    payment_hash=payment_result.get('payment_hash'),
                    fee_satoshi=payment_result.get('fee_sats', 0)
                )

                return jsonify({
                    'success': True,
                    'data': {
                        'transaction_id': transaction.id,
                        'withdrawal_method': 'lightning',
                        'amount_satoshi': amount_satoshi,
                        'amount_btc': amount_satoshi / 100000000,
                        'recipient_address': recipient_address[:50] + "...",
                        'payment_hash': payment_result.get('payment_hash'),
                        'fee_satoshi': payment_result.get('fee_sats', 0),
                        'fee_btc': payment_result.get('fee_sats', 0) / 100000000,
                        'status': 'completed',
                        'description': description,
                        'message': 'Lightning payment sent successfully'
                    }
                })
            else:
                # Payment failed
                error_msg = payment_result.get('error', 'Unknown error')
                transaction.mark_as_failed(error_msg)

                log(
                    'bitcoin_admin_lightning_withdrawal_failed',
                    user=admin_user.id,
                    amount_satoshi=amount_satoshi,
                    transaction_id=transaction.id,
                    error_message=error_msg
                )

                return jsonify({
                    'success': False,
                    'message': f'Lightning payment failed: {error_msg}'
                }), 400

        else:  # onchain
            # On-chain withdrawal
            fee_satoshi = bitcoin_payouts.estimate_network_fee(recipient_address, amount_satoshi)
            total_cost = amount_satoshi + fee_satoshi

            if current_balance < total_cost:
                return jsonify({
                    'success': False,
                    'message': f'Insufficient balance including fees. Available: {current_balance:,} sats, Total cost: {total_cost:,} sats'
                }), 400

            # Create transaction record
            transaction = BitcoinAdminTransaction.create_withdrawal_transaction(
                admin_user_id=admin_user.id,
                amount_satoshi=amount_satoshi,
                recipient_address=recipient_address,
                fee_satoshi=fee_satoshi,
                description=description
            )
            record_admin_operation(admin_user.id, 'withdrawal', amount_satoshi)

            # Initiate on-chain withdrawal
            withdrawal_result = bitcoin_payouts.send_onchain_payment(
                recipient_address, amount_satoshi
            )

            if withdrawal_result.get('success'):
                transaction_hash = withdrawal_result.get('transaction_hash')
                transaction.mark_as_confirmed(transaction_hash=transaction_hash)

                # Store withdrawal metadata
                metadata = {
                    'withdrawal_method': 'onchain',
                    'fee_estimate_sats': fee_satoshi,
                    'actual_fee_sats': withdrawal_result.get('fee_sats', fee_satoshi),
                    'withdrawal_result': withdrawal_result
                }
                transaction.metadata_json = json.dumps(metadata)
                db.session.commit()

                log(
                    'bitcoin_admin_onchain_withdrawal_success',
                    user=admin_user.id,
                    amount_satoshi=amount_satoshi,
                    transaction_id=transaction.id,
                    transaction_hash=transaction_hash,
                    fee_satoshi=fee_satoshi
                )

                return jsonify({
                    'success': True,
                    'data': {
                        'transaction_id': transaction.id,
                        'withdrawal_method': 'onchain',
                        'amount_satoshi': amount_satoshi,
                        'amount_btc': amount_satoshi / 100000000,
                        'recipient_address': recipient_address,
                        'transaction_hash': transaction_hash,
                        'fee_satoshi': fee_satoshi,
                        'fee_btc': fee_satoshi / 100000000,
                        'total_cost_satoshi': total_cost,
                        'total_cost_btc': total_cost / 100000000,
                        'status': 'confirmed',
                        'description': description,
                        'estimated_confirmations': '30-60 minutes',
                        'message': 'On-chain transaction sent successfully'
                    }
                })
            else:
                error_msg = withdrawal_result.get('error', 'Unknown error')
                transaction.mark_as_failed(error_msg)

                log(
                    'bitcoin_admin_onchain_withdrawal_failed',
                    user=admin_user.id,
                    amount_satoshi=amount_satoshi,
                    transaction_id=transaction.id,
                    error_message=error_msg
                )

                return jsonify({
                    'success': False,
                    'message': f'On-chain withdrawal failed: {error_msg}'
                }), 400

    except BitcoinValidationError as e:
        logger.warning(f"Bitcoin validation error in withdraw_from_wallet: {e}")
        return jsonify({
            'success': False,
            'message': str(e)
        }), 400

    except Exception as e:
        logger.error(f"Unexpected error in withdraw_from_wallet: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Internal server error'
        }), 500


@admin_bp.route('/transactions', methods=['GET'])
@admins_only
def get_admin_transactions():
    """
    Get admin Bitcoin transactions with filtering and pagination.
    """
    try:
        admin_user = get_current_user()

        # Query parameters
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 100)
        transaction_type = request.args.get('type')
        status = request.args.get('status')
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        # If table is missing, return empty dataset with guidance
        inspector = inspect(db.engine)
        if not inspector.has_table('bitcoin_admin_transactions'):
            return jsonify({
                'success': True,
                'data': {
                    'transactions': [],
                    'pagination': {'page': 1, 'per_page': 0, 'total': 0, 'pages': 0}
                },
                'message': 'bitcoin_admin_transactions table not found. Ensure plugin migrations have run.'
            })

        # Build query
        query = BitcoinAdminTransaction.query

        # Apply filters
        if transaction_type:
            query = query.filter_by(transaction_type=transaction_type)

        if status:
            query = query.filter_by(status=status)

        if start_date:
            try:
                start_dt = datetime.fromisoformat(start_date.replace('Z', '+00:00'))
                query = query.filter(BitcoinAdminTransaction.created_at >= start_dt)
            except ValueError:
                return jsonify({
                    'success': False,
                    'message': 'Invalid start_date format. Use ISO format (YYYY-MM-DDTHH:MM:SS)'
                }), 400

        if end_date:
            try:
                end_dt = datetime.fromisoformat(end_date.replace('Z', '+00:00'))
                query = query.filter(BitcoinAdminTransaction.created_at <= end_dt)
            except ValueError:
                return jsonify({
                    'success': False,
                    'message': 'Invalid end_date format. Use ISO format (YYYY-MM-DDTHH:MM:SS)'
                }), 400

        # Order by creation date (newest first)
        query = query.order_by(desc(BitcoinAdminTransaction.created_at))

        # Paginate
        total = query.count()
        transactions = query.offset((page - 1) * per_page).limit(per_page).all()

        # Refresh pending Lightning funding statuses on the fly (lightweight polling)
        for tx in transactions:
            if tx.status == 'pending' and tx.transaction_type == 'funding':
                try:
                    metadata = json.loads(tx.metadata_json or "{}") if tx.metadata_json else {}
                    payment_hash = metadata.get('payment_hash') or tx.lightning_payment_hash
                    if payment_hash and bitcoin_payouts.is_initialized:
                        status_info = bitcoin_payouts.check_payment_hash(payment_hash)
                        if status_info.get('status') == 'completed':
                            tx.mark_as_confirmed(lightning_payment_hash=payment_hash)
                            tx.metadata_json = json.dumps({**metadata, 'payment_status': 'completed'})
                        elif status_info.get('status') == 'failed':
                            tx.mark_as_failed(status_info.get('message', 'Payment failed'))
                            tx.metadata_json = json.dumps({**metadata, 'payment_status': 'failed'})
                except Exception:
                    pass

        return jsonify({
            'success': True,
            'data': {
                'transactions': [
                    transaction.to_json(include_sensitive_data=True)
                    for transaction in transactions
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
        current_app.logger.error(f"Error getting admin transactions: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve transactions'
        }), 500


@admin_bp.route('/transactions/<int:transaction_id>', methods=['GET'])
@admins_only
def get_admin_transaction(transaction_id: int):
    """
    Get detailed information about a specific admin transaction.
    """
    try:
        transaction = BitcoinAdminTransaction.query.filter_by(id=transaction_id).first()

        if not transaction:
            return jsonify({
                'success': False,
                'message': 'Transaction not found'
            }), 404

        # If pending Lightning funding has a payment_hash, refresh status via SDK
        if transaction.status == 'pending' and transaction.transaction_type == 'funding':
            metadata = json.loads(transaction.metadata_json or "{}") if transaction.metadata_json else {}
            payment_hash = metadata.get('payment_hash') or transaction.lightning_payment_hash
            if payment_hash and bitcoin_payouts.is_initialized:
                status_info = bitcoin_payouts.check_payment_hash(payment_hash)
                if status_info.get('status') == 'completed':
                    transaction.mark_as_confirmed(lightning_payment_hash=payment_hash)
                    transaction.metadata_json = json.dumps({**metadata, 'payment_status': 'completed'})
                    db.session.commit()
                elif status_info.get('status') == 'failed':
                    transaction.mark_as_failed(status_info.get('message', 'Payment failed'))
                    transaction.metadata_json = json.dumps({**metadata, 'payment_status': 'failed'})
                    db.session.commit()

        return jsonify({
            'success': True,
            'data': transaction.to_json(include_sensitive_data=True)
        })

    except Exception as e:
        current_app.logger.error(f"Error getting admin transaction {transaction_id}: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve transaction'
        }), 500


@admin_bp.route('/transactions/<int:transaction_id>/confirm', methods=['POST'])
@admins_only
@require_admin_session()
@require_csrf()
def confirm_admin_transaction(transaction_id: int):
    """
    Manually confirm an admin transaction (for on-chain transactions that need confirmation).
    """
    try:
        admin_user = get_current_user()
        data = request.get_json() or {}

        transaction = BitcoinAdminTransaction.query.filter_by(id=transaction_id).first()

        if not transaction:
            return jsonify({
                'success': False,
                'message': 'Transaction not found'
            }), 404

        if transaction.status != 'pending':
            return jsonify({
                'success': False,
                'message': f'Cannot confirm transaction with status: {transaction.status}'
            }), 400

        transaction_hash = data.get('transaction_hash')
        confirmations = data.get('confirmations', 1)

        if transaction.transaction_type in ['funding', 'withdrawal'] and not transaction_hash:
            return jsonify({
                'success': False,
                'message': 'Transaction hash is required for confirmation'
            }), 400

        transaction.mark_as_confirmed(transaction_hash=transaction_hash)
        transaction.confirmations = confirmations

        log(
            'bitcoin_admin_transaction_manually_confirmed',
            user=admin_user.id,
            transaction_id=transaction.id,
            transaction_hash=transaction_hash,
            confirmations=confirmations
        )

        return jsonify({
            'success': True,
            'data': transaction.to_json(include_sensitive_data=True),
            'message': 'Transaction confirmed successfully'
        })

    except Exception as e:
        current_app.logger.error(f"Error confirming admin transaction {transaction_id}: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to confirm transaction'
        }), 500


@admin_bp.route('/transactions/summary', methods=['GET'])
@admins_only
def get_transactions_summary():
    """
    Get a summary of admin transactions by type and status.
    """
    try:
        summary = BitcoinAdminTransaction.get_transaction_summary()

        # Add additional computed metrics
        total_funded = summary['by_type'].get('funding', {}).get('total_amount_satoshi', 0)
        total_withdrawn = summary['by_type'].get('withdrawal', {}).get('total_amount_satoshi', 0)
        total_fees = summary['by_type'].get('fee', {}).get('total_amount_satoshi', 0)

        # Get current wallet balance if available
        wallet_balance = 0
        if bitcoin_payouts.is_initialized:
            try:
                wallet_info = bitcoin_payouts.get_wallet_balance()
                wallet_balance = wallet_info.get('balance_sats', 0) if isinstance(wallet_info, dict) else 0
            except Exception:
                pass

        summary['metrics'] = {
            'total_funded_satoshi': total_funded,
            'total_funded_btc': total_funded / 100000000,
            'total_withdrawn_satoshi': total_withdrawn,
            'total_withdrawn_btc': total_withdrawn / 100000000,
            'total_fees_satoshi': total_fees,
            'total_fees_btc': total_fees / 100000000,
            'net_funds_satoshi': total_funded - total_withdrawn - total_fees,
            'net_funds_btc': (total_funded - total_withdrawn - total_fees) / 100000000,
            'current_wallet_balance_satoshi': wallet_balance,
            'current_wallet_balance_btc': wallet_balance / 100000000
        }

        return jsonify({
            'success': True,
            'data': summary
        })

    except Exception as e:
        current_app.logger.error(f"Error getting transactions summary: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve transaction summary'
        }), 500


@admin_bp.route('/wallet/balance', methods=['GET'])
@admins_only
def get_wallet_balance():
    """
    Get detailed wallet balance information.
    """
    try:
        # Ensure SDK is connected
        if not bitcoin_payouts._ensure_sdk_connected():
            return jsonify({
                'success': False,
                'message': 'Failed to connect to Bitcoin wallet SDK'
            }), 500

        # Get wallet balance from SDK
        wallet_info = bitcoin_payouts.get_wallet_balance()

        if not isinstance(wallet_info, dict):
            return jsonify({
                'success': False,
                'message': 'Unable to retrieve wallet balance'
            }), 500

        if wallet_info.get('error'):
            return jsonify({
                'success': False,
                'message': f"SDK error: {wallet_info.get('error')}"
            }), 500

        # Get user balances summary
        total_user_balances = db.session.query(
            func.sum(BitcoinBalance.balance_satoshi)
        ).scalar() or 0

        # Get pending withdrawals
        pending_withdrawals = db.session.query(
            func.sum(BitcoinWithdrawal.amount_satoshi)
        ).filter_by(status='pending').scalar() or 0

        return jsonify({
            'success': True,
            'data': {
                'wallet_balance': wallet_info,
                'total_user_balances_satoshi': total_user_balances,
                'total_user_balances_btc': total_user_balances / 100000000,
                'pending_withdrawals_satoshi': pending_withdrawals,
                'pending_withdrawals_btc': pending_withdrawals / 100000000,
                'available_balance_satoshi': wallet_info.get('balance_sats', 0) - pending_withdrawals,
                'available_balance_btc': (wallet_info.get('balance_sats', 0) - pending_withdrawals) / 100000000
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting wallet balance: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve wallet balance'
        }), 500


@admin_bp.route('/user/balances', methods=['GET'])
@admins_only
def get_user_balances():
    """
    Get all user Bitcoin balances with pagination.
    """
    try:
        page = request.args.get('page', 1, type=int)
        per_page = min(request.args.get('per_page', 50, type=int), 100)
        search = request.args.get('search', '').strip()

        # Build query with user search
        query = db.session.query(
            BitcoinBalance, Users
        ).join(Users, BitcoinBalance.user_id == Users.id)

        if search:
            query = query.filter(
                Users.name.ilike(f'%{search}%') |
                Users.email.ilike(f'%{search}%')
            )

        # Order by balance (highest first)
        query = query.order_by(desc(BitcoinBalance.balance_satoshi))

        total = query.count()
        results = query.offset((page - 1) * per_page).limit(per_page).all()

        balances = []
        for balance, user in results:
            balances.append({
                'user_id': user.id,
                'username': user.name,
                'email': user.email,
                'balance_satoshi': balance.balance_satoshi,
                'balance_btc': balance.balance_satoshi / 100000000,
                'total_earned_satoshi': balance.total_earned_satoshi,
                'total_earned_btc': balance.total_earned_satoshi / 100000000,
                'total_withdrawn_satoshi': balance.total_withdrawn_satoshi,
                'total_withdrawn_btc': balance.total_withdrawn_satoshi / 100000000,
                'created_at': balance.created_at.isoformat() if balance.created_at else None,
                'updated_at': balance.updated_at.isoformat() if balance.updated_at else None
            })

        return jsonify({
            'success': True,
            'data': {
                'balances': balances,
                'pagination': {
                    'page': page,
                    'per_page': per_page,
                    'total': total,
                    'pages': (total + per_page - 1) // per_page
                }
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting user balances: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve user balances'
        }), 500


@admin_bp.route('/stats/overview', methods=['GET'])
@admins_only
def get_admin_overview_stats():
    """
    Get comprehensive overview statistics for the Bitcoin plugin.
    """
    try:
        # Basic counts
        total_users_with_balance = BitcoinBalance.query.filter(
            BitcoinBalance.balance_satoshi > 0
        ).count()

        total_challenges = db.session.query(func.count(Challenges.id)).filter(
            Challenges.type == 'bitcoin'
        ).scalar() or 0

        # Transaction summaries
        admin_summary = BitcoinAdminTransaction.get_transaction_summary()

        # User transaction data
        total_rewards = BitcoinReward.query.count()
        total_withdrawals = BitcoinWithdrawal.query.count()
        pending_withdrawals = BitcoinWithdrawal.query.filter_by(status='pending').count()

        # Balance calculations
        total_user_balance = db.session.query(
            func.sum(BitcoinBalance.balance_satoshi)
        ).scalar() or 0

        total_rewards_issued = db.session.query(
            func.sum(BitcoinReward.amount_satoshi)
        ).scalar() or 0

        total_withdrawn_amount = db.session.query(
            func.sum(BitcoinWithdrawal.amount_satoshi)
        ).filter(
            BitcoinWithdrawal.status.in_(['completed', 'confirmed'])
        ).scalar() or 0

        # Wallet info
        wallet_balance = 0
        wallet_available = False
        if bitcoin_payouts.is_initialized:
            try:
                wallet_info = bitcoin_payouts.get_wallet_balance()
                wallet_balance = wallet_info.get('balance_sats', 0) if isinstance(wallet_info, dict) else 0
                wallet_available = True
            except Exception:
                pass

        return jsonify({
            'success': True,
            'data': {
                'user_stats': {
                    'total_users_with_balance': total_users_with_balance,
                    'total_user_balance_satoshi': total_user_balance,
                    'total_user_balance_btc': total_user_balance / 100000000
                },
                'challenge_stats': {
                    'total_bitcoin_challenges': total_challenges
                },
                'transaction_stats': {
                    'total_rewards_issued': total_rewards,
                    'total_rewards_satoshi': total_rewards_issued,
                    'total_rewards_btc': total_rewards_issued / 100000000,
                    'total_withdrawals': total_withdrawals,
                    'total_withdrawn_satoshi': total_withdrawn_amount,
                    'total_withdrawn_btc': total_withdrawn_amount / 100000000,
                    'pending_withdrawals': pending_withdrawals
                },
                'admin_transactions': admin_summary,
                'wallet_stats': {
                    'available': wallet_available,
                    'balance_satoshi': wallet_balance,
                    'balance_btc': wallet_balance / 100000000
                }
            }
        })

    except Exception as e:
        current_app.logger.error(f"Error getting admin overview stats: {str(e)}")
        return jsonify({
            'success': False,
            'message': 'Failed to retrieve overview statistics'
        }), 500


@admin_bp.route('/wallet/payments', methods=['GET'])
@admins_only
def get_sdk_payments():
    """
    Get payments directly from the SDK (real-time wallet transactions).
    This provides actual Lightning/Bitcoin payment history from the wallet.
    """
    try:
        # Ensure SDK is connected
        if not bitcoin_payouts._ensure_sdk_connected():
            return jsonify({
                'success': False,
                'message': 'Failed to connect to Bitcoin wallet SDK'
            }), 500

        # Query parameters
        offset = request.args.get('offset', 0, type=int)
        limit = min(request.args.get('limit', 50, type=int), 100)

        # Get payments from SDK
        payments_result = bitcoin_payouts.list_payments(
            offset=offset,
            limit=limit
        )

        if payments_result.get('error'):
            return jsonify({
                'success': False,
                'message': f"SDK error: {payments_result.get('error')}"
            }), 500

        return jsonify({
            'success': True,
            'data': payments_result
        })

    except Exception as e:
        current_app.logger.error(f"Error getting SDK payments: {str(e)}")
        return jsonify({
            'success': False,
            'message': f'Failed to retrieve payments: {str(e)}'
        }), 500
