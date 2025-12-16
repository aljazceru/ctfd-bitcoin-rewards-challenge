/**
 * Bitcoin Challenge Success UI
 * Displays congratulations message and withdrawal form when a Bitcoin challenge is solved
 */
(function() {
    'use strict';

    // Only run on challenges page
    if (!window.location.pathname.includes('/challenges')) {
        return;
    }

    let sectionInjected = false;
    let userLightningAddress = '';
    let withdrawalInProgress = false;
    let currentChallengeId = null;
    let currentRewardSatoshi = 0;

    // Fetch user's lightning address from settings
    function fetchUserSettings() {
        return CTFd.fetch('/api/v1/bitcoin/settings', {
            method: 'GET',
            credentials: 'same-origin',
            headers: {
                'Accept': 'application/json'
            }
        }).then(function(response) {
            return response.json();
        }).then(function(data) {
            if (data.success && data.data) {
                userLightningAddress = data.data.lightning_address || '';
            }
            return userLightningAddress;
        }).catch(function(err) {
            console.error('[Bitcoin] Failed to fetch user settings:', err);
            return '';
        });
    }

    // Create the Bitcoin success section HTML
    function createBitcoinSectionHTML(rewardSatoshi) {
        return `
            <div class="mt-3">
                <hr>
                <div class="text-center">
                    <!-- Congratulations Message -->
                    <div class="mb-3">
                        <p class="mb-1"><strong>Congratulations!</strong></p>
                        <p class="mb-0">You won <strong>${rewardSatoshi.toLocaleString()}</strong> sats</p>
                    </div>

                    <!-- Withdrawal Form -->
                    <div id="btc-withdrawal-form-container">
                        <div class="mb-3 text-start">
                            <label for="btc-lightning-address-input" class="form-label small">
                                Lightning Address
                            </label>
                            <input type="text"
                                   class="form-control form-control-sm"
                                   id="btc-lightning-address-input"
                                   placeholder="you@walletofsatoshi.com"
                                   value="${userLightningAddress}">
                        </div>
                        <button id="btc-withdraw-btn" class="btn btn-warning btn-sm w-100">
                            Withdraw ${rewardSatoshi.toLocaleString()} sats
                        </button>
                    </div>

                    <!-- Loading State -->
                    <div id="btc-withdrawal-loading" style="display: none;" class="py-3">
                        <div class="spinner-border spinner-border-sm text-warning" role="status"></div>
                        <span class="ms-2">Processing...</span>
                    </div>

                    <!-- Success State -->
                    <div id="btc-withdrawal-success" style="display: none;" class="py-3">
                        <p class="text-success mb-0">
                            <i class="fas fa-check"></i>
                            <strong id="btc-success-amount">0</strong> sats sent to your wallet
                        </p>
                    </div>

                    <!-- Error State -->
                    <div id="btc-withdrawal-error" style="display: none;">
                        <p class="text-danger small mb-2">
                            <i class="fas fa-exclamation-triangle"></i>
                            <span id="btc-error-message">Withdrawal failed</span>
                        </p>
                        <button id="btc-retry-btn" class="btn btn-outline-secondary btn-sm">
                            Try Again
                        </button>
                    </div>

                    <!-- Settings Link -->
                    <div class="mt-2">
                        <a href="/settings#bitcoin" class="text-muted small">
                            <i class="fas fa-cog"></i> Settings
                        </a>
                    </div>
                </div>
            </div>
        `;
    }

    // Inject Bitcoin success section
    function injectBitcoinSuccessSection(rewardSatoshi) {
        if (sectionInjected) return;
        if (!rewardSatoshi || rewardSatoshi <= 0) return;

        // Find the rating section to replace
        let ratingsSection = null;

        // Method 1: Find rating-buttons
        const ratingButtons = document.querySelector('#challenge-window .rating-buttons');
        if (ratingButtons) {
            ratingsSection = ratingButtons.closest('.mt-3');
        }

        // Method 2: Find the hr + text-center structure
        if (!ratingsSection) {
            const notificationRow = document.querySelector('#challenge-window .notification-row');
            if (notificationRow) {
                const hrElements = notificationRow.querySelectorAll('hr');
                for (let hr of hrElements) {
                    const parent = hr.parentElement;
                    if (parent && parent.querySelector('.text-center')) {
                        ratingsSection = parent;
                        break;
                    }
                }
            }
        }

        // Fallback: Insert after the success message
        let insertAfter = null;
        if (!ratingsSection) {
            const successAlert = document.querySelector('#challenge-window .alert.alert-success');
            if (successAlert) {
                // Look for existing content after the message
                const xShowDiv = successAlert.querySelector('div[x-show]');
                if (xShowDiv) {
                    insertAfter = xShowDiv;
                } else {
                    insertAfter = successAlert;
                }
            }
        }

        if (!ratingsSection && !insertAfter) {
            console.log('[Bitcoin] Could not find location to inject UI');
            return;
        }

        sectionInjected = true;
        currentRewardSatoshi = rewardSatoshi;

        const bitcoinSection = document.createElement('div');
        bitcoinSection.id = 'bitcoin-success-section';
        bitcoinSection.innerHTML = createBitcoinSectionHTML(rewardSatoshi);

        if (ratingsSection) {
            ratingsSection.parentNode.replaceChild(bitcoinSection, ratingsSection);
        } else if (insertAfter) {
            insertAfter.appendChild(bitcoinSection);
        }

        bindEventHandlers();
        console.log('[Bitcoin] UI injected successfully');
    }

    // Bind event handlers
    function bindEventHandlers() {
        const withdrawBtn = document.getElementById('btc-withdraw-btn');
        if (withdrawBtn) {
            withdrawBtn.addEventListener('click', handleWithdrawal);
        }

        const retryBtn = document.getElementById('btc-retry-btn');
        if (retryBtn) {
            retryBtn.addEventListener('click', showWithdrawalForm);
        }
    }

    // Handle withdrawal
    function handleWithdrawal() {
        if (withdrawalInProgress) return;

        const addressInput = document.getElementById('btc-lightning-address-input');
        const lightningAddress = addressInput ? addressInput.value.trim() : '';

        if (!lightningAddress) {
            showWithdrawalError('Please enter a Lightning address');
            return;
        }

        if (!lightningAddress.includes('@') || lightningAddress.startsWith('@') || lightningAddress.endsWith('@')) {
            showWithdrawalError('Please enter a valid Lightning address (e.g., you@wallet.com)');
            return;
        }

        withdrawalInProgress = true;
        showWithdrawalLoading();

        const csrfToken = document.querySelector('meta[name="csrf-token"]');

        CTFd.fetch('/api/v1/bitcoin/withdraw', {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
                'Accept': 'application/json',
                'Content-Type': 'application/json',
                'CSRF-Token': csrfToken ? csrfToken.getAttribute('content') : ''
            },
            body: JSON.stringify({
                amount_satoshi: currentRewardSatoshi,
                withdrawal_address: lightningAddress
            })
        }).then(function(response) {
            return response.json();
        }).then(function(data) {
            withdrawalInProgress = false;
            if (data.success) {
                showWithdrawalSuccess(data.data);
            } else {
                showWithdrawalError(data.message || 'Withdrawal failed. Please try again.');
            }
        }).catch(function(err) {
            withdrawalInProgress = false;
            console.error('[Bitcoin] Withdrawal error:', err);
            showWithdrawalError('Network error. Please try again.');
        });
    }

    // UI state functions
    function showWithdrawalForm() {
        const form = document.getElementById('btc-withdrawal-form-container');
        const loading = document.getElementById('btc-withdrawal-loading');
        const success = document.getElementById('btc-withdrawal-success');
        const error = document.getElementById('btc-withdrawal-error');

        if (form) form.style.display = 'block';
        if (loading) loading.style.display = 'none';
        if (success) success.style.display = 'none';
        if (error) error.style.display = 'none';
    }

    function showWithdrawalLoading() {
        const form = document.getElementById('btc-withdrawal-form-container');
        const loading = document.getElementById('btc-withdrawal-loading');
        const success = document.getElementById('btc-withdrawal-success');
        const error = document.getElementById('btc-withdrawal-error');

        if (form) form.style.display = 'none';
        if (loading) loading.style.display = 'block';
        if (success) success.style.display = 'none';
        if (error) error.style.display = 'none';
    }

    function showWithdrawalSuccess(data) {
        const form = document.getElementById('btc-withdrawal-form-container');
        const loading = document.getElementById('btc-withdrawal-loading');
        const success = document.getElementById('btc-withdrawal-success');
        const error = document.getElementById('btc-withdrawal-error');
        const successAmount = document.getElementById('btc-success-amount');

        if (form) form.style.display = 'none';
        if (loading) loading.style.display = 'none';
        if (success) success.style.display = 'block';
        if (error) error.style.display = 'none';
        if (successAmount) {
            successAmount.textContent = (data.amount_satoshi || currentRewardSatoshi).toLocaleString();
        }
    }

    function showWithdrawalError(message) {
        const form = document.getElementById('btc-withdrawal-form-container');
        const loading = document.getElementById('btc-withdrawal-loading');
        const success = document.getElementById('btc-withdrawal-success');
        const error = document.getElementById('btc-withdrawal-error');
        const errorMsg = document.getElementById('btc-error-message');

        if (form) form.style.display = 'none';
        if (loading) loading.style.display = 'none';
        if (success) success.style.display = 'none';
        if (error) error.style.display = 'block';
        if (errorMsg) errorMsg.textContent = message;
    }

    // Check if current challenge is a bitcoin challenge with reward
    function getBitcoinChallengeInfo() {
        // Check Alpine store for challenge data
        if (window.Alpine && Alpine.store && Alpine.store('challenge')) {
            const data = Alpine.store('challenge').data;
            if (data && data.type === 'bitcoin') {
                // reward_satoshi can be at top level or in type_data
                let reward = data.reward_satoshi;
                if (!reward && data.type_data) {
                    reward = data.type_data.reward_satoshi;
                }
                console.log('[Bitcoin] Challenge data:', {type: data.type, reward: reward, type_data: data.type_data});
                if (reward && reward > 0) {
                    return {
                        id: data.id,
                        reward: reward
                    };
                }
            }
        }
        return null;
    }

    // Check if challenge was solved
    function isChallengeSuccess() {
        // Check for alert-success class
        const successAlert = document.querySelector('#challenge-window .alert.alert-success');
        if (successAlert) return true;

        // Check Alpine state
        if (window.Alpine && Alpine.store && Alpine.store('challenge')) {
            const challengeEl = document.querySelector('[x-data="Challenge"]');
            if (challengeEl && challengeEl._x_dataStack) {
                const data = challengeEl._x_dataStack[0];
                if (data && data.response &&
                    (data.response.data.status === 'correct' || data.response.data.status === 'already_solved')) {
                    return true;
                }
            }
        }

        return false;
    }

    // Main check function
    function checkAndInject() {
        if (sectionInjected) return;

        // Check if already exists
        if (document.getElementById('bitcoin-success-section')) {
            sectionInjected = true;
            return;
        }

        const bitcoinInfo = getBitcoinChallengeInfo();
        if (!bitcoinInfo) return;

        if (isChallengeSuccess()) {
            console.log('[Bitcoin] Challenge solved, injecting UI for reward:', bitcoinInfo.reward);
            currentChallengeId = bitcoinInfo.id;
            injectBitcoinSuccessSection(bitcoinInfo.reward);
        }
    }

    // Initialize
    function init() {
        console.log('[Bitcoin] Challenge success script initialized');

        // Fetch user settings
        fetchUserSettings();

        // Set up observer for challenge modal
        const observer = new MutationObserver(function(mutations) {
            // Reset when modal content changes (new challenge loaded)
            const modal = document.getElementById('challenge-window');
            if (modal) {
                for (let mutation of mutations) {
                    if (mutation.type === 'childList' && mutation.target === modal) {
                        sectionInjected = false;
                    }
                    // Check for success state changes
                    if (mutation.type === 'attributes' && mutation.attributeName === 'class') {
                        if (mutation.target.classList.contains('alert-success')) {
                            setTimeout(checkAndInject, 100);
                        }
                    }
                }
            }

            // Always check after DOM changes
            setTimeout(checkAndInject, 200);
        });

        observer.observe(document.body, {
            childList: true,
            subtree: true,
            attributes: true,
            attributeFilter: ['class']
        });

        // Also hook into CTFd.fetch to detect submission responses
        const originalFetch = window.CTFd && window.CTFd.fetch;
        if (originalFetch) {
            window.CTFd.fetch = function(url, options) {
                return originalFetch.apply(this, arguments).then(function(response) {
                    if (url.includes('/api/v1/challenges/attempt')) {
                        const clone = response.clone();
                        clone.json().then(function(data) {
                            if (data.data && (data.data.status === 'correct' || data.data.status === 'already_solved')) {
                                console.log('[Bitcoin] Correct submission detected');
                                // Delay to allow Alpine to update
                                setTimeout(checkAndInject, 500);
                                setTimeout(checkAndInject, 1000);
                                setTimeout(checkAndInject, 1500);
                            }
                        }).catch(function() {});
                    }
                    return response;
                });
            };
        }

        // Periodic check as fallback
        setInterval(checkAndInject, 2000);
    }

    // Start when DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
