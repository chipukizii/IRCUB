"""Staff administration for payment records and callback processing."""
from django.contrib import admin

from payments.models import (
    ChannelStatement,
    ChannelStatementEntry,
    FailedPaymentLog,
    IdempotencyRecord,
    Payment,
    PaymentReversalRequest,
    PaymentStatusAttempt,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """Prevent admin-site edits from bypassing audited payment workflows."""

    def has_add_permission(self, request, obj=None) -> bool:
        """Disallow manual creation outside domain services."""
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """Allow read-only detail pages for users with the model's view permission."""
        opts = self.model._meta
        return request.user.has_perm(f"{opts.app_label}.view_{opts.model_name}")

    def has_delete_permission(self, request, obj=None) -> bool:
        """Preserve payment and provider audit evidence."""
        return False


@admin.register(Payment)
class PaymentAdmin(ReadOnlyAdmin):
    """Expose payment receipts and FX snapshots without allowing direct edits."""

    list_display = (
        "external_ref", "payer", "amount", "currency", "channel",
        "provider_status", "fmis_status", "paid_at",
    )
    list_filter = ("channel", "currency", "provider_status", "fmis_status")
    search_fields = ("external_ref", "payer__full_name", "payer__tin")
    readonly_fields = tuple(field.name for field in Payment._meta.fields)


@admin.register(PaymentReversalRequest)
class PaymentReversalRequestAdmin(ReadOnlyAdmin):
    """Display requests and decisions while keeping reversal policy in service code."""

    list_display = ("payment", "status", "requested_by", "approved_by", "created_at")
    list_filter = ("status",)
    readonly_fields = tuple(field.name for field in PaymentReversalRequest._meta.fields)


@admin.register(PaymentStatusAttempt)
class PaymentStatusAttemptAdmin(ReadOnlyAdmin):
    """Keep provider status-check results immutable for supervisors."""

    list_display = ("payment", "attempt_number", "status", "checked_at")
    readonly_fields = tuple(field.name for field in PaymentStatusAttempt._meta.fields)


@admin.register(ChannelStatement)
class ChannelStatementAdmin(ReadOnlyAdmin):
    """Show uploaded daily statement headers without permitting modification."""

    list_display = ("statement_date", "channel", "source_file_name", "created_at")
    list_filter = ("channel", "statement_date")
    readonly_fields = tuple(field.name for field in ChannelStatement._meta.fields)


@admin.register(ChannelStatementEntry)
class ChannelStatementEntryAdmin(ReadOnlyAdmin):
    """Show statement reconciliation lines and their match decisions."""

    list_display = ("statement", "external_ref", "amount", "currency", "match_status")
    list_filter = ("match_status", "currency")
    search_fields = ("external_ref", "matched_payment__external_ref")
    readonly_fields = tuple(field.name for field in ChannelStatementEntry._meta.fields)


admin.site.register([FailedPaymentLog, IdempotencyRecord], ReadOnlyAdmin)
