"""Django application configuration for authentication and roles."""
from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Register account, session, and role-management endpoints."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

