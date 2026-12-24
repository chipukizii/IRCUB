"""Django application configuration for FMIS reconciliation."""
from django.apps import AppConfig


class ReconciliationConfig(AppConfig):
    """Register FMIS journal batches and posting workflows."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "reconciliation"

