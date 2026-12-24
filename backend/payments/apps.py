"""Django application configuration for payment processing."""
from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    """Register payment records, APIs, and idempotent processing."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "payments"

