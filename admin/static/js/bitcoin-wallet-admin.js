/**
 * Bitcoin Wallet Admin Controller
 *
 * Handles all Bitcoin wallet operations for the admin interface including
 * balance management, invoice generation, and payment processing.
 */

class BitcoinWalletAdmin {
    constructor() {
        this.walletInfo = null;
        this.statistics = null;
        this.refreshInterval = null;
        this.csrfToken = null;
        this.isSubmitting = false;  // Guard against duplicate submissions
        this.init();
    }

    async init() {
        console.log('Initializing Bitcoin Wallet Admin...');

        try {
            // Get CSRF token
            this.csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content') ||
                             window.init?.csrfNonce;

            // Initial data load
            await Promise.all([
                this.loadWalletInfo(),
                this.loadStatistics(),
                this.loadRecentTransactions()
            ]);

            // Setup event listeners
            this.setupEventListeners();

            // Start auto-refresh
            this.startAutoRefresh();

            console.log('Bitcoin Wallet Admin initialized successfully');
        } catch (error) {
            console.error('Failed to initialize Bitcoin Wallet Admin:', error);
            this.showError('Failed to initialize wallet interface');
        }
    }

    async loadWalletInfo() {
        try {
            const response = await this.apiCall('/api/v1/bitcoin/admin/wallet/balance');

            if (response.success) {
                this.walletInfo = response.data;
                this.updateWalletDisplay();
            } else {
                console.error('Failed to load wallet info:', response.message);
                this.updateWalletStatus(`SDK Error: ${response.message}`, 'error');
            }
        } catch (error) {
            console.error('Error loading wallet info:', error);
            this.updateWalletStatus(`Error: ${error.message || 'Failed to load wallet'}`, 'error');
        }
    }

    async loadStatistics() {
        try {
            const response = await this.apiCall('/api/v1/bitcoin/admin/stats/overview');

            if (response.success) {
                this.statistics = response.data;
                this.updateStatisticsDisplay();
            }
        } catch (error) {
            console.error('Error loading statistics:', error);
        }
    }

    async loadRecentTransactions(limit = 10) {
        try {
            // Fetch SDK payments only
            const response = await this.apiCall(`/api/v1/bitcoin/admin/wallet/payments?limit=${limit}`);

            if (!response.success) {
                throw new Error(response.message || 'Failed to load payments from SDK');
            }

            const payments = response.data.payments || [];
            this.updateTransactionsTable(payments);
        } catch (error) {
            console.error('Error loading transactions:', error);
            const tbody = document.querySelector('#recent-transactions-table tbody');
            if (tbody) {
                tbody.innerHTML = `<tr><td colspan="6" class="text-center text-danger">Error: ${error.message || 'Failed to load transactions'}</td></tr>`;
            }
        }
    }

    updateWalletDisplay() {
        if (!this.walletInfo) return;

        const satsElement = document.getElementById('balance-sats');
        const walletBalance = this.walletInfo.wallet_balance || {};
        const balanceSats = walletBalance.balance_sats || 0;

        if (satsElement) {
            satsElement.textContent = `${balanceSats.toLocaleString()} sats`;
        }

        this.updateWalletStatus('Wallet connected', 'success');
    }

    updateWalletStatus(message, type = 'info') {
        const statusElement = document.getElementById('wallet-status');
        if (statusElement) {
            statusElement.textContent = message;
            statusElement.className = `text-${type === 'success' ? 'success' : type === 'error' ? 'danger' : 'muted'}`;
        }
    }

