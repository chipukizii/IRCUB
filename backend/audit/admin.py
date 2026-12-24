"""Read-only staff access to audit history."""
from django.contrib import admin

from audit.models import AuditEvent


@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    """Prevent edits or deletion of audit evidence from the admin site."""

    list_display = ("created_at", "actor", "action", "entity_type", "entity_id")
    list_filter = ("action", "entity_type", "created_at")
    search_fields = ("entity_type", "entity_id", "actor__username")
    readonly_fields = (
        "actor",
        "action",
        "entity_type",
        "entity_id",
        "before_data",
        "after_data",
        "metadata",
        "created_at",
    )

    def has_add_permission(self, request, obj=None) -> bool:
        """Disallow manually creating audit records."""
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """Allow opening the read-only detail page to users with view access."""
        return request.user.has_perm("audit.view_auditevent")

    def has_delete_permission(self, request, obj=None) -> bool:
        """Disallow deleting audit records."""
        return False
