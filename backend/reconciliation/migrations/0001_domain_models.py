"""Move FMIS journal model state without recreating its existing table."""
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    """Register FMIS journal batches under their domain app."""

    initial = True

    dependencies = [
        ("billing", "0004_alter_assessment_currency_alter_payment_currency"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="FmisJournalBatch",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("batch_date", models.DateField()),
                        ("total_debits", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("total_credits", models.DecimalField(decimal_places=2, max_digits=14)),
                        ("currency_totals", models.JSONField(default=dict)),
                        ("journal_lines", models.JSONField()),
                        ("status", models.CharField(choices=[("PENDING", "Pending"), ("POSTED", "Posted"), ("FAILED", "Failed")], default="PENDING", max_length=20)),
                        ("attempts", models.PositiveIntegerField(default=0)),
                        ("fmis_reference", models.CharField(blank=True, max_length=80)),
                        ("last_error", models.TextField(blank=True)),
                        ("updated_at", models.DateTimeField(auto_now=True)),
                    ],
                    options={"db_table": "billing_fmisjournalbatch"},
                ),
            ],
            database_operations=[],
        ),
    ]
