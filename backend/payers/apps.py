"""Django application configuration for payer profiles."""
from django.apps import AppConfig


class PayersConfig(AppConfig):
    """Register payer profile models and their API."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "payers"

