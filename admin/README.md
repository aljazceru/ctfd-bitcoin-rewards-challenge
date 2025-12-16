# Bitcoin Admin Wallet Management

This module provides comprehensive administrative functionality for managing Bitcoin wallet operations in the CTFd Bitcoin challenges plugin.

## Features

### Core Functionality
- **Wallet Funding**: Generate BOLT11 invoices for Lightning funding and record on-chain transactions
- **Wallet Withdrawals**: Send Bitcoin via Lightning (invoices/addresses) and on-chain transactions
- **Transaction Management**: Complete CRUD operations for admin Bitcoin transactions
- **Balance Monitoring**: Real-time wallet balance and user balance tracking
- **Audit Logging**: Comprehensive security audit trail for all operations

### Security Features
- **Rate Limiting**: Configurable per-admin rate limits for funding and withdrawals
- **Input Validation**: Comprehensive validation and sanitization of all inputs
- **Data Encryption**: Encryption of sensitive data (BOLT11 invoices, private keys)
- **Session Management**: Secure admin session validation and timeout handling
- **CSRF Protection**: Cross-site request forgery protection for admin operations
- **Security Audit**: Suspicious activity detection and reporting

### API Endpoints

#### Wallet Operations
- `POST /api/v1/bitcoin/admin/wallet/fund` - Fund the admin wallet
- `POST /api/v1/bitcoin/admin/wallet/withdraw` - Withdraw from admin wallet
- `GET /api/v1/bitcoin/admin/wallet/balance` - Get wallet balance information

#### Transaction Management
- `GET /api/v1/bitcoin/admin/transactions` - List admin transactions with filtering
- `GET /api/v1/bitcoin/admin/transactions/<id>` - Get specific transaction details
- `POST /api/v1/bitcoin/admin/transactions/<id>/confirm` - Manually confirm transaction
- `GET /api/v1/bitcoin/admin/transactions/summary` - Get transaction statistics

#### User Management
- `GET /api/v1/bitcoin/admin/user/balances` - List all user Bitcoin balances
- `GET /api/v1/bitcoin/admin/stats/overview` - Get comprehensive platform statistics

## Security Configuration

The following environment variables control security behavior:

```bash
# Rate limiting (in satoshis)
BITCOIN_ADMIN_MAX_WITHDRAWAL_PER_HOUR=10000000    # 0.1 BTC per hour
BITCOIN_ADMIN_MAX_WITHDRAWAL_PER_DAY=100000000    # 1 BTC per day
BITCOIN_ADMIN_MAX_FUNDING_PER_DAY=1000000000      # 10 BTC per day

# Session management
BITCOIN_ADMIN_SESSION_TIMEOUT=60                  # 60 minutes
BITCOIN_ADMIN_REQUIRE_2FA=true                    # Require 2FA for operations

# Audit and logging
BITCOIN_ADMIN_AUDIT_RETENTION_DAYS=365            # Keep audit logs for 1 year
```

## Database Schema

### BitcoinAdminTransaction Table
Tracks all administrative Bitcoin operations:

```sql
CREATE TABLE bitcoin_admin_transactions (
    id SERIAL PRIMARY KEY,
    admin_user_id INTEGER NOT NULL REFERENCES users(id),
    transaction_type VARCHAR(50) NOT NULL,  -- funding, withdrawal, fee, refund, adjustment
    amount_satoshi BIGINT NOT NULL,
    transaction_hash VARCHAR(255),           -- For on-chain transactions
    lightning_payment_hash VARCHAR(255),     -- For Lightning payments
    bolt11_invoice TEXT,                     -- Encrypted BOLT11 invoice
    recipient_address VARCHAR(255),          -- Destination address
    description TEXT NOT NULL,
    metadata TEXT,                           -- JSON metadata
    status VARCHAR(20) DEFAULT 'pending',    -- pending, confirmed, failed, cancelled
    fee_satoshi INTEGER DEFAULT 0,
    confirmations INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    confirmed_at TIMESTAMP,
    expires_at TIMESTAMP,                    -- For invoice expiration
    error_message TEXT,

    CONSTRAINT check_transaction_type CHECK (transaction_type IN ('funding', 'withdrawal', 'fee', 'refund', 'adjustment')),
    CONSTRAINT check_transaction_status CHECK (status IN ('pending', 'confirmed', 'failed', 'cancelled'))
);
```

## Usage Examples

### Fund Wallet via Lightning
```python
import requests

response = requests.post('/api/v1/bitcoin/admin/wallet/fund', json={
    'method': 'lightning',
    'amount_satoshi': 1000000,  # 0.01 BTC
    'description': 'Monthly wallet funding'
}, headers={
    'Authorization': 'Bearer <admin_token>',
    'CSRF-Token': '<csrf_token>'
})
```

### Withdraw to Bitcoin Address
```python
response = requests.post('/api/v1/bitcoin/admin/wallet/withdraw', json={
    'method': 'onchain',
    'amount_satoshi': 500000,   # 0.005 BTC
    'recipient_address': 'bc1qexample...',
    'description': 'Platform profit withdrawal'
}, headers={
    'Authorization': 'Bearer <admin_token>',
    'CSRF-Token': '<csrf_token>'
})
```

## Security Features

### Rate Limiting
- Hourly and daily limits for withdrawals and funding
- Per-admin tracking with automatic cleanup
- Configurable limits via environment variables

### Input Validation
- Bitcoin address format validation
- BOLT11 invoice validation
- Transaction integrity checking
- Data sanitization to prevent injection attacks

### Data Protection
- Encryption of sensitive data (BOLT11 invoices)
- No logging of private keys or full sensitive data
- Secure session management with timeout
- CSRF protection for all state-changing operations

### Audit Trail
- Comprehensive logging of all admin operations
- Suspicious activity detection and reporting
- IP address and user agent tracking
- Operation details and timestamps

## Error Handling

The module implements comprehensive error handling with:
- Specific error codes and messages
- Security violation logging
- Graceful degradation for Bitcoin service unavailability
- Transaction rollback on critical errors

## Monitoring

### Health Checks
- Bitcoin wallet connectivity status
- Rate limit usage monitoring
- Suspicious activity alerts
- Transaction status monitoring

### Metrics Available
- Total funding amount by period
- Withdrawal patterns and amounts
- Fee payment statistics
- User balance distributions
- Transaction confirmation times

## Integration Points

### With Existing Bitcoin Plugin
- Uses existing `bitcoin_payouts` module for Lightning operations
- Integrates with user balance system
- Extends existing database models
- Compatible with existing authentication system

### With CTFd Core
- Uses CTFd's authentication and authorization
- Integrates with CTFd's logging system
- Follows CTFd's plugin patterns and conventions
- Compatible with CTFd's database migrations

## Development Notes

### Testing
The module includes comprehensive security considerations:
- Input validation testing
- Rate limit enforcement
- Session security testing
- Audit log verification

### Security Best Practices
- Never log sensitive data (private keys, full invoices)
- Always validate inputs on both client and server side
- Use parameterized queries to prevent SQL injection
- Implement proper error handling without information leakage
- Regular security audits and penetration testing

## Migration Notes

The migration file `004_add_admin_transactions.py` creates the necessary database schema. The migration:
- Creates the `bitcoin_admin_transactions` table
- Adds appropriate constraints and indexes
- Maintains data integrity with foreign keys
- Includes performance indexes for common queries