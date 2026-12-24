"""Staff administration for revenue code configuration."""
from django.contrib import admin

from audit.services.events import record_audit_event
from revenue.models import RevenueType


@admin.register(RevenueType)
class RevenueTypeAdmin(admin.ModelAdmin):
    """Manage revenue and GL configuration while recording before/after changes."""

    list_display = ("revenue_code", "name", "category", "gl_code", "rate_type", "rate", "is_active")
    list_filter = ("category", "rate_type", "is_active")
    search_fields = ("revenue_code", "name", "gl_code")

    def save_model(self, request, obj, form, change):
        """Persist a revenue type and audit its collection and ledger configuration."""
        before = None
        if change:
            old = RevenueType.objects.get(pk=obj.pk)
            before = {
                "name": old.name,
                "category": old.category,
                "gl_code": old.gl_code,
                "rate_type": old.rate_type,
                "rate": str(old.rate) if old.rate is not None else None,
                "is_active": old.is_active,
            }
        super().save_model(request, obj, form, change)
        record_audit_event(
            actor=request.user,
            action="revenue_type.updated" if change else "revenue_type.created",
            entity=obj,
            before=before or {},
            after={
                "name": obj.name,
                "category": obj.category,
                "gl_code": obj.gl_code,
                "rate_type": obj.rate_type,
                "rate": str(obj.rate) if obj.rate is not None else None,
                "is_active": obj.is_active,
            },
        )
