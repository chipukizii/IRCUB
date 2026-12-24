"""Create the evaluation's baseline roles while preserving database-driven permissions."""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError

from accounts.role_cache import invalidate_role_collection_cache


ROLE_PERMISSIONS = {
    "System Administrator": [
        "auth.add_user",
        "auth.change_user",
        "auth.view_user",
        "auth.add_group",
        "auth.change_group",
        "auth.view_group",
        "payers.add_payer",
        "payers.change_payer",
        "payers.view_payer",
        "payers.review_payer_duplicates",
        "audit.view_auditevent",
        "revenue.add_revenuetype",
        "revenue.change_revenuetype",
        "revenue.view_revenuetype",
        "billing.add_assessment",
        "billing.change_assessment",
        "billing.view_assessment",
        "payments.add_payment",
        "payments.change_payment",
        "payments.view_payment",
        "payments.approve_payment",
        "payments.reverse_payment",
        "payments.approve_payment_reversal",
        "payments.view_paymentreversalrequest",
        "billing.add_wateraccount",
        "billing.change_wateraccount",
        "billing.view_wateraccount",
        "billing.add_meterreading",
        "billing.view_meterreading",
        "billing.add_billingcycle",
        "billing.view_billingcycle",
        "billing.approve_waterbillingcycle",
        "billing.release_waterbillingcycle",
        "reconciliation.view_fmisjournalbatch",
        "reconciliation.post_fmisjournalbatch",
        "dashboard.add_revenuetarget",
        "dashboard.change_revenuetarget",
        "dashboard.view_revenuetarget",
        "dashboard.acknowledge_dashboardalert",
        "dashboard.view_dashboardalert",
    ],
    "Revenue Supervisor": [
        "payments.view_payment",
        "billing.view_assessment",
        "reconciliation.view_fmisjournalbatch",
        "reconciliation.post_fmisjournalbatch",
        "audit.view_auditevent",
        "billing.view_billingcycle",
        "billing.view_wateraccount",
        "billing.view_meterreading",
        "billing.approve_waterbillingcycle",
        "billing.release_waterbillingcycle",
        "payers.review_payer_duplicates",
        "payments.approve_payment",
        "payments.reverse_payment",
        "payments.approve_payment_reversal",
        "payments.view_paymentreversalrequest",
        "dashboard.add_revenuetarget",
        "dashboard.change_revenuetarget",
        "dashboard.view_revenuetarget",
        "revenue.view_revenuetype",
        "dashboard.acknowledge_dashboardalert",
        "dashboard.view_dashboardalert",
    ],
    "Revenue Officer": [
        "payers.add_payer",
        "payers.view_payer",
        "billing.add_assessment",
        "billing.view_assessment",
        "payments.add_payment",
        "payments.view_payment",
        "revenue.view_revenuetype",
    ],
    "Water Billing Officer": [
        "billing.add_wateraccount",
        "billing.change_wateraccount",
        "billing.view_wateraccount",
        "billing.add_meterreading",
        "billing.view_meterreading",
        "billing.add_billingcycle",
        "billing.view_billingcycle",
        "billing.view_assessment",
        "payers.view_payer",
        "revenue.view_revenuetype",
    ],
    "Auditor": [
        "payers.view_payer",
        "revenue.view_revenuetype",
        "billing.view_assessment",
        "payments.view_payment",
        "billing.view_wateraccount",
        "billing.view_meterreading",
        "billing.view_billingcycle",
        "reconciliation.view_fmisjournalbatch",
        "audit.view_auditevent",
        "payments.view_paymentreversalrequest",
        "dashboard.view_revenuetarget",
        "dashboard.view_dashboardalert",
    ],
    "Taxpayer/Customer": [
        "payers.view_own_account",
        "payers.make_own_payment",
        "revenue.view_revenuetype",
    ],
}


class Command(BaseCommand):
    """Provision default groups and permissions for a new IRCUB database."""

    help = "Create or refresh the default IRCUB role groups and their permissions."

    def handle(self, *args, **options):
        """Create the baseline role groups after Django has installed model permissions."""
        for role_name, permission_names in ROLE_PERMISSIONS.items():
            resolved = []
            missing = []
            for full_name in permission_names:
                app_label, codename = full_name.split(".", 1)
                permission = Permission.objects.filter(
                    content_type__app_label=app_label,
                    codename=codename,
                ).first()
                if permission is None:
                    missing.append(full_name)
                else:
                    resolved.append(permission)
            if missing:
                raise CommandError(
                    f"Missing permissions for {role_name}: {', '.join(missing)}. "
                    "Run migrations before seeding roles."
                )
            group, _created = Group.objects.get_or_create(name=role_name)
            group.permissions.set(resolved)
        invalidate_role_collection_cache()
        self.stdout.write(self.style.SUCCESS("Default IRCUB roles are ready."))
