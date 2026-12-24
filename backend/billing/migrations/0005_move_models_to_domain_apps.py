"""Transfer Django model ownership without renaming or recreating data tables."""
import django.db.models.deletion
from django.db import migrations
from django.db import models


MODEL_MOVES = (
    ("payer", "payers"),
    ("payeruser", "payers"),
    ("revenuetype", "revenue"),
    ("payment", "payments"),
    ("failedpaymentlog", "payments"),
    ("idempotencyrecord", "payments"),
    ("fmisjournalbatch", "reconciliation"),
)


def move_content_types_to_domain_apps(apps, schema_editor):
    """Keep existing role permissions attached to their renamed domain labels."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    database = schema_editor.connection.alias
    for model_name, app_label in MODEL_MOVES:
        ContentType.objects.using(database).filter(
            app_label="billing",
            model=model_name,
        ).update(app_label=app_label)


def move_content_types_to_billing(apps, schema_editor):
    """Restore the legacy model labels if this ownership migration is reversed."""
    ContentType = apps.get_model("contenttypes", "ContentType")
    database = schema_editor.connection.alias
    for model_name, app_label in MODEL_MOVES:
        ContentType.objects.using(database).filter(
            app_label=app_label,
            model=model_name,
        ).update(app_label="billing")


class Migration(migrations.Migration):
    """Remove old billing model state after domain state is registered."""

    dependencies = [
        ("billing", "0004_alter_assessment_currency_alter_payment_currency"),
        ("payers", "0001_domain_models"),
        ("revenue", "0001_domain_models"),
        ("reconciliation", "0001_domain_models"),
        ("payments", "0001_domain_models"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [
        migrations.RunPython(
            move_content_types_to_domain_apps,
            move_content_types_to_billing,
        ),
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.AlterField(
                    model_name="assessment",
                    name="payer",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="assessments",
                        to="payers.payer",
                    ),
                ),
                migrations.AlterField(
                    model_name="assessment",
                    name="revenue_type",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="revenue.revenuetype",
                    ),
                ),
                migrations.AlterField(
                    model_name="wateraccount",
                    name="payer",
                    field=models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="water_accounts",
                        to="payers.payer",
                    ),
                ),
                migrations.DeleteModel(name="Payment"),
                migrations.DeleteModel(name="PayerUser"),
                migrations.DeleteModel(name="Payer"),
                migrations.DeleteModel(name="RevenueType"),
                migrations.DeleteModel(name="FailedPaymentLog"),
                migrations.DeleteModel(name="IdempotencyRecord"),
                migrations.DeleteModel(name="FmisJournalBatch"),
            ],
            database_operations=[],
        ),
    ]
