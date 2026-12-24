"""Read-only JSON representation of audit events."""


def serialize_audit_event(event) -> dict:
    """Return audit fields without exposing actor credentials or unrelated data."""
    return {
        "id": event.id,
        "actor_id": event.actor_id,
        "actor_username": event.actor.get_username() if event.actor else None,
        "action": event.action,
        "entity_type": event.entity_type,
        "entity_id": event.entity_id,
        "before": event.before_data,
        "after": event.after_data,
        "metadata": event.metadata,
        "created_at": event.created_at,
    }
