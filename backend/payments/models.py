"""Payment intake, provider idempotency, and rejected-record models."""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class Payment(models.Model):
    """Record a validated collection and its FMIS posting state."""

    CHANNELS = [("BANK", "Bank"), ("MOBILE_MONEY", "Mobile Money"), ("CASH", "Cash")]
    FMIS_STATUSES = [
        ("PENDING", "Pending"),
        ("PROCESSING", "Processing"),
        ("POSTED", "Posted"),
        ("FAILED", "Failed"),
        ("REVERSED", "Reversed"),
    ]
    PROVIDER_STATUSES = [
        ("UNVERIFIED", "Unverified"),
        ("CONFIRMED", "Confirmed"),
        ("FAILED", "Failed"),
        ("CHECK_ERROR", "Check error"),
    ]

    payer = models.ForeignKey("payers.Payer", on_delete=models.PROTECT, related_name="payments")
    assessment = models.ForeignKey(
        "billing.Assessment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="payments",
    )
    revenue_type = models.ForeignKey("revenue.RevenueType", on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=10, default="KES")
    channel = models.CharField(max_length=20, choices=CHANNELS)
    external_ref = models.CharField(max_length=80, unique=True)
    paid_at = models.DateTimeField(default=timezone.now)
    fmis_status = models.CharField(max_length=20, choices=FMIS_STATUSES, default="PENDING")
    fmis_batch_ref = models.CharField(max_length=80, blank=True)
    provider_status = models.CharField(
        max_length=20,
        choices=PROVIDER_STATUSES,
        default="CONFIRMED",
    )
    provider_check_attempts = models.PositiveSmallIntegerField(default=0)
    provider_last_error = models.CharField(max_length=500, blank=True)
    fx_rate_to_kes = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    base_amount_kes = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    fx_rate_as_of = models.DateTimeField(null=True, blank=True)
    fx_rate_source = models.CharField(max_length=40, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recorded_payments",
    )
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        """Preserve the collection table, posting indexes, and explicit permissions."""

        db_table = "billing_payment"
        permissions = [
            ("approve_payment", "Can approve payment actions"),
            ("reverse_payment", "Can reverse payment actions"),
            ("approve_payment_reversal", "Can approve or reject payment reversals"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="payment_amount_positive"),
        ]
        indexes = [
            models.Index(fields=["paid_at", "fmis_status"], name="billing_pay_paid_at_b10082_idx"),
            models.Index(fields=["revenue_type", "paid_at"], name="billing_pay_revenue_235556_idx"),
            models.Index(fields=["payer", "paid_at"], name="billing_pay_payer_i_3733a6_idx"),
        ]

    def save(self, *args, **kwargs):
        """Snapshot a configured KES conversion rate before persisting a payment."""
        if (
            self.fx_rate_to_kes is None
            or self.base_amount_kes is None
            or self.fx_rate_as_of is None
            or not self.fx_rate_source
        ):
            from payments.services.exchange_rates import get_mock_exchange_rate_to_kes

            (
                self.fx_rate_to_kes,
                self.fx_rate_as_of,
                self.fx_rate_source,
            ) = get_mock_exchange_rate_to_kes(self.currency)
            self.base_amount_kes = (self.amount * self.fx_rate_to_kes).quantize(
                Decimal("0.01")
            )
            if self.base_amount_kes.adjusted() > 11:
                raise ValueError("The KES-equivalent payment amount is outside the supported range.")
        super().save(*args, **kwargs)


class FailedPaymentLog(models.Model):
    """Store rejected payment payloads and reasons for administrative review."""

    external_ref = models.CharField(max_length=80, blank=True)
    raw_payload = models.JSONField()
    reason = models.TextField()
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Preserve the existing rejected-payment log table."""

        db_table = "billing_failedpaymentlog"


class IdempotencyRecord(models.Model):
    """Prevent duplicate processing of provider callbacks with the same key."""

    key = models.CharField(max_length=120, unique=True)
    request_hash = models.CharField(max_length=64)
    status = models.CharField(
        max_length=12,
        choices=[("PROCESSING", "Processing"), ("COMPLETED", "Completed"), ("FAILED", "Failed")],
        default="PROCESSING",
    )
    response_payload = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Preserve the existing idempotency table."""

        db_table = "billing_idempotencyrecord"


class PaymentStatusAttempt(models.Model):
    """Keep a visible record of each provider-status query and response."""

    payment = models.ForeignKey(
        Payment,
        on_delete=models.CASCADE,
        related_name="status_attempts",
    )
    attempt_number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=20)
    response_data = models.JSONField(default=dict, blank=True)
    error_message = models.CharField(max_length=500, blank=True)
    checked_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Prevent duplicate attempt sequence numbers for one payment."""

        constraints = [
            models.UniqueConstraint(
                fields=["payment", "attempt_number"],
                name="unique_payment_status_attempt",
            ),
        ]


class PaymentReversalRequest(models.Model):
    """Record a reversal request and independent approval decision."""

    STATUSES = [
        ("PENDING", "Pending approval"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    ]

    payment = models.ForeignKey(
        Payment,
        on_delete=models.PROTECT,
        related_name="reversal_request",
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="requested_payment_reversals",
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_payment_reversals",
    )
    status = models.CharField(max_length=20, choices=STATUSES, default="PENDING")
    reason = models.CharField(max_length=500)
    decision_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        """Allow one outstanding reversal request while preserving earlier decisions."""

        constraints = [
            models.UniqueConstraint(
                fields=["payment"],
                condition=models.Q(status="PENDING"),
                name="unique_pending_payment_reversal",
            ),
        ]


class ChannelStatement(models.Model):
    """Represent one uploaded daily bank, mobile-money, or cash settlement statement."""

    CHANNELS = Payment.CHANNELS

    statement_date = models.DateField()
    channel = models.CharField(max_length=20, choices=CHANNELS)
    source_file_name = models.CharField(max_length=255)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_channel_statements",
    )
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Allow one daily statement per channel and prevent ambiguous reconciliation."""

        constraints = [
            models.UniqueConstraint(
                fields=["statement_date", "channel"],
                name="unique_daily_channel_statement",
            ),
        ]


class ChannelStatementEntry(models.Model):
    """Store one statement line and its match result against IRCUB payments."""

    MATCH_STATUSES = [
        ("MATCHED", "Matched"),
        ("UNMATCHED", "Unmatched"),
        ("MISMATCH", "Mismatch"),
    ]

    statement = models.ForeignKey(
        ChannelStatement,
        on_delete=models.CASCADE,
        related_name="entries",
    )
    external_ref = models.CharField(max_length=80)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=10)
    paid_at = models.DateTimeField(null=True, blank=True)
    matched_payment = models.ForeignKey(
        Payment,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_entries",
    )
    match_status = models.CharField(max_length=20, choices=MATCH_STATUSES)
    reason = models.CharField(max_length=200, blank=True)
    raw_row = models.JSONField(default=dict, blank=True)

    class Meta:
        """Prevent duplicate references within a daily statement."""

        constraints = [
            models.UniqueConstraint(
                fields=["statement", "external_ref"],
                name="unique_channel_statement_reference",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="channel_statement_amount_positive",
            ),
        ]
