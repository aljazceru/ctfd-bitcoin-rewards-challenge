/**
 * Bitcoin Profile Widget Injector
 *
 * Dynamically injects the Bitcoin balance widget into user profile pages.
 */

(function() {
    'use strict';

    const ProfileInjector = {
        config: {
            widgetUrl: '/plugins/bitcoin_challenges/assets/profile_balance.html',
            balanceJsUrl: '/plugins/bitcoin_challenges/assets/balance.js',
            checkInterval: 1000, // Check for elements every 1 second
            maxAttempts: 30 // Maximum attempts to inject
        },

        state: {
            attempts: 0,
            injected: false
        },

        /**
         * Initialize the profile injector
         */
        init: function() {
            this.checkPageAndInject();
        },

        /**
         * Check if we're on a profile page and inject the widget
         */
        checkPageAndInject: function() {
            // Check if we're on a profile page
            if (this.isProfilePage()) {
                this.injectWidget();
            }
        },

        /**
         * Check if current page is a user profile
         */
        isProfilePage: function() {
            // Check URL patterns for profile pages
            const pathname = window.location.pathname;
            return pathname === '/profile' ||
                   pathname === '/user' ||
                   pathname.includes('/users/') && !pathname.includes('/users');
        },

        /**
         * Inject the Bitcoin balance widget
         */
        injectWidget: function() {
            if (this.state.injected) {
                return;
            }

            // First check if Bitcoin plugin is enabled
            this.checkPluginEnabled().then(enabled => {
                if (!enabled) {
                    console.log('Bitcoin plugin not enabled, skipping widget injection');
                    return;
                }

                // Find the injection point in the profile page
                const injectionPoint = this.findInjectionPoint();

                if (injectionPoint) {
                    this.loadWidget(injectionPoint);
                } else {
                    // Try again if injection point not found
                    this.state.attempts++;
                    if (this.state.attempts < this.config.maxAttempts) {
                        setTimeout(() => {
                            this.injectWidget();
                        }, this.config.checkInterval);
                    }
                }
            });
        },

        /**
         * Check if Bitcoin plugin is enabled
         */
        checkPluginEnabled: function() {
            return fetch('/api/v1/bitcoin/price', {
                method: 'GET',
                headers: {
                    'Content-Type': 'application/json'
                }
            })
            .then(response => response.ok)
            .catch(() => false);
        },

        /**
         * Find the best injection point in the profile page
         */
        findInjectionPoint: function() {
            // Look for the main container in the profile page
            const container = document.querySelector('.container');

            if (container) {
                // Try to find the jumbotron section to inject after it
                const jumbotron = container.querySelector('.jumbotron');
                if (jumbotron) {
                    return jumbotron;
                }

                // Fallback to the first child of container
                const firstChild = container.firstElementChild;
                if (firstChild) {
                    return firstChild;
                }

                // Last resort - inject at the beginning of container
                return container;
            }

            return null;
        },

        /**
         * Load the widget HTML and inject it
         */
        loadWidget: function(injectionPoint) {
            fetch(this.config.widgetUrl)
                .then(response => response.text())
                .then(html => {
                    this.createWidgetContainer(injectionPoint, html);
                    this.loadBalanceScript();
                })
                .catch(error => {
                    console.error('Error loading Bitcoin profile widget:', error);
                });
        },

        /**
         * Create container and inject widget HTML
         */
        createWidgetContainer: function(injectionPoint, widgetHtml) {
            // Create a container for the widget
            const widgetContainer = document.createElement('div');
            widgetContainer.innerHTML = widgetHtml;

            // Insert after the injection point
            if (injectionPoint.classList.contains('jumbotron')) {
                injectionPoint.parentNode.insertBefore(widgetContainer.firstElementChild, injectionPoint.nextSibling);
            } else {
                injectionPoint.insertBefore(widgetContainer.firstElementChild, injectionPoint.firstChild);
            }

            this.state.injected = true;
        },

        /**
         * Load the balance management script
         */
        loadBalanceScript: function() {
            // Check if balance.js is already loaded
            if (window.BitcoinBalanceManager) {
                // Initialize if already loaded
                if (typeof window.BitcoinBalanceManager.init === 'function') {
                    setTimeout(() => {
                        window.BitcoinBalanceManager.init();
                    }, 100); // Small delay to ensure DOM is ready
                }
                return;
            }

            // Load the script
            const script = document.createElement('script');
            script.src = this.config.balanceJsUrl;
            script.onload = () => {
                console.log('Bitcoin balance script loaded');
                // Initialize after a small delay to ensure Alpine.js is ready
                setTimeout(() => {
                    if (window.BitcoinBalanceManager && typeof window.BitcoinBalanceManager.init === 'function') {
                        window.BitcoinBalanceManager.init();
                    }
                }, 200);
            };
            script.onerror = () => {
                console.error('Failed to load Bitcoin balance script');
            };

            document.head.appendChild(script);
        }
    };

    // Initialize when DOM is ready
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function() {
            ProfileInjector.init();
        });
    } else {
        ProfileInjector.init();
    }

    // Export for global access
    window.BitcoinProfileInjector = ProfileInjector;

})();