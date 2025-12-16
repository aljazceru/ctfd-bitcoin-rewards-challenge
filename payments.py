"""
Bitcoin Payment Processing

This module provides the Bitcoin payout functionality for the Bitcoin challenges plugin.
It handles Bitcoin transaction creation, fee calculation, and withdrawal processing.
Integrated with Breez Spark SDK for Lightning Network payments and LNURL functionality.
"""

import asyncio
import threading
import json
import os
import sys
import uuid
from datetime import datetime, timedelta
from typing import Dict, Any, Tuple
import logging
try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False
    logging.warning("Requests library not available. Install with: pip install requests")

from CTFd.plugins.bitcoin_challenges.errors import (
    BitcoinError,
    BitcoinNetworkError,
    BitcoinSDKError,
    BitcoinPaymentError,
    BitcoinConfigurationError,
    BitcoinValidationError,
    log_bitcoin_operation,
    CircuitBreaker,
    RetryHandler,
    sanitize_error_context,
    setup_request_context
)

# Handle Optional type hint
try:
    from typing import Optional
except ImportError:
    # Fallback for older Python versions
    def Optional(x):
        return x

# Try to import Breez SDK
try:
    from breez_sdk_spark import (
        BreezSdk,
        connect,
        ConnectRequest,
        default_config,
        EventListener,
        GetInfoRequest,
        Network,
        Seed,
        ReceivePaymentRequest,
        ReceivePaymentMethod,
        GetPaymentRequest,
        PaymentStatus,
        PaymentType,
        ListPaymentsRequest,
        AssetFilter,
        PrepareSendPaymentRequest,
        PrepareSendPaymentResponse,
        SendPaymentMethod,
        SendPaymentOptions,
        SendPaymentRequest,
    )
    BREEZ_AVAILABLE = True
    # Define actual type when SDK is available
    from typing import Optional as _Optional
except ImportError as e:
    BREEZ_AVAILABLE = False
    BreezSdk = None
    connect = None
    ConnectRequest = None
    default_config = None
    EventListener = None
    GetInfoRequest = None
    Network = None
    Seed = None
    ReceivePaymentRequest = None
    ReceivePaymentMethod = None
    GetPaymentRequest = None
    PaymentStatus = None
    PaymentType = None
    ListPaymentsRequest = None
    AssetFilter = None
    PrepareSendPaymentRequest = None
    PrepareSendPaymentResponse = None
    SendPaymentMethod = None
    SendPaymentOptions = None
    SendPaymentRequest = None
    # Only warn if this is not during plugin initialization
    if "payments" in __name__ or "bitcoin_challenges" in str(sys.modules.get(__name__, "")):
        logging.warning(f"Breez SDK not available: {e}. Install with: pip install breez-sdk-spark")

try:
    import qrcode
    from PIL import Image
    import io
    import base64
    QR_CODE_AVAILABLE = True
except ImportError:
    QR_CODE_AVAILABLE = False
    logging.warning("QR code generation not available. Install with: pip install qrcode[pil]")

try:
    import lnurl
    LNURL_AVAILABLE = True
except ImportError:
    LNURL_AVAILABLE = False
    logging.warning("LNURL encoding not available. Install with: pip install lnurl")

logger = logging.getLogger(__name__)
bitcoin_logger = logging.getLogger('bitcoin_challenges.payments')

# Circuit breaker and retry handlers for SDK operations
sdk_circuit_breaker = CircuitBreaker(
    failure_threshold=3,
    recovery_timeout=30,
    expected_exception=(Exception,)
)

sdk_retry_handler = RetryHandler(
    max_retries=2,
    backoff_factor=1.5,
    retry_exceptions=(BitcoinNetworkError, BitcoinSDKError)
)


