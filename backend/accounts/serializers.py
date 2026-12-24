"""Authentication response serializers and a request-parser compatibility export."""

from backendcore.request_parsing import read_json_object


def serialize_user(user) -> dict:
    """Expose only the user identity and role data needed by browser clients."""
    return {
        "id": user.pk,
        "username": user.get_username(),
        "email": user.email,
        "is_active": user.is_active,
        "roles": sorted(group.name for group in user.groups.all()),
        "permissions": sorted(user.get_all_permissions()),
        "payer_ids": sorted(link.payer_id for link in user.payer_links.all()),
    }
