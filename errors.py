"""
Bitcoin Error Handling and Logging

This module provides comprehensive error handling and logging for the Bitcoin challenges plugin.
Includes custom exceptions, error recovery mechanisms, and structured logging.
"""

import logging
import traceback
import json
import time
from typing import Optional, Dict, Any, Callable
from functools import wraps
from datetime import datetime, timedelta
from enum import Enum

from flask import current_app, request, g
from werkzeug.exceptions import BadRequest
import uuid


# Configure Bitcoin-specific logger
bitcoin_logger = logging.getLogger('bitcoin_challenges')


class BitcoinErrorSeverity(Enum):
    """Error severity levels for Bitcoin operations."""
    LOW = "low"          # User errors, input validation
    MEDIUM = "medium"    # Service issues, temporary failures
    HIGH = "high"        # System failures, data corruption
    CRITICAL = "critical"  # Security issues, complete service outage


class BitcoinErrorCategory(Enum):
    """Categories of Bitcoin-related errors."""
    VALIDATION = "validation"           # Input validation errors
    NETWORK = "network"               # Bitcoin/Lightning network errors
    DATABASE = "database"             # Database operation errors
    SDK = "sdk"                      # Breez SDK errors
    WITHDRAWAL = "withdrawal"         # Withdrawal processing errors
    BALANCE = "balance"              # Balance calculation errors
    CONFIGURATION = "configuration"   # Configuration errors
    RATE_LIMIT = "rate_limit"        # Rate limiting errors
    SECURITY = "security"            # Security-related errors
    PAYMENT = "payment"              # Payment processing errors


# Base Bitcoin Exception
class BitcoinError(Exception):
    """Base exception for all Bitcoin-related errors."""

    def __init__(
        self,
        message: str,
        category: BitcoinErrorCategory = BitcoinErrorCategory.VALIDATION,
        severity: BitcoinErrorSeverity = BitcoinErrorSeverity.MEDIUM,
        error_code: str = None,
        user_message: str = None,
        context: Dict[str, Any] = None
    ):
        super().__init__(message)
        self.message = message
        self.category = category
        self.severity = severity
        self.error_code = error_code or self.__class__.__name__
        self.user_message = user_message or message
        self.context = context or {}
        self.timestamp = datetime.utcnow()
        self.traceback_info = traceback.format_exc()
        self.request_id = getattr(g, 'request_id', str(uuid.uuid4()))

    def to_dict(self) -> Dict[str, Any]:
        """Convert error to dictionary for logging/API responses."""
        return {
            'error_type': self.__class__.__name__,
            'error_code': self.error_code,
            'message': self.message,
            'user_message': self.user_message,
            'category': self.category.value,
            'severity': self.severity.value,
            'timestamp': self.timestamp.isoformat(),
            'request_id': self.request_id,
            'context': self.context
        }

    def log(self, extra_context: Dict[str, Any] = None):
        """Log the error with appropriate level and context."""
        log_data = {
            **self.to_dict(),
            'user_id': getattr(g, 'user_id', None),
            'ip_address': getattr(request, 'remote_addr', None) if request else None,
            'endpoint': getattr(request, 'endpoint', None) if request else None,
            'method': getattr(request, 'method', None) if request else None
        }

        if extra_context:
            log_data['context'].update(extra_context)

        # Choose appropriate log level based on severity
        if self.severity == BitcoinErrorSeverity.CRITICAL:
            bitcoin_logger.critical(f"Bitcoin Critical Error: {self.message}", extra=log_data)
        elif self.severity == BitcoinErrorSeverity.HIGH:
            bitcoin_logger.error(f"Bitcoin Error: {self.message}", extra=log_data)
        elif self.severity == BitcoinErrorSeverity.MEDIUM:
            bitcoin_logger.warning(f"Bitcoin Warning: {self.message}", extra=log_data)
        else:
            bitcoin_logger.info(f"Bitcoin Info: {self.message}", extra=log_data)


