"""Revenue-type model used by assessments, payments, and reporting."""
from django.core.exceptions import ValidationError
from django.db import models


class RevenueType(models.Model):
    """Identify a collectible revenue stream and its general-ledger account."""

    CATEGORIES = [("TAX", "Tax"), ("WATER", "Water")]
    RATE_TYPES = [
        ("FLAT", "Flat amount"),
        ("PER_UNIT", "Per unit"),
        ("PERCENT", "Percentage"),
    ]

    revenue_code = models.CharField(max_length=30, primary_key=True)
    name = models.CharField(max_length=120)
    category = models.CharField(max_length=10, choices=CATEGORIES)
    gl_code = models.CharField(max_length=30)
    rate_type = models.CharField(max_length=20, choices=RATE_TYPES, default="FLAT")
    rate = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    effective_from = models.DateField(null=True, blank=True)
    effective_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        """Keep the original revenue-type table during the app ownership migration."""

        db_table = "billing_revenuetype"

    def clean(self) -> None:
        """Reject negative configured rates and backwards effective date ranges."""
        errors = {}
        if self.rate is not None and self.rate < 0:
            errors["rate"] = "Rate cannot be negative."
        if self.effective_from and self.effective_to and self.effective_to < self.effective_from:
            errors["effective_to"] = "Effective end date cannot be before its start date."
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        """Return the revenue code and category for admin and shell output."""
        return f"{self.revenue_code} ({self.category})"
