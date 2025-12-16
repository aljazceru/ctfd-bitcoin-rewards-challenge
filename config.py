"""
Bitcoin Plugin Configuration

This module provides configuration management for the Bitcoin challenges plugin,
including environment variable handling, validation, and default settings.
"""

import os
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, asdict
import logging

from CTFd.plugins.bitcoin_challenges.errors import BitcoinConfigurationError

config_logger = logging.getLogger('bitcoin_challenges.config')


@dataclass
class BitcoinNetworkConfig:
    """Bitcoin network configuration (mainnet only)."""
    network: str = "mainnet"  # Always mainnet
    breez_api_key: str = ""
    wallet_mnemonic: str = ""
    storage_dir: str = "./data/bitcoin_wallet"

    def validate(self) -> List[str]:
        """Validate network configuration and return list of errors."""
        errors = []

        if not self.breez_api_key:
            errors.append("Breez API key is required")

        if not self.wallet_mnemonic:
            errors.append("Wallet mnemonic is required")

        return errors


@dataclass
class BitcoinLimitsConfig:
    """Bitcoin limits and thresholds configuration (rate limiting only)."""
    max_daily_withdrawals: int = 3
    max_hourly_withdrawals: int = 1

    # Note: min/max withdrawal amounts are determined by the Spark SDK
    # These are not configurable as they depend on network conditions and SDK limits

    def validate(self) -> List[str]:
        """Validate limits configuration and return list of errors."""
        errors = []

        if self.max_daily_withdrawals <= 0:
            errors.append("Maximum daily withdrawals must be positive")

        if self.max_hourly_withdrawals <= 0:
            errors.append("Maximum hourly withdrawals must be positive")

        if self.max_hourly_withdrawals > self.max_daily_withdrawals:
            errors.append("Maximum hourly withdrawals cannot exceed daily limit")

        return errors


@dataclass
class BitcoinLoggingConfig:
    """Bitcoin logging configuration."""
    log_level: str = "INFO"
    log_dir: str = "./logs"
    enable_console: bool = True
    enable_file: bool = True
    enable_audit: bool = True

    def validate(self) -> List[str]:
        """Validate logging configuration and return list of errors."""
        errors = []

        valid_log_levels = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
        if self.log_level.upper() not in valid_log_levels:
            errors.append(f"Invalid log level: {self.log_level}. Must be one of {valid_log_levels}")

        return errors


@dataclass
class BitcoinPluginConfig:
    """Complete Bitcoin plugin configuration."""
    # Network configuration
    network: BitcoinNetworkConfig = None

    # Limits configuration
    limits: BitcoinLimitsConfig = None

    # Logging configuration
    logging: BitcoinLoggingConfig = None

    # Security settings
    require_verified_email: bool = True
    enable_rate_limiting: bool = True
    session_timeout: int = 3600  # seconds

    def __post_init__(self):
        """Initialize default sub-configurations if not provided."""
        if self.network is None:
            self.network = BitcoinNetworkConfig()
        if self.limits is None:
            self.limits = BitcoinLimitsConfig()
        if self.logging is None:
            self.logging = BitcoinLoggingConfig()

    def validate(self) -> List[str]:
        """Validate complete configuration and return list of errors."""
        all_errors = []

        # Validate sub-configurations
        all_errors.extend(self.network.validate())
        all_errors.extend(self.limits.validate())
        all_errors.extend(self.logging.validate())

        # Validate cross-configuration rules
        if not self.network.breez_api_key:
            all_errors.append("Breez API key is not configured")

        if not self.network.wallet_mnemonic:
            all_errors.append("Wallet mnemonic is not configured")

        return all_errors

    def to_dict(self) -> Dict[str, Any]:
        """Convert configuration to dictionary (sanitized for logging)."""
        config_dict = asdict(self)

        # Sanitize sensitive data
        if config_dict.get('network'):
            config_dict['network']['breez_api_key'] = '***REDACTED***' if config_dict['network']['breez_api_key'] else ''
            config_dict['network']['wallet_mnemonic'] = '***REDACTED***' if config_dict['network']['wallet_mnemonic'] else ''

        return config_dict


def load_config_from_env() -> BitcoinPluginConfig:
    """
    Load Bitcoin plugin configuration from environment variables.

    :return: BitcoinPluginConfig instance
    """
    # Network configuration (always mainnet)
    network_config = BitcoinNetworkConfig(
        breez_api_key=os.environ.get('BREEZ_API_KEY', ''),
        wallet_mnemonic=os.environ.get('WALLET_MNEMONIC', ''),
        storage_dir=os.environ.get('BITCOIN_DATA_DIR', './data/bitcoin_wallet')
    )

    # Limits configuration (only rate limiting)
    limits_config = BitcoinLimitsConfig(
        max_daily_withdrawals=int(os.environ.get('BITCOIN_MAX_DAILY_WITHDRAWALS', 3)),
        max_hourly_withdrawals=int(os.environ.get('BITCOIN_MAX_HOURLY_WITHDRAWALS', 1))
    )

    # Logging configuration
    logging_config = BitcoinLoggingConfig(
        log_level=os.environ.get('BITCOIN_LOG_LEVEL', 'INFO'),
        log_dir=os.environ.get('BITCOIN_LOG_DIR', './logs'),
        enable_console=os.environ.get('BITCOIN_LOG_CONSOLE', 'true').lower() == 'true',
        enable_file=os.environ.get('BITCOIN_LOG_FILE', 'true').lower() == 'true',
        enable_audit=os.environ.get('BITCOIN_LOG_AUDIT', 'true').lower() == 'true'
    )

    # Security settings
    require_verified_email = os.environ.get('BITCOIN_REQUIRE_VERIFIED_EMAIL', 'true').lower() == 'true'
    enable_rate_limiting = os.environ.get('BITCOIN_ENABLE_RATE_LIMITING', 'true').lower() == 'true'
    session_timeout = int(os.environ.get('BITCOIN_SESSION_TIMEOUT', 3600))

    config = BitcoinPluginConfig(
        network=network_config,
        limits=limits_config,
        logging=logging_config,
        require_verified_email=require_verified_email,
        enable_rate_limiting=enable_rate_limiting,
        session_timeout=session_timeout
    )

    return config