    updateStatisticsDisplay() {
        if (!this.statistics) return;

        // this.statistics is already response.data from loadStatistics()
        const userStats = this.statistics.user_stats || {};
        const txStats = this.statistics.transaction_stats || {};

        const totalRewardedSats = txStats.total_rewards_satoshi || Math.round((txStats.total_rewards_btc || 0) * 100000000);
        const totalWithdrawnSats = txStats.total_withdrawn_satoshi || Math.round((txStats.total_withdrawn_btc || 0) * 100000000);

        const elements = {
            'total-users': userStats.total_users_with_balance || 0,
            'total-rewarded': `${totalRewardedSats.toLocaleString()} sats`,
            'total-withdrawn': `${totalWithdrawnSats.toLocaleString()} sats`,
            'pending-count': txStats.pending_withdrawals || 0
        };

        Object.entries(elements).forEach(([id, value]) => {
            const element = document.getElementById(id);
            if (element) {
                element.textContent = value;
            }
        });
    }

    updateTransactionsTable(payments) {
        const tbody = document.querySelector('#recent-transactions-table tbody');
        if (!tbody) return;

        if (!payments || payments.length === 0) {
            tbody.innerHTML = '<tr><td colspan="6" class="text-center text-muted">No transactions found</td></tr>';
            return;
        }

        tbody.innerHTML = payments.map(p => {
            // Parse SDK payment data
            const timestamp = p.timestamp ? new Date(p.timestamp * 1000).toLocaleString() : '-';
            const paymentType = (p.type || '').replace('PaymentType.', '');
            const isReceive = paymentType.toUpperCase().includes('RECEIVE');
            const typeLabel = isReceive ? 'receive' : 'send';
            const typeClass = isReceive ? 'positive' : 'negative';

            // Parse status
            const statusRaw = (p.status || '').replace('PaymentStatus.', '');
            const status = statusRaw.toLowerCase();
            const statusClass = status.includes('completed') ? 'status-confirmed' :
                               status.includes('failed') ? 'status-failed' : 'status-pending';

            const amountSats = p.amount_sats || 0;
            const feeSats = p.fee_sats || 0;

            return `
                <tr>
                    <td>${timestamp}</td>
                    <td>
                        <span class="transaction-type-badge badge bg-${isReceive ? 'success' : 'warning'}">
                            ${typeLabel}
                        </span>
                    </td>
                    <td class="transaction-amount ${typeClass}">
                        ${amountSats.toLocaleString()} sats
                    </td>
                    <td>${p.description || '-'}</td>
                    <td>
                        <span class="status-badge ${statusClass}">
                            ${statusRaw}
                        </span>
                    </td>
                    <td>${feeSats > 0 ? feeSats.toLocaleString() + ' sats' : '-'}</td>
                </tr>
            `;
        }).join('');
    }

    getTypeColor(type) {
        const colors = {
            'funding': 'success',
            'withdrawal': 'danger',
            'fee': 'warning',
            'refund': 'info',
            'adjustment': 'secondary'
        };
        return colors[type] || 'secondary';
    }

