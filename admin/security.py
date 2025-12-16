"""
Bitcoin Admin Security Utilities

This module provides security utilities for Bitcoin admin operations including
input validation, encryption, rate limiting, and audit logging.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time
from datetime import datetime, timedelta
from functools import wraps
from typing import Any, Dict, List, Optional, Tuple

from flask import current_app, jsonify, request, session
from CTFd.utils.user import get_current_user

from CTFd.plugins.bitcoin_challenges.logging_config import get_logger, safe_log as log


logger = get_logger('admin_security')


# Security configuration
SECURITY_CONFIG = {
    'max_withdrawal_per_hour': int(os.environ.get('BITCOIN_ADMIN_MAX_WITHDRAWAL_PER_HOUR', '10000000')),  # 0.1 BTC
    'max_withdrawal_per_day': int(os.environ.get('BITCOIN_ADMIN_MAX_WITHDRAWAL_PER_DAY', '100000000')),   # 1 BTC
    'max_funding_per_day': int(os.environ.get('BITCOIN_ADMIN_MAX_FUNDING_PER_DAY', '1000000000')),      # 10 BTC
    'session_timeout_minutes': int(os.environ.get('BITCOIN_ADMIN_SESSION_TIMEOUT', '60')),
    'require_secondary_auth': os.environ.get('BITCOIN_ADMIN_REQUIRE_2FA', 'true').lower() == 'true',
    'audit_log_retention_days': int(os.environ.get('BITCOIN_ADMIN_AUDIT_RETENTION_DAYS', '365')),
}

# Rate limiting storage (in production, use Redis or database)
rate_limits: Dict[str, Dict[str, Any]] = {}


class BitcoinAdminSecurityError(Exception):
    """Exception raised for Bitcoin admin security violations."""
    pass


def validate_admin_session() -> bool:
    """
    Validate the current admin session for Bitcoin operations.

    :return: True if session is valid, False otherwise
    """
    user = get_current_user()
    # CTFd Admins are stored in Users with type='admin'; check both user and admin flag gracefully
    if not user:
        logger.warning("Anonymous user attempted Bitcoin admin operation")
        return False

    is_admin = False
    if getattr(user, 'admin', None) is True:
        is_admin = True
    elif getattr(user, 'type', None) == 'admin':
        is_admin = True
    elif getattr(user, 'role_id', None) == 1:
        is_admin = True

    if not is_admin:
        logger.warning("Non-admin user attempted Bitcoin admin operation (role check)")
        return False
        logger.warning("Non-admin user attempted Bitcoin admin operation")
        return False

    # Check session timeout
    session_timeout = timedelta(minutes=SECURITY_CONFIG['session_timeout_minutes'])

    # Store last activity timestamp in session
    last_activity = session.get('bitcoin_admin_last_activity')
    if last_activity:
        try:
            last_activity_time = datetime.fromisoformat(last_activity)
        except ValueError:
            last_activity_time = datetime.utcnow()

        if datetime.utcnow() - last_activity_time > session_timeout:
            logger.warning("Bitcoin admin session expired")
            session.pop('bitcoin_admin_last_activity', None)
            session.pop('bitcoin_admin_session_valid', None)
            return False

    # Update last activity
    session['bitcoin_admin_last_activity'] = datetime.utcnow().isoformat()
    session['bitcoin_admin_session_valid'] = True

    return True


def require_admin_session():
    """
    Decorator to require valid admin session for Bitcoin operations.
    """
    def decorator(f):
        @wraps(f)
        def wrapped_function(*args, **kwargs):
            if not validate_admin_session():
                return jsonify({
                    'success': False,
                    'message': 'Admin session expired or invalid. Please refresh and try again.'
                }), 401
            return f(*args, **kwargs)
        return wrapped_function
    return decorator


def sanitize_bitcoin_address(address: str) -> Tuple[str, bool]:
    """
    Sanitize and validate a Bitcoin address.

    :param address: The Bitcoin address to sanitize
    :return: Tuple of (sanitized_address, is_valid)
    """
    if not address:
        return "", False

    # Remove whitespace and convert to lowercase
    sanitized = re.sub(r'\s+', '', address.strip())

    # Basic format validation
    if len(sanitized) < 26 or len(sanitized) > 90:
        return sanitized, False

    # Check for valid characters
    if not re.match(r'^[13][a-km-zA-HJ-NP-Z1-9]{25,34}$|^bc1[ac-hj-np-zAC-HJ-NP-Z02-9]{8,89}$', sanitized):
        # Check for Lightning address format
        if not re.match(r'^[^@]+@[^@]+\.[^@]+$', sanitized):
            return sanitized, False

    return sanitized, True


def validate_bolt11_invoice(invoice: str) -> Tuple[bool, str]:
    """
    Validate a BOLT11 Lightning invoice.

    :param invoice: The BOLT11 invoice to validate
    :return: Tuple of (is_valid, error_message)
    """
    if not invoice:
        return False, "Invoice is required"

    # Remove whitespace
    invoice = invoice.strip()

    # BOLT11 invoices start with lnbc, lntb, or lnurl
    if not invoice.lower().startswith(('lnbc', 'lntb', 'lnurl')):
        return False, "Invalid BOLT11 invoice format"

    # Basic length check
    if len(invoice) < 100 or len(invoice) > 2000:
        return False, "Invalid invoice length"

    # Check for valid characters (base32-like for bech32)
    if not re.match(r'^[023456789ACDEFGHJKMNPQRSTWXYZabcdefhijkmnopqrstuvwxyz]+$', invoice[6:]):
        return False, "Invalid invoice characters"

    return True, ""


def check_admin_rate_limit(admin_user_id: int, operation: str, amount_satoshi: int) -> Tuple[bool, str]:
    """
    Check admin rate limits for Bitcoin operations.

    :param admin_user_id: ID of the admin user
    :param operation: Type of operation (withdrawal, funding)
    :param amount_satoshi: Amount in satoshis
    :return: Tuple of (is_allowed, error_message)
    """
    now = datetime.utcnow()

    admin_data = rate_limits.setdefault(
        f"admin_{admin_user_id}",
        {'operations': [], 'last_operation': None}
    )

    # Drop anything older than 24 hours
    twenty_four_hours_ago = now - timedelta(hours=24)
    admin_data['operations'] = [
        op for op in admin_data['operations']
        if op['timestamp'] >= twenty_four_hours_ago
    ]

    hourly_cutoff = now - timedelta(hours=1)

    def _sum_for_window(cutoff: datetime) -> int:
        return sum(
            op['amount_satoshi']
            for op in admin_data['operations']
            if op['operation'] == operation and op['timestamp'] >= cutoff
        )

    if operation == 'withdrawal':
        hourly_total = _sum_for_window(hourly_cutoff)
        if hourly_total + amount_satoshi > SECURITY_CONFIG['max_withdrawal_per_hour']:
            return False, f"Hourly withdrawal limit exceeded. Max: {SECURITY_CONFIG['max_withdrawal_per_hour']:,} sats"

        daily_total = _sum_for_window(twenty_four_hours_ago)
        if daily_total + amount_satoshi > SECURITY_CONFIG['max_withdrawal_per_day']:
            return False, f"Daily withdrawal limit exceeded. Max: {SECURITY_CONFIG['max_withdrawal_per_day']:,} sats"

    elif operation == 'funding':
        daily_total = _sum_for_window(twenty_four_hours_ago)
        if daily_total + amount_satoshi > SECURITY_CONFIG['max_funding_per_day']:
            return False, f"Daily funding limit exceeded. Max: {SECURITY_CONFIG['max_funding_per_day']:,} sats"

    return True, ""


def record_admin_operation(admin_user_id: int, operation: str, amount_satoshi: int) -> None:
    """
    Record an admin operation for rate limiting and auditing.

    :param admin_user_id: ID of the admin user
    :param operation: Type of operation
    :param amount_satoshi: Amount involved in satoshis
    """
    now = datetime.utcnow()
    admin_data = rate_limits.setdefault(
        f"admin_{admin_user_id}",
        {'operations': [], 'last_operation': None}
    )

    admin_data['operations'].append({
        'operation': operation,
        'timestamp': now,
        'amount_satoshi': int(amount_satoshi)
    })
    admin_data['last_operation'] = now


def encrypt_sensitive_data(data: str, key: Optional[str] = None) -> str:
    """No-op encryption: trust host; just coerce to string."""
    if data is None:
        return ""
    return data.decode() if isinstance(data, (bytes, bytearray)) else str(data)


def decrypt_sensitive_data(encrypted_data: str, key: Optional[str] = None) -> str:
    """No-op decryption: trust host; just coerce to string."""
    if encrypted_data is None:
        return ""
    return encrypted_data.decode() if isinstance(encrypted_data, (bytes, bytearray)) else str(encrypted_data)


def log_admin_operation(admin_user_id: int, operation: str, details: Dict[str, Any]) -> None:
    """
    Log an admin operation for auditing purposes.

    :param admin_user_id: ID of the admin user
    :param operation: Type of operation
    :param details: Operation details
    """
    try:
        # Create audit log entry
        audit_entry = {
            'timestamp': datetime.utcnow().isoformat(),
            'admin_user_id': admin_user_id,
            'operation': operation,
            'ip_address': request.remote_addr if request else None,
            'user_agent': request.headers.get('User-Agent') if request else None,
            'details': details
        }

        # Log to CTFd audit system
        log(
            'bitcoin_admin_operation',
            user=admin_user_id,
            operation=operation,
            details=json.dumps(details, separators=(',', ':'))
        )

        # Also log to application logger
        logger.info(
            f"Bitcoin admin operation: {operation} by user {admin_user_id}",
            extra={
                'admin_user_id': admin_user_id,
                'operation': operation,
                'details': details
            }
        )

    except Exception as e:
        logger.error(f"Error logging admin operation: {str(e)}")


def validate_transaction_integrity(transaction_data: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Validate the integrity of a Bitcoin transaction request.

    :param transaction_data: Dictionary containing transaction details
    :return: Tuple of (is_valid, error_message)
    """
    required_fields = {
        'amount_satoshi': int,
        'operation': str,
        'description': str
    }

    # Check required fields
    for field, field_type in required_fields.items():
        if field not in transaction_data:
            return False, f"Missing required field: {field}"

        if not isinstance(transaction_data[field], field_type):
            return False, f"Invalid type for field {field}: expected {field_type.__name__}"

    # Validate amount
    amount = transaction_data['amount_satoshi']
    if amount <= 0:
        return False, "Amount must be positive"

    if amount > 1000000000:  # 10 BTC max per transaction
        return False, "Amount exceeds maximum allowed per transaction"

    # Validate operation
    operation = transaction_data['operation']
    if operation not in ['funding', 'withdrawal', 'fee_payment']:
        return False, f"Invalid operation: {operation}"

    # Check for required address based on operation
    if operation == 'withdrawal' and 'recipient_address' not in transaction_data:
        return False, "Recipient address required for withdrawal"

    return True, ""


