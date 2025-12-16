"""
Bitcoin Challenges Admin Module

This module provides administrative functionality for managing Bitcoin
wallet operations, transactions, and plugin configuration.
"""

from .routes import admin_bp, admin_ui_bp

__all__ = ['admin_bp', 'admin_ui_bp']
