/**
 * Bitcoin Challenge View JavaScript
 *
 * Handles the front-end functionality for viewing Bitcoin challenge statistics,
 * rewards history, and real-time updates.
 */

// CTFd expects these functions to be defined
CTFd._internal.challenge = CTFd._internal.challenge || {};
CTFd._internal.challenge.preRender = function() {};
CTFd._internal.challenge.postRender = function() {};

(function() {
    'use strict';

    const BitcoinChallengeView = {
        // Configuration
        config: {
            apiBase: '/api/v1/bitcoin',
            challengeId: null,
            refreshInterval: 30000, // 30 seconds
            satoshiToBTC: 0.00000001
        },

        // Current state
        state: {
            stats: {
                totalSolves: 0,
                totalRewarded: 0,
                totalPaid: 0,
                pendingRewards: 0
            },
            rewards: [],
            isLoading: false
        },

        /**
         * Initialize the Bitcoin challenge view
         */
        init: function() {
            this.getChallengeId();
            this.bindEvents();
            this.loadStatistics();
            this.loadRewards();
            this.startAutoRefresh();
        },

        /**
         * Get the current challenge ID from the page
         */
        getChallengeId: function() {
            // Try to find challenge ID in various locations
            const challengeIdElement = document.querySelector('[data-challenge-id]');
            if (challengeIdElement) {
                this.config.challengeId = challengeIdElement.getAttribute('data-challenge-id');
            } else {
                // Fallback: extract from URL
                const pathParts = window.location.pathname.split('/');
                const challengeIndex = pathParts.indexOf('challenge');
                if (challengeIndex !== -1 && pathParts[challengeIndex + 1]) {
                    this.config.challengeId = parseInt(pathParts[challengeIndex + 1]);
                }
            }
        },

        /**
         * Bind event handlers
         */
        bindEvents: function() {
            // Refresh button
            const refreshButton = document.getElementById('refresh-bitcoin-stats');
            if (refreshButton) {
                refreshButton.addEventListener('click', this.loadStatistics.bind(this));
            }

            // Export data button
            const exportButton = document.getElementById('export-bitcoin-data');
            if (exportButton) {
                exportButton.addEventListener('click', this.exportData.bind(this));
            }

            // Filter controls
            this.setupFilters();
        },

        /**
         * Setup filter controls for rewards
         */
        setupFilters: function() {
            const statusFilter = document.getElementById('reward-status-filter');
            const dateFilter = document.getElementById('reward-date-filter');

            if (statusFilter) {
                statusFilter.addEventListener('change', this.filterRewards.bind(this));
            }

            if (dateFilter) {
                dateFilter.addEventListener('change', this.filterRewards.bind(this));
            }
        },

        /**
         * Load Bitcoin challenge statistics
         */
        loadStatistics: function() {
            if (!this.config.challengeId) {
                console.error('Challenge ID not found');
                return;
            }

            this.setLoading(true);

            const url = `${this.config.apiBase}/challenges/${this.config.challengeId}/stats`;

            fetch(url, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': this.getCSRFToken()
                }
            })
            .then(response => response.json())
            .then(data => {
                this.state.stats = data.stats || this.state.stats;
                this.updateStatisticsDisplay();
            })
            .catch(error => {
                console.error('Error loading Bitcoin statistics:', error);
                this.showError('Failed to load Bitcoin statistics');
            })
            .finally(() => {
                this.setLoading(false);
            });
        },

        /**
         * Load rewards for this challenge
         */
        loadRewards: function() {
            if (!this.config.challengeId) {
                return;
            }

            const url = `${this.config.apiBase}/challenges/${this.config.challengeId}/rewards`;

            fetch(url, {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json',
                    'CSRF-Token': this.getCSRFToken()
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
         * Update statistics display
         */
        updateStatisticsDisplay: function() {
            const stats = this.state.stats;

            // Update total solves
            const solvesElement = document.getElementById('total-solves');
            if (solvesElement) {
                solvesElement.textContent = stats.totalSolves.toLocaleString();
            }

            // Update total rewarded
            const rewardedElement = document.getElementById('total-btc-rewarded');
            if (rewardedElement) {
                const btcAmount = stats.totalRewarded * this.config.satoshiToBTC;
                rewardedElement.textContent = `${stats.totalRewarded.toLocaleString()} sats (${btcAmount.toFixed(8)} BTC)`;
            }

            // Update total paid
            const paidElement = document.getElementById('total-btc-paid');
            if (paidElement) {
                const btcAmount = stats.totalPaid * this.config.satoshiToBTC;
                paidElement.textContent = `${stats.totalPaid.toLocaleString()} sats (${btcAmount.toFixed(8)} BTC)`;
            }

            // Update pending rewards
            const pendingElement = document.getElementById('pending-rewards');
            if (pendingElement && stats.pendingRewards > 0) {
                pendingElement.textContent = stats.pendingRewards.toLocaleString();
                pendingElement.parentElement.style.display = 'block';
            }
        },

        /**
         * Update rewards display
         */
        updateRewardsDisplay: function() {
            const rewardsList = document.getElementById('bitcoin-rewards-list');
            if (!rewardsList) return;

            if (this.state.rewards.length === 0) {
                rewardsList.innerHTML = `
                    <div class="text-center text-muted py-4">
                        <i class="fas fa-coins fa-3x mb-3"></i>
                        <p>No Bitcoin rewards have been awarded for this challenge yet.</p>
                    </div>
                `;
                return;
            }

            const rewardsHTML = this.state.rewards.slice(0, 20).map(reward => {
                const date = new Date(reward.awarded_at);
                const btcAmount = reward.amount_satoshi * this.config.satoshiToBTC;

                return `
                    <div class="list-group-item reward-item" data-status="${reward.is_paid ? 'paid' : 'pending'}" data-date="${date.toISOString().split('T')[0]}">
                        <div class="d-flex w-100 justify-content-between">
                            <div>
                                <h6 class="mb-1">${reward.user_name || 'Anonymous User'}</h6>
                                <p class="mb-1">
                                    <strong>${reward.amount_satoshi.toLocaleString()} satoshis</strong>
                                    <small class="text-muted">(${btcAmount.toFixed(8)} BTC)</small>
                                </p>
                                <small class="text-muted">
                                    <i class="far fa-calendar"></i> ${date.toLocaleDateString()} ${date.toLocaleTimeString()}
                                    ${reward.team_name ? ` • Team: ${reward.team_name}` : ''}
                                </small>
                            </div>
                            <div class="text-right">
                                ${reward.is_paid ?
                                    '<span class="badge badge-success"><i class="fas fa-check"></i> Paid</span>' :
                                    '<span class="badge badge-warning"><i class="far fa-clock"></i> Pending</span>'
                                }
                                ${reward.transaction_hash ?
                                    `<br><small class="text-muted"><a href="https://blockstream.info/tx/${reward.transaction_hash}" target="_blank">View Transaction</a></small>` :
                                    ''
                                }
                            </div>
                        </div>
                    </div>
                `;
            }).join('');

            rewardsList.innerHTML = rewardsHTML;

            // Add "Load more" button if there are more rewards
            if (this.state.rewards.length > 20) {
                const loadMoreButton = document.createElement('button');
                loadMoreButton.className = 'btn btn-outline-primary btn-sm btn-block mt-3';
                loadMoreButton.innerHTML = '<i class="fas fa-chevron-down"></i> Load More Rewards';
                loadMoreButton.addEventListener('click', () => this.loadMoreRewards(20));
                rewardsList.appendChild(loadMoreButton);
            }
        },

        /**
         * Load more rewards
         */
        loadMoreRewards: function(offset) {
            // This would typically make an API call with pagination
            // For now, just show more of the existing rewards
            const rewardsList = document.getElementById('bitcoin-rewards-list');
            const loadMoreButton = rewardsList.querySelector('button');

            if (loadMoreButton) {
                loadMoreButton.remove();
            }

            const additionalRewards = this.state.rewards.slice(offset, offset + 20);
            const additionalHTML = additionalRewards.map(reward => {
                const date = new Date(reward.awarded_at);
                const btcAmount = reward.amount_satoshi * this.config.satoshiToBTC;

                return `
                    <div class="list-group-item reward-item" data-status="${reward.is_paid ? 'paid' : 'pending'}" data-date="${date.toISOString().split('T')[0]}">
                        <div class="d-flex w-100 justify-content-between">
                            <div>
                                <h6 class="mb-1">${reward.user_name || 'Anonymous User'}</h6>
                                <p class="mb-1">
                                    <strong>${reward.amount_satoshi.toLocaleString()} satoshis</strong>
                                    <small class="text-muted">(${btcAmount.toFixed(8)} BTC)</small>
                                </p>
                                <small class="text-muted">
                                    <i class="far fa-calendar"></i> ${date.toLocaleDateString()} ${date.toLocaleTimeString()}
                                </small>
                            </div>
                            <div class="text-right">
                                ${reward.is_paid ?
                                    '<span class="badge badge-success"><i class="fas fa-check"></i> Paid</span>' :
                                    '<span class="badge badge-warning"><i class="far fa-clock"></i> Pending</span>'
                                }
                            </div>
                        </div>
                    </div>
                `;
            }).join('');

            rewardsList.insertAdjacentHTML('beforeend', additionalHTML);

            // Add load more button if there are still more rewards
            if (this.state.rewards.length > offset + 20) {
                const newLoadMoreButton = document.createElement('button');
                newLoadMoreButton.className = 'btn btn-outline-primary btn-sm btn-block mt-3';
                newLoadMoreButton.innerHTML = '<i class="fas fa-chevron-down"></i> Load More Rewards';
                newLoadMoreButton.addEventListener('click', () => this.loadMoreRewards(offset + 20));
                rewardsList.appendChild(newLoadMoreButton);
            }
        },

        /**
         * Filter rewards based on status and date
         */
        filterRewards: function() {
            const statusFilter = document.getElementById('reward-status-filter');
            const dateFilter = document.getElementById('reward-date-filter');
            const rewardItems = document.querySelectorAll('.reward-item');

            const statusValue = statusFilter ? statusFilter.value : 'all';
            const dateValue = dateFilter ? dateFilter.value : 'all';

            rewardItems.forEach(item => {
                const status = item.getAttribute('data-status');
                const date = item.getAttribute('data-date');

                let showItem = true;

                // Filter by status
                if (statusValue !== 'all' && status !== statusValue) {
                    showItem = false;
                }

                // Filter by date
                if (dateValue !== 'all') {
                    const itemDate = new Date(date);
                    const filterDate = new Date(dateValue);

                    if (dateValue === 'today') {
                        const today = new Date();
                        showItem = showItem && itemDate.toDateString() === today.toDateString();
                    } else if (dateValue === 'week') {
                        const weekAgo = new Date();
                        weekAgo.setDate(weekAgo.getDate() - 7);
                        showItem = showItem && itemDate >= weekAgo;
                    } else if (dateValue === 'month') {
                        const monthAgo = new Date();
                        monthAgo.setMonth(monthAgo.getMonth() - 1);
                        showItem = showItem && itemDate >= monthAgo;
                    }
                }

                item.style.display = showItem ? 'block' : 'none';
            });
        },

        /**
         * Export rewards data
         */
        exportData: function() {
            const data = {
                challenge_id: this.config.challengeId,
                stats: this.state.stats,
                rewards: this.state.rewards,
                export_date: new Date().toISOString()
            };

            const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);

            const a = document.createElement('a');
            a.href = url;
            a.download = `bitcoin_challenge_${this.config.challengeId}_rewards_${new Date().toISOString().split('T')[0]}.json`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            URL.revokeObjectURL(url);
        },

        /**
         * Set loading state
         */
        setLoading: function(isLoading) {
            this.state.isLoading = isLoading;

            const loadingElements = document.querySelectorAll('.bitcoin-loading');
            loadingElements.forEach(element => {
                element.style.display = isLoading ? 'inline-block' : 'none';
            });

            const refreshButton = document.getElementById('refresh-bitcoin-stats');
            if (refreshButton) {
                refreshButton.disabled = isLoading;
                refreshButton.innerHTML = isLoading ?
                    '<i class="fas fa-spinner fa-spin"></i> Refreshing...' :
                    '<i class="fas fa-sync-alt"></i> Refresh';
            }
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

            const container = document.getElementById('bitcoin-stats-section');
            if (container) {
                container.insertBefore(alertDiv, container.firstChild);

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
                this.loadStatistics();
                this.loadRewards();
            }, this.config.refreshInterval);
        },

        /**
         * Get CSRF token
         */
        getCSRFToken: function() {
            // Use CTFd's window.init.csrfNonce if available
            if (window.init && window.init.csrfNonce) {
                return window.init.csrfNonce;
            }
            // Fallback to meta tag method
            const token = document.querySelector('meta[name="csrf-token"]');
            return token ? token.getAttribute('content') : '';
        }
    };

    // Initialize when DOM is ready
    document.addEventListener('DOMContentLoaded', function() {
        // Check if we're on a Bitcoin challenge view page
        if (document.querySelector('#bitcoin-stats-section') ||
            document.querySelector('.bitcoin-challenge-view')) {
            BitcoinChallengeView.init();
        }
    });

    // Export for global access
    window.BitcoinChallengeView = BitcoinChallengeView;

})();