# Specific Bitcoin Error Classes
class BitcoinValidationError(BitcoinError):
    """Raised for input validation errors."""

    def __init__(self, message: str, field: str = None, value: Any = None, **kwargs):
        context = kwargs.get('context', {})
        if field:
            context['validation_field'] = field
        if value is not None:
            context['validation_value'] = str(value)[:100]  # Limit length

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.VALIDATION,
            severity=BitcoinErrorSeverity.LOW,
            user_message=f"Invalid input: {message}",
            context=context,
            **kwargs
        )


class BitcoinNetworkError(BitcoinError):
    """Raised for Bitcoin/Lightning network connectivity issues."""

    def __init__(self, message: str, network_type: str = None, **kwargs):
        context = kwargs.get('context', {})
        if network_type:
            context['network_type'] = network_type

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.NETWORK,
            severity=BitcoinErrorSeverity.HIGH,
            user_message="Bitcoin network temporarily unavailable. Please try again later.",
            context=context,
            **kwargs
        )


class BitcoinSDKError(BitcoinError):
    """Raised for Breez SDK related errors."""

    def __init__(self, message: str, sdk_operation: str = None, **kwargs):
        context = kwargs.get('context', {})
        if sdk_operation:
            context['sdk_operation'] = sdk_operation

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.SDK,
            severity=BitcoinErrorSeverity.HIGH,
            user_message="Bitcoin service temporarily unavailable. Please try again later.",
            context=context,
            **kwargs
        )


class BitcoinWithdrawalError(BitcoinError):
    """Raised for withdrawal processing errors."""

    def __init__(self, message: str, withdrawal_id: str = None, amount: int = None, **kwargs):
        context = kwargs.get('context', {})
        if withdrawal_id:
            context['withdrawal_id'] = withdrawal_id
        if amount:
            context['amount_satoshi'] = amount

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.WITHDRAWAL,
            severity=BitcoinErrorSeverity.HIGH,
            user_message="Withdrawal processing failed. Please contact support.",
            context=context,
            **kwargs
        )


class BitcoinBalanceError(BitcoinError):
    """Raised for balance calculation and management errors."""

    def __init__(self, message: str, user_id: int = None, balance: int = None, **kwargs):
        context = kwargs.get('context', {})
        if user_id:
            context['user_id'] = user_id
        if balance is not None:
            context['balance'] = balance

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.BALANCE,
            severity=BitcoinErrorSeverity.MEDIUM,
            user_message="Balance calculation error. Please contact support.",
            context=context,
            **kwargs
        )


class BitcoinInsufficientBalanceError(BitcoinBalanceError):
    """Raised when user has insufficient balance for an operation."""

    def __init__(self, user_id: int, requested: int, available: int, **kwargs):
        super().__init__(
            message=f"Insufficient balance for user {user_id}: requested {requested}, available {available}",
            user_id=user_id,
            balance=available,
            context={
                'requested_satoshi': requested,
                'available_satoshi': available,
                'shortage_satoshi': requested - available
            },
            **kwargs
        )
        self.user_message = f"Insufficient balance. You have {available:,} satoshis available, but {requested:,} satoshis are required."


class BitcoinRateLimitError(BitcoinError):
    """Raised when rate limits are exceeded."""

    def __init__(self, message: str, limit_type: str = None, retry_after: int = None, **kwargs):
        context = kwargs.get('context', {})
        if limit_type:
            context['limit_type'] = limit_type
        if retry_after:
            context['retry_after_seconds'] = retry_after

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.RATE_LIMIT,
            severity=BitcoinErrorSeverity.LOW,
            user_message=f"Rate limit exceeded. Please try again in {retry_after or 60} seconds.",
            context=context,
            **kwargs
        )


class BitcoinConfigurationError(BitcoinError):
    """Raised for configuration-related errors."""

    def __init__(self, message: str, config_key: str = None, **kwargs):
        context = kwargs.get('context', {})
        if config_key:
            context['config_key'] = config_key

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.CONFIGURATION,
            severity=BitcoinErrorSeverity.HIGH,
            user_message="Bitcoin service configuration error. Please contact administrator.",
            context=context,
            **kwargs
        )