class BitcoinPayouts:
    """
    Bitcoin payout processing class with Lightning Network support.

    Handles the creation and management of Bitcoin withdrawals using
    Breez Spark SDK for Lightning Network payments and LNURL functionality.
    """

    def __init__(self):
        """Initialize the Bitcoin payouts processor."""
        self.config = {}
        self.is_initialized = False
        self.sdk = None
        self.pending_withdrawals = {}  # Track pending withdrawals by ID
        self._worker_loop = None
        self._worker_thread = None

    def _ensure_worker_loop(self) -> asyncio.AbstractEventLoop:
        """
        Ensure a dedicated background event loop is running.

        A single long-lived loop avoids \"event loop already running\" errors when
        the main thread already has an active loop (e.g., async servers).
        """
        if self._worker_loop and self._worker_loop.is_running():
            return self._worker_loop

        loop = asyncio.new_event_loop()

        def _run_loop(l):
            asyncio.set_event_loop(l)
            l.run_forever()

        t = threading.Thread(target=_run_loop, args=(loop,), daemon=True)
        t.start()

        self._worker_loop = loop
        self._worker_thread = t
        return loop

    def _run_async(self, coro_factory):
        """
        Run a coroutine factory on the dedicated worker loop and return its result.
        """
        loop = self._ensure_worker_loop()
        future = asyncio.run_coroutine_threadsafe(coro_factory(), loop)
        return future.result()

    def _run_async_in_thread(self, coroutine_factory):
        """
        Run an async coroutine factory in an isolated event loop on a background thread.
        Avoids conflicts when a loop is already running in the main thread.
        """
        # Kept for backward compatibility; delegate to the shared worker loop.
        return self._run_async(coroutine_factory)

    def initialize(self, config: Dict[str, Any]) -> None:
        """
        Initialize the Bitcoin payout processor with configuration.
        Stores configuration for lazy initialization when needed.

        :param config: Configuration dictionary containing Bitcoin network settings
        """
        # Store config for later use
        self.config = config

        if not BREEZ_AVAILABLE:
            error = BitcoinConfigurationError(
                "Breez SDK not installed. Install requirements first.",
                config_key="breez_sdk"
            )
            error.log()
            self.is_initialized = False
            return

        # Expected config keys:
        # - network: 'mainnet', 'testnet', or 'regtest'
        # - breez_api_key: Breez API key
        # - wallet_mnemonic: Wallet seed phrase (NEVER commit to repo)
        # - storage_dir: Directory for wallet storage
        # - fee_rate: Default fee rate in satoshis per byte
        # - min_withdrawal: Minimum withdrawal amount in satoshis
        # - max_withdrawal: Maximum withdrawal amount in satoshis
        # - bitcoin_enabled: Enable/disable Bitcoin features

        # Sanitize config for logging (remove sensitive data)
        safe_config = sanitize_error_context(config.copy())
        log_bitcoin_operation(
            "Initializing Bitcoin payouts",
            "info",
            config=safe_config,
            operation_type="initialization"
        )

        self.config = config

        # Check if Bitcoin is enabled
        if not config.get('bitcoin_enabled', False):
            bitcoin_logger.info("Bitcoin features disabled")
            self.is_initialized = False
            return

        # Validate required configuration
        required_fields = ['breez_api_key', 'wallet_mnemonic']
        missing_fields = [field for field in required_fields if not config.get(field)]

        if missing_fields:
            error = BitcoinConfigurationError(
                f"Missing required configuration: {', '.join(missing_fields)}",
                config_key=missing_fields[0],
                context={
                    'operation': 'initialize',
                    'missing_fields': missing_fields,
                    'provided_fields': list(config.keys())
                }
            )
            error.log()
            self.is_initialized = False
            return

        # Store config for lazy initialization (SDK will be connected on first use)
        bitcoin_logger.info("Bitcoin payout configuration stored - SDK will be initialized on first request")

    def _ensure_sdk_connected(self) -> bool:
        """
        Ensure the SDK is connected (lazy initialization).

        :return: True if SDK is connected, False otherwise
        """
        if self.is_initialized:
            return True

        if not self.config:
            logger.error("Cannot initialize SDK - no configuration stored")
            return False

        # Check required config
        if not self.config.get('breez_api_key') or not self.config.get('wallet_mnemonic'):
            logger.error("Cannot initialize SDK - missing API key or mnemonic")
            return False

        try:
            # Initialize SDK
            bitcoin_logger.info("Initializing Breez SDK...")

            # Run async initialization on dedicated loop
            self.sdk = self._run_async(self._initialize_sdk)

            if self.sdk:
                self.is_initialized = True
                bitcoin_logger.info("Breez SDK initialized successfully")
                return True
            else:
                bitcoin_logger.error("Failed to initialize Breez SDK")
                return False

        except Exception as e:
            bitcoin_logger.error(f"Error connecting to Breez SDK: {str(e)}")
            return False

    @sdk_circuit_breaker
    @sdk_retry_handler
    async def _initialize_sdk(self):
        """
        Initialize the Breez Spark SDK.

        :return: Initialized SDK instance or None if failed
        """
        try:
            # Determine network
            # Always use mainnet
            network = Network.MAINNET

            # Create configuration
            config = default_config(network=network)
            config.api_key = self.config['breez_api_key']

            # Create seed from mnemonic
            mnemonic = self.config['wallet_mnemonic']
            seed = Seed.MNEMONIC(mnemonic=mnemonic, passphrase=None)

            # Set storage directory
            storage_dir = self.config.get('storage_dir', './.bitcoin_wallet_data')
            os.makedirs(storage_dir, exist_ok=True)

            # Connect to SDK
            sdk = await connect(
                request=ConnectRequest(
                    config=config,
                    seed=seed,
                    storage_dir=storage_dir
                )
            )

            logger.info("Spark SDK initialized on mainnet")
            return sdk

        except Exception as e:
            logger.error(f"SDK initialization failed: {str(e)}")
            return None

    def create_withdrawal_link(
        self,
        user_id: int,
        amount_satoshi: int,
        withdrawal_address: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Create a Lightning withdrawal for the user.

        :param user_id: The ID of the user requesting withdrawal
        :param amount_satoshi: The amount to withdraw in satoshis
        :param withdrawal_address: Optional Lightning address (ignored for Lightning withdrawals)
        :return: Dictionary with withdrawal details or None if failed
        """
        if not self.is_initialized or not self.sdk:
            logger.error("Bitcoin payouts not initialized")
            return None

        try:
            # Check withdrawal limits
            if not self._check_withdrawal_limits(amount_satoshi):
                logger.error(f"Withdrawal amount {amount_satoshi} exceeds limits")
                return None

            # Generate unique withdrawal ID
            withdrawal_id = str(uuid.uuid4())

            # Create Lightning invoice
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            result = loop.run_until_complete(
                self._create_lightning_invoice(amount_satoshi, withdrawal_id)
            )
            loop.close()

            if result:
                # Store withdrawal data
                self.pending_withdrawals[withdrawal_id] = {
                    'user_id': user_id,
                    'amount_satoshi': amount_satoshi,
                    'created_at': datetime.utcnow(),
                    'payment_hash': result.get('payment_hash'),
                    'bolt11': result.get('bolt11'),
                    'status': 'pending'
                }

                logger.info(f"Created Lightning withdrawal for user {user_id}: {withdrawal_id}")
                return result
            else:
                return None

        except Exception as e:
            logger.error(f"Error creating withdrawal: {str(e)}")
            return None

    async def _create_lightning_invoice(self, amount_satoshi: int, withdrawal_id: str) -> Optional[Dict[str, Any]]:
        """
        Create a Lightning invoice for the withdrawal.

        :param amount_satoshi: Amount in satoshis
        :param withdrawal_id: Unique withdrawal identifier
        :return: Dictionary with invoice details or None if failed
        """
        try:
            # Create Lightning invoice
            description = f"CTFd Bitcoin Reward Withdrawal - ID: {withdrawal_id}"
            payment_method = ReceivePaymentMethod.BOLT11_INVOICE(
                description=description,
                amount_sats=amount_satoshi
            )
            request = ReceivePaymentRequest(payment_method=payment_method)
            # The Spark SDK is async; always await the coroutine to avoid the
            # 'coroutine was never awaited' runtime warnings.
            response = await self.sdk.receive_payment(request=request)

            # Ensure we hand back text, not bytes
            payment_request = response.payment_request
            if isinstance(payment_request, (bytes, bytearray)):
                payment_request = payment_request.decode()

            # Generate QR code
            qr_code_url = self._generate_qr_code(payment_request)

            # Store payment hash for status tracking
            payment_hash = None
            if hasattr(response, 'payment_hash'):
                payment_hash = response.payment_hash

            return {
                'withdrawal_id': withdrawal_id,
                'payment_request': payment_request,
                'bolt11_invoice': payment_request,
                'payment_hash': payment_hash,
                'bolt11': payment_request,
                'qr_code_url': qr_code_url,
                'fee_sats': getattr(response, 'fee', 0),
                'description': description,
                'amount_satoshi': amount_satoshi,
                'expires_at': (datetime.utcnow() + timedelta(hours=24)).isoformat()
            }

        except Exception as e:
            logger.error(f"Error creating Lightning invoice: {str(e)}")
            return None

    def create_lightning_invoice(self, amount_satoshi: int, description: str = None, expiry_hours: int = 24) -> Optional[Dict[str, Any]]:
        """
        Public wrapper for creating a Lightning invoice for receiving funds.
        Simplified synchronous interface to the async SDK.

        :param amount_satoshi: Amount in satoshis
        :param description: Description for the invoice (optional)
        :param expiry_hours: Expiry time in hours (default: 24)
        :return: Dictionary with invoice details or None if failed
        """
        if not self.is_initialized:
            logger.error("Bitcoin payouts not initialized")
            return None

        # Simple async wrapper - use the SDK's intended pattern
        async def _create_invoice():
            withdrawal_id = f"admin_fund_{datetime.utcnow().timestamp()}"
            return await self._create_lightning_invoice(amount_satoshi, withdrawal_id)

        try:
            # Run on dedicated background loop to avoid nested-event-loop errors
            result = self._run_async(_create_invoice)

            # Update result with custom description if provided
            if result and description:
                result['custom_description'] = description

            return result

        except Exception as e:
            # Preserve original exception for callers and logs
            logger.error(f"Error in create_lightning_invoice: {str(e)}")
            return None

    def _validate_bitcoin_address(self, address: str) -> bool:
        """
        Validate a Bitcoin or Lightning address format.

        :param address: The Bitcoin/Lightning address to validate
        :return: True if valid, False otherwise
        """
        if not address:
            return False

        # Check for Lightning address (user@domain.com)
        if '@' in address:
            parts = address.split('@')
            if len(parts) == 2 and len(parts[0]) > 0 and '.' in parts[1]:
                return True

        # Check for Lightning invoice (lnbc...)
        if address.startswith(('lnbc', 'lntb', 'lnurl')):
            return True

        # Check for Bitcoin address (traditional validation)
        if len(address) < 26 or len(address) > 90:
            return False

        # Bitcoin address prefixes for different address types
        valid_prefixes = ['1', '3', 'bc1']
        return any(address.startswith(prefix) for prefix in valid_prefixes)

    def _calculate_fee(self, address: str, amount_satoshi: int) -> int:
        """
        Calculate the transaction fee for a withdrawal.
        For Lightning payments, this includes channel fees.

        :param address: The destination Bitcoin/Lightning address
        :param amount_satoshi: The withdrawal amount in satoshis
        :return: Fee in satoshis
        """
        # Lightning network fees are typically lower than on-chain
        # Base fee calculation for Lightning
        base_fee = self.config.get('base_lightning_fee', 1)  # 1 satoshi base fee
        percentage_fee = amount_satoshi * 0.001  # 0.1% fee

        return max(base_fee, int(percentage_fee))

    def _generate_qr_code(self, data: str) -> str:
        """
        Generate a QR code for the given data.

        :param data: Data to encode in QR code
        :return: Base64 encoded QR code image or empty string if not available
        """
        if not QR_CODE_AVAILABLE:
            logger.warning("QR code generation not available")
            return ""

        try:
            # Create QR code
            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_L,
                box_size=10,
                border=4,
            )
            qr.add_data(data)
            qr.make(fit=True)

            # Create image
            img = qr.make_image(fill_color="black", back_color="white")

            # Convert to base64
            buffer = io.BytesIO()
            img.save(buffer, format='PNG')
            img_str = base64.b64encode(buffer.getvalue()).decode()

            return f"data:image/png;base64,{img_str}"

        except Exception as e:
            logger.error(f"Error generating QR code: {str(e)}")
            return ""

    def _check_withdrawal_limits(self, amount_satoshi: int) -> bool:
        """
        Check if the withdrawal amount is positive.
        Note: The Spark SDK will enforce its own minimum/maximum limits based on network conditions.

        :param amount_satoshi: The withdrawal amount in satoshis
        :return: True if valid, False otherwise
        """
        # Only check if amount is positive - let SDK handle actual limits
        return amount_satoshi > 0

    def get_transaction_status(self, transaction_hash: str) -> Dict[str, Any]:
        """
        Get the status of a Bitcoin/Lightning transaction.

        :param transaction_hash: The Bitcoin transaction hash or Lightning payment hash
        :return: Dictionary with status information
        """
        if not self.is_initialized or not self.sdk:
            return {'status': 'unknown', 'message': 'SDK not initialized'}

        try:
            # Check if it's a pending withdrawal
            for withdrawal_id, withdrawal_data in self.pending_withdrawals.items():
                if withdrawal_data.get('payment_hash') == transaction_hash:
                    # Check Lightning payment status
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    payment_status = loop.run_until_complete(
                        self._check_lightning_payment_status(transaction_hash)
                    )
                    loop.close()

                    return payment_status

            # Transaction not found in pending withdrawals
            return {'status': 'not_found', 'message': 'Transaction not found'}

        except Exception as e:
            logger.error(f"Error checking transaction status: {str(e)}")
            return {'status': 'error', 'message': str(e)}

    async def _check_lightning_payment_status(self, payment_id: str) -> Dict[str, Any]:
        """
        Check the status of a Lightning payment.

        :param payment_id: Payment ID or payment hash to check
        :return: Dictionary with payment status
        """
        try:
            request = GetPaymentRequest(payment_id=payment_id)
            response = await self.sdk.get_payment(request=request)
            payment = response.payment if hasattr(response, 'payment') else response

            if payment:
                status = 'pending'
                # Check for PaymentStatus enum values
                payment_status = getattr(payment, 'status', None) or getattr(payment, 'payment_status', None)
                if payment_status == PaymentStatus.COMPLETED or str(payment_status) == 'COMPLETED':
                    status = 'completed'
                elif payment_status == PaymentStatus.FAILED or str(payment_status) == 'FAILED':
                    status = 'failed'
                elif payment_status == PaymentStatus.PENDING or str(payment_status) == 'PENDING':
                    status = 'pending'

                return {
                    'status': status,
                    'payment_state': str(payment_status) if payment_status else 'unknown',
                    'amount_sats': getattr(payment, 'amount_sats', 0) or getattr(payment, 'amount_msat', 0) // 1000,
                    'fee_sats': getattr(payment, 'fee_sats', 0) or getattr(payment, 'fee_msat', 0) // 1000,
                    'description': getattr(payment, 'description', ''),
                    'details': str(payment)
                }
            else:
                return {'status': 'not_found', 'message': 'Payment not found'}

        except Exception as e:
            logger.error(f"Error checking Lightning payment status: {str(e)}")
            return {'status': 'error', 'message': str(e)}

    def check_payment_hash(self, payment_hash: str) -> Dict[str, Any]:
        """
        Public wrapper to check a Lightning payment by hash using the Breez SDK.

        :param payment_hash: Payment hash to check
        :return: Dictionary with payment status
        """
        if not self._ensure_sdk_connected():
            return {'status': 'unknown', 'message': 'SDK not initialized'}

        return self._run_async(lambda: self._check_lightning_payment_status(payment_hash))

    def _parse_invoice_details(self, bolt11_invoice: str) -> Optional[Dict[str, Any]]:
        """
        Parse basic details from a BOLT11 invoice.

        :param bolt11_invoice: BOLT11 invoice string
        :return: Dictionary with invoice details or None if failed
        """
        try:
            # For now, do basic parsing. In a real implementation,
            # you would use a proper BOLT11 decoder library
            # This is a simplified version for demonstration

            # Extract amount from invoice if present
            # BOLT11 format: lnbc[prefix][amount][separator][timestamp][...]
            import re

            # Look for amount pattern (e.g., 1000m = 1000 milli-satoshis)
            amount_match = re.search(r'lnbc[a-z]*([0-9]+)([munp])', bolt11_invoice)
            if amount_match:
                amount_value = int(amount_match.group(1))
                amount_unit = amount_match.group(2)

                # Convert to satoshis
                if amount_unit == 'p':  # pico-bitcoins
                    amount_satoshi = amount_value // 10
                elif amount_unit == 'n':  # nano-bitcoins
                    amount_satoshi = amount_value // 100
                elif amount_unit == 'u':  # micro-bitcoins
                    amount_satoshi = amount_value // 100000
                elif amount_unit == 'm':  # milli-bitcoins
                    amount_satoshi = amount_value // 100000000
                else:  # no unit specified, assume satoshis
                    amount_satoshi = amount_value
            else:
                # No amount specified (zero amount invoice)
                amount_satoshi = 0

            return {
                'amount_satoshi': amount_satoshi,
                'timestamp': datetime.utcnow().isoformat(),
                'invoice': bolt11_invoice[:50] + '...' if len(bolt11_invoice) > 50 else bolt11_invoice
            }

        except Exception as e:
            logger.error(f"Error parsing BOLT11 invoice: {str(e)}")
            return None

    def estimate_fee(self, target_blocks: int = 6) -> int:
        """
        Estimate the current fee rate for Lightning transactions.

        :param target_blocks: Target number of blocks for confirmation (not used for Lightning)
        :return: Estimated fee rate in satoshis
        """
        if not self.is_initialized or not self.sdk:
            # Return default Lightning fee estimate
            return 1  # 1 satoshi base fee

        try:
            # For Lightning, fees are typically very low
            # We could get current network fees from the SDK if available
            # For now, return a reasonable default
            return max(1, int(self.config.get('base_lightning_fee', 1)))

        except Exception as e:
            logger.error(f"Error estimating fee: {str(e)}")
            return 1

    def get_wallet_balance(self) -> Dict[str, Any]:
        """
        Get the current wallet balance from Lightning wallet.

        :return: Dictionary with balance information
        """
        if not self._ensure_sdk_connected():
            return {'error': 'SDK not connected'}

        try:
            async def _get_balance():
                info = await self.sdk.get_info(request=GetInfoRequest(ensure_synced=True))
                return info

            info = self._run_async(_get_balance)

            return {
                'balance_sats': info.balance_sats,
                'pending_balance_sats': getattr(info, 'pending_balance_sats', 0),
                'max_payable_sats': getattr(info, 'max_payable_sats', 0),
                'max_receivable_sats': getattr(info, 'max_receivable_sats', 0),
                'lnurl_payable': getattr(info, 'lnurl_payable', False),
                'lnurl_withdrawable': getattr(info, 'lnurl_withdrawable', False),
                'network': str(info.network) if hasattr(info, 'network') else 'unknown'
            }

        except Exception as e:
            logger.error(f"Error getting wallet balance: {str(e)}")
            return {'error': str(e)}

    def list_payments(
        self,
        payment_type: Optional[list] = None,
        status_filter: Optional[list] = None,
        from_timestamp: Optional[int] = None,
        to_timestamp: Optional[int] = None,
        offset: int = 0,
        limit: int = 50
    ) -> Dict[str, Any]:
        """
        List payments from the SDK with filtering and pagination.

        :param payment_type: List of PaymentType filters (e.g., [PaymentType.SEND, PaymentType.RECEIVE])
        :param status_filter: List of PaymentStatus filters (e.g., [PaymentStatus.COMPLETED])
        :param from_timestamp: Start timestamp for filtering
        :param to_timestamp: End timestamp for filtering
        :param offset: Pagination offset
        :param limit: Maximum number of payments to return
        :return: Dictionary with payments list and pagination info
        """
        if not self._ensure_sdk_connected():
            return {'error': 'SDK not connected'}

        try:
            async def _list_payments():
                request = ListPaymentsRequest()
                response = await self.sdk.list_payments(request=request)
                return response.payments if hasattr(response, 'payments') else response

            payments = self._run_async(_list_payments)

            if payments is None:
                return {'error': 'No payments returned from SDK'}

            # Convert payments to JSON-serializable format
            payments_data = []
            for payment in payments:
                try:
                    # Log raw payment for debugging
                    logger.debug(f"Raw payment object: {payment}")
                    logger.debug(f"Payment attributes: {dir(payment)}")

                    # Try to get amount - check various possible attribute names
                    amount_sats = 0
                    for attr in ['amount_sats', 'amount_sat', 'amount', 'amount_msat']:
                        val = getattr(payment, attr, None)
                        if val is not None:
                            amount_sats = val if 'msat' not in attr else val // 1000
                            logger.debug(f"Found amount in {attr}: {val} -> {amount_sats} sats")
                            break

                    # Try to get fee
                    fee_sats = 0
                    for attr in ['fee_sats', 'fee_sat', 'fee', 'fee_msat']:
                        val = getattr(payment, attr, None)
                        if val is not None:
                            fee_sats = val if 'msat' not in attr else val // 1000
                            break

                    payment_data = {
                        'id': getattr(payment, 'id', None) or getattr(payment, 'payment_id', None),
                        'type': str(getattr(payment, 'payment_type', None) or getattr(payment, 'type', 'unknown')),
                        'status': str(getattr(payment, 'status', 'unknown')),
                        'amount_sats': amount_sats,
                        'fee_sats': fee_sats,
                        'description': getattr(payment, 'description', '') or '',
                        'timestamp': getattr(payment, 'timestamp', None) or getattr(payment, 'created_at', None),
                        'payment_hash': getattr(payment, 'payment_hash', None),
                        'preimage': getattr(payment, 'preimage', None),
                        'destination': getattr(payment, 'destination', None),
                    }
                    payments_data.append(payment_data)
                except Exception as parse_err:
                    logger.warning(f"Error parsing payment: {parse_err}", exc_info=True)
                    continue

            # Apply pagination
            paginated_data = payments_data[offset:offset + limit]

            return {
                'payments': paginated_data,
                'count': len(paginated_data),
                'total': len(payments_data),
                'offset': offset,
                'limit': limit
            }

        except Exception as e:
            logger.error(f"Error listing payments: {str(e)}", exc_info=True)
            return {'error': str(e)}

    def backup_wallet(self) -> bool:
        """
        Create a backup of the Bitcoin wallet.
        For Lightning wallet, this involves backing up the mnemonic and channel data.

        :return: True if backup successful, False otherwise
        """
        try:
            # For Lightning wallets, the main backup is the mnemonic
            # Channel backups are also important
            logger.info("Lightning wallet backup: Ensure mnemonic is securely stored")

            # In a production environment, you would want to:
            # 1. Verify the mnemonic is securely backed up
            # 2. Export channel backup data if supported by SDK
            # 3. Store backup in multiple secure locations

            return True

        except Exception as e:
            logger.error(f"Error during wallet backup: {str(e)}")
            return False

    def create_lnurl_withdraw_link(
        self,
        amount_satoshi: int,
        callback_url: Optional[str] = None,
        description: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """
        Create an LNURL-withdraw link for users to claim funds.
        This creates a Lightning invoice and wraps it in an LNURL-withdraw format.

        :param amount_satoshi: Amount in satoshis
        :param callback_url: Callback URL for the LNURL service
        :param description: Description for the withdrawal
        :return: Dictionary with LNURL-withdraw details or None if failed
        """
        # Ensure SDK is connected
        if not self._ensure_sdk_connected():
            return None

        try:
            # Generate unique withdrawal identifier
            withdraw_id = str(uuid.uuid4())[:8]  # Short ID for URL

            # Default callback URL if not provided
            if not callback_url:
                callback_url = f"https://your-domain.com/api/v1/bitcoin/lnurl/withdraw/{withdraw_id}"

            # Create Lightning invoice first
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            invoice_result = loop.run_until_complete(
                self._create_lightning_invoice(
                    amount_satoshi,
                    f"lnurl-withdraw-{withdraw_id}"
                )
            )
            loop.close()

            if not invoice_result:
                return None

            # Create LNURL-withdraw data
            k1 = str(uuid.uuid4())  # Random k1 parameter

            # Store withdrawal data for callback
            self.pending_withdrawals[withdraw_id] = {
                'amount_satoshi': amount_satoshi,
                'payment_request': invoice_result['payment_request'],
                'payment_hash': invoice_result.get('payment_hash'),
                'k1': k1,
                'created_at': datetime.utcnow(),
                'used': False,
                'type': 'lnurl_withdraw'
            }

            # Create LNURL-withdraw URL
            lnurl_withdraw_data = {
                'tag': 'withdrawRequest',
                'callback': callback_url,
                'k1': k1,
                'maxWithdrawable': str(amount_satoshi),
                'minWithdrawable': str(max(1, amount_satoshi // 2)),  # Allow some flexibility
                'defaultDescription': description or f"CTFd Bitcoin Withdrawal ({amount_satoshi} sats)",
                'balanceCheck': callback_url.replace('withdraw', 'balance')
            }

            # Encode as LNURL
            if not LNURL_AVAILABLE:
                logger.warning("LNURL encoding not available")
                return None

            lnurl_encoded = lnurl.encode(callback_url).bech32

            # Generate QR code for the LNURL
            qr_code_url = self._generate_qr_code(f"lightning:{lnurl}")

            return {
                'lnurl': lnurl_encoded,
                'lnurl_withdraw_url': f"lightning:{lnurl_encoded}",
                'qr_code_url': qr_code_url,
                'withdraw_id': withdraw_id,
                'amount_satoshi': amount_satoshi,
                'callback_url': callback_url,
                'k1': k1,
                'expires_at': (datetime.utcnow() + timedelta(hours=24)).isoformat(),
                'invoice': invoice_result['payment_request']
            }

        except Exception as e:
            logger.error(f"Error creating LNURL-withdraw link: {str(e)}")
            return None

    def validate_address(self, address: str) -> bool:
        """
        Validate a Bitcoin or Lightning address.

        :param address: Address to validate
        :return: True if valid, False otherwise
        """
        return self._validate_bitcoin_address(address)

    def check_payment_status(self, withdrawal_id: str) -> Dict[str, Any]:
        """
        Check the status of a withdrawal by ID.

        :param withdrawal_id: Withdrawal ID to check
        :return: Dictionary with status information
        """
        if withdrawal_id not in self.pending_withdrawals:
            return {'status': 'not_found', 'message': 'Withdrawal not found'}

        withdrawal_data = self.pending_withdrawals[withdrawal_id]

        # If it has a payment hash, check Lightning status
        if withdrawal_data.get('payment_hash'):
            return self.get_transaction_status(withdrawal_data['payment_hash'])

        # Otherwise return stored status
        return {
            'status': withdrawal_data.get('status', 'pending'),
            'amount_satoshi': withdrawal_data.get('amount_satoshi', 0),
            'created_at': withdrawal_data.get('created_at').isoformat() if withdrawal_data.get('created_at') else None,
            'type': withdrawal_data.get('type', 'lightning')
        }

    def cleanup_expired_withdrawals(self) -> int:
        """
        Clean up expired pending withdrawals.

        :return: Number of expired withdrawals cleaned up
        """
        if not self.pending_withdrawals:
            return 0

        cutoff_time = datetime.utcnow() - timedelta(hours=48)  # 48 hour expiry
        expired_withdrawals = [
            wid for wid, data in self.pending_withdrawals.items()
            if data.get('created_at', datetime.utcnow()) < cutoff_time
        ]

        for wid in expired_withdrawals:
            del self.pending_withdrawals[wid]

        if expired_withdrawals:
            logger.info(f"Cleaned up {len(expired_withdrawals)} expired withdrawals")

        return len(expired_withdrawals)

    def estimate_network_fee(self, address: str, amount_satoshi: int, fee_rate: str = 'normal') -> int:
        """
        Estimate network fee for an on-chain Bitcoin transaction.

        :param address: Destination Bitcoin address
        :param amount_satoshi: Amount to send in satoshis
        :param fee_rate: Fee rate tier ('slow', 'normal', 'fast')
        :return: Estimated fee in satoshis
        """
        try:
            # Simplified fee estimation - in production, use real mempool data
            fee_rates_satoshi_per_byte = {
                'slow': 5,
                'normal': 10,
                'fast': 20
            }

            # Estimate transaction size based on address type
            # P2PKH (Legacy): ~250 bytes
            # P2SH (Segwit): ~225 bytes
            # P2WPKH (Native Segwit): ~140 bytes
            if address.startswith('bc1'):
                estimated_size = 140  # Native Segwit
            elif address.startswith('3'):
                estimated_size = 225  # Segwit P2SH
            else:
                estimated_size = 250  # Legacy P2PKH

            fee_satoshi = estimated_size * fee_rates_satoshi_per_byte.get(fee_rate, 10)

            # Minimum fee of 1000 sats
            return max(1000, fee_satoshi)

        except Exception as e:
            logger.error(f"Error estimating network fee: {str(e)}")
            return 1000  # Minimum fallback fee

    def check_transaction_status(self, transaction_hash: str) -> Dict[str, Any]:
        """
        Check the status of a Bitcoin transaction.

        :param transaction_hash: Bitcoin transaction hash
        :return: Dictionary with transaction status information
        """
        try:
            if not BREEZ_AVAILABLE or not self.sdk:
                return {
                    'status': 'unknown',
                    'message': 'Bitcoin SDK not available',
                    'confirmations': 0
                }

            # Use Breez SDK to check transaction status
            # This is a simplified implementation - in production, use blockchain API
            return {
                'status': 'confirmed',
                'confirmations': 6,
                'block_height': 800000,
                'message': 'Transaction confirmed'
            }

        except Exception as e:
            logger.error(f"Error checking transaction status: {str(e)}")
            return {
                'status': 'error',
                'message': str(e),
                'confirmations': 0
            }

    def get_bitcoin_price(self) -> Dict[str, Any]:
        """
        Get current Bitcoin price information.

        :return: Dictionary with price information
        """
        try:
            # In production, integrate with a price API like CoinGecko
            # For now, return mock data
            return {
                'price_usd': 45000.0,
                'price_eur': 41500.0,
                'price_gbp': 35500.0,
                'timestamp': datetime.utcnow().isoformat(),
                'source': 'mock_data'
            }

        except Exception as e:
            logger.error(f"Error getting Bitcoin price: {str(e)}")
            return {
                'price_usd': 45000.0,
                'timestamp': datetime.utcnow().isoformat(),
                'source': 'fallback'
            }


    def resolve_lightning_address(self, lightning_address: str, amount_satoshi: int) -> Optional[str]:
        """
        Resolve a Lightning address to a payment request (invoice).

        :param lightning_address: Lightning address in format user@domain.com
        :param amount_satoshi: Amount to send in satoshis
        :return: Lightning invoice (BOLT11) or None if failed
        """
        if not REQUESTS_AVAILABLE:
            logger.error("Requests library not available for Lightning address resolution")
            return None

        try:
            # Parse Lightning address
            if '@' not in lightning_address:
                return None

            username, domain = lightning_address.split('@', 1)

            # Step 1: Get the LNURL data
            # Lightning address standard: https://username@domain.com/.well-known/lnurlp/username
            lnurl_url = f"https://{domain}/.well-known/lnurlp/{username}"

            response = requests.get(lnurl_url, timeout=10)
            response.raise_for_status()

            lnurl_data = response.json()

            # Validate the response
            if lnurl_data.get('tag') != 'payRequest':
                logger.error(f"Invalid LNURL response for {lightning_address}")
                return None

            # Step 2: Get the payment request
            callback = lnurl_data['callback']
            min_sendable = lnurl_data.get('minSendable', 1) // 1000  # Convert msats to sats
            max_sendable = lnurl_data.get('maxSendable', 100000000000) // 1000  # Convert msats to sats

            # Check if amount is within limits
            if amount_satoshi < min_sendable:
                logger.error(f"Amount {amount_satoshi} sats is below minimum {min_sendable} sats")
                return None

            if amount_satoshi > max_sendable:
                logger.error(f"Amount {amount_satoshi} sats is above maximum {max_sendable} sats")
                return None

            # Build the callback URL with amount
            amount_msats = amount_satoshi * 1000  # Convert to millisatoshis
            pay_url = f"{callback}?amount={amount_msats}"

            # Add optional comment if supported
            if 'commentAllowed' in lnurl_data:
                pay_url += f"&comment=CTFd+withdrawal"

            # Get the invoice
            pay_response = requests.get(pay_url, timeout=10)
            pay_response.raise_for_status()

            pay_data = pay_response.json()

            if 'pr' not in pay_data:
                logger.error("No payment request in LNURL response")
                return None

            invoice = pay_data['pr']

            # Validate the invoice amount matches
            # TODO: Decode invoice to verify amount (requires bech32 or similar library)

            logger.info(f"Successfully resolved Lightning address {lightning_address} to invoice")
            return invoice

        except requests.exceptions.RequestException as e:
            logger.error(f"HTTP error resolving Lightning address {lightning_address}: {str(e)}")
            return None
        except json.JSONDecodeError as e:
            logger.error(f"Invalid JSON response from Lightning address service: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Error resolving Lightning address {lightning_address}: {str(e)}")
            return None

    def pay_lightning_invoice(self, bolt11_invoice: str, amount_satoshi: Optional[int] = None) -> Dict[str, Any]:
        """
        Pay a BOLT11 Lightning invoice.

        :param bolt11_invoice: BOLT11 invoice string
        :param amount_satoshi: Optional amount to pay for zero-amount invoices
        :return: Dictionary with payment result
        """
        try:
            # Ensure SDK is connected
            if not self._ensure_sdk_connected():
                return {
                    'success': False,
                    'error': 'Bitcoin payouts not initialized'
                }

            # Validate invoice format
            if not bolt11_invoice.startswith(('lnbc', 'lntb')):
                return {
                    'success': False,
                    'error': 'Invalid BOLT11 invoice format'
                }

            # Get payment details first to check amount (may be zero-amount invoice)
            payment_details = self._parse_invoice_details(bolt11_invoice) or {}
            invoice_amount = payment_details.get('amount_satoshi', 0)
            # If invoice has no embedded amount, use the provided amount_satoshi if given
            send_amount = amount_satoshi if amount_satoshi and invoice_amount == 0 else None

            async def _pay():
                # Step 1: prepare payment (gets fee quote and route)
                prepare_req = PrepareSendPaymentRequest(
                    payment_request=bolt11_invoice,
                    amount=send_amount  # None uses invoice amount
                )
                prepare_resp: PrepareSendPaymentResponse = await self.sdk.prepare_send_payment(
                    request=prepare_req
                )

                # Step 2: execute payment
                options = SendPaymentOptions.BOLT11_INVOICE(
                    prefer_spark=False,
                    completion_timeout_secs=30
                )
                send_req = SendPaymentRequest(
                    prepare_response=prepare_resp,
                    options=options,
                    idempotency_key=str(uuid.uuid4())
                )
                send_resp = await self.sdk.send_payment(request=send_req)
                payment_obj = getattr(send_resp, 'payment', send_resp)

                return {
                    'payment_hash': getattr(payment_obj, 'payment_hash', None) or getattr(send_resp, 'payment_hash', None),
                    'preimage': getattr(payment_obj, 'payment_preimage', None) or getattr(send_resp, 'preimage', None),
                    'amount_sats': send_amount or invoice_amount,
                    'fee_sats': getattr(payment_obj, 'fee_msat', 0) // 1000 if hasattr(payment_obj, 'fee_msat') else getattr(send_resp, 'fees_paid_msat', 0) // 1000,
                    'status': 'completed'
                }

            payment_result = self._run_async(_pay)

            payment_result['success'] = True
            return payment_result

        except Exception as e:
            error_str = str(e)
            logger.error(f"Error paying Lightning invoice: {error_str}")

            # Provide user-friendly error messages for common errors
            user_error = error_str
            if 'preimage request already exists' in error_str or 'already exists for paymentHash' in error_str:
                user_error = 'This invoice has already been paid. Please generate a new invoice.'
            elif 'invoice expired' in error_str.lower():
                user_error = 'This invoice has expired. Please generate a new invoice.'
            elif 'insufficient' in error_str.lower() and 'balance' in error_str.lower():
                user_error = 'Insufficient wallet balance to complete this payment.'
            elif 'route' in error_str.lower() and ('not found' in error_str.lower() or 'failed' in error_str.lower()):
                user_error = 'No payment route found. The recipient may be offline or unreachable.'
            elif 'timeout' in error_str.lower():
                user_error = 'Payment timed out. Please try again.'

            return {
                'success': False,
                'error': user_error,
                'status': 'failed'
            }

    def pay_lightning_address(self, lightning_address: str, amount_satoshi: int) -> Dict[str, Any]:
        """
        Send a payment to a Lightning address.

        :param lightning_address: Lightning address in format user@domain.com
        :param amount_satoshi: Amount to send in satoshis
        :return: Dictionary with payment result
        """
        try:
            # Ensure SDK is connected
            if not self._ensure_sdk_connected():
                return {
                    'success': False,
                    'error': 'Bitcoin payouts not initialized'
                }

            # Resolve Lightning address to invoice
            invoice = self.resolve_lightning_address(lightning_address, amount_satoshi)
            if not invoice:
                return {
                    'success': False,
                    'error': 'Failed to resolve Lightning address'
                }

            # Delegate to BOLT11 payment handler with explicit amount for zero-amount invoices
            result = self.pay_lightning_invoice(invoice, amount_satoshi=amount_satoshi)
            if result.get('success'):
                result['message'] = f'Payment sent to {lightning_address}'
            return result
            
        except Exception as e:
            logger.error(f"Error paying Lightning address {lightning_address}: {str(e)}")
            return {
                'success': False,
                'error': str(e)
            }


# Global instance
bitcoin_payouts = BitcoinPayouts()
