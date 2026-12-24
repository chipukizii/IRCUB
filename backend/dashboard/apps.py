"""Django application configuration for revenue dashboards."""
from django.apps import AppConfig


class DashboardConfig(AppConfig):
    """Register reporting endpoints and cached dashboard queries."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "dashboard"