class BitcoinPaymentError(BitcoinError):
    """Raised for payment processing errors."""

    def __init__(self, message: str, payment_hash: str = None, amount: int = None, **kwargs):
        context = kwargs.get('context', {})
        if payment_hash:
            context['payment_hash'] = payment_hash
        if amount:
            context['amount_satoshi'] = amount

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.PAYMENT,
            severity=BitcoinErrorSeverity.HIGH,
            user_message="Payment processing failed. Please try again or contact support.",
            context=context,
            **kwargs
        )


class BitcoinSecurityError(BitcoinError):
    """Raised for security-related issues."""

    def __init__(self, message: str, security_event: str = None, **kwargs):
        context = kwargs.get('context', {})
        if security_event:
            context['security_event'] = security_event

        super().__init__(
            message=message,
            category=BitcoinErrorCategory.SECURITY,
            severity=BitcoinErrorSeverity.CRITICAL,
            user_message="Security violation detected. This incident has been logged.",
            context=context,
            **kwargs
        )


# Error Decorators and Utilities
def handle_bitcoin_errors(func: Callable) -> Callable:
    """
    Decorator to handle Bitcoin errors consistently across API endpoints.

    Converts BitcoinError exceptions to appropriate HTTP responses with proper logging.
    """
    @wraps(func)
    def wrapper(*args, **kwargs):
        # Generate request ID if not present
        if not hasattr(g, 'request_id'):
            g.request_id = str(uuid.uuid4())

        try:
            return func(*args, **kwargs)
        except BitcoinValidationError as e:
            e.log()
            return {
                'success': False,
                'error': e.user_message,
                'error_code': e.error_code,
                'request_id': e.request_id
            }, 400
        except BitcoinRateLimitError as e:
            e.log()
            response_data = {
                'success': False,
                'error': e.user_message,
                'error_code': e.error_code,
                'request_id': e.request_id
            }
            if e.context.get('retry_after_seconds'):
                response_data['retry_after'] = e.context['retry_after_seconds']
            return response_data, 429
        except BitcoinInsufficientBalanceError as e:
            e.log()
            return {
                'success': False,
                'error': e.user_message,
                'error_code': e.error_code,
                'request_id': e.request_id,
                'available_balance': e.context.get('available_satoshi', 0),
                'requested_amount': e.context.get('requested_satoshi', 0)
            }, 400
        except (BitcoinNetworkError, BitcoinSDKError, BitcoinWithdrawalError, BitcoinPaymentError) as e:
            e.log()
            return {
                'success': False,
                'error': e.user_message,
                'error_code': e.error_code,
                'request_id': e.request_id
            }, 503
        except BitcoinSecurityError as e:
            e.log()
            # Don't expose security details to users
            return {
                'success': False,
                'error': 'Access denied',
                'error_code': 'SECURITY_ERROR',
                'request_id': e.request_id
            }, 403
        except BitcoinError as e:
            e.log()
            return {
                'success': False,
                'error': e.user_message,
                'error_code': e.error_code,
                'request_id': e.request_id
            }, 500
        except Exception as e:
            # Handle unexpected errors
            error_id = str(uuid.uuid4())
            bitcoin_logger.error(
                f"Unexpected error in {func.__name__}: {str(e)}",
                extra={
                    'error_type': 'UNEXPECTED_ERROR',
                    'error_id': error_id,
                    'request_id': getattr(g, 'request_id', None),
                    'traceback': traceback.format_exc(),
                    'function': func.__name__,
                    'func_args': str(args)[:200],
                    'func_kwargs': str(kwargs)[:200]
                }
            )
            return {
                'success': False,
                'error': 'An unexpected error occurred. Please try again later.',
                'error_code': 'INTERNAL_ERROR',
                'error_id': error_id,
                'request_id': getattr(g, 'request_id', None)
            }, 500

    return wrapper


