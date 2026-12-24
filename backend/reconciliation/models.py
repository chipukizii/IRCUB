"""FMIS journal batch records used for reconciliation and posting."""
from django.db import models


class FmisJournalBatch(models.Model):
    """Track daily collection journals sent to the FMIS."""

    STATUSES = [
        ("PENDING", "Pending"),
        ("POSTED", "Posted"),
        ("FAILED", "Failed"),
        ("REVERSED", "Reversed"),
    ]

    batch_date = models.DateField()
    total_debits = models.DecimalField(max_digits=18, decimal_places=2)
    total_credits = models.DecimalField(max_digits=18, decimal_places=2)
    currency_totals = models.JSONField(default=dict)
    journal_lines = models.JSONField()
    status = models.CharField(max_length=20, choices=STATUSES, default="PENDING")
    attempts = models.PositiveIntegerField(default=0)
    fmis_reference = models.CharField(max_length=80, blank=True)
    last_error = models.TextField(blank=True)
    is_reversal = models.BooleanField(default=False)
    reversal_of = models.ForeignKey(
        "reconciliation.FmisJournalBatch",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reversal_batches",
    )
    payment_ids = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Preserve the existing journal batch table."""

        db_table = "billing_fmisjournalbatch"
        permissions = [
            ("post_fmisjournalbatch", "Can post journal batches to the FMIS"),
        ]
