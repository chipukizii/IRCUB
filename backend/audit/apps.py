"""Django application configuration for immutable audit events."""
from django.apps import AppConfig


class AuditConfig(AppConfig):
    """Register audit history models and read-only review APIs."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "audit"

