"""URL routes for authentication and user/role administration."""
from django.urls import path

from accounts.views import (
    csrf_cookie_view,
    current_user_view,
    login_view,
    logout_view,
    role_collection_view,
    user_collection_view,
    user_detail_view,
)

urlpatterns = [
    path("auth/csrf/", csrf_cookie_view, name="auth-csrf"),
    path("auth/login/", login_view, name="auth-login"),
    path("auth/logout/", logout_view, name="auth-logout"),
    path("auth/me/", current_user_view, name="auth-current-user"),
    path("admin/roles/", role_collection_view, name="role-collection"),
    path("admin/users/", user_collection_view, name="user-collection"),
    path("admin/users/<int:user_id>/", user_detail_view, name="user-detail"),
]