    setupEventListeners() {
        // Receive button
        const receiveBtn = document.getElementById('receive-btn');
        if (receiveBtn) {
            receiveBtn.addEventListener('click', () => this.showReceiveModal());
        }

        // Send button
        const sendBtn = document.getElementById('send-btn');
        if (sendBtn) {
            sendBtn.addEventListener('click', () => this.showSendModal());
        }

        // Refresh button
        const refreshBtn = document.getElementById('refresh-btn');
        if (refreshBtn) {
            refreshBtn.addEventListener('click', () => this.refresh());
        }

        // Receive form
        const receiveForm = document.getElementById('receive-form');
        if (receiveForm) {
            receiveForm.addEventListener('submit', (e) => {
                e.preventDefault();
                this.generateInvoice();
            });
        }

        // Send form
        const sendForm = document.getElementById('send-form');
        if (sendForm) {
            sendForm.addEventListener('submit', (e) => {
                e.preventDefault();
                this.sendPayment();
            });
        }

        // Paste invoice button
        const pasteBtn = document.getElementById('paste-invoice');
        if (pasteBtn) {
            pasteBtn.addEventListener('click', async () => {
                try {
                    const text = await navigator.clipboard.readText();
                    const invoiceField = document.getElementById('send-invoice');
                    if (invoiceField) {
                        invoiceField.value = text.trim();
                        this.decodeInvoice(text.trim());
                    }
                } catch (error) {
                    console.error('Failed to paste from clipboard:', error);
                    this.showError('Failed to paste from clipboard');
                }
            });
        }

        // Invoice field input listener - decode on paste/type
        const invoiceField = document.getElementById('send-invoice');
        if (invoiceField) {
            invoiceField.addEventListener('input', (e) => {
                const value = e.target.value.trim();
                if (value) {
                    this.decodeInvoice(value);
                }
            });
        }

        // Copy invoice button
        const copyBtn = document.getElementById('copy-invoice');
        if (copyBtn) {
            copyBtn.addEventListener('click', () => {
                const invoiceField = document.getElementById('invoice-text');
                if (invoiceField) {
                    invoiceField.select();
                    document.execCommand('copy');

                    const originalText = copyBtn.innerHTML;
                    copyBtn.innerHTML = '<i class="fas fa-check"></i> Copied!';
                    setTimeout(() => {
                        copyBtn.innerHTML = originalText;
                    }, 2000);
                }
            });
        }

        // Invoice field change
        // No live decoding endpoint; keep input simple

        // Modal close handlers
        document.querySelectorAll('.modal').forEach(modal => {
            modal.addEventListener('hidden.bs.modal', () => {
                // Reset forms when modals close
                this.resetForms();
            });
        });
    }

    async generateInvoice() {
        const amount = parseInt(document.getElementById('receive-amount').value, 10);
        const description = document.getElementById('receive-description').value;

        if (!amount || amount <= 0) {
            this.showError('Please enter a positive amount in satoshis.');
            return;
        }

        try {
            const response = await this.apiCall('/api/v1/bitcoin/admin/wallet/fund', {
                method: 'POST',
                body: JSON.stringify({
                    method: 'lightning',
                    amount_satoshi: amount,
                    description: description
                })
            });

            if (response.success) {
                this.displayInvoice(response.data);
            } else {
                this.showError(response.message || 'Failed to generate invoice');
            }
        } catch (error) {
            console.error('Error generating invoice:', error);
            this.showError('Failed to generate invoice');
        }
    }

    displayInvoice(data) {
        const resultDiv = document.getElementById('invoice-result');
        const invoiceText = document.getElementById('invoice-text');
        const statusDiv = document.getElementById('invoice-status');

        const bolt11 = data.bolt11_invoice || data.payment_request || data.invoice;

        if (invoiceText) {
            invoiceText.value = bolt11;
        }

        if (statusDiv) {
            statusDiv.textContent = 'Invoice generated. Waiting for payment...';
        }

        // Generate QR code
        if (window.QRCode && bolt11) {
            const qrCanvas = document.getElementById('invoice-qr');
            if (qrCanvas) {
                QRCode.toCanvas(qrCanvas, bolt11, {
                    width: 256,
                    height: 256,
                    margin: 2,
                    color: {
                        dark: '#000000',
                        light: '#FFFFFF'
                    }
                }, (error) => {
                    if (error) {
                        console.error('Error generating QR code:', error);
                    }
                });
            }
        }

        resultDiv.style.display = 'block';

        // Start monitoring for payment
        if (data.transaction_id) {
            this.monitorInvoicePayment(data.transaction_id);
        }
    }

