"""Move revenue-type model state while retaining its existing database table."""
from django.db import migrations, models


class Migration(migrations.Migration):
    """Register the revenue model under its domain app without table changes."""

    initial = True

    dependencies = [
        ("billing", "0004_alter_assessment_currency_alter_payment_currency"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="RevenueType",
                    fields=[
                        ("revenue_code", models.CharField(max_length=30, primary_key=True, serialize=False)),
                        ("name", models.CharField(max_length=120)),
                        ("category", models.CharField(choices=[("TAX", "Tax"), ("WATER", "Water")], max_length=10)),
                        ("gl_code", models.CharField(max_length=30)),
                        ("is_active", models.BooleanField(default=True)),
                    ],
                    options={"db_table": "billing_revenuetype"},
                ),
            ],
            database_operations=[],
        ),
    ]
