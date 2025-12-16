"""
Bitcoin Plugin Logging Configuration

This module provides comprehensive logging configuration for the Bitcoin challenges plugin,
including structured logging, log formatting, and log rotation.
"""

import logging
import logging.handlers
import json
import os
from datetime import datetime
from typing import Dict, Any
from pathlib import Path


class BitcoinJSONFormatter(logging.Formatter):
    """
    Custom JSON formatter for Bitcoin plugin logs.

    Formats log records as structured JSON with additional Bitcoin-specific fields.
    """

    def format(self, record):
        """Format log record as JSON with Bitcoin-specific context."""
        log_object = {
            'timestamp': datetime.utcnow().isoformat() + 'Z',
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
            'module': record.module,
            'function': record.funcName,
            'line': record.lineno
        }

        # Add Bitcoin-specific fields from extra
        bitcoin_fields = [
            'operation', 'user_id', 'request_id', 'amount_satoshi', 'withdrawal_id',
            'challenge_id', 'balance_satoshi', 'network', 'operation_type',
            'error_code', 'error_type', 'category', 'severity', 'ip_address',
            'transaction_hash', 'payment_hash', 'withdrawal_address', 'fee_satoshi'
        ]

        for field in bitcoin_fields:
            if hasattr(record, field):
                value = getattr(record, field)
                # Sanitize sensitive data
                if field in ['withdrawal_address', 'payment_hash', 'transaction_hash']:
                    log_object[field] = str(value)[:64] + '...' if value and len(str(value)) > 64 else value
                else:
                    log_object[field] = value

        # Add exception info if present
        if record.exc_info:
            log_object['exception'] = {
                'type': record.exc_info[0].__name__,
                'message': str(record.exc_info[1]),
                'traceback': self.formatException(record.exc_info)
            }

        # Add any extra fields that aren't in the standard or Bitcoin fields
        for key, value in record.__dict__.items():
            if key not in log_object and not key.startswith('_'):
                if isinstance(value, (str, int, float, bool, type(None))):
                    log_object[key] = value
                elif isinstance(value, dict):
                    # Truncate large dictionaries
                    if len(str(value)) > 1000:
                        log_object[key] = str(value)[:1000] + '...'
                    else:
                        log_object[key] = value

        return json.dumps(log_object, default=str)


def setup_bitcoin_logging(log_level: str = "INFO", log_dir: str = None) -> None:
    """
    Set up comprehensive logging for the Bitcoin plugin.

    :param log_level: Logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL)
    :param log_dir: Directory for log files (defaults to CTFd logs directory)
    """
    # Convert string log level to logging constant
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)

    # Determine log directory
    if log_dir is None:
        # Default to CTFd logs directory or current directory
        log_dir = os.environ.get('LOG_FOLDER', os.environ.get('CTFD_LOG_DIR', './logs'))

    # Create log directory if it doesn't exist
    try:
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        log_dir_accessible = True
    except (OSError, PermissionError):
        log_dir_accessible = False

    # Configure Bitcoin-specific loggers
    bitcoin_loggers = [
        'bitcoin_challenges',
        'bitcoin_challenges.balances',
        'bitcoin_challenges.payments',
        'bitcoin_challenges.errors',
        'bitcoin_challenges.models'
    ]

    # Create formatters
    json_formatter = BitcoinJSONFormatter()
    console_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    for logger_name in bitcoin_loggers:
        logger = logging.getLogger(logger_name)
        logger.setLevel(numeric_level)

        # Clear existing handlers to avoid duplicates
        logger.handlers.clear()

        # Console handler for development/debugging
        console_handler = logging.StreamHandler()
        console_handler.setLevel(numeric_level)
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)

        # File handler for structured JSON logs (only if log directory is writable)
        if log_dir_accessible:
            try:
                log_file = os.path.join(log_dir, f'{logger_name}.json')
                file_handler = logging.handlers.RotatingFileHandler(
                    filename=log_file,
                    maxBytes=50 * 1024 * 1024,  # 50MB
                    backupCount=5,
                    encoding='utf-8'
                )
                file_handler.setLevel(numeric_level)
                file_handler.setFormatter(json_formatter)
                logger.addHandler(file_handler)

                # Separate error file for errors and above
                error_log_file = os.path.join(log_dir, f'{logger_name}_errors.json')
                error_handler = logging.handlers.RotatingFileHandler(
                    filename=error_log_file,
                    maxBytes=10 * 1024 * 1024,  # 10MB
                    backupCount=3,
                    encoding='utf-8'
                )
                error_handler.setLevel(logging.ERROR)
                error_handler.setFormatter(json_formatter)
                logger.addHandler(error_handler)
            except (OSError, PermissionError):
                # If file handlers fail, continue with console only
                pass

        # Prevent propagation to avoid duplicate logs
        logger.propagate = False

    # Configure audit logging for critical Bitcoin operations (only if log directory is writable)
    if log_dir_accessible:
        try:
            setup_audit_logging(log_dir)
        except (OSError, PermissionError):
            # Audit logging failed, but continue with regular logging
            pass


