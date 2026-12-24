"""Staff administration for revenue targets and dashboard anomaly history."""
from django.contrib import admin

from audit.services.events import record_audit_event
from dashboard.models import DashboardAlert, RevenueTarget


@admin.register(RevenueTarget)
class RevenueTargetAdmin(admin.ModelAdmin):
    """Configure monthly targets and audit every target change."""

    list_display = ("revenue_type", "target_month", "currency", "amount", "updated_at")
    list_filter = ("target_month", "currency")
    search_fields = ("revenue_type__revenue_code", "revenue_type__name")

    def save_model(self, request, obj, form, change):
        """Save the target and record its before/after accounting values."""
        before = None
        if change:
            previous = RevenueTarget.objects.get(pk=obj.pk)
            before = {
                "revenue_code": previous.revenue_type_id,
                "target_month": previous.target_month.isoformat(),
                "currency": previous.currency,
                "amount": str(previous.amount),
            }
        super().save_model(request, obj, form, change)
        record_audit_event(
            actor=request.user,
            action="dashboard.revenue_target_updated" if change else "dashboard.revenue_target_created",
            entity=obj,
            before=before or {},
            after={
                "revenue_code": obj.revenue_type_id,
                "target_month": obj.target_month.isoformat(),
                "currency": obj.currency,
                "amount": str(obj.amount),
            },
        )


@admin.register(DashboardAlert)
class DashboardAlertAdmin(admin.ModelAdmin):
    """Expose generated anomaly alerts without allowing manual edits or deletion."""

    list_display = ("alert_type", "severity", "created_at", "acknowledged_by")
    list_filter = ("alert_type", "severity", "created_at")
    readonly_fields = tuple(field.name for field in DashboardAlert._meta.fields)

    def has_add_permission(self, request, obj=None) -> bool:
        """Require dashboard services to create alerts."""
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """Allow users with alert-view permission to inspect alert details."""
        return request.user.has_perm("dashboard.view_dashboardalert")

    def has_delete_permission(self, request, obj=None) -> bool:
        """Preserve anomaly alert history."""
        return False
