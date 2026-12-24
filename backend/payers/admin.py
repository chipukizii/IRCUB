"""Staff administration for payer profiles and self-service links."""
from django.contrib import admin

from audit.services.events import record_audit_event
from payers.models import Payer, PayerDuplicateReview, PayerUser


@admin.register(Payer)
class PayerAdmin(admin.ModelAdmin):
    """Manage payer profiles and audit changes without copying sensitive identifiers."""

    list_display = ("id", "payer_type", "full_name", "tin", "phone", "created_at")
    search_fields = ("full_name", "tin", "phone", "email")
    readonly_fields = ("created_at",)

    def save_model(self, request, obj, form, change):
        """Persist a payer and record only safe identity metadata in the audit log."""
        before = None
        if change:
            previous = Payer.objects.get(pk=obj.pk)
            before = {
                "payer_type": previous.payer_type,
                "full_name": previous.full_name,
                "national_id_present": bool(previous.national_id),
            }
        super().save_model(request, obj, form, change)
        record_audit_event(
            actor=request.user,
            action="payer.updated" if change else "payer.created",
            entity=obj,
            before=before or {},
            after={
                "payer_type": obj.payer_type,
                "full_name": obj.full_name,
                "national_id_present": bool(obj.national_id),
            },
        )


@admin.register(PayerUser)
class PayerUserAdmin(admin.ModelAdmin):
    """Manage the explicit payer-to-customer access mapping."""

    list_display = ("user", "payer")
    search_fields = ("user__username", "payer__full_name", "payer__tin")

    def save_model(self, request, obj, form, change):
        """Audit account-to-payer access grants without recording credential data."""
        before = None
        if change:
            previous = PayerUser.objects.get(pk=obj.pk)
            before = {"user_id": previous.user_id, "payer_id": previous.payer_id}
        super().save_model(request, obj, form, change)
        record_audit_event(
            actor=request.user,
            action="payer.access_link_updated" if change else "payer.access_link_created",
            entity=obj,
            before=before or {},
            after={"user_id": obj.user_id, "payer_id": obj.payer_id},
        )

    def delete_model(self, request, obj):
        """Audit a customer access-link removal before deleting the relationship."""
        record_audit_event(
            actor=request.user,
            action="payer.access_link_deleted",
            entity=obj,
            before={"user_id": obj.user_id, "payer_id": obj.payer_id},
        )
        super().delete_model(request, obj)


@admin.register(PayerDuplicateReview)
class PayerDuplicateReviewAdmin(admin.ModelAdmin):
    """Keep potential duplicate status changes inside the audited review workflow."""

    list_display = ("id", "payer", "candidate", "matching_fields", "status", "created_at")
    readonly_fields = (
        "payer", "candidate", "matching_fields", "status", "reviewed_by",
        "reviewed_at", "review_note", "created_at",
    )

    def has_add_permission(self, request, obj=None) -> bool:
        """Require the registry workflow to create duplicate review rows."""
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """Permit read-only access to the duplicate review detail page."""
        return request.user.has_perm("payers.view_payer")

    def has_delete_permission(self, request, obj=None) -> bool:
        """Preserve duplicate review history."""
        return False
