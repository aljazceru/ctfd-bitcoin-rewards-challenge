/**
 * Bitcoin Challenge Creation JavaScript
 *
 * Handles front-end validation and user experience enhancements
 * for creating Bitcoin challenges.
 */

(function() {
    'use strict';

    const BitcoinChallengeCreate = {
        // Configuration
        config: {
            satoshiToBTC: 0.00000001,
            minReward: 1, // Minimum 1 satoshi
            maxReward: 100000000, // Maximum 1 BTC
            defaultReward: 0, // No default - admin must set
            // Approximate USD conversion rate (should be fetched from API)
            satoshiToUSD: 0.000043, // ~$43,000 per BTC
            // Network fee information
            lightningFeeSats: 1, // Minimum Lightning fee
            onchainFeeSats: 1000 // Approximate on-chain fee
        },

        /**
         * Initialize the Bitcoin challenge creation form
         */
        init: function() {
            this.bindEvents();
            this.setupValidation();
            this.updateBTCDisplay();
        },

        /**
         * Bind event handlers
         */
        bindEvents: function() {
            // Reward amount change
            const rewardInput = document.getElementById('reward_satoshi');
            if (rewardInput) {
                rewardInput.addEventListener('input', this.updateBTCDisplay.bind(this));
            }


            // Form submission validation
            const createForm = document.querySelector('form[method="post"]');
            if (createForm) {
                createForm.addEventListener('submit', this.validateForm.bind(this));
            }

            // Quick reward buttons
            this.addQuickRewardButtons();
        },

        /**
         * Add quick reward amount buttons
         */
        addQuickRewardButtons: function() {
            const rewardInput = document.getElementById('reward_satoshi');
            if (!rewardInput) return;

            // Use existing preset buttons from HTML template
            const presetButtons = document.querySelectorAll('.preset-btn');
            presetButtons.forEach(button => {
                button.addEventListener('click', () => {
                    const satoshis = parseInt(button.dataset.sats);
                    rewardInput.value = satoshis;
                    this.updateBTCDisplay();

                    // Visual feedback
                    presetButtons.forEach(btn => btn.classList.remove('active', 'btn-primary'));
                    button.classList.add('active', 'btn-primary');
                });
            });

            // Load current Bitcoin price
            this.loadBitcoinPrice();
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

                let displayElement = document.getElementById('btc-conversion-display');
                if (!displayElement) {
                    displayElement = document.createElement('div');
                    displayElement.id = 'btc-conversion-display';
                    displayElement.className = 'mt-2';
                    rewardInput.parentElement.appendChild(displayElement);
                }

                if (satoshis > 0) {
                    displayElement.innerHTML = `
                        <small class="text-muted">
                            ⚡ ${btc.toFixed(8)} BTC ≈ $${usd.toFixed(2)} USD<br>
                            <span id="fee-info">Lightning fee: ~${this.config.lightningFeeSats} sats | On-chain fee: ~${this.config.onchainFeeSats} sats</span>
                        </small>
                    `;
                    this.validateRewardAmount(satoshis, displayElement);
                } else {
                    displayElement.innerHTML = '<small class="text-muted">💡 USD conversion will appear here</small>';
                }
            }

        },

        /**
         * Validate reward amount
         */
        validateRewardAmount: function(satoshis, displayElement) {
            if (satoshis < this.config.minReward) {
                displayElement.className = 'alert alert-danger mt-2';
                displayElement.innerHTML = `
                    <small>
                        ⚠️ <strong>Invalid amount:</strong> Minimum ${this.config.minReward} satoshi required
                    </small>
                `;
            } else if (satoshis > this.config.maxReward) {
                displayElement.className = 'alert alert-danger mt-2';
                displayElement.innerHTML = `
                    <small>
                        ⚠️ <strong>Too high:</strong> Maximum ${this.config.maxReward.toLocaleString()} satoshis (${(this.config.maxReward / 100000000).toFixed(2)} BTC)
                    </small>
                `;
            } else {
                const usd = satoshis * this.config.satoshiToUSD;
                displayElement.className = 'alert alert-success mt-2';
                displayElement.innerHTML = `
                    <small>
                        ✅ <strong>Valid amount:</strong> ${satoshis.toLocaleString()} sats ≈ $${usd.toFixed(2)}
                    </small>
                `;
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


            return true;
        },

        /**
         * Load current Bitcoin price from API
         */
        loadBitcoinPrice: function() {
            const rateElement = document.getElementById('current-btc-rate');
            if (!rateElement) return;

            // In a real implementation, this would fetch from a price API
            // For now, using a reasonable approximation
            const priceUSD = 43000; // $43,000 per BTC
            this.config.satoshiToUSD = priceUSD / 100000000;

            rateElement.innerHTML = `
                <span class="badge badge-success">1 BTC = $${priceUSD.toLocaleString()}</span><br>
                <small class="text-muted">1 sat = $${this.config.satoshiToUSD.toFixed(6)}</small>
            `;

            // Update all existing displays with new rate
            this.updateBTCDisplay();
        },

        /**
         * Show error message
         */
        showError: function(message) {
            const alertDiv = document.createElement('div');
            alertDiv.className = 'alert alert-danger alert-dismissible fade show';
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
        // Check if we're on the Bitcoin challenge creation page
        if (document.querySelector('[name="type"][value="bitcoin"]')) {
            BitcoinChallengeCreate.init();
        }
    });

    // Export for global access
    window.BitcoinChallengeCreate = BitcoinChallengeCreate;

})();