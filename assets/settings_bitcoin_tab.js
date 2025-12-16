/**
 * Bitcoin Settings Tab Injector
 *
 * Injects Bitcoin functionality into the settings page
 */

(function() {
    'use strict';

    let isInjected = false;

    function injectBitcoinTab() {
        if (isInjected) return;

        // Check if we're on the settings page
        if (!window.location.pathname.includes('/settings')) {
            return;
        }

        // Find the navigation pills
        const navPills = document.querySelector('.nav-pills[role="tablist"]');
        if (!navPills) {
            // Try again after a delay
            setTimeout(injectBitcoinTab, 500);
            return;
        }

        // Check if Bitcoin tab already exists
        if (document.getElementById('settings-bitcoin-tab')) {
            isInjected = true;
            return;
        }

        // Create Bitcoin tab
        const bitcoinTab = document.createElement('button');
        bitcoinTab.className = 'nav-link';
        bitcoinTab.id = 'settings-bitcoin-tab';
        bitcoinTab.setAttribute('data-bs-toggle', 'pill');
        bitcoinTab.setAttribute('data-bs-target', '#bitcoin');
        bitcoinTab.setAttribute('role', 'tab');
        bitcoinTab.setAttribute('aria-controls', 'bitcoin');
        bitcoinTab.innerHTML = '<i class="fab fa-bitcoin"></i> Bitcoin';

        // Add click handler
        bitcoinTab.addEventListener('click', function() {
            // Load Bitcoin content if not already loaded
            if (!document.getElementById('bitcoin').innerHTML.includes('bitcoin-profile-widget')) {
                loadBitcoinContent();
            }
        });

        // Add tab to navigation
        navPills.appendChild(bitcoinTab);

        // Find the tab content container
        const tabContent = document.querySelector('#v-pills-tabContent');
        if (tabContent) {
            // Create Bitcoin tab content
            const bitcoinPane = document.createElement('div');
            bitcoinPane.className = 'tab-pane fade';
            bitcoinPane.id = 'bitcoin';
            bitcoinPane.setAttribute('role', 'tabpanel');
            bitcoinPane.setAttribute('aria-labelledby', 'settings-bitcoin-tab');

            // Set initial loading state
            bitcoinPane.innerHTML = `
                <div class="text-center py-5">
                    <div class="spinner-border text-warning" role="status">
                        <span class="visually-hidden">Loading...</span>
                    </div>
                    <p class="mt-2">Loading Bitcoin rewards...</p>
                </div>
            `;

            // Add Bitcoin tab content
            tabContent.appendChild(bitcoinPane);

            // Auto-load Bitcoin content when tab is first shown
            const observer = new MutationObserver(function(mutations) {
                mutations.forEach(function(mutation) {
                    if (mutation.target.classList.contains('show') &&
                        mutation.target.id === 'bitcoin' &&
                        !bitcoinPane.innerHTML.includes('bitcoin-profile-widget')) {
                        loadBitcoinContent();
                    }
                });
            });

            observer.observe(bitcoinPane, {
                attributes: true,
                attributeFilter: ['class']
            });
        }

        isInjected = true;
        console.log('Bitcoin tab injected successfully');
    }

    function loadBitcoinContent() {
        const bitcoinPane = document.getElementById('bitcoin');
        if (!bitcoinPane) return;

        // Show loading state
        bitcoinPane.innerHTML = `
            <div class="row">
                <div class="col-12">
                    <div class="text-center py-5">
                        <div class="spinner-border text-warning" role="status">
                            <span class="visually-hidden">Loading...</span>
                        </div>
                        <p class="mt-2">Loading Bitcoin rewards...</p>
                    </div>
                </div>
            </div>
        `;

        // Check if Bitcoin plugin is enabled and get balance
        fetch('/api/v1/bitcoin/balance', {
            method: 'GET',
            headers: {
                'Content-Type': 'application/json'
            }
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                displayBitcoinContent(data.data);
            } else {
                showError('Unable to load Bitcoin rewards. Please ensure you have solved at least one Bitcoin challenge.');
            }
        })
        .catch(error => {
            console.error('Error loading Bitcoin balance:', error);
            showError('Failed to load Bitcoin rewards. Please try again later.');
        });
    }

    function displayBitcoinContent(balanceData) {
        const bitcoinPane = document.getElementById('bitcoin');
        if (!bitcoinPane) return;

        bitcoinPane.innerHTML = `
            <div class="row">
                <div class="col-12">
                    <!-- Bitcoin Balance Widget -->
                    <div class="card mb-4">
                        <div class="card-header">
                            <h5 class="mb-0 d-flex align-items-center">
                                <i class="fab fa-bitcoin me-2"></i>
                                ⚡ Bitcoin Rewards
                                ${balanceData.service_unavailable ? '<span class="badge bg-warning ms-auto">Service Unavailable</span>' : ''}
                            </h5>
                        </div>
                        <div class="card-body">
                            ${balanceData.service_unavailable ? `
                                <!-- Service Unavailable Message -->
                                <div class="alert alert-warning mb-3" role="alert">
                                    <i class="fas fa-exclamation-triangle me-2"></i>
                                    Bitcoin withdrawals are currently unavailable. The Lightning payment service is not properly configured.
                                </div>
                            ` : ''}
                            <!-- Balance Display Section -->
                            <div class="row text-center mb-3">
                                <div class="col-md-4">
                                    <div class="p-3 border rounded">
                                        <h6 class="text-muted mb-1">Available Balance</h6>
                                        <h4 class="text-success mb-0" id="profile-balance-sats">${balanceData.balance_satoshi.toLocaleString()}</h4>
                                        <small class="text-muted">satoshis</small>
                                    </div>
                                </div>
                                <div class="col-md-4">
                                    <div class="p-3 border rounded">
                                        <h6 class="text-muted mb-1">USD Value</h6>
                                        <h4 class="text-primary mb-0" id="profile-balance-usd">$${(balanceData.balance_satoshi * 0.00045).toFixed(2)}</h4>
                                        <small class="text-muted" id="profile-balance-btc">${(balanceData.balance_satoshi / 100000000).toFixed(8)} BTC</small>
                                    </div>
                                </div>
                                <div class="col-md-4">
                                    <div class="p-3 border rounded">
                                        <h6 class="text-muted mb-1">Total Earned</h6>
                                        <h4 class="text-info mb-0" id="profile-total-earned">${(balanceData.total_earned || balanceData.balance_satoshi).toLocaleString()}</h4>
                                        <small class="text-muted">lifetime satoshis</small>
                                    </div>
                                </div>
                            </div>

                            <!-- Lightning Address Settings -->
                            <div class="row mb-3">
                                <div class="col-md-6">
                                    <label for="saved-lightning-address" class="form-label">
                                        <i class="fas fa-bolt me-1" style="color: #f7931a;"></i>Your Lightning Address
                                    </label>
                                    <div class="input-group">
                                        <input type="text" class="form-control" id="saved-lightning-address"
                                               placeholder="you@getalby.com" value="${balanceData.lightning_address || ''}">
                                        <button id="save-settings-btn" class="btn btn-outline-secondary" type="button">
                                            Save
                                        </button>
                                    </div>
                                    <small class="text-muted">Save for quick withdrawals</small>
                                </div>
                                <div class="col-md-6 d-flex align-items-center">
                                    <div class="form-check mt-3">
                                        <input class="form-check-input" type="checkbox" id="auto-withdraw-toggle" ${balanceData.auto_withdraw ? 'checked' : ''}>
                                        <label class="form-check-label" for="auto-withdraw-toggle">
                                            Auto-withdraw rewards to this address
                                        </label>
                                    </div>
                                </div>
                            </div>
                            <hr>

                            <!-- Withdrawal Section -->
                            <div id="withdrawal-section" class="mb-3">
                                <div id="withdrawal-toggle" class="text-center">
                                    <button id="withdraw-bitcoin-btn" class="btn btn-primary" ${balanceData.balance_satoshi <= 0 || balanceData.service_unavailable ? 'disabled' : ''}>
                                        <i class="fas fa-bolt me-2"></i>
                                        ${balanceData.lightning_address ? 'Withdraw to ' + balanceData.lightning_address : 'Send to Lightning Address'}
                                    </button>
                                    <div id="withdrawal-info" class="mt-2">
                                        <small class="text-muted">
                                            ${balanceData.service_unavailable
                                                ? 'Bitcoin withdrawals are currently unavailable. Please contact an administrator.'
                                                : (balanceData.lightning_address
                                                    ? 'Click to withdraw your full balance instantly'
                                                    : 'Send satoshis to any Lightning address (user@wallet.com)')
                                            }
                                            ${balanceData.balance_satoshi <= 0 && !balanceData.service_unavailable ? ' (Insufficient balance)' : ''}
                                        </small>
                                    </div>
                                </div>
                                <div id="withdrawal-form" class="mt-3" style="display: none;">
                                    <hr>
                                    <h6 class="mb-3"><i class="fas fa-bolt me-2" style="color: #f7931a;"></i>Lightning Withdrawal</h6>
                                    <div class="row">
                                        <div class="col-md-6 mb-3">
                                            <label for="withdrawal-amount" class="form-label">Amount (satoshis)</label>
                                            <input type="number" class="form-control" id="withdrawal-amount" value="${balanceData.balance_satoshi}" min="1" max="${balanceData.balance_satoshi}">
                                            <small class="text-muted">Available: ${balanceData.balance_satoshi.toLocaleString()} sats</small>
                                        </div>
                                        <div class="col-md-6 mb-3">
                                            <label for="withdrawal-address" class="form-label">Lightning Address</label>
                                            <input type="text" class="form-control" id="withdrawal-address"
                                                   placeholder="user@wallet.com" value="${balanceData.lightning_address || ''}">
                                            <small class="text-muted">e.g., you@getalby.com</small>
                                        </div>
                                    </div>
                                    <div class="d-flex gap-2">
                                        <button id="withdrawal-cancel" class="btn btn-secondary">Cancel</button>
                                        <button id="withdrawal-confirm" class="btn btn-warning">
                                            <i class="fas fa-paper-plane me-1"></i> Send
                                        </button>
                                    </div>
                                </div>
                            </div>

                            <!-- Stats Section -->
                            <div class="row text-center">
                                <div class="col-md-6">
                                    <small class="text-muted">
                                        Total Withdrawn: <strong id="profile-total-withdrawn">${(balanceData.total_withdrawn || 0).toLocaleString()}</strong> sats
                                    </small>
                                </div>
                                <div class="col-md-6">
                                    <small class="text-muted">
                                        Last Withdrawal: <span id="profile-last-withdrawal">${balanceData.last_withdrawal ? new Date(balanceData.last_withdrawal).toLocaleDateString() : 'Never'}</span>
                                    </small>
                                </div>
                            </div>
                        </div>
                    </div>

                    <!-- Withdrawal History -->
                    <div class="card mb-4">
                        <div class="card-header">
                            <h5 class="mb-0">
                                <i class="fas fa-history me-2"></i>
                                Withdrawal History
                            </h5>
                        </div>
                        <div class="card-body">
                            <div id="bitcoin-withdrawals">
                                <div class="text-center text-muted py-4">
                                    <i class="fas fa-spinner fa-spin"></i>
                                    <p class="mt-2">Loading withdrawal history...</p>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        `;

        // Add event listeners
        const withdrawBtn = document.getElementById('withdraw-bitcoin-btn');
        if (withdrawBtn && balanceData.balance_satoshi > 0) {
            withdrawBtn.addEventListener('click', function() {
                // If user has saved lightning address, offer quick withdrawal
                if (balanceData.lightning_address) {
                    showQuickWithdrawal(balanceData);
                } else {
                    showWithdrawalForm();
                }
            });
        }

        const cancelBtn = document.getElementById('withdrawal-cancel');
        if (cancelBtn) {
            cancelBtn.addEventListener('click', hideWithdrawalForm);
        }

        const confirmBtn = document.getElementById('withdrawal-confirm');
        if (confirmBtn) {
            confirmBtn.addEventListener('click', submitWithdrawal);
        }

        const saveSettingsBtn = document.getElementById('save-settings-btn');
        if (saveSettingsBtn) {
            saveSettingsBtn.addEventListener('click', saveSettings);
        }

        // Load withdrawal history
        loadWithdrawalHistory();
    }

    function showQuickWithdrawal(balanceData) {
        const amount = balanceData.balance_satoshi;
        const address = balanceData.lightning_address;

        if (confirm(`Withdraw ${amount.toLocaleString()} sats to ${address}?`)) {
            createWithdrawal(amount, address);
        }
    }

    function saveSettings() {
        const lightningAddress = document.getElementById('saved-lightning-address').value.trim();
        const autoWithdraw = document.getElementById('auto-withdraw-toggle').checked;

        // Validate lightning address if provided
        if (lightningAddress && (!lightningAddress.includes('@') || lightningAddress.startsWith('@') || lightningAddress.endsWith('@'))) {
            showNotification('Invalid Lightning address format (user@domain.com)', 'error');
            return;
        }

        // Auto-withdraw requires a lightning address
        if (autoWithdraw && !lightningAddress) {
            showNotification('Please enter a Lightning address for auto-withdraw', 'error');
            return;
        }

        const csrfToken = window.init && window.init.csrfNonce ? window.init.csrfNonce : '';

        fetch('/api/v1/bitcoin/settings', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'CSRF-Token': csrfToken
            },
            body: JSON.stringify({
                lightning_address: lightningAddress,
                auto_withdraw: autoWithdraw
            })
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                showNotification('Settings saved successfully', 'success');
                // Reload to update button text
                loadBitcoinContent();
            } else {
                showNotification(data.message || 'Failed to save settings', 'error');
            }
        })
        .catch(error => {
            console.error('Error saving settings:', error);
            showNotification('Failed to save settings', 'error');
        });
    }

    function showWithdrawalForm() {
        document.getElementById('withdrawal-toggle').style.display = 'none';
        document.getElementById('withdrawal-form').style.display = 'block';
        document.getElementById('withdrawal-address').focus();
    }

    function hideWithdrawalForm() {
        document.getElementById('withdrawal-toggle').style.display = 'block';
        document.getElementById('withdrawal-form').style.display = 'none';
        document.getElementById('withdrawal-address').value = '';
    }

    function submitWithdrawal() {
        const balanceSats = parseInt(document.getElementById('profile-balance-sats').textContent.replace(/,/g, ''));
        const amount = parseInt(document.getElementById('withdrawal-amount').value);
        const address = document.getElementById('withdrawal-address').value.trim();

        if (!amount || amount <= 0 || amount > balanceSats) {
            showNotification('Please enter a valid amount', 'error');
            return;
        }

        if (!address || !address.includes('@') || address.startsWith('@') || address.endsWith('@')) {
            showNotification('Please enter a valid Lightning address (user@domain.com)', 'error');
            return;
        }

        createWithdrawal(amount, address);
    }

    function loadWithdrawalHistory() {
        fetch('/api/v1/bitcoin/withdrawals', {
            method: 'GET',
            headers: {
                'Content-Type': 'application/json'
            }
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                displayWithdrawals(data.data.withdrawals || data.data || []);
            } else {
                displayWithdrawals([]);
            }
        })
        .catch(error => {
            console.error('Error loading withdrawals:', error);
            displayWithdrawals([]);
        });
    }

    function displayWithdrawals(withdrawals) {
        const container = document.getElementById('bitcoin-withdrawals');
        if (!container) return;

        if (!withdrawals || withdrawals.length === 0) {
            container.innerHTML = `
                <div class="text-center text-muted py-4">
                    <i class="fas fa-paper-plane fa-3x mb-3"></i>
                    <p>No withdrawals yet.</p>
                </div>
            `;
            return;
        }

        let html = '<div class="table-responsive"><table class="table table-striped">';
        html += `
            <thead>
                <tr>
                    <th>Date</th>
                    <th>Amount</th>
                    <th>Destination</th>
                    <th>Status</th>
                </tr>
            </thead>
            <tbody>
        `;

        withdrawals.forEach(withdrawal => {
            const date = new Date(withdrawal.created_at);
            const address = withdrawal.withdrawal_address || '';
            const truncatedAddress = address.length > 20 ? address.substring(0, 20) + '...' : address;

            let statusBadge;
            switch (withdrawal.status) {
                case 'completed':
                    statusBadge = '<span class="badge bg-success">Completed</span>';
                    break;
                case 'pending':
                    statusBadge = '<span class="badge bg-warning">Pending</span>';
                    break;
                case 'processing':
                    statusBadge = '<span class="badge bg-info">Processing</span>';
                    break;
                case 'failed':
                    statusBadge = '<span class="badge bg-danger">Failed</span>';
                    break;
                default:
                    statusBadge = `<span class="badge bg-secondary">${withdrawal.status}</span>`;
            }

            html += `
                <tr>
                    <td>${date.toLocaleDateString()} ${date.toLocaleTimeString()}</td>
                    <td>${withdrawal.amount_satoshi.toLocaleString()} sats</td>
                    <td title="${address}">${truncatedAddress}</td>
                    <td>${statusBadge}</td>
                </tr>
            `;
        });

        html += '</tbody></table></div>';
        container.innerHTML = html;
    }

    function showNotification(message, type = 'info', duration = 5000) {
        // Remove existing notifications
        const existing = document.querySelector('.bitcoin-notification');
        if (existing) existing.remove();

        // Create notification element
        const notification = document.createElement('div');
        notification.className = `bitcoin-notification bitcoin-notification-${type}`;

        const icons = {
            success: 'fa-check-circle',
            error: 'fa-exclamation-circle',
            warning: 'fa-exclamation-triangle',
            info: 'fa-info-circle'
        };

        notification.innerHTML = `
            <div class="bitcoin-notification-content">
                <i class="fas ${icons[type] || icons.info}"></i>
                <span>${message}</span>
            </div>
            <button class="bitcoin-notification-close">&times;</button>
        `;

        // Add styles if not already present
        if (!document.getElementById('bitcoin-notification-styles')) {
            const styles = document.createElement('style');
            styles.id = 'bitcoin-notification-styles';
            styles.textContent = `
                .bitcoin-notification {
                    position: fixed;
                    top: 20px;
                    right: 20px;
                    padding: 16px 20px;
                    border-radius: 8px;
                    box-shadow: 0 4px 12px rgba(0,0,0,0.15);
                    z-index: 10000;
                    display: flex;
                    align-items: center;
                    justify-content: space-between;
                    gap: 12px;
                    max-width: 400px;
                    animation: btcSlideIn 0.3s ease;
                    font-family: inherit;
                }
                @keyframes btcSlideIn {
                    from { transform: translateX(100%); opacity: 0; }
                    to { transform: translateX(0); opacity: 1; }
                }
                @keyframes btcSlideOut {
                    from { transform: translateX(0); opacity: 1; }
                    to { transform: translateX(100%); opacity: 0; }
                }
                .bitcoin-notification-content {
                    display: flex;
                    align-items: center;
                    gap: 10px;
                }
                .bitcoin-notification-content i {
                    font-size: 1.2em;
                }
                .bitcoin-notification-close {
                    background: none;
                    border: none;
                    font-size: 1.3em;
                    cursor: pointer;
                    opacity: 0.7;
                    padding: 0;
                    line-height: 1;
                }
                .bitcoin-notification-close:hover { opacity: 1; }
                .bitcoin-notification-success {
                    background: #d4edda;
                    color: #155724;
                    border: 1px solid #c3e6cb;
                }
                .bitcoin-notification-error {
                    background: #f8d7da;
                    color: #721c24;
                    border: 1px solid #f5c6cb;
                }
                .bitcoin-notification-warning {
                    background: #fff3cd;
                    color: #856404;
                    border: 1px solid #ffeeba;
                }
                .bitcoin-notification-info {
                    background: #d1ecf1;
                    color: #0c5460;
                    border: 1px solid #bee5eb;
                }
            `;
            document.head.appendChild(styles);
        }

        document.body.appendChild(notification);

        // Close button handler
        notification.querySelector('.bitcoin-notification-close').addEventListener('click', () => {
            notification.style.animation = 'btcSlideOut 0.3s ease';
            setTimeout(() => notification.remove(), 300);
        });

        // Auto remove
        if (duration > 0) {
            setTimeout(() => {
                if (notification.parentNode) {
                    notification.style.animation = 'btcSlideOut 0.3s ease';
                    setTimeout(() => notification.remove(), 300);
                }
            }, duration);
        }
    }

    function createWithdrawal(amount, address) {
        // Get CSRF token from CTFd's window.init
        const csrfToken = window.init && window.init.csrfNonce ? window.init.csrfNonce : '';

        if (!csrfToken) {
            showNotification('Security token not found. Please refresh the page.', 'error');
            return;
        }

        // Show loading notification
        showNotification('Processing withdrawal...', 'info', 0);

        // Auto-detect withdrawal type based on address
        let withdrawalType = 'lightning';
        if (!address.includes('@') && !address.startsWith('lnbc') && !address.startsWith('lntb') && !address.startsWith('lnurl')) {
            withdrawalType = 'onchain';
        }

        fetch('/api/v1/bitcoin/withdraw', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'CSRF-Token': csrfToken
            },
            body: JSON.stringify({
                amount_satoshi: amount,
                withdrawal_address: address,
                type: withdrawalType
            })
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                if (data.data.withdrawal_type === 'lightning' && data.data.status === 'completed') {
                    showNotification(`Sent ${amount.toLocaleString()} sats to ${address}`, 'success', 8000);
                } else {
                    showNotification('Withdrawal request created successfully!', 'success');
                }
                // Reload the Bitcoin content
                loadBitcoinContent();
            } else {
                showNotification(data.message || 'Withdrawal failed', 'error');
            }
        })
        .catch(error => {
            console.error('Error creating withdrawal:', error);
            showNotification('Failed to process withdrawal. Please try again.', 'error');
        });
    }

    function showError(message) {
        const bitcoinPane = document.getElementById('bitcoin');
        if (!bitcoinPane) return;

        bitcoinPane.innerHTML = `
            <div class="alert alert-warning">
                <i class="fas fa-exclamation-triangle me-2"></i>
                ${message}
            </div>
        `;
    }

    // Initialize
    function init() {
        // Check if we're on the settings page
        if (!window.location.pathname.includes('/settings')) {
            return;
        }

        // Try to inject immediately
        injectBitcoinTab();

        // Also try after DOM is loaded
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', injectBitcoinTab);
        }

        // Also try after a delay (for dynamic content)
        setTimeout(injectBitcoinTab, 1000);
        setTimeout(injectBitcoinTab, 2000);
    }

    // Auto-inject when script loads
    init();

    // Also listen for navigation events (for SPA-like behavior)
    let lastPath = window.location.pathname;
    setInterval(() => {
        if (window.location.pathname !== lastPath) {
            lastPath = window.location.pathname;
            if (lastPath.includes('/settings')) {
                setTimeout(injectBitcoinTab, 500);
            }
        }
    }, 1000);
})();