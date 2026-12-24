"""Move payer model state while leaving existing billing tables untouched."""
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Register payer-owned models without recreating their existing tables."""

    initial = True

    dependencies = [
        ("billing", "0004_alter_assessment_currency_alter_payment_currency"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Payer",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("payer_type", models.CharField(choices=[("INDIVIDUAL", "Individual"), ("BUSINESS", "Business")], max_length=20)),
                        ("full_name", models.CharField(max_length=150)),
                        ("tin", models.CharField(max_length=30, unique=True)),
                        ("phone", models.CharField(blank=True, max_length=30)),
                        ("email", models.EmailField(blank=True, max_length=254)),
                        ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                    ],
                    options={
                        "db_table": "billing_payer",
                        "permissions": [
                            ("make_own_payment", "Can make payments for linked payer profiles"),
                            ("view_own_account", "Can view linked payer profiles"),
                        ],
                    },
                ),
                migrations.CreateModel(
                    name="PayerUser",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        ("payer", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="user_links", to="payers.payer")),
                        ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="payer_links", to=settings.AUTH_USER_MODEL)),
                    ],
                    options={
                        "db_table": "billing_payeruser",
                        "constraints": [
                            models.UniqueConstraint(fields=("user", "payer"), name="unique_user_payer_link"),
                        ],
                    },
                ),
            ],
            database_operations=[],
        ),
    ]
