"""Targets and actionable alerts used by revenue and water dashboards."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class RevenueTarget(models.Model):
    """Store a monthly collection target per revenue stream and currency."""

    revenue_type = models.ForeignKey(
        "revenue.RevenueType",
        on_delete=models.PROTECT,
        related_name="monthly_targets",
    )
    target_month = models.DateField()
    currency = models.CharField(
        max_length=10,
        default="KES",
        choices=[("KES", "KES"), ("USD", "USD"), ("SOS", "SOS")],
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_revenue_targets",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Prevent multiple targets for one revenue code, month, and currency."""

        constraints = [
            models.UniqueConstraint(
                fields=["revenue_type", "target_month", "currency"],
                name="unique_monthly_revenue_target",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="revenue_target_amount_positive",
            ),
        ]

    def clean(self) -> None:
        """Require target months to use their first calendar day."""
        if self.target_month and self.target_month.day != 1:
            raise ValidationError({"target_month": "Use the first day of the target month."})


class DashboardAlert(models.Model):
    """Persist a deduplicated revenue anomaly until an authorized user acknowledges it."""

    ALERT_TYPES = [
        ("COLLECTION_DROP", "Collection drop"),
        ("REVERSAL_SPIKE", "Reversal spike"),
    ]

    alert_key = models.CharField(max_length=120, unique=True)
    alert_type = models.CharField(max_length=30, choices=ALERT_TYPES)
    severity = models.CharField(max_length=20, default="WARNING")
    message = models.CharField(max_length=300)
    details = models.JSONField(default=dict, blank=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="acknowledged_dashboard_alerts",
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Expose a separate permission for alert acknowledgement."""

        ordering = ["-created_at", "-id"]
        permissions = [
            ("acknowledge_dashboardalert", "Can acknowledge dashboard anomaly alerts"),
        ]