def load_config_from_ctfd_config() -> BitcoinPluginConfig:
    """
    Load Bitcoin plugin configuration from CTFd config system.

    :return: BitcoinPluginConfig instance
    """
    try:
        from CTFd.utils import get_config

        # Network configuration (always mainnet)
        network_config = BitcoinNetworkConfig(
            breez_api_key=get_config('breez_api_key', default=''),
            wallet_mnemonic=get_config('wallet_mnemonic', default=''),
            storage_dir=get_config('bitcoin_data_dir', default='./data/bitcoin_wallet')
        )

        # Limits configuration (only rate limiting)
        limits_config = BitcoinLimitsConfig(
            max_daily_withdrawals=int(get_config('bitcoin_max_daily_withdrawals', default='3')),
            max_hourly_withdrawals=int(get_config('bitcoin_max_hourly_withdrawals', default='1'))
        )

        # Logging configuration
        logging_config = BitcoinLoggingConfig(
            log_level=get_config('bitcoin_log_level', default='INFO'),
            log_dir=get_config('bitcoin_log_dir', default='./logs'),
            enable_console=get_config('bitcoin_log_console', default='true').lower() == 'true',
            enable_file=get_config('bitcoin_log_file', default='true').lower() == 'true',
            enable_audit=get_config('bitcoin_log_audit', default='true').lower() == 'true'
        )

        config = BitcoinPluginConfig(
            network=network_config,
            limits=limits_config,
            logging=logging_config,
            require_verified_email=get_config('bitcoin_require_verified_email', default='true').lower() == 'true',
            enable_rate_limiting=get_config('bitcoin_enable_rate_limiting', default='true').lower() == 'true',
            session_timeout=int(get_config('bitcoin_session_timeout', default='3600'))
        )

        return config

    except Exception as e:
        config_logger.warning(f"Failed to load config from CTFd, using defaults: {str(e)}")
        return load_config_from_env()


def validate_and_load_config() -> BitcoinPluginConfig:
    """
    Load configuration from all sources and validate it.

    :return: Validated BitcoinPluginConfig instance
    :raises BitcoinConfigurationError: If configuration is invalid
    """
    # Try to load from CTFd config first, fallback to environment
    try:
        config = load_config_from_ctfd_config()
    except Exception:
        config = load_config_from_env()

    # Validate configuration
    errors = config.validate()
    if errors:
        error_msg = "Bitcoin plugin configuration validation failed:\n" + "\n".join(f"- {error}" for error in errors)
        config_logger.error(f"Configuration validation failed: {error_msg}")
        raise BitcoinConfigurationError(
            error_msg,
            context={
                'operation': 'config_validation',
                'validation_errors': errors,
                'config': config.to_dict()
            }
        )

    config_logger.info(
        "Bitcoin plugin configuration loaded and validated successfully",
        extra={
            'operation': 'config_loaded',
            'network': config.network.network,
            'log_level': config.logging.log_level
        }
    )

    return config


def get_config_defaults() -> Dict[str, Any]:
    """
    Get default configuration values for documentation and setup.

    :return: Dictionary of default configuration values
    """
    config = BitcoinPluginConfig()
    return config.to_dict()


def get_required_env_vars() -> List[str]:
    """
    Get list of required environment variables.

    :return: List of required environment variable names
    """
    return [
        'BREEZ_API_KEY',
        'WALLET_MNEMONIC'
    ]


def get_optional_env_vars() -> Dict[str, str]:
    """
    Get dictionary of optional environment variables and their descriptions.

    :return: Dictionary of env var names and descriptions
    """
    return {
        'BITCOIN_DATA_DIR': 'Directory for Bitcoin wallet storage',
        'BITCOIN_MAX_DAILY_WITHDRAWALS': 'Maximum daily withdrawals per user',
        'BITCOIN_MAX_HOURLY_WITHDRAWALS': 'Maximum hourly withdrawals per user',
        'BITCOIN_LOG_LEVEL': 'Logging level (DEBUG/INFO/WARNING/ERROR/CRITICAL)',
        'BITCOIN_LOG_DIR': 'Directory for Bitcoin plugin logs',
        'BITCOIN_REQUIRE_VERIFIED_EMAIL': 'Require verified email for withdrawals',
        'BITCOIN_ENABLE_RATE_LIMITING': 'Enable withdrawal rate limiting'
    }


# Global configuration instance
_global_config: Optional[BitcoinPluginConfig] = None


def get_global_config() -> BitcoinPluginConfig:
    """
    Get the global configuration instance.

    :return: BitcoinPluginConfig instance
    """
    global _global_config
    if _global_config is None:
        _global_config = validate_and_load_config()
    return _global_config


def set_global_config(config: BitcoinPluginConfig):
    """
    Set the global configuration instance.

    :param config: BitcoinPluginConfig instance to set
    """
    global _global_config
    _global_config = config


def reload_config():
    """
    Reload the global configuration from sources.
    """
    global _global_config
    _global_config = validate_and_load_config()
    config_logger.info("Bitcoin plugin configuration reloaded")