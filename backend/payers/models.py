"""Payer profile and authenticated-user linkage models."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class Payer(models.Model):
    """Represent an individual or business that can be assessed and billed."""

    PAYER_TYPES = [("INDIVIDUAL", "Individual"), ("BUSINESS", "Business")]

    payer_type = models.CharField(max_length=20, choices=PAYER_TYPES)
    full_name = models.CharField(max_length=150)
    tin = models.CharField(max_length=30, unique=True)
    national_id = models.CharField(max_length=40, blank=True, db_index=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Keep existing payer tables and define customer self-service permissions."""

        db_table = "billing_payer"
        permissions = [
            ("make_own_payment", "Can make payments for linked payer profiles"),
            ("view_own_account", "Can view linked payer profiles"),
            ("review_payer_duplicates", "Can review likely duplicate payer profiles"),
        ]

    def __str__(self) -> str:
        """Return the payer's human-readable display identity."""
        return f"{self.full_name} ({self.tin})"


class PayerUser(models.Model):
    """Link an authenticated user to only the payer profiles they may access."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="payer_links",
    )
    payer = models.ForeignKey(Payer, on_delete=models.CASCADE, related_name="user_links")

    class Meta:
        """Prevent duplicate user-to-payer self-service links."""

        db_table = "billing_payeruser"
        constraints = [
            models.UniqueConstraint(fields=["user", "payer"], name="unique_user_payer_link"),
        ]


class PayerDuplicateReview(models.Model):
    """Track a likely duplicate pair until a human confirms or dismisses it."""

    STATUSES = [
        ("OPEN", "Open"),
        ("CONFIRMED", "Confirmed duplicate"),
        ("NOT_DUPLICATE", "Not a duplicate"),
    ]

    payer = models.ForeignKey(Payer, on_delete=models.CASCADE, related_name="duplicate_reviews")
    candidate = models.ForeignKey(
        Payer,
        on_delete=models.CASCADE,
        related_name="duplicate_candidates",
    )
    matching_fields = models.JSONField(default=list)
    status = models.CharField(max_length=20, choices=STATUSES, default="OPEN")
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payer_duplicate_reviews",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        """Prevent duplicate review rows for the same canonical payer pair."""

        constraints = [
            models.UniqueConstraint(
                fields=["payer", "candidate"],
                name="unique_payer_duplicate_pair",
            ),
        ]
        indexes = [models.Index(fields=["status", "created_at"])]