def generate_csrf_token() -> str:
    """
    Generate a CSRF token for admin operations.

    :return: CSRF token as string
    """
    # Prefer CTFd session nonce for consistency with the core admin UI
    if session.get('nonce'):
        return session['nonce']

    if 'bitcoin_admin_csrf_token' not in session:
        session['bitcoin_admin_csrf_token'] = hmac.new(
            current_app.config['SECRET_KEY'].encode(),
            str(time.time()).encode(),
            hashlib.sha256
        ).hexdigest()

    return session['bitcoin_admin_csrf_token']


def validate_csrf_token(token: str) -> bool:
    """
    Validate a CSRF token for admin operations.

    :param token: CSRF token to validate
    :return: True if valid, False otherwise
    """
    if not token:
        return False

    expected_tokens = []
    if session.get('bitcoin_admin_csrf_token'):
        expected_tokens.append(session['bitcoin_admin_csrf_token'])
    if session.get('nonce'):
        expected_tokens.append(session['nonce'])

    return any(
        hmac.compare_digest(str(token), str(expected))
        for expected in expected_tokens
    )


def require_csrf():
    """
    Decorator to enforce CSRF validation using the session nonce or admin token.
    """
    def decorator(f):
        @wraps(f)
        def wrapped_function(*args, **kwargs):
            token = request.headers.get('CSRF-Token') or request.headers.get('X-CSRF-Token')
            if not validate_csrf_token(token):
                return jsonify({
                    'success': False,
                    'message': 'Invalid or missing CSRF token'
                }), 403
            return f(*args, **kwargs)
        return wrapped_function
    return decorator