def log_bitcoin_operation(operation: str, severity: str = "info", **kwargs):
    """
    Log Bitcoin-related operations with structured data.

    :param operation: Description of the operation
    :param severity: Log level (info, warning, error, critical)
    :param kwargs: Additional context data
    """
    log_data = {
        'operation': operation,
        'timestamp': datetime.utcnow().isoformat(),
        'user_id': getattr(g, 'user_id', None),
        'request_id': getattr(g, 'request_id', None),
        'ip_address': getattr(request, 'remote_addr', None) if request else None,
        **kwargs
    }

    log_method = getattr(bitcoin_logger, severity, bitcoin_logger.info)
    log_method(f"Bitcoin Operation: {operation}", extra=log_data)


class CircuitBreaker:
    """
    Circuit breaker pattern for Bitcoin operations to prevent cascading failures.
    """

    def __init__(self, failure_threshold: int = 5, recovery_timeout: int = 60, expected_exception: type = Exception):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception
        self.failure_count = 0
        self.last_failure_time = None
        self.state = 'CLOSED'  # CLOSED, OPEN, HALF_OPEN

    def __call__(self, func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if self.state == 'OPEN':
                if time.time() - self.last_failure_time > self.recovery_timeout:
                    self.state = 'HALF_OPEN'
                    log_bitcoin_operation(
                        f"Circuit breaker HALF_OPEN for {func.__name__}",
                        "info",
                        failure_count=self.failure_count
                    )
                else:
                    log_bitcoin_operation(
                        f"Circuit breaker OPEN for {func.__name__}",
                        "warning",
                        failure_count=self.failure_count,
                        recovery_timeout=self.recovery_timeout
                    )
                    raise BitcoinNetworkError(
                        f"Service temporarily unavailable (circuit breaker open)",
                        context={
                            'circuit_breaker_state': 'OPEN',
                            'failure_count': self.failure_count,
                            'function': func.__name__
                        }
                    )

            try:
                result = func(*args, **kwargs)
                if self.state == 'HALF_OPEN':
                    self.state = 'CLOSED'
                    self.failure_count = 0
                    log_bitcoin_operation(
                        f"Circuit breaker CLOSED for {func.__name__}",
                        "info"
                    )
                return result
            except self.expected_exception as e:
                self.failure_count += 1
                self.last_failure_time = time.time()

                if self.failure_count >= self.failure_threshold:
                    self.state = 'OPEN'
                    log_bitcoin_operation(
                        f"Circuit breaker OPEN for {func.__name__}",
                        "error",
                        failure_count=self.failure_count,
                        error=str(e)
                    )

                raise

        return wrapper


def validate_bitcoin_address(address: str) -> tuple[bool, str]:
    """
    Enhanced Bitcoin address validation with detailed error reporting.

    :param address: The Bitcoin address to validate
    :return: Tuple of (is_valid, error_message)
    """
    if not address:
        return False, "Address cannot be empty"

    # Check length constraints
    if len(address) > 255:
        return False, "Address too long (max 255 characters)"

    # Check for Lightning address (user@domain.com)
    if '@' in address:
        parts = address.split('@')
        if len(parts) != 2 or not parts[0] or '.' not in parts[1]:
            return False, "Invalid Lightning address format"
        return True, None

    # Check for Lightning invoice (lnbc...)
    if address.lower().startswith(('lnbc', 'lntb', 'lnurl')):
        # Basic length check for Lightning invoices
        if len(address) < 100 or len(address) > 2000:
            return False, "Invalid Lightning invoice length"
        return True, None

    # Bitcoin address validation patterns
    import re

    # Legacy addresses (P2PKH)
    legacy_pattern = r'^[13][a-km-zA-HJ-NP-Z1-9]{25,34}$'
    # Segwit P2SH addresses
    segwit_pattern = r'^3[a-km-zA-HJ-NP-Z1-9]{33}$'
    # Bech32 addresses
    bech32_pattern = r'^bc1[ac-hj-np-z02-9]{8,87}$'

    if re.match(legacy_pattern, address):
        return True, None
    elif re.match(segwit_pattern, address):
        return True, None
    elif re.match(bech32_pattern, address):
        return True, None
    else:
        return False, "Invalid Bitcoin address format"


def sanitize_error_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """
    Sanitize context data to prevent logging sensitive information.

    :param context: Raw context dictionary
    :return: Sanitized context dictionary
    """
    sensitive_keys = {
        'mnemonic', 'private_key', 'seed', 'password', 'api_key', 'token',
        'breez_api_key', 'wallet_mnemonic', 'authorization', 'auth'
    }

    sanitized = {}
    for key, value in context.items():
        if any(sensitive in key.lower() for sensitive in sensitive_keys):
            # Mask sensitive values
            sanitized[key] = '***REDACTED***'
        elif isinstance(value, str) and len(value) > 500:
            # Truncate long strings
            sanitized[key] = value[:500] + '...'
        elif isinstance(value, (dict, list)) and len(str(value)) > 1000:
            # Truncate large structures
            sanitized[key] = str(value)[:1000] + '...'
        else:
            sanitized[key] = value

    return sanitized


def setup_request_context():
    """Set up request context for error tracking."""
    if not hasattr(g, 'request_id'):
        g.request_id = str(uuid.uuid4())

    if hasattr(request, 'view_args') and request.view_args.get('user_id'):
        g.user_id = request.view_args['user_id']
    else:
        # Try to get user_id from JSON data, but handle errors gracefully
        try:
            if hasattr(request, 'json') and request.json and 'user_id' in request.json:
                g.user_id = request.json['user_id']
        except (BadRequest, TypeError, ValueError):
            # JSON parsing failed, continue without user_id
            pass


# Error Metrics and Monitoring
class ErrorMetrics:
    """Track Bitcoin error metrics for monitoring."""

    def __init__(self):
        self.error_counts = {}
        self.error_history = []
        self.max_history = 1000

    def record_error(self, error: BitcoinError):
        """Record an error for metrics tracking."""
        error_key = f"{error.category.value}_{error.__class__.__name__}"

        if error_key not in self.error_counts:
            self.error_counts[error_key] = 0
        self.error_counts[error_key] += 1

        # Add to history
        error_record = {
            'timestamp': error.timestamp,
            'error_type': error.__class__.__name__,
            'category': error.category.value,
            'severity': error.severity.value,
            'user_id': getattr(g, 'user_id', None),
            'request_id': error.request_id
        }

        self.error_history.append(error_record)

        # Maintain history size
        if len(self.error_history) > self.max_history:
            self.error_history.pop(0)

    def get_error_summary(self) -> Dict[str, Any]:
        """Get error summary for monitoring."""
        recent_errors = [
            e for e in self.error_history
            if (datetime.utcnow() - e['timestamp']).total_seconds() < 3600  # Last hour
        ]

        return {
            'total_errors': len(self.error_history),
            'recent_errors_1h': len(recent_errors),
            'error_counts_by_type': self.error_counts.copy(),
            'last_error_time': max([e['timestamp'] for e in self.error_history]) if self.error_history else None
        }


# Global metrics instance
error_metrics = ErrorMetrics()


class RetryHandler:
    """Simple retry handler for Bitcoin operations."""

    def __init__(self, max_retries: int = 3, backoff_factor: float = 1.0, retry_exceptions: tuple = (Exception,)):
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self.retry_exceptions = retry_exceptions

    def __call__(self, func):
        """Decorator to apply retry logic to a function."""
        import time
        import functools

        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None

            for attempt in range(self.max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except self.retry_exceptions as e:
                    last_exception = e
                    if attempt < self.max_retries:
                        sleep_time = self.backoff_factor * (2 ** attempt)
                        time.sleep(sleep_time)
                    else:
                        raise last_exception

            raise last_exception

        return wrapper