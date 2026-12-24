"""Compatibility imports for authentication views now owned by accounts."""
from accounts.views import (
    csrf_cookie_view,
    current_user_view,
    login_view,
    logout_view,
    role_collection_view,
    user_collection_view,
    user_detail_view,
)

__all__ = [
    "csrf_cookie_view",
    "current_user_view",
    "login_view",
    "logout_view",
    "role_collection_view",
    "user_collection_view",
    "user_detail_view",
]
