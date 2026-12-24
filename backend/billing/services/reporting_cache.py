"""Compatibility imports for the dashboard revenue summary cache."""
from dashboard.services.reporting_cache import (
    DASHBOARD_SUMMARY_CACHE_KEY,
    REVENUE_SUMMARY_CACHE_KEY,
    get_dashboard_summary_report,
    get_revenue_summary_report,
    invalidate_dashboard_summary_cache,
    invalidate_revenue_summary_cache,
)

__all__ = [
    "DASHBOARD_SUMMARY_CACHE_KEY",
    "REVENUE_SUMMARY_CACHE_KEY",
    "get_dashboard_summary_report",
    "get_revenue_summary_report",
    "invalidate_dashboard_summary_cache",
    "invalidate_revenue_summary_cache",
]
