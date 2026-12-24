"""Django application configuration for revenue types."""
from django.apps import AppConfig


class RevenueConfig(AppConfig):
    """Register revenue code models and their API."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "revenue"