    /**
     * Decode a BOLT11 invoice and extract the amount.
     * BOLT11 format: ln[tb|bc][amount][multiplier]1[data]
     * Multipliers: m=milli (100k sats), u=micro (100 sats), n=nano (0.1 sats), p=pico
     */
    decodeInvoice(invoice) {
        if (!invoice) return;

        const lowerInvoice = invoice.toLowerCase().trim();
        if (!lowerInvoice.startsWith('lnbc') && !lowerInvoice.startsWith('lntb')) {
            return; // Not a valid BOLT11 invoice
        }

        // Extract amount from invoice
        // Format: lnbc[amount][multiplier]1... or lntb[amount][multiplier]1...
        const prefix = lowerInvoice.startsWith('lnbc') ? 'lnbc' : 'lntb';
        const afterPrefix = lowerInvoice.substring(prefix.length);

        // Find the '1' separator that marks the end of the human-readable part
        const separatorIndex = afterPrefix.indexOf('1');
        if (separatorIndex <= 0) return;

        const amountPart = afterPrefix.substring(0, separatorIndex);
        if (!amountPart) return; // Zero-amount invoice

        // Parse amount and multiplier
        const match = amountPart.match(/^(\d+)([munp]?)$/);
        if (!match) return;

        const value = parseInt(match[1], 10);
        const multiplier = match[2] || '';

        let satoshis = 0;
        switch (multiplier) {
            case 'm': // milli-BTC = 0.001 BTC = 100,000 sats
                satoshis = value * 100000;
                break;
            case 'u': // micro-BTC = 0.000001 BTC = 100 sats
                satoshis = value * 100;
                break;
            case 'n': // nano-BTC = 0.000000001 BTC = 0.1 sats
                satoshis = Math.round(value * 0.1);
                break;
            case 'p': // pico-BTC = 0.0001 sats (round up)
                satoshis = Math.ceil(value * 0.0001);
                break;
            default: // No multiplier = BTC
                satoshis = value * 100000000;
                break;
        }

        if (satoshis > 0) {
            const amountField = document.getElementById('send-amount');
            if (amountField) {
                amountField.value = satoshis;
            }
        }
    }

    async sendPayment() {
        // Prevent duplicate submissions
        if (this.isSubmitting) {
            console.log('Payment already in progress, ignoring duplicate submission');
            return;
        }

        const invoice = document.getElementById('send-invoice').value.trim();
        const amount = parseInt(document.getElementById('send-amount').value, 10);
        const description = document.getElementById('send-description').value;

        if (!invoice) {
            this.showError('BOLT11 invoice is required');
            return;
        }
        if (!amount || amount <= 0) {
            this.showError('Please enter a positive amount in satoshis.');
            return;
        }

        // Set submission guard
        this.isSubmitting = true;

        const progressDiv = document.getElementById('send-progress');
        const submitBtn = document.querySelector('#send-form button[type="submit"]');

        if (progressDiv) {
            progressDiv.style.display = 'block';
        }
        if (submitBtn) {
            submitBtn.disabled = true;
        }

        try {
            const response = await this.apiCall('/api/v1/bitcoin/admin/wallet/withdraw', {
                method: 'POST',
                body: JSON.stringify({
                    method: 'lightning',
                    amount_satoshi: amount,
                    recipient_address: invoice,
                    description: description
                })
            });

            if (response.success) {
                this.showSuccess('Payment sent successfully!');
                this.closeModal('send-modal');
                this.refresh();
            } else {
                this.showError(response.message || 'Payment failed');
            }
        } catch (error) {
            console.error('Error sending payment:', error);
            this.showError('Failed to send payment');
        } finally {
            // Reset submission guard
            this.isSubmitting = false;
            if (progressDiv) {
                progressDiv.style.display = 'none';
            }
            if (submitBtn) {
                submitBtn.disabled = false;
            }
        }
    }

    async monitorInvoicePayment(transactionId) {
        // Check payment status every 5 seconds
        const checkStatus = async () => {
            try {
                const response = await this.apiCall(`/api/v1/bitcoin/admin/transactions/${transactionId}`);

                if (response.success) {
                    const status = response.data.status;

                    if (status === 'confirmed') {
                        this.showSuccess('Payment received!');
                        this.refresh();
                        return; // Stop monitoring
                    } else if (status === 'failed') {
                        this.showError('Payment failed or expired');
                        return; // Stop monitoring
                    }
                }

                // Continue monitoring
                setTimeout(checkStatus, 5000);
            } catch (error) {
                console.error('Error checking payment status:', error);
                setTimeout(checkStatus, 10000); // Retry in 10 seconds on error
            }
        };

        // Start monitoring after a short delay
        setTimeout(checkStatus, 5000);
    }

