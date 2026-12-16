"""Compatibility import; rolling HTTP now adapts the shared persistent workspace."""
from web.workspace_api import register_rolling_horizon_routes

__all__ = ['register_rolling_horizon_routes']
