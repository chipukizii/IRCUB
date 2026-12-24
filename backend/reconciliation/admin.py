"""Staff administration for FMIS journal batches."""
from django.contrib import admin

from reconciliation.models import FmisJournalBatch


@admin.register(FmisJournalBatch)
class FmisJournalBatchAdmin(admin.ModelAdmin):
    """Expose posting results without allowing manual journal mutation."""

    list_display = ("batch_date", "status", "total_debits", "total_credits", "is_reversal", "attempts")
    list_filter = ("status", "is_reversal", "batch_date")
    readonly_fields = tuple(field.name for field in FmisJournalBatch._meta.fields)

    def has_add_permission(self, request, obj=None) -> bool:
        """Require reconciliation services to create journal batches."""
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        """Allow detail inspection to users with batch-view permission."""
        return request.user.has_perm("reconciliation.view_fmisjournalbatch")

    def has_delete_permission(self, request, obj=None) -> bool:
        """Preserve reconciliation history."""
        return False
