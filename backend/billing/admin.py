"""Staff administration for water accounts and payer assessments."""
from django.contrib import admin

from audit.services.events import record_audit_event
from billing.models import Assessment, BillingCycle, MeterReading, WaterAccount


class AuditOnSaveAdmin(admin.ModelAdmin):
    """Add an audit event whenever staff update a water-billing business record."""

    def save_model(self, request, obj, form, change):
        """Save the model then record actor and a domain-specific state snapshot."""
        before = {}
        if change:
            previous = obj.__class__.objects.get(pk=obj.pk)
            before = self.audit_snapshot(previous)
        super().save_model(request, obj, form, change)
        record_audit_event(
            actor=request.user,
            action=f"{obj._meta.model_name}.updated" if change else f"{obj._meta.model_name}.created",
            entity=obj,
            before=before,
            after=self.audit_snapshot(obj),
        )

    def audit_snapshot(self, obj) -> dict:
        """Return safe fields for the concrete domain record."""
        return {"id": obj.pk}


@admin.register(Assessment)
class AssessmentAdmin(AuditOnSaveAdmin):
    """Review assessment details and audit all staff edits."""

    list_display = ("control_number", "payer", "revenue_type", "amount_due", "currency", "status")
    list_filter = ("status", "bill_status", "currency")
    search_fields = ("control_number", "payer__full_name", "payer__tin")

    def audit_snapshot(self, obj) -> dict:
        """Capture assessment balances and workflow state without unrelated payer data."""
        return {
            "control_number": obj.control_number,
            "payer_id": obj.payer_id,
            "amount_due": str(obj.amount_due),
            "currency": obj.currency,
            "status": obj.status,
            "bill_status": obj.bill_status,
        }


@admin.register(WaterAccount)
class WaterAccountAdmin(AuditOnSaveAdmin):
    """Manage water service accounts and record all changes."""

    list_display = ("account_no", "payer", "meter_no", "tariff_class", "status")
    search_fields = ("account_no", "meter_no", "payer__full_name", "payer__tin")

    def audit_snapshot(self, obj) -> dict:
        """Capture the account-to-payer relationship and billing configuration."""
        return {
            "account_no": obj.account_no,
            "payer_id": obj.payer_id,
            "tariff_class": obj.tariff_class,
            "status": obj.status,
        }


@admin.register(MeterReading)
class MeterReadingAdmin(AuditOnSaveAdmin):
    """Review meter readings while preserving the original values in audit history."""

    list_display = ("water_account", "read_date", "reading_value", "reading_type", "entered_by")
    list_filter = ("reading_type",)
    search_fields = ("water_account__account_no", "water_account__meter_no")

    def audit_snapshot(self, obj) -> dict:
        """Capture the reading, date, and account reference."""
        return {
            "water_account_id": obj.water_account_id,
            "read_date": obj.read_date.isoformat(),
            "reading_value": str(obj.reading_value) if obj.reading_value is not None else None,
            "reading_type": obj.reading_type,
        }


@admin.register(BillingCycle)
class BillingCycleAdmin(admin.ModelAdmin):
    """Provide read-only cycle visibility; approval and release use dedicated services."""

    list_display = ("period", "status", "created_by", "reviewed_by", "released_by")
    readonly_fields = (
        "period", "status", "summary", "created_by", "reviewed_by", "released_by",
        "review_note", "created_at", "reviewed_at", "released_at",
    )

    def has_add_permission(self, request, obj=None) -> bool:
        """Require the cycle-run endpoint to create a monthly billing cycle."""
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """Permit read-only cycle inspection to users with cycle-view permission."""
        return request.user.has_perm("billing.view_billingcycle")

    def has_delete_permission(self, request, obj=None) -> bool:
        """Preserve billing-cycle history."""
        return False
