"""Move payment model state without changing the existing billing tables."""
import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    """Register payment records under their domain app."""

    initial = True

    dependencies = [
        ("billing", "0004_alter_assessment_currency_alter_payment_currency"),
        ("payers", "0001_domain_models"),
        ("revenue", "0001_domain_models"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Payment",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("currency", models.CharField(default="KES", max_length=10)),
                        ("channel", models.CharField(choices=[("BANK", "Bank"), ("MOBILE_MONEY", "Mobile Money"), ("CASH", "Cash")], max_length=20)),
                        ("external_ref", models.CharField(max_length=80, unique=True)),
                        ("paid_at", models.DateTimeField(default=django.utils.timezone.now)),
                        ("fmis_status", models.CharField(choices=[("PENDING", "Pending"), ("PROCESSING", "Processing"), ("POSTED", "Posted"), ("FAILED", "Failed")], default="PENDING", max_length=20)),
                        ("fmis_batch_ref", models.CharField(blank=True, max_length=80)),
                        ("assessment", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="payments", to="billing.assessment")),
                        ("payer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payments", to="payers.payer")),
                        ("revenue_type", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to="revenue.revenuetype")),
                    ],
                    options={
                        "db_table": "billing_payment",
                        "permissions": [
                            ("approve_payment", "Can approve payment actions"),
                            ("reverse_payment", "Can reverse payment actions"),
                        ],
                        "indexes": [
                            models.Index(fields=["paid_at", "fmis_status"], name="billing_pay_paid_at_b10082_idx"),
                            models.Index(fields=["revenue_type", "paid_at"], name="billing_pay_revenue_235556_idx"),
                            models.Index(fields=["payer", "paid_at"], name="billing_pay_payer_i_3733a6_idx"),
                        ],
                        "constraints": [
                            models.CheckConstraint(condition=models.Q(("amount__gt", 0)), name="payment_amount_positive"),
                        ],
                    },
                ),
                migrations.CreateModel(
                    name="FailedPaymentLog",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("external_ref", models.CharField(blank=True, max_length=80)),
                        ("raw_payload", models.JSONField()),
                        ("reason", models.TextField()),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                    ],
                    options={"db_table": "billing_failedpaymentlog"},
                ),
                migrations.CreateModel(
                    name="IdempotencyRecord",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("key", models.CharField(max_length=120, unique=True)),
                        ("request_hash", models.CharField(max_length=64)),
                        ("status", models.CharField(choices=[("PROCESSING", "Processing"), ("COMPLETED", "Completed"), ("FAILED", "Failed")], default="PROCESSING", max_length=12)),
                        ("response_payload", models.JSONField(blank=True, null=True)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                    ],
                    options={"db_table": "billing_idempotencyrecord"},
                ),
            ],
            database_operations=[],
        ),
    ]
