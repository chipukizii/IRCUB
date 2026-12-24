"""Water billing models and compatibility imports for the other domain apps."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from payments.models import FailedPaymentLog, IdempotencyRecord, Payment
from payers.models import Payer, PayerUser
from reconciliation.models import FmisJournalBatch
from revenue.models import RevenueType


class WaterAccount(models.Model):
    """Connect a payer to a metered water service account."""

    TARIFF_CLASSES = [
        ("DOMESTIC", "Domestic"),
        ("COMMERCIAL", "Commercial"),
        ("INSTITUTIONAL", "Institutional"),
    ]

    account_no = models.CharField(max_length=30, unique=True)
    payer = models.ForeignKey("payers.Payer", on_delete=models.CASCADE, related_name="water_accounts")
    meter_no = models.CharField(max_length=30, unique=True)
    tariff_class = models.CharField(max_length=20, choices=TARIFF_CLASSES)
    status = models.CharField(max_length=20, default="ACTIVE")

    def __str__(self) -> str:
        """Return the water account number and tariff class."""
        return f"{self.account_no} ({self.tariff_class})"


class Assessment(models.Model):
    """Record a payer's assessed amount, due date, and outstanding status."""

    STATUSES = [
        ("OPEN", "Open"),
        ("PART_PAID", "Part Paid"),
        ("PAID", "Paid"),
        ("ROLLED_OVER", "Rolled Over"),
    ]
    BILL_STATUSES = [
        ("DRAFT", "Draft"),
        ("REVIEW", "Review"),
        ("RELEASED", "Released"),
    ]

    payer = models.ForeignKey("payers.Payer", on_delete=models.CASCADE, related_name="assessments")
    revenue_type = models.ForeignKey("revenue.RevenueType", on_delete=models.PROTECT)
    water_account = models.ForeignKey(
        "billing.WaterAccount",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assessments",
    )
    billing_cycle = models.ForeignKey(
        "billing.BillingCycle",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="assessments",
    )
    billing_period = models.DateField(null=True, blank=True, db_index=True)
    control_number = models.CharField(max_length=40, unique=True, default=uuid.uuid4)
    amount_due = models.DecimalField(max_digits=14, decimal_places=2)
    current_charge = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    arrears_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    consumption_m3 = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    is_estimated = models.BooleanField(default=False)
    anomaly_flag = models.BooleanField(default=False)
    superseded_by = models.ForeignKey(
        "billing.Assessment",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="superseded_assessments",
    )
    currency = models.CharField(max_length=10, default="KES")
    penalty_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    due_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUSES, default="OPEN")
    bill_status = models.CharField(max_length=20, choices=BILL_STATUSES, default="RELEASED")

    class Meta:
        """Retain the original assessment constraints, index, and table."""

        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount_due__gt=0),
                name="assessment_amount_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(penalty_amount__gte=0),
                name="assessment_penalty_nonnegative",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "due_date"],
                name="billing_ass_status_ce990c_idx",
            ),
        ]


class MeterReading(models.Model):
    """Store a dated water-meter reading and its explicit exception type."""

    READING_TYPES = [
        ("ACTUAL", "Actual"),
        ("ROLLOVER", "Meter rollover"),
        ("REPLACEMENT", "Meter replacement"),
        ("ESTIMATED", "Estimated"),
    ]

    water_account = models.ForeignKey(
        WaterAccount,
        on_delete=models.CASCADE,
        related_name="meter_readings",
    )
    read_date = models.DateField()
    reading_value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    reading_type = models.CharField(max_length=20, choices=READING_TYPES, default="ACTUAL")
    note = models.CharField(max_length=500, blank=True)
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="entered_meter_readings",
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Allow only one reading per account on a given date."""

        constraints = [
            models.UniqueConstraint(
                fields=["water_account", "read_date"],
                name="unique_account_meter_reading_date",
            ),
            models.CheckConstraint(
                condition=models.Q(reading_value__isnull=True) | models.Q(reading_value__gte=0),
                name="meter_reading_nonnegative",
            ),
        ]
        indexes = [models.Index(fields=["water_account", "read_date"])]


class BillingCycle(models.Model):
    """Track a monthly bill run, review decision, and release state."""

    STATUSES = [
        ("DRAFT", "Draft"),
        ("REVIEW", "Review"),
        ("APPROVED", "Approved"),
        ("RELEASED", "Released"),
    ]

    period = models.DateField(unique=True)
    status = models.CharField(max_length=20, choices=STATUSES, default="DRAFT")
    summary = models.JSONField(default=dict, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_billing_cycles",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_billing_cycles",
    )
    released_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="released_billing_cycles",
    )
    review_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    released_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        """Keep cycle approvals separate from the monthly water assessments."""

        permissions = [
            ("approve_waterbillingcycle", "Can approve water billing cycle exceptions"),
            ("release_waterbillingcycle", "Can release water billing cycles"),
        ]

__all__ = [
    "Assessment",
    "FailedPaymentLog",
    "FmisJournalBatch",
    "IdempotencyRecord",
    "Payer",
    "PayerUser",
    "Payment",
    "RevenueType",
    "WaterAccount",
]
