/**
 * Bitcoin Balance Management JavaScript
 *
 * This module handles the front-end functionality for Bitcoin balance
 * management, withdrawals, and reward tracking for users.
 */

(function() {
    'use strict';

    // Bitcoin Balance Manager
    const BitcoinBalanceManager = {
        // Configuration
        config: {
            apiBase: '/api/v1/bitcoin',
            refreshInterval: 30000, // 30 seconds
            satoshiToBTC: 0.00000001
        },

        // Current state
        state: {
            balance: 0,
            rewards: [],
            withdrawals: [],
            isLoading: false,
            btcPrice: 0,
            profileData: {
                totalEarned: 0,
                totalWithdrawn: 0,
                lastWithdrawal: null
            },
            withdrawal: {
                method: 'lightning',
                amount: 0,
                address: '',
                feeTier: 'standard',
                fees: {
                    low: 0,
                    standard: 0,
                    high: 0
                }
            }
        },

        /**
         * Initialize the Bitcoin balance manager
         */
        init: function() {
            this.bindEvents();
            this.loadBalance();
            this.initProfileWidget();
            this.startAutoRefresh();
        },

        /**
         * Bind event handlers
         */
        bindEvents: function() {
            // Withdrawal form submission
            const withdrawalForm = document.getElementById('bitcoin-withdrawal-form');
            if (withdrawalForm) {
                withdrawalForm.addEventListener('submit', this.handleWithdrawal.bind(this));
            }

            // Address validation
            const addressInput = document.getElementById('withdrawal-address');
            if (addressInput) {
                addressInput.addEventListener('input', this.validateAddress.bind(this));
            }

            // Refresh button
            const refreshButton = document.getElementById('refresh-bitcoin-balance');
            if (refreshButton) {
                refreshButton.addEventListener('click', this.loadBalance.bind(this));
            }

            // Profile-specific events
            this.bindProfileEvents();
        },

        /**
         * Load current Bitcoin balance
         */
        loadBalance: function() {
            this.setLoading(true);

            fetch(`${this.config.apiBase}/balance`, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                this.state.balance = data.balance_satoshi || 0;
                this.updateBalanceDisplay();
                this.updateProfileDisplay(); // Also update profile display
                this.loadRewards();
                this.loadWithdrawals();
            })
            .catch(error => {
                console.error('Error loading Bitcoin balance:', error);
                this.showError('Failed to load Bitcoin balance');
            })
            .finally(() => {
                this.setLoading(false);
            });
        },

        /**
         * Load Bitcoin rewards history
         */
        loadRewards: function() {
            fetch(`${this.config.apiBase}/rewards`, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                this.state.rewards = data.rewards || [];
                this.updateRewardsDisplay();
            })
            .catch(error => {
                console.error('Error loading Bitcoin rewards:', error);
            });
        },

        /**
         * Load withdrawal history
         */
        loadWithdrawals: function() {
            fetch(`${this.config.apiBase}/withdrawals`, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                this.state.withdrawals = data.withdrawals || [];
                this.updateWithdrawalsDisplay();
            })
            .catch(error => {
                console.error('Error loading withdrawals:', error);
            });
        },

        /**
         * Handle withdrawal form submission
         */
        handleWithdrawal: function(event) {
            event.preventDefault();

            const amount = parseInt(document.getElementById('withdrawal-amount').value);
            const address = document.getElementById('withdrawal-address').value;

            if (!this.validateWithdrawal(amount, address)) {
                return;
            }

            this.setLoading(true);

            fetch(`${this.config.apiBase}/withdraw`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                },
                body: JSON.stringify({
                    amount_satoshi: amount,
                    withdrawal_address: address
                })
            })
            .then(response => response.json())
            .then(data => {
                if (data.success) {
                    this.showSuccess('Withdrawal request submitted successfully!');
                    this.loadBalance(); // Refresh balance
                    event.target.reset();
                } else {
                    this.showError(data.message || 'Withdrawal failed');
                }
            })
            .catch(error => {
                console.error('Error processing withdrawal:', error);
                this.showError('Failed to process withdrawal request');
            })
            .finally(() => {
                this.setLoading(false);
            });
        },

        /**
         * Validate withdrawal parameters
         */
        validateWithdrawal: function(amount, address) {
            if (amount <= 0) {
                this.showError('Withdrawal amount must be positive');
                return false;
            }

            if (amount > this.state.balance) {
                this.showError('Insufficient balance for withdrawal');
                return false;
            }

            if (!this.isValidBitcoinAddress(address)) {
                this.showError('Invalid Bitcoin address');
                return false;
            }

            return true;
        },

        /**
         * Validate Bitcoin address format
         */
        isValidBitcoinAddress: function(address) {
            if (!address || address.length < 26 || address.length > 90) {
                return false;
            }

            // Basic validation for Bitcoin addresses
            const validPrefixes = ['1', '3', 'bc1'];
            return validPrefixes.some(prefix => address.startsWith(prefix));
        },

        /**
         * Validate address in real-time
         */
        validateAddress: function(event) {
            const address = event.target.value;
            const feedback = document.getElementById('address-feedback');

            if (!address) {
                feedback.textContent = '';
                feedback.className = '';
                return;
            }

            if (this.isValidBitcoinAddress(address)) {
                feedback.textContent = 'Valid Bitcoin address';
                feedback.className = 'form-text text-success';
            } else {
                feedback.textContent = 'Invalid Bitcoin address format';
                feedback.className = 'form-text text-danger';
            }
        },

        /**
         * Update balance display
         */
        updateBalanceDisplay: function() {
            const balanceElement = document.getElementById('bitcoin-balance');
            const btcElement = document.getElementById('bitcoin-balance-btc');

            if (balanceElement) {
                balanceElement.textContent = this.state.balance.toLocaleString();
            }

            if (btcElement) {
                const btcAmount = this.state.balance * this.config.satoshiToBTC;
                btcElement.textContent = btcAmount.toFixed(8);
            }
        },

        /**
         * Update rewards display
         */
        updateRewardsDisplay: function() {
            const rewardsList = document.getElementById('bitcoin-rewards-list');
            if (!rewardsList) return;

            if (this.state.rewards.length === 0) {
                rewardsList.innerHTML = '<p class="text-muted">No Bitcoin rewards yet</p>';
                return;
            }

            const rewardsHTML = this.state.rewards.slice(0, 10).map(reward => `
                <div class="list-group-item">
                    <div class="d-flex w-100 justify-content-between">
                        <h6 class="mb-1">${reward.challenge_name || 'Challenge'}</h6>
                        <small class="text-muted">${new Date(reward.awarded_at).toLocaleDateString()}</small>
                    </div>
                    <p class="mb-1">${reward.amount_satoshi.toLocaleString()} satoshis</p>
                    ${reward.is_paid ? '<span class="badge badge-success">Paid</span>' : '<span class="badge badge-warning">Pending</span>'}
                </div>
            `).join('');

            rewardsList.innerHTML = rewardsHTML;
        },

        /**
         * Update withdrawals display
         */
        updateWithdrawalsDisplay: function() {
            const withdrawalsList = document.getElementById('bitcoin-withdrawals-list');
            if (!withdrawalsList) return;

            if (this.state.withdrawals.length === 0) {
                withdrawalsList.innerHTML = '<p class="text-muted">No withdrawals yet</p>';
                return;
            }

            const withdrawalsHTML = this.state.withdrawals.slice(0, 5).map(withdrawal => `
                <div class="list-group-item">
                    <div class="d-flex w-100 justify-content-between">
                        <h6 class="mb-1">${withdrawal.amount_satoshi.toLocaleString()} satoshis</h6>
                        <small class="text-muted">${new Date(withdrawal.created_at).toLocaleDateString()}</small>
                    </div>
                    <p class="mb-1">To: ${withdrawal.withdrawal_address.substring(0, 10)}...</p>
                    <span class="badge badge-${this.getStatusClass(withdrawal.status)}">${withdrawal.status}</span>
                </div>
            `).join('');

            withdrawalsList.innerHTML = withdrawalsHTML;
        },

        /**
         * Get status badge class
         */
        getStatusClass: function(status) {
            const statusClasses = {
                'pending': 'warning',
                'processing': 'info',
                'completed': 'success',
                'failed': 'danger'
            };
            return statusClasses[status] || 'secondary';
        },

        /**
         * Set loading state
         */
        setLoading: function(isLoading) {
            this.state.isLoading = isLoading;

            const loadingElements = document.querySelectorAll('.bitcoin-loading');
            loadingElements.forEach(element => {
                element.style.display = isLoading ? 'block' : 'none';
            });
        },

        /**
         * Show success message
         */
        showSuccess: function(message) {
            this.showMessage(message, 'success');
        },

        /**
         * Show error message
         */
        showError: function(message) {
            this.showMessage(message, 'danger');
        },

        /**
         * Show message
         */
        showMessage: function(message, type) {
            const alertDiv = document.createElement('div');
            alertDiv.className = `alert alert-${type} alert-dismissible fade show`;
            alertDiv.innerHTML = `
                ${message}
                <button type="button" class="close" data-dismiss="alert">
                    <span>&times;</span>
                </button>
            `;

            const container = document.getElementById('bitcoin-messages');
            if (container) {
                container.appendChild(alertDiv);

                // Auto-remove after 5 seconds
                setTimeout(() => {
                    alertDiv.remove();
                }, 5000);
            }
        },

        /**
         * Start auto refresh
         */
        startAutoRefresh: function() {
            setInterval(() => {
                this.loadBalance();
            }, this.config.refreshInterval);
        },

        /**
         * Initialize profile widget
         */
        initProfileWidget: function() {
            const widget = document.getElementById('bitcoin-profile-widget');
            if (widget) {
                this.loadBTCPrice();
                this.loadProfileData();
                widget.style.display = 'block';
            }
        },

        /**
         * Bind profile-specific events
         */
        bindProfileEvents: function() {
            // Withdraw button
            const withdrawBtn = document.getElementById('withdraw-bitcoin-btn');
            if (withdrawBtn) {
                withdrawBtn.addEventListener('click', this.openWithdrawalModal.bind(this));
            }

            // Withdrawal modal events
            const confirmWithdrawalBtn = document.getElementById('confirm-withdrawal-btn');
            if (confirmWithdrawalBtn) {
                confirmWithdrawalBtn.addEventListener('click', this.processWithdrawal.bind(this));
            }

            const cancelWithdrawalBtn = document.getElementById('cancel-withdrawal-btn');
            if (cancelWithdrawalBtn) {
                cancelWithdrawalBtn.addEventListener('click', this.closeWithdrawalModal.bind(this));
            }

            const copyLnurlBtn = document.getElementById('copy-lnurl-btn');
            if (copyLnurlBtn) {
                copyLnurlBtn.addEventListener('click', this.copyLNURL.bind(this));
            }

            const refreshQrBtn = document.getElementById('refresh-qr-btn');
            if (refreshQrBtn) {
                refreshQrBtn.addEventListener('click', this.refreshQRCode.bind(this));
            }

            const openWalletBtn = document.getElementById('open-wallet-btn');
            if (openWalletBtn) {
                openWalletBtn.addEventListener('click', this.openInWallet.bind(this));
            }

            // Lightning amount events
            const useMaxLightningBtn = document.getElementById('use-max-lightning');
            if (useMaxLightningBtn) {
                useMaxLightningBtn.addEventListener('click', () => this.useMaxAmount('lightning'));
            }

            const lightningAmountInput = document.getElementById('lightning-amount');
            if (lightningAmountInput) {
                lightningAmountInput.addEventListener('input', () => this.updateAmountDisplay('lightning'));
            }

            // On-chain amount events
            const useMaxOnchainBtn = document.getElementById('use-max-onchain');
            if (useMaxOnchainBtn) {
                useMaxOnchainBtn.addEventListener('click', () => this.useMaxAmount('onchain'));
            }

            const onchainAmountInput = document.getElementById('onchain-amount');
            if (onchainAmountInput) {
                onchainAmountInput.addEventListener('input', () => this.updateAmountDisplay('onchain'));
            }

            // Address validation
            const bitcoinAddressInput = document.getElementById('bitcoin-address');
            if (bitcoinAddressInput) {
                bitcoinAddressInput.addEventListener('input', this.validateBitcoinAddressRealtime.bind(this));
                bitcoinAddressInput.addEventListener('blur', this.estimateOnchainFees.bind(this));
            }

            const lightningAddressInput = document.getElementById('lightning-address');
            if (lightningAddressInput) {
                lightningAddressInput.addEventListener('input', this.validateLightningAddress.bind(this));
            }

            // Tab events
            const lightningTab = document.getElementById('lightning-tab');
            const onchainTab = document.getElementById('onchain-tab');

            if (lightningTab) {
                lightningTab.addEventListener('shown.bs.tab', () => this.switchToMethod('lightning'));
            }

            if (onchainTab) {
                onchainTab.addEventListener('shown.bs.tab', () => {
                    this.switchToMethod('onchain');
                    this.estimateOnchainFees();
                });
            }

            // Fee tier selection
            ['low', 'standard', 'high'].forEach(tier => {
                const element = document.getElementById(`fee-${tier}`);
                if (element) {
                    element.addEventListener('click', () => this.selectFeeTier(tier));
                }
            });

            // QR scan buttons
            const scanQRLightning = document.getElementById('scan-qr-lightning');
            if (scanQRLightning) {
                scanQRLightning.addEventListener('click', () => this.showQRScanner('lightning'));
            }

            const scanQROnchain = document.getElementById('scan-qr-onchain');
            if (scanQROnchain) {
                scanQROnchain.addEventListener('click', () => this.showQRScanner('onchain'));
            }
        },

        /**
         * Load current Bitcoin price
         */
        loadBTCPrice: function() {
            fetch(`${this.config.apiBase}/price`, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                this.state.btcPrice = data.price_usd || 0;
                this.updatePriceDisplay();
            })
            .catch(error => {
                console.error('Error loading Bitcoin price:', error);
                // Fallback price
                this.state.btcPrice = 45000; // fallback price
                this.updatePriceDisplay();
            });
        },

        /**
         * Load profile-specific data
         */
        loadProfileData: function() {
            fetch(`${this.config.apiBase}/profile/stats`, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                this.state.profileData = {
                    totalEarned: data.total_earned || 0,
                    totalWithdrawn: data.total_withdrawn || 0,
                    lastWithdrawal: data.last_withdrawal || null
                };
                this.updateProfileDisplay();
            })
            .catch(error => {
                console.error('Error loading profile data:', error);
            });
        },

        /**
         * Format satoshis amount
         */
        formatSatsAmount: function(sats) {
            return sats.toLocaleString();
        },

        /**
         * Convert satoshis to USD
         */
        convertToUSD: function(sats) {
            const btc = sats * this.config.satoshiToBTC;
            return btc * this.state.btcPrice;
        },

        /**
         * Update price display
         */
        updatePriceDisplay: function() {
            const priceDisplay = document.getElementById('bitcoin-price-display');
            if (priceDisplay) {
                priceDisplay.textContent = `1 BTC = $${this.state.btcPrice.toLocaleString()}`;
            }
        },

        /**
         * Update profile display
         */
        updateProfileDisplay: function() {
            // Update balance displays
            const balanceSats = document.getElementById('profile-balance-sats');
            const balanceUSD = document.getElementById('profile-balance-usd');
            const balanceBTC = document.getElementById('profile-balance-btc');

            if (balanceSats) {
                balanceSats.textContent = this.formatSatsAmount(this.state.balance);
            }

            if (balanceUSD && balanceBTC) {
                const usdValue = this.convertToUSD(this.state.balance);
                balanceUSD.textContent = `$${usdValue.toFixed(2)}`;
                balanceBTC.textContent = `${(this.state.balance * this.config.satoshiToBTC).toFixed(8)} BTC`;
            }

            // Update stats
            const totalEarned = document.getElementById('profile-total-earned');
            const totalWithdrawn = document.getElementById('profile-total-withdrawn');
            const lastWithdrawal = document.getElementById('profile-last-withdrawal');

            if (totalEarned) {
                totalEarned.textContent = this.formatSatsAmount(this.state.profileData.totalEarned);
            }

            if (totalWithdrawn) {
                totalWithdrawn.textContent = this.formatSatsAmount(this.state.profileData.totalWithdrawn);
            }

            if (lastWithdrawal) {
                if (this.state.profileData.lastWithdrawal) {
                    const date = new Date(this.state.profileData.lastWithdrawal);
                    lastWithdrawal.textContent = date.toLocaleDateString();
                } else {
                    lastWithdrawal.textContent = 'Never';
                }
            }

            // Enable/disable withdraw button
            const withdrawBtn = document.getElementById('withdraw-bitcoin-btn');
            if (withdrawBtn) {
                withdrawBtn.disabled = this.state.balance < 1000; // minimum withdrawal
            }
        },

        /**
         * Open withdrawal modal
         */
        openWithdrawalModal: function() {
            if (this.state.balance < 1000) {
                this.showError('Insufficient balance for withdrawal (minimum 1,000 sats)');
                return;
            }

            // Reset modal state
            this.resetWithdrawalModal();

            // Set initial amounts for both methods
            this.useMaxAmount('lightning');
            this.useMaxAmount('onchain');

            // Show modal using Alpine.js global function
            if (typeof window.showBitcoinWithdrawalModal === 'function') {
                window.showBitcoinWithdrawalModal();
            }

            // Initialize fee estimation for on-chain
            setTimeout(() => {
                this.estimateOnchainFees();
            }, 500);
        },

        /**
         * Reset withdrawal modal state
         */
        resetWithdrawalModal: function() {
            // Reset withdrawal state
            this.state.withdrawal = {
                method: 'lightning',
                amount: 0,
                address: '',
                feeTier: 'standard',
                fees: { low: 0, standard: 0, high: 0 }
            };

            // Show tab content, hide QR and status sections
            const qrSection = document.getElementById('qr-section');
            const statusSection = document.getElementById('withdrawal-status');
            const confirmBtn = document.getElementById('confirm-withdrawal-btn');
            const closeBtn = document.getElementById('close-withdrawal-btn');

            if (qrSection) qrSection.classList.add('hidden');
            if (statusSection) statusSection.classList.add('hidden');
            if (confirmBtn) confirmBtn.classList.remove('hidden');
            if (closeBtn) closeBtn.classList.add('hidden');

            // Clear form inputs and validation states
            const lightningAddress = document.getElementById('lightning-address');
            const bitcoinAddress = document.getElementById('bitcoin-address');

            if (lightningAddress) {
                lightningAddress.value = '';
                lightningAddress.classList.remove('is-valid', 'is-invalid');
            }
            if (bitcoinAddress) {
                bitcoinAddress.value = '';
                bitcoinAddress.classList.remove('is-valid', 'is-invalid');
            }

            // Clear validation feedback
            const feedback = document.getElementById('address-validation-feedback');
            if (feedback) feedback.innerHTML = '';

            // Reset to Lightning tab
            const lightningTab = document.getElementById('lightning-tab');
            if (lightningTab && !lightningTab.classList.contains('active')) {
                const tab = new bootstrap.Tab(lightningTab);
                tab.show();
            }

            // Hide minimum warning
            const minWarning = document.getElementById('minimum-warning');
            if (minWarning) minWarning.style.display = 'none';
        },

        /**
         * Toggle withdrawal method
         */
        toggleWithdrawalMethod: function() {
            const lightningSection = document.getElementById('lightning-section');
            const onchainSection = document.getElementById('onchain-section');
            const selectedMethod = document.querySelector('input[name="withdrawal-method"]:checked').value;

            if (selectedMethod === 'lightning') {
                if (lightningSection) lightningSection.classList.remove('hidden');
                if (onchainSection) onchainSection.classList.add('hidden');
            } else {
                if (lightningSection) lightningSection.classList.add('hidden');
                if (onchainSection) onchainSection.classList.remove('hidden');
            }
        },

        /**
         * Process withdrawal
         */
        processWithdrawal: function() {
            const method = this.state.withdrawal.method;
            let amount = this.state.withdrawal.amount;
            let address = '';

            // Get address based on method
            if (method === 'lightning') {
                address = document.getElementById('lightning-address').value;
            } else {
                address = document.getElementById('bitcoin-address').value;
            }

            // Validate inputs
            if (!this.validateWithdrawalInputs(method, amount, address)) {
                return;
            }

            // Set loading state on button
            const confirmBtn = document.getElementById('confirm-withdrawal-btn');
            const btnText = document.getElementById('confirm-btn-text');
            if (confirmBtn) {
                confirmBtn.classList.add('btn-loading');
                btnText.textContent = 'Processing...';
            }

            this.setLoading(true);

            const endpoint = method === 'lightning' ? '/withdraw/lnurl' : '/withdraw/onchain';
            const requestBody = {
                amount_satoshi: amount,
                withdrawal_address: address
            };

            // Add fee tier for on-chain withdrawals
            if (method === 'onchain') {
                requestBody.fee_tier = this.state.withdrawal.feeTier;
            }

            fetch(`${this.config.apiBase}${endpoint}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                },
                body: JSON.stringify(requestBody)
            })
            .then(response => response.json())
            .then(data => {
                if (data.success) {
                    if (method === 'lightning' && data.lnurl) {
                        this.showLNURLQR(data.lnurl, data.withdrawal_id, amount);
                    } else if (method === 'onchain' && data.transaction_id) {
                        this.showOnchainSuccess(data, amount);
                    } else {
                        this.showWithdrawalSuccess('Withdrawal request submitted successfully!');
                    }
                } else {
                    this.showWithdrawalError(data.message || 'Withdrawal failed', data.errors || []);
                }
            })
            .catch(error => {
                console.error('Error processing withdrawal:', error);
                this.showWithdrawalError('Failed to process withdrawal request. Please try again.');
            })
            .finally(() => {
                this.setLoading(false);
                if (confirmBtn) {
                    confirmBtn.classList.remove('btn-loading');
                    btnText.textContent = 'Create Withdrawal';
                }
            });
        },

        /**
         * Validate withdrawal inputs
         */
        validateWithdrawalInputs: function(method, amount, address) {
            // Check minimum balance
            if (this.state.balance < 1000) {
                this.showWithdrawalError('Insufficient balance for withdrawal (minimum 1,000 sats)');
                return false;
            }

            // Check amount
            if (!amount || amount < 1000) {
                this.showWithdrawalError('Minimum withdrawal amount is 1,000 satoshis');
                return false;
            }

            if (amount > this.state.balance) {
                this.showWithdrawalError('Insufficient balance for this withdrawal amount');
                return false;
            }

            if (amount > 100000000) { // 1 BTC
                this.showWithdrawalError('Maximum withdrawal amount is 1 BTC (100,000,000 satoshis)');
                return false;
            }

            // Check address
            if (!address) {
                const field = method === 'lightning' ? 'Lightning address' : 'Bitcoin address';
                this.showWithdrawalError(`Please enter a ${field}`);
                return false;
            }

            // Method-specific validation
            if (method === 'lightning') {
                const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
                const lnurlRegex = /^(lnurl|lightning):/i;

                if (!emailRegex.test(address) && !lnurlRegex.test(address)) {
                    this.showWithdrawalError('Invalid Lightning address format. Use format: user@wallet.com');
                    return false;
                }
            } else {
                const validation = this.validateBitcoinAddress(address);
                if (!validation.valid) {
                    this.showWithdrawalError(`Invalid Bitcoin address: ${validation.error}`);
                    return false;
                }
            }

            return true;
        },

        /**
         * Show LNURL QR code
         */
        showLNURLQR: function(lnurl, withdrawalId, amount) {
            const qrContainer = document.getElementById('withdrawal-qr-code');

            // Generate QR code (using a simple QR code library or API)
            const qrUrl = `https://api.qrserver.com/v1/create-qr-code/?size=256x256&data=${encodeURIComponent(lnurl)}`;
            qrContainer.innerHTML = `<img src="${qrUrl}" alt="LNURL QR Code" class="img-fluid" />`;

            // Update QR section details
            document.getElementById('qr-amount').textContent = this.formatSatsAmount(amount);
            document.getElementById('qr-usd-value').textContent = this.convertToUSD(amount).toFixed(2);

            // Store withdrawal ID and LNURL for monitoring
            qrContainer.dataset.withdrawalId = withdrawalId;
            qrContainer.dataset.lnurl = lnurl;

            // Show QR section, hide tab content
            const tabContent = document.getElementById('withdrawal-tab-content');
            const qrSection = document.getElementById('qr-section');
            const confirmBtn = document.getElementById('confirm-withdrawal-btn');

            if (tabContent) tabContent.style.display = 'none';
            if (qrSection) qrSection.classList.remove('hidden');
            if (confirmBtn) confirmBtn.classList.add('hidden');

            // Start expiration countdown
            this.startExpirationCountdown(300); // 5 minutes

            // Start monitoring withdrawal status
            this.startWithdrawalMonitoring(withdrawalId);
        },

        /**
         * Show on-chain success
         */
        showOnchainSuccess: function(data, amount) {
            const statusSection = document.getElementById('withdrawal-status');
            const statusIcon = document.getElementById('status-icon');
            const statusTitle = document.getElementById('status-title');
            const statusMessage = document.getElementById('status-message');
            const transactionDetails = document.getElementById('transaction-details');
            const transactionInfo = document.getElementById('transaction-info');

            // Hide tab content
            const tabContent = document.getElementById('withdrawal-tab-content');
            if (tabContent) tabContent.style.display = 'none';

            if (statusSection) {
                statusSection.classList.remove('hidden');
                if (statusIcon) statusIcon.innerHTML = '<i class="fas fa-check-circle fa-3x text-success"></i>';
                if (statusTitle) statusTitle.textContent = 'Withdrawal Initiated!';
                if (statusMessage) statusMessage.textContent = `Your Bitcoin withdrawal of ${this.formatSatsAmount(amount)} sats has been initiated.`;
            }

            // Show transaction details
            if (transactionDetails && transactionInfo && data.transaction_id) {
                transactionDetails.style.display = 'block';
                transactionInfo.innerHTML = `
                    <div class="row">
                        <div class="col-6"><strong>Transaction ID:</strong></div>
                        <div class="col-6"><code>${data.transaction_id}</code></div>
                    </div>
                    <div class="row">
                        <div class="col-6"><strong>Amount:</strong></div>
                        <div class="col-6">${this.formatSatsAmount(amount)} sats</div>
                    </div>
                    <div class="row">
                        <div class="col-6"><strong>Fee:</strong></div>
                        <div class="col-6">${this.formatSatsAmount(data.fee_satoshi || 0)} sats</div>
                    </div>
                    <div class="row">
                        <div class="col-6"><strong>Estimated Time:</strong></div>
                        <div class="col-6">${data.estimated_confirmation || '30-60 minutes'}</div>
                    </div>
                `;
            }

            // Show close button
            const closeBtn = document.getElementById('close-withdrawal-btn');
            if (closeBtn) closeBtn.classList.remove('hidden');

            // Refresh balance
            this.loadBalance();
        },

        /**
         * Start expiration countdown
         */
        startExpirationCountdown: function(seconds) {
            const countdownEl = document.getElementById('expiration-countdown');
            let timeLeft = seconds;

            const updateCountdown = () => {
                const minutes = Math.floor(timeLeft / 60);
                const secs = timeLeft % 60;
                countdownEl.textContent = `${minutes}:${secs.toString().padStart(2, '0')}`;

                timeLeft--;

                if (timeLeft < 0) {
                    clearInterval(this.countdownInterval);
                    this.showWithdrawalError('Withdrawal link expired');
                }
            };

            updateCountdown();
            this.countdownInterval = setInterval(updateCountdown, 1000);
        },

        /**
         * Start withdrawal status monitoring
         */
        startWithdrawalMonitoring: function(withdrawalId) {
            this.monitoringInterval = setInterval(() => {
                this.checkWithdrawalStatus(withdrawalId);
            }, 5000); // Check every 5 seconds
        },

        /**
         * Check withdrawal status
         */
        checkWithdrawalStatus: function(withdrawalId) {
            fetch(`${this.config.apiBase}/withdrawal/${withdrawalId}/status`, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                if (data.success) {
                    if (data.status === 'completed') {
                        this.showWithdrawalSuccess('Bitcoin claimed successfully!');
                        this.stopWithdrawalMonitoring();
                        this.loadBalance(); // Refresh balance
                    } else if (data.status === 'failed') {
                        this.showWithdrawalError('Withdrawal failed');
                        this.stopWithdrawalMonitoring();
                    }
                }
            })
            .catch(error => {
                console.error('Error checking withdrawal status:', error);
            });
        },

        /**
         * Stop withdrawal monitoring
         */
        stopWithdrawalMonitoring: function() {
            if (this.monitoringInterval) {
                clearInterval(this.monitoringInterval);
            }
            if (this.countdownInterval) {
                clearInterval(this.countdownInterval);
            }
        },

        /**
         * Copy LNURL to clipboard
         */
        copyLNURL: function() {
            const qrImg = document.querySelector('#withdrawal-qr-code img');
            if (qrImg) {
                const lnurl = decodeURIComponent(qrImg.src.split('data=')[1]);
                navigator.clipboard.writeText(lnurl).then(() => {
                    this.showSuccess('LNURL copied to clipboard!');
                });
            }
        },

        /**
         * Refresh QR code
         */
        refreshQRCode: function() {
            const qrContainer = document.getElementById('withdrawal-qr-code');
            const withdrawalId = qrContainer.dataset.withdrawalId;

            if (withdrawalId) {
                this.stopWithdrawalMonitoring();
                // Create new withdrawal
                this.processWithdrawal();
            }
        },

        /**
         * Show withdrawal success
         */
        showWithdrawalSuccess: function(message) {
            const statusSection = document.getElementById('withdrawal-status');
            const statusIcon = document.getElementById('status-icon');
            const statusTitle = document.getElementById('status-title');
            const statusMessage = document.getElementById('status-message');
            const tabContent = document.getElementById('withdrawal-tab-content');
            const qrSection = document.getElementById('qr-section');
            const closeBtn = document.getElementById('close-withdrawal-btn');
            const confirmBtn = document.getElementById('confirm-withdrawal-btn');

            // Hide all content sections
            if (tabContent) tabContent.style.display = 'none';
            if (qrSection) qrSection.classList.add('hidden');
            if (confirmBtn) confirmBtn.classList.add('hidden');

            // Show success status
            if (statusSection) {
                statusSection.classList.remove('hidden');
                if (statusIcon) statusIcon.innerHTML = '<i class="fas fa-check-circle fa-3x text-success"></i>';
                if (statusTitle) statusTitle.textContent = 'Success!';
                if (statusMessage) statusMessage.textContent = message;
            }

            if (closeBtn) closeBtn.classList.remove('hidden');

            // Refresh balance
            this.loadBalance();
        },

        /**
         * Show withdrawal error
         */
        showWithdrawalError: function(message, errors = []) {
            const statusSection = document.getElementById('withdrawal-status');
            const statusIcon = document.getElementById('status-icon');
            const statusTitle = document.getElementById('status-title');
            const statusMessage = document.getElementById('status-message');
            const errorDetails = document.getElementById('error-details');
            const errorInfo = document.getElementById('error-info');
            const statusActions = document.getElementById('status-actions');
            const tabContent = document.getElementById('withdrawal-tab-content');
            const qrSection = document.getElementById('qr-section');
            const closeBtn = document.getElementById('close-withdrawal-btn');
            const confirmBtn = document.getElementById('confirm-withdrawal-btn');

            // Hide content sections but keep tab content for retry
            if (qrSection) qrSection.classList.add('hidden');
            if (confirmBtn) confirmBtn.classList.add('hidden');

            // Show error status
            if (statusSection) {
                statusSection.classList.remove('hidden');
                if (statusIcon) statusIcon.innerHTML = '<i class="fas fa-exclamation-circle fa-3x text-danger"></i>';
                if (statusTitle) statusTitle.textContent = 'Withdrawal Failed';
                if (statusMessage) statusMessage.textContent = message;
            }

            // Show error details if available
            if (errorDetails && errorInfo && errors.length > 0) {
                errorDetails.style.display = 'block';
                errorInfo.innerHTML = errors.map(error => `<div class="mb-1">• ${error}</div>`).join('');
            }

            // Show retry option
            if (statusActions) {
                statusActions.innerHTML = `
                    <button class="btn btn-warning me-2" onclick="BitcoinBalanceManager.retryWithdrawal()">
                        <i class="fas fa-redo me-2"></i>Try Again
                    </button>
                    <button class="btn btn-secondary" onclick="BitcoinBalanceManager.closeWithdrawalModal()">
                        <i class="fas fa-times me-2"></i>Close
                    </button>
                `;
            }

            if (closeBtn) closeBtn.classList.remove('hidden');

            this.stopWithdrawalMonitoring();
        },

        /**
         * Retry withdrawal
         */
        retryWithdrawal: function() {
            // Reset modal to initial state
            this.resetWithdrawalModal();
        },

        /**
         * Close withdrawal modal
         */
        closeWithdrawalModal: function() {
            this.stopWithdrawalMonitoring();
            if (typeof window.showBitcoinWithdrawalModal === 'function') {
                const modal = document.querySelector('[x-data*="show"]');
                if (modal && modal.__x) {
                    modal.__x.$data.show = false;
                }
            }
        },

        /**
         * Switch withdrawal method
         */
        switchToMethod: function(method) {
            this.state.withdrawal.method = method;
            this.resetWithdrawalModal();
            this.updateAmountDisplay(method);
        },

        /**
         * Use maximum available amount
         */
        useMaxAmount: function(method) {
            const maxAmount = Math.min(this.state.balance, 100000000); // 1 BTC max
            const amountInput = document.getElementById(`${method}-amount`);

            if (amountInput) {
                amountInput.value = maxAmount;
                this.state.withdrawal.amount = maxAmount;
                this.updateAmountDisplay(method);
            }
        },

        /**
         * Update amount display
         */
        updateAmountDisplay: function(method) {
            const amountInput = document.getElementById(`${method}-amount`);
            const usdValue = document.getElementById(`${method}-usd-value`);
            const minWarning = document.getElementById('minimum-warning');

            if (amountInput) {
                let amount = parseInt(amountInput.value) || 0;

                // Validate amount range
                if (amount < 1000) {
                    amount = 1000;
                    amountInput.value = 1000;
                } else if (amount > this.state.balance) {
                    amount = this.state.balance;
                    amountInput.value = this.state.balance;
                }

                this.state.withdrawal.amount = amount;

                // Update USD display
                if (usdValue) {
                    usdValue.textContent = this.convertToUSD(amount).toFixed(2);
                }

                // Show/hide minimum warning
                if (minWarning && amount < 1000) {
                    minWarning.style.display = 'block';
                } else if (minWarning) {
                    minWarning.style.display = 'none';
                }
            }
        },

        /**
         * Validate Bitcoin address in real-time
         */
        validateBitcoinAddressRealtime: function(event) {
            const address = event.target.value;
            const feedback = document.getElementById('address-validation-feedback');

            if (!address) {
                feedback.innerHTML = '';
                return;
            }

            const validation = this.validateBitcoinAddress(address);
            if (validation.valid) {
                feedback.innerHTML = `<span class="text-success"><i class="fas fa-check"></i> Valid ${validation.type} address</span>`;
                event.target.classList.remove('is-invalid');
                event.target.classList.add('is-valid');
            } else {
                feedback.innerHTML = `<span class="text-danger"><i class="fas fa-times"></i> ${validation.error}</span>`;
                event.target.classList.remove('is-valid');
                event.target.classList.add('is-invalid');
            }
        },

        /**
         * Enhanced Bitcoin address validation
         */
        validateBitcoinAddress: function(address) {
            if (!address || address.length < 26 || address.length > 90) {
                return { valid: false, error: 'Invalid address length' };
            }

            // P2PKH (Legacy)
            if (address.startsWith('1') && address.length >= 26 && address.length <= 35) {
                const base58Regex = /^[1-9A-HJ-NP-Za-km-z]+$/;
                return { valid: base58Regex.test(address), type: 'P2PKH (Legacy)' };
            }

            // P2SH (Segwit)
            if (address.startsWith('3') && address.length >= 26 && address.length <= 35) {
                const base58Regex = /^[1-9A-HJ-NP-Za-km-z]+$/;
                return { valid: base58Regex.test(address), type: 'P2SH (Segwit)' };
            }

            // Bech32 (Native Segwit)
            if (address.startsWith('bc1')) {
                const bech32Regex = /^bc1[ac-hj-np-z02-9]{8,87}$/;
                return { valid: bech32Regex.test(address), type: 'Bech32 (Native Segwit)' };
            }

            return { valid: false, error: 'Invalid Bitcoin address format' };
        },

        /**
         * Validate Lightning address
         */
        validateLightningAddress: function(event) {
            const address = event.target.value;

            if (!address) {
                return;
            }

            // Lightning address validation (user@domain.com)
            const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
            const lnurlRegex = /^(lnurl|lightning):/i;

            if (emailRegex.test(address) || lnurlRegex.test(address)) {
                event.target.classList.remove('is-invalid');
                event.target.classList.add('is-valid');
            } else {
                event.target.classList.remove('is-valid');
                event.target.classList.add('is-invalid');
            }
        },

        /**
         * Estimate on-chain fees
         */
        estimateOnchainFees: function() {
            const address = document.getElementById('bitcoin-address').value;
            const amount = this.state.withdrawal.amount;

            if (!address || !amount || this.state.withdrawal.method !== 'onchain') {
                return;
            }

            this.setLoading(true);

            fetch(`${this.config.apiBase}/withdraw/onchain/estimate`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': getCSRFToken()
                },
                body: JSON.stringify({
                    withdrawal_address: address,
                    amount_satoshi: amount
                })
            })
            .then(response => response.json())
            .then(data => {
                if (data.success && data.fee_estimates) {
                    this.state.withdrawal.fees = data.fee_estimates;
                    this.updateFeeDisplay();
                }
            })
            .catch(error => {
                console.error('Error estimating fees:', error);
                // Use fallback estimates
                this.state.withdrawal.fees = {
                    low: amount * 0.001,  // 0.1%
                    standard: amount * 0.002,  // 0.2%
                    high: amount * 0.003  // 0.3%
                };
                this.updateFeeDisplay();
            })
            .finally(() => {
                this.setLoading(false);
            });
        },

        /**
         * Update fee display
         */
        updateFeeDisplay: function() {
            const fees = this.state.withdrawal.fees;

            ['low', 'standard', 'high'].forEach(tier => {
                const element = document.getElementById(`fee-${tier}`);
                if (element && fees[tier]) {
                    element.textContent = `${fees[tier].toLocaleString()} sats`;
                }
            });

            // Select standard tier by default
            this.selectFeeTier('standard');
        },

        /**
         * Select fee tier
         */
        selectFeeTier: function(tier) {
            this.state.withdrawal.feeTier = tier;

            // Update visual selection
            ['low', 'standard', 'high'].forEach(t => {
                const element = document.getElementById(`fee-${t}`);
                if (element) {
                    const parent = element.closest('.col-4').querySelector('.border');
                    if (t === tier) {
                        parent.classList.add('selected');
                    } else {
                        parent.classList.remove('selected');
                    }
                }
            });

            document.getElementById('selected-fee-tier').value = tier;
        },

        /**
         * Show QR scanner (placeholder)
         */
        showQRScanner: function(method) {
            // This would integrate with a QR code scanning library
            // For now, show a message
            this.showInfo('QR code scanning would be implemented here with a library like qr-scanner or html5-qrcode');
        },

        /**
         * Open in wallet app
         */
        openInWallet: function() {
            const qrImg = document.querySelector('#withdrawal-qr-code img');
            if (qrImg) {
                const lnurl = decodeURIComponent(qrImg.src.split('data=')[1]);

                // Try to open in wallet app
                window.location.href = lnurl;

                // Fallback: show instructions
                setTimeout(() => {
                    this.showInfo('If your wallet app did not open automatically, please scan the QR code with your Lightning wallet app.');
                }, 1000);
            }
        },

        /**
         * Show info message
         */
        showInfo: function(message) {
            this.showMessage(message, 'info');
        }
    };

    // Helper function to get CSRF token
    function getCSRFToken() {
        // Use CTFd's window.init.csrfNonce if available
        if (window.init && window.init.csrfNonce) {
            return window.init.csrfNonce;
        }
        // Fallback to meta tag method
        const token = document.querySelector('meta[name="csrf-token"]');
        return token ? token.getAttribute('content') : '';
    }

    // Initialize when DOM is ready
    document.addEventListener('DOMContentLoaded', function() {
        // Initialize for both regular balance sections and profile pages
        if (document.querySelector('.bitcoin-balance-section') ||
            document.querySelector('.bitcoin-profile-section')) {
            BitcoinBalanceManager.init();
        }
    });

    // Export for global access
    window.BitcoinBalanceManager = BitcoinBalanceManager;

})();