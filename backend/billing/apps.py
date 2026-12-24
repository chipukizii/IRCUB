"""Compatibility Django app for the original schema migration history."""
from django.apps import AppConfig


class BillingConfig(AppConfig):
    """Keep the original billing migration graph available during domain ownership."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "billing"
