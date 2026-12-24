"""Reusable permission checks for authenticated domain API endpoints."""
from functools import wraps

from django.http import JsonResponse


def is_read_only_auditor(user) -> bool:
    """Return whether a non-superuser belongs to the dedicated Auditor role."""
    return not user.is_superuser and user.groups.filter(name="Auditor").exists()


def permission_required(permission: str):
    """Require a Django permission and return JSON 401/403 errors for API callers."""

    def decorator(view_func):
        """Wrap an API view with an explicit authenticated permission check."""

        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            """Reject anonymous or unauthorized callers before running the view."""
            if not request.user.is_authenticated:
                return JsonResponse({"error": "Authentication is required."}, status=401)
            if (
                request.method not in {"GET", "HEAD", "OPTIONS"}
                and is_read_only_auditor(request.user)
            ):
                return JsonResponse({"error": "Auditor accounts are read-only."}, status=403)
            if not request.user.is_superuser and not request.user.has_perm(permission):
                return JsonResponse({"error": "You do not have permission for this action."}, status=403)
            return view_func(request, *args, **kwargs)

        return wrapped

    return decorator


def write_permission_required(permission: str):
    """Require a permission for writes and keep auditor accounts read-only."""
    return permission_required(permission)


def administrator_required(view_func):
    """Restrict user and role administration endpoints to system administrators."""

    @wraps(view_func)
    def wrapped(request, *args, **kwargs):
        """Check system-administrator status before entering an admin API view."""
        if not request.user.is_authenticated:
            return JsonResponse({"error": "Authentication is required."}, status=401)
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and is_read_only_auditor(request.user)
        ):
            return JsonResponse({"error": "Auditor accounts are read-only."}, status=403)
        if not (request.user.is_superuser or request.user.has_perm("auth.change_group")):
            return JsonResponse({"error": "System administrator access is required."}, status=403)
        return view_func(request, *args, **kwargs)

    return wrapped
