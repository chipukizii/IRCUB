"""Create append-only audit events for business workflows."""
from audit.models import AuditEvent


def record_audit_event(
    *,
    actor,
    action: str,
    entity,
    before: dict | None = None,
    after: dict | None = None,
    metadata: dict | None = None,
) -> AuditEvent:
    """Persist an explicit, safe snapshot of a business-state transition."""
    return AuditEvent.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        entity_type=f"{entity._meta.app_label}.{entity._meta.model_name}",
        entity_id=str(entity.pk),
        before_data=before or {},
        after_data=after or {},
        metadata=metadata or {},
    )