    async refresh() {
        const refreshBtn = document.getElementById('refresh-btn');
        const originalIcon = refreshBtn ? refreshBtn.querySelector('i').className : null;

        // Show loading state
        if (refreshBtn) {
            refreshBtn.querySelector('i').className = 'fas fa-spinner fa-spin';
            refreshBtn.disabled = true;
        }

        try {
            await Promise.all([
                this.loadWalletInfo(),
                this.loadStatistics(),
                this.loadRecentTransactions()
            ]);
        } finally {
            // Restore button state
            if (refreshBtn) {
                refreshBtn.querySelector('i').className = originalIcon;
                refreshBtn.disabled = false;
            }
        }
    }

    startAutoRefresh() {
        // Refresh wallet info every 30 seconds
        this.refreshInterval = setInterval(() => {
            this.refresh();
        }, 30000);
    }

    stopAutoRefresh() {
        if (this.refreshInterval) {
            clearInterval(this.refreshInterval);
            this.refreshInterval = null;
        }
    }

    showReceiveModal() {
        const modal = new bootstrap.Modal(document.getElementById('receive-modal'));
        modal.show();
    }

    showSendModal() {
        const modal = new bootstrap.Modal(document.getElementById('send-modal'));
        modal.show();
    }

    closeModal(modalId) {
        const modal = bootstrap.Modal.getInstance(document.getElementById(modalId));
        if (modal) {
            modal.hide();
        }
    }

    resetForms() {
        // Reset receive form
        const receiveForm = document.getElementById('receive-form');
        if (receiveForm) {
            receiveForm.reset();
            document.getElementById('receive-description').value = 'Platform funding';
        }

        // Reset send form
        const sendForm = document.getElementById('send-form');
        if (sendForm) {
            sendForm.reset();
        }

        // Hide result displays
        document.getElementById('invoice-result').style.display = 'none';
        document.getElementById('send-progress').style.display = 'none';
        document.getElementById('invoice-preview').style.display = 'none';
    }

    showError(message) {
        // Use CTFd's notification system if available
        if (window.ctfd && window.ctfd.notify) {
            window.ctfd.notify(message, 'error');
        } else {
            alert(`Error: ${message}`);
        }
    }

    showSuccess(message) {
        // Use CTFd's notification system if available
        if (window.ctfd && window.ctfd.notify) {
            window.ctfd.notify(message, 'success');
        } else {
            alert(`Success: ${message}`);
        }
    }

    async apiCall(url, options = {}) {
        const defaultOptions = {
            headers: {
                'Content-Type': 'application/json',
                'Accept': 'application/json'
            }
        };

        if (this.csrfToken) {
            defaultOptions.headers['CSRF-Token'] = this.csrfToken;
        }

        const finalOptions = {
            ...defaultOptions,
            ...options,
            headers: {
                ...defaultOptions.headers,
                ...options.headers
            }
        };

        const response = await fetch(url, finalOptions);
        return await response.json();
    }

    // Cleanup on page unload
    destroy() {
        this.stopAutoRefresh();
    }
}

// Initialize when DOM is ready (with guard against double initialization)
document.addEventListener('DOMContentLoaded', () => {
    // Check if we're on the admin page and not already initialized
    if (window.location.pathname.includes('/admin/bitcoin') && !window.bitcoinWalletAdmin) {
        window.bitcoinWalletAdmin = new BitcoinWalletAdmin();

        // Cleanup on page unload
        window.addEventListener('beforeunload', () => {
            if (window.bitcoinWalletAdmin) {
                window.bitcoinWalletAdmin.destroy();
            }
        });
    }
});
