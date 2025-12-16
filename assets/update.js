/**
 * Bitcoin Challenge Update JavaScript
 *
 * Handles front-end validation and user experience enhancements
 * for updating Bitcoin challenges.
 */

(function() {
    'use strict';

    const BitcoinChallengeUpdate = {
        // Configuration
        config: {
            satoshiToBTC: 0.00000001,
            minReward: 1, // Minimum 1 satoshi
            maxReward: 100000000, // Maximum 1 BTC
            satoshiToUSD: 0.000043, // ~$43,000 per BTC
            lightningFeeSats: 1, // Minimum Lightning fee
            onchainFeeSats: 1000 // Approximate on-chain fee
        },

        // Current challenge state
        currentReward: 0,

        /**
         * Initialize the Bitcoin challenge update form
         */
        init: function() {
            this.loadCurrentValues();
            this.bindEvents();
            this.setupValidation();
            this.updateBTCDisplay();
            this.addWarningMessages();
            this.loadBitcoinPrice();
            this.loadBitcoinStatistics();
        },

        /**
         * Load current challenge values
         */
        loadCurrentValues: function() {
            const rewardInput = document.getElementById('reward_satoshi');
            if (rewardInput) {
                this.currentReward = parseInt(rewardInput.value) || 0;
            }
        },

        /**
         * Bind event handlers
         */
        bindEvents: function() {
            // Reward amount change
            const rewardInput = document.getElementById('reward_satoshi');
            if (rewardInput) {
                rewardInput.addEventListener('input', this.updateBTCDisplay.bind(this));
                rewardInput.addEventListener('change', this.validateRewardChange.bind(this));
            }


            // Active checkbox change
            const activeCheckbox = document.getElementById('bitcoin-active');
            if (activeCheckbox) {
                activeCheckbox.addEventListener('change', this.toggleActiveWarning.bind(this));
            }

            // Form submission validation
            const updateForm = document.querySelector('form[method="post"]');
            if (updateForm) {
                updateForm.addEventListener('submit', this.validateForm.bind(this));
            }
        },

        /**
         * Add warning messages about updating Bitcoin challenges
         */
        addWarningMessages: function() {
            const headerElement = document.querySelector('.alert-warning');
            if (headerElement) {
                const warningList = document.createElement('ul');
                warningList.className = 'mb-0 mt-2';
                warningList.innerHTML = `
                    <li>Changing the Bitcoin reward amount will only affect <strong>future</strong> solves</li>
                    <li>Previous rewards will remain at their original amounts</li>
                    <li>Disabling rewards will pause Bitcoin payments but won't affect previous rewards</li>
                    <li>Consider the impact on existing users before making changes</li>
                `;
                headerElement.appendChild(warningList);
            }
        },

        /**
         * Setup form validation
         */
        setupValidation: function() {
            const rewardInput = document.getElementById('reward_satoshi');

            if (rewardInput) {
                rewardInput.setAttribute('min', this.config.minReward);
                rewardInput.setAttribute('max', this.config.maxReward);
            }
        },

        /**
         * Update BTC display when satoshi values change
         */
        updateBTCDisplay: function() {
            const rewardInput = document.getElementById('reward_satoshi');

            // Update reward display with USD conversion
            if (rewardInput) {
                const satoshis = parseInt(rewardInput.value) || 0;
                const btc = satoshis * this.config.satoshiToBTC;
                const usd = satoshis * this.config.satoshiToUSD;

                let displayElement = document.getElementById('current-reward-display');
                if (displayElement) {
                    if (satoshis > 0) {
                        displayElement.innerHTML = `
                            <small class="text-muted">New: ${satoshis.toLocaleString()} sats ≈ ${btc.toFixed(8)} BTC ≈ $${usd.toFixed(2)} USD</small>
                        `;

                        if (satoshis !== this.currentReward) {
                            const changeIndicator = document.getElementById('reward-change-indicator');
                            if (!changeIndicator && satoshis !== this.currentReward) {
                                const indicator = document.createElement('span');
                                indicator.id = 'reward-change-indicator';
                                indicator.className = 'badge badge-warning ml-2';
                                indicator.textContent = satoshis > this.currentReward ? '↑ Increased' : '↓ Decreased';
                                displayElement.appendChild(indicator);
                            } else if (changeIndicator) {
                                changeIndicator.textContent = satoshis > this.currentReward ? '↑ Increased' : '↓ Decreased';
                                changeIndicator.className = satoshis > this.currentReward ? 'badge badge-success ml-2' : 'badge badge-warning ml-2';
                            }
                        }
                    } else {
                        displayElement.innerHTML = '<small class="text-muted">Reward amount not set</small>';
                    }
                }

                this.validateRewardAmount(satoshis);

                // Show/hide change warning
                const warningDiv = document.getElementById('reward-change-warning');
                if (warningDiv) {
                    warningDiv.style.display = satoshis !== this.currentReward ? 'block' : 'none';
                }
            }

        },

        /**
         * Validate reward amount
         */
        validateRewardAmount: function(satoshis) {
            const rewardInput = document.getElementById('reward_satoshi');
            if (!rewardInput) return;

            const usd = satoshis * this.config.satoshiToUSD;
            let validationElement = document.getElementById('reward-validation-display');

            if (!validationElement) {
                validationElement = document.createElement('div');
                validationElement.id = 'reward-validation-display';
                validationElement.className = 'mt-2';
                rewardInput.parentElement.appendChild(validationElement);
            }

            if (satoshis < this.config.minReward) {
                validationElement.className = 'alert alert-danger mt-2';
                validationElement.innerHTML = `
                    <small>
                        ⚠️ <strong>Invalid amount:</strong> Minimum ${this.config.minReward} satoshi required
                    </small>
                `;
            } else if (satoshis > this.config.maxReward) {
                validationElement.className = 'alert alert-danger mt-2';
                validationElement.innerHTML = `
                    <small>
                        ⚠️ <strong>Too high:</strong> Maximum ${this.config.maxReward.toLocaleString()} satoshis (${(this.config.maxReward / 100000000).toFixed(2)} BTC)
                    </small>
                `;
            } else if (satoshis > 0) {
                validationElement.className = 'alert alert-success mt-2';
                validationElement.innerHTML = `
                    <small>
                        ✅ <strong>Valid amount:</strong> ${satoshis.toLocaleString()} sats ≈ $${usd.toFixed(2)} USD
                        ${satoshis < 100 ? '<br><span class="text-warning">⚠️ Very low amount - may be below network fees</span>' : ''}
                    </small>
                `;
            } else {
                validationElement.innerHTML = '';
            }
        },


        /**
         * Validate reward changes
         */
        validateRewardChange: function(event) {
            const newReward = parseInt(event.target.value) || 0;
            const activeCheckbox = document.getElementById('bitcoin-active');

            if (activeCheckbox && activeCheckbox.checked) {
                if (newReward === 0) {
                    this.showWarning('Bitcoin reward cannot be 0 when rewards are enabled');
                } else if (newReward < this.currentReward) {
                    const confirmed = confirm(
                        `You are reducing the Bitcoin reward from ${this.currentReward.toLocaleString()} to ${newReward.toLocaleString()} satoshis. ` +
                        'This will affect future solves only. Continue?'
                    );
                    if (!confirmed) {
                        event.target.value = this.currentReward;
                        this.updateBTCDisplay();
                    }
                }
            }
        },

        /**
         * Toggle active warning message
         */
        toggleActiveWarning: function(event) {
            const isActive = event.target.checked;
            const warningDiv = document.getElementById('active-warning');

            if (isActive) {
                if (!warningDiv) {
                    const warning = document.createElement('div');
                    warning.id = 'active-warning';
                    warning.className = 'alert alert-info mt-3';
                    warning.innerHTML = `
                        <strong>Note:</strong> Enabling Bitcoin rewards will require a funded Bitcoin wallet
                        to process payouts. Make sure your wallet is properly configured.
                    `;
                    event.target.parentElement.parentElement.appendChild(warning);
                }
            } else {
                if (warningDiv) {
                    warningDiv.remove();
                }
            }
        },

        /**
         * Validate form before submission
         */
        validateForm: function(event) {
            const rewardInput = document.getElementById('reward_satoshi');
            const isActiveCheckbox = document.getElementById('bitcoin-active');

            const rewardSatoshis = parseInt(rewardInput.value) || 0;
            const isActive = isActiveCheckbox.checked;

            // Validate reward amount if Bitcoin rewards are active
            if (isActive && rewardSatoshis <= 0) {
                event.preventDefault();
                this.showError('Bitcoin reward amount must be greater than 0 when rewards are enabled');
                return false;
            }


            // Check if there are significant changes that need confirmation
            const hasMajorChanges = this.hasMajorChanges(rewardSatoshis, isActive);
            if (hasMajorChanges) {
                const confirmed = confirm(
                    'You are making significant changes to this Bitcoin challenge. ' +
                    'These changes will affect future solves. Continue?'
                );
                if (!confirmed) {
                    event.preventDefault();
                    return false;
                }
            }

            return true;
        },

        /**
         * Check if there are major changes to the challenge
         */
        hasMajorChanges: function(newReward, isActive) {
            const currentActive = document.getElementById('bitcoin-active').getAttribute('value') === 'True';

            // Consider it a major change if:
            // - Reward changed by more than 50%
            // - Active status changed
            const rewardChangeRatio = Math.abs(newReward - this.currentReward) / Math.max(this.currentReward, 1);
            const activeChanged = isActive !== currentActive;

            return rewardChangeRatio > 0.5 || activeChanged;
        },

        /**
         * Show error message
         */
        showError: function(message) {
            const alertDiv = document.createElement('div');
            alertDiv.className = 'alert alert-danger alert-dismissible fade show';
            alertDiv.innerHTML = `
                ${message}
                <button type="button" class="close" data-dismiss="alert">
                    <span>&times;</span>
                </button>
            `;

            const form = document.querySelector('form[method="post"]');
            if (form) {
                form.parentElement.insertBefore(alertDiv, form);
            }
        },

        /**
         * Load current Bitcoin price
         */
        loadBitcoinPrice: function() {
            // In a real implementation, this would fetch from a price API
            const priceUSD = 43000; // $43,000 per BTC
            this.config.satoshiToUSD = priceUSD / 100000000;
            this.updateBTCDisplay();
        },

        /**
         * Load Bitcoin statistics for this challenge
         */
        loadBitcoinStatistics: function() {
            // This would normally fetch from an API endpoint
            // For now, using placeholder data that will be enhanced by the template
            setTimeout(() => {
                // The actual stats are loaded by the template's inline JavaScript
                // This method can be expanded to make API calls in the future
            }, 500);
        },

        /**
         * Show warning message
         */
        showWarning: function(message) {
            const alertDiv = document.createElement('div');
            alertDiv.className = 'alert alert-warning alert-dismissible fade show';
            alertDiv.innerHTML = `
                ⚠️ ${message}
                <button type="button" class="close" data-dismiss="alert">
                    <span>&times;</span>
                </button>
            `;

            const form = document.querySelector('form[method="post"]');
            if (form) {
                form.parentElement.insertBefore(alertDiv, form);
            }
        },

        /**
         * Show success message
         */
        showSuccess: function(message) {
            const alertDiv = document.createElement('div');
            alertDiv.className = 'alert alert-success alert-dismissible fade show';
            alertDiv.innerHTML = `
                ✅ ${message}
                <button type="button" class="close" data-dismiss="alert">
                    <span>&times;</span>
                </button>
            `;

            const form = document.querySelector('form[method="post"]');
            if (form) {
                form.parentElement.insertBefore(alertDiv, form);
            }
        }
    };

    // Initialize when DOM is ready
    document.addEventListener('DOMContentLoaded', function() {
        // Check if we're on the Bitcoin challenge update page
        if (document.querySelector('[name="type"][value="bitcoin"]')) {
            BitcoinChallengeUpdate.init();
        }
    });

    // Export for global access
    window.BitcoinChallengeUpdate = BitcoinChallengeUpdate;

})();