def setup_audit_logging(log_dir: str) -> None:
    """
    Set up audit logging for critical Bitcoin operations.

    :param log_dir: Directory for audit log files
    """
    audit_logger = logging.getLogger('bitcoin_challenges.audit')
    audit_logger.setLevel(logging.INFO)

    # Clear existing handlers
    audit_logger.handlers.clear()

    # Audit log file with rotation
    audit_log_file = os.path.join(log_dir, 'bitcoin_audit.json')
    audit_handler = logging.handlers.RotatingFileHandler(
        filename=audit_log_file,
        maxBytes=20 * 1024 * 1024,  # 20MB
        backupCount=10,  # Keep more backup files for audit
        encoding='utf-8'
    )
    audit_handler.setFormatter(BitcoinJSONFormatter())
    audit_logger.addHandler(audit_handler)

    # Prevent propagation
    audit_logger.propagate = False


def get_audit_logger() -> logging.Logger:
    """
    Get the audit logger for critical Bitcoin operations.

    :return: Audit logger instance
    """
    return logging.getLogger('bitcoin_challenges.audit')

def safe_log(logger: str, format: str = None, **kwargs) -> None:
    """
    Plugin-local wrapper around CTFd.utils.logging.log that tolerates callers
    omitting the format string (a common pattern in this plugin).

    It builds a minimal, safe format string using only keys that are guaranteed
    to exist (`id`, `ip`, `date`) plus any provided keyword arguments, avoiding
    `KeyError` and the positional-argument TypeError seen in the admin wallet
    flows.
    """
    from CTFd.utils.logging import log as core_log

    # Base fields always available from core_log
    base_format = "id={id} ip={ip} date={date}"

    if format:
        fmt = format
    else:
        dynamic_bits = " ".join(f"{k}={{{k}}}" for k in kwargs.keys())
        fmt = f"{base_format}" + (f" {dynamic_bits}" if dynamic_bits else "")

    try:
        core_log(logger, fmt, **kwargs)
    except Exception:
        # Last-resort fallback to avoid breaking request handling
        logging.getLogger(logger).info(fmt + f" | props={kwargs}")


def log_critical_operation(
    operation: str,
    user_id: int = None,
    amount_satoshi: int = None,
    **kwargs
) -> None:
    """
    Log a critical Bitcoin operation to the audit log.

    :param operation: Description of the critical operation
    :param user_id: ID of the user performing the operation
    :param amount_satoshi: Amount involved in satoshis (if applicable)
    :param kwargs: Additional context data
    """
    audit_logger = get_audit_logger()

    audit_data = {
        'operation': operation,
        'timestamp': datetime.utcnow().isoformat() + 'Z',
        'critical': True
    }

    if user_id:
        audit_data['user_id'] = user_id
    if amount_satoshi:
        audit_data['amount_satoshi'] = amount_satoshi

    audit_data.update(kwargs)

    audit_logger.info(
        f"CRITICAL Bitcoin operation: {operation}",
        extra=audit_data
    )


def configure_logger_from_env() -> Dict[str, Any]:
    """
    Configure logging settings from environment variables.

    :return: Dictionary of logging configuration
    """
    config = {
        'log_level': os.environ.get('BITCOIN_LOG_LEVEL', 'INFO'),
        'log_dir': os.environ.get('BITCOIN_LOG_DIR', None),
        'enable_console': os.environ.get('BITCOIN_LOG_CONSOLE', 'true').lower() == 'true',
        'enable_file': os.environ.get('BITCOIN_LOG_FILE', 'true').lower() == 'true',
        'enable_audit': os.environ.get('BITCOIN_LOG_AUDIT', 'true').lower() == 'true'
    }

    return config


def initialize_logging() -> None:
    """
    Initialize Bitcoin plugin logging from environment configuration.
    """
    config = configure_logger_from_env()

    if config['enable_file']:
        setup_bitcoin_logging(
            log_level=config['log_level'],
            log_dir=config['log_dir']
        )

    # Log initialization
    bitcoin_logger = logging.getLogger('bitcoin_challenges')
    bitcoin_logger.info(
        f"Bitcoin plugin logging initialized",
        extra={
            'operation': 'logging_initialization',
            'config': config,
            'log_level': config['log_level']
        }
    )


# Log level mapping for easy configuration
LOG_LEVELS = {
    'DEBUG': logging.DEBUG,
    'INFO': logging.INFO,
    'WARNING': logging.WARNING,
    'ERROR': logging.ERROR,
    'CRITICAL': logging.CRITICAL
}


def get_logger(name: str) -> logging.Logger:
    """
    Get a Bitcoin plugin logger with the specified name.

    :param name: Logger name (will be prefixed with 'bitcoin_challenges.')
    :return: Logger instance
    """
    if not name.startswith('bitcoin_challenges'):
        name = f'bitcoin_challenges.{name}'

    return logging.getLogger(name)


# Example usage documentation
"""
Example usage of the Bitcoin logging system:

from CTFd.plugins.bitcoin_challenges.logging_config import (
    setup_bitcoin_logging,
    log_critical_operation,
    get_audit_logger
)

# Initialize logging
setup_bitcoin_logging(log_level="INFO", log_dir="./logs")

# Log a critical operation
log_critical_operation(
    operation="withdrawal_created",
    user_id=123,
    amount_satoshi=1000000,
    withdrawal_id="abc123",
    withdrawal_address="bc1qexample"
)

# Use structured logging
bitcoin_logger = get_logger('payments')
bitcoin_logger.info(
    "Payment processed successfully",
    extra={
        'operation': 'payment_process',
        'user_id': 123,
        'amount_satoshi': 1000000,
        'payment_hash': 'abc123...',
        'network': 'testnet'
    }
)
"""