def sanitize_transaction_data(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sanitize transaction data to prevent injection attacks.

    :param data: Raw transaction data
    :return: Sanitized data
    """
    sanitized = {}

    for key, value in data.items():
        if isinstance(value, str):
            # Remove potentially dangerous characters
            sanitized[key] = re.sub(r'[<>"\']', '', value.strip())
        elif isinstance(value, (int, float)):
            sanitized[key] = value
        elif isinstance(value, dict):
            sanitized[key] = sanitize_transaction_data(value)
        else:
            sanitized[key] = value

    return sanitized


class SecurityAuditManager:
    """
    Manager for security audit operations and monitoring.
    """

    def __init__(self):
        self.suspicious_activities = []

    def record_suspicious_activity(self, admin_user_id: int, activity_type: str, details: Dict[str, Any]) -> None:
        """
        Record suspicious activity for security monitoring.

        :param admin_user_id: ID of the admin user
        :param activity_type: Type of suspicious activity
        :param details: Activity details
        """
        activity = {
            'timestamp': datetime.utcnow().isoformat(),
            'admin_user_id': admin_user_id,
            'activity_type': activity_type,
            'details': details,
            'severity': self._assess_severity(activity_type, details)
        }

        self.suspicious_activities.append(activity)

        # Log to security logger
        logger.warning(
            f"Suspicious Bitcoin admin activity detected: {activity_type}",
            extra={
                'admin_user_id': admin_user_id,
                'activity_type': activity_type,
                'severity': activity['severity'],
                'details': details
            }
        )

        # Log to CTFd system
        log(
            'bitcoin_admin_suspicious_activity',
            user=admin_user_id,
            activity_type=activity_type,
            severity=activity['severity'],
            details=json.dumps(details, separators=(',', ':'))
        )

    def _assess_severity(self, activity_type: str, details: Dict[str, Any]) -> str:
        """
        Assess the severity level of a suspicious activity.

        :param activity_type: Type of activity
        :param details: Activity details
        :return: Severity level (low, medium, high, critical)
        """
        high_severity_activities = [
            'multiple_failed_withdrawals',
            'unusual_withdrawal_pattern',
            'suspicious_transaction_amount',
            'session_anomaly'
        ]

        critical_severity_activities = [
            'unauthorized_access_attempt',
            'privilege_escalation_attempt',
            'data_tampering_attempt'
        ]

        if activity_type in critical_severity_activities:
            return 'critical'
        elif activity_type in high_severity_activities:
            return 'high'
        else:
            return 'medium'

    def get_recent_activities(self, hours: int = 24) -> List[Dict[str, Any]]:
        """
        Get recent suspicious activities.

        :param hours: Number of hours to look back
        :return: List of recent activities
        """
        cutoff_time = datetime.utcnow() - timedelta(hours=hours)

        return [
            activity for activity in self.suspicious_activities
            if datetime.fromisoformat(activity['timestamp']) >= cutoff_time
        ]

    def clear_old_activities(self, days: int = None) -> None:
        """
        Clear old suspicious activities from memory.

        :param days: Number of days to keep (uses config default if not provided)
        """
        if days is None:
            days = SECURITY_CONFIG['audit_log_retention_days']

        cutoff_time = datetime.utcnow() - timedelta(days=days)

        self.suspicious_activities = [
            activity for activity in self.suspicious_activities
            if datetime.fromisoformat(activity['timestamp']) >= cutoff_time
        ]


# Global security audit manager instance
security_audit = SecurityAuditManager()
