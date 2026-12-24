"""Short-lived cache for the administrator-only role and permission choices."""
from django.contrib.auth.models import Group, Permission

from backendcore.cache_utils import get_or_build_cached_value, invalidate_cache_keys

ROLE_COLLECTION_CACHE_KEY = "ircub:accounts:role_collection:v1"
ROLE_COLLECTION_CACHE_TTL_SECONDS = 300


def _build_role_collection() -> dict:
    """Load role names and permission choices for user and role administration."""
    roles = [
        {
            "id": group.pk,
            "name": group.name,
            "permissions": sorted(
                f"{permission.content_type.app_label}.{permission.codename}"
                for permission in group.permissions.all()
            ),
        }
        for group in Group.objects.prefetch_related("permissions").order_by("name")
    ]
    available_permissions = [
        f"{permission.content_type.app_label}.{permission.codename}"
        for permission in Permission.objects.select_related("content_type").order_by(
            "content_type__app_label", "codename"
        )
    ]
    return {"results": roles, "available_permissions": available_permissions}


def get_role_collection() -> dict:
    """Return cached role choices or query PostgreSQL on a cold cache."""
    return get_or_build_cached_value(
        ROLE_COLLECTION_CACHE_KEY,
        _build_role_collection,
        ROLE_COLLECTION_CACHE_TTL_SECONDS,
    )


def invalidate_role_collection_cache() -> None:
    """Invalidate role choices after API or seed-command permission changes."""
    invalidate_cache_keys([ROLE_COLLECTION_CACHE_KEY])
