"""Create a guarded, synthetic dataset for manually testing IRCUB workflows."""
import os
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError, call_command
from django.db import connection, transaction

from billing.models import Assessment, BillingCycle, MeterReading, WaterAccount
from billing.services.cycles import (
    record_meter_reading,
    release_billing_cycle,
    review_billing_cycle,
    run_monthly_billing,
)
from payers.models import Payer, PayerUser
from revenue.models import RevenueType


DEMO_PERIOD = date(2026, 12, 1)
DEMO_PAYER_TIN = "DEMO-IRCUB-2026-001"
DEMO_PAYER_NAME = "IRCUB Demo Household (Synthetic)"
DEMO_ACCOUNT_NO = "DEMO-WATER-001"
DEMO_METER_NO = "DEMO-METER-001"
DEMO_REVENUE_CODE = "DEMO_WATER"
DEMO_USERS = {
    "ircub_demo_admin": ("ircub-demo-admin@example.test", "System Administrator"),
    "ircub_demo_revenue": ("ircub-demo-revenue@example.test", "Revenue Officer"),
    "ircub_demo_supervisor": ("ircub-demo-supervisor@example.test", "Revenue Supervisor"),
    "ircub_demo_water": ("ircub-demo-water@example.test", "Water Billing Officer"),
    "ircub_demo_auditor": ("ircub-demo-auditor@example.test", "Auditor"),
    "ircub_demo_customer": ("ircub-demo-customer@example.test", "Taxpayer/Customer"),
}
DEMO_READINGS = [
    (date(2026, 8, 1), Decimal("1000.00")),
    (date(2026, 9, 1), Decimal("1010.00")),
    (date(2026, 10, 1), Decimal("1022.00")),
    (date(2026, 11, 1), Decimal("1035.00")),
    (date(2026, 12, 10), Decimal("1049.00")),
]


class Command(BaseCommand):
    """Provision demo-only users and a released water bill without deleting data."""

    help = "Create synthetic IRCUB demo users, payer, readings, and a released bill."

    def add_arguments(self, parser):
        """Require an explicit acknowledgement before writing to a remote database."""
        parser.add_argument(
            "--allow-remote",
            action="store_true",
            help="Acknowledge that the configured remote database is a development database.",
        )

    def handle(self, *args, **options):
        """Validate the target, then create or refresh only reserved demo records."""
        self._validate_target(options["allow_remote"])
        password = os.environ.get("DEMO_USER_PASSWORD", "")
        if not password:
            raise CommandError("Set DEMO_USER_PASSWORD to a strong demo-only password.")

        with transaction.atomic():
            call_command("seed_roles", stdout=self.stdout)
            groups = {
                name: Group.objects.get(name=name)
                for _, name in DEMO_USERS.values()
            }
            users = {
                username: self._ensure_demo_user(
                    username=username,
                    email=email,
                    role=groups[role_name],
                    password=password,
                )
                for username, (email, role_name) in DEMO_USERS.items()
            }
            payer = self._ensure_demo_payer()
            PayerUser.objects.get_or_create(
                user=users["ircub_demo_customer"],
                payer=payer,
            )
            revenue = self._ensure_demo_revenue_type()
            account = self._ensure_demo_account(payer)
            self._ensure_demo_readings(account, users["ircub_demo_water"])
            cycle = self._ensure_demo_cycle(
                account=account,
                water_officer=users["ircub_demo_water"],
                supervisor=users["ircub_demo_supervisor"],
            )
            bill = Assessment.objects.get(
                billing_cycle=cycle,
                water_account=account,
            )

        self.stdout.write(self.style.SUCCESS("Synthetic IRCUB demo data is ready."))
        for username, (email, role_name) in DEMO_USERS.items():
            self.stdout.write(f"{username} | {email} | {role_name}")
        self.stdout.write(f"Payer ID: {payer.pk}")
        self.stdout.write(f"Water account: {account.account_no}")
        self.stdout.write(
            f"Released demo bill: {bill.control_number} | "
            f"KES {bill.amount_due} | due {bill.due_date}"
        )
        self.stdout.write(f"Revenue type: {revenue.revenue_code}")

    def _validate_target(self, allow_remote: bool) -> None:
        """Prevent this demo seeder from running against production by default."""
        if not settings.DEBUG:
            raise CommandError("Demo seeding is permitted only while DEBUG is enabled.")
        host = (connection.settings_dict.get("HOST") or "").lower()
        if host not in {"", "localhost", "127.0.0.1", "::1"} and not allow_remote:
            raise CommandError(
                "The configured database is remote; use --allow-remote only for a "
                "confirmed development database."
            )

    def _ensure_demo_user(self, *, username, email, role, password):
        """Create or refresh one reserved demo login and its single role."""
        user_model = get_user_model()
        user = user_model.objects.filter(username__iexact=username).first()
        if user and (
            user.email.lower() != email.lower()
            or user.is_superuser
            or user.is_staff
        ):
            raise CommandError(
                f"Reserved demo username {username!r} belongs to a non-demo account."
            )
        if user is None:
            user = user_model(username=username, email=email)
        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError(
                f"DEMO_USER_PASSWORD does not meet the password policy: "
                f"{'; '.join(exc.messages)}"
            ) from exc
        user.email = email
        user.is_active = True
        user.set_password(password)
        user.save()
        user.groups.set([role])
        return user

    def _ensure_demo_payer(self) -> Payer:
        """Create the synthetic payer, refusing to reuse its TIN for other data."""
        payer, _created = Payer.objects.get_or_create(
            tin=DEMO_PAYER_TIN,
            defaults={
                "payer_type": "INDIVIDUAL",
                "full_name": DEMO_PAYER_NAME,
                "email": "demo-household@example.test",
            },
        )
        if payer.full_name != DEMO_PAYER_NAME or payer.payer_type != "INDIVIDUAL":
            raise CommandError("The reserved demo payer TIN is already used by other data.")
        return payer

    def _ensure_demo_revenue_type(self) -> RevenueType:
        """Create the one active synthetic WATER revenue type required by billing."""
        revenue, _created = RevenueType.objects.get_or_create(
            revenue_code=DEMO_REVENUE_CODE,
            defaults={
                "name": "Demo Water Charges",
                "category": "WATER",
                "gl_code": "DEMO-GL-WATER",
                "rate_type": "PER_UNIT",
                "rate": Decimal("1.0000"),
                "is_active": True,
            },
        )
        if (
            revenue.name != "Demo Water Charges"
            or revenue.category != "WATER"
            or not revenue.is_active
        ):
            raise CommandError("The reserved demo revenue code is already used by other data.")
        active_water_revenues = RevenueType.objects.filter(
            category="WATER",
            is_active=True,
        )
        if list(active_water_revenues.values_list("pk", flat=True)) != [DEMO_REVENUE_CODE]:
            raise CommandError(
                "Demo billing requires DEMO_WATER to be the only active WATER revenue type."
            )
        return revenue

    def _ensure_demo_account(self, payer: Payer) -> WaterAccount:
        """Create the demo water account without taking over a conflicting account."""
        account, _created = WaterAccount.objects.get_or_create(
            account_no=DEMO_ACCOUNT_NO,
            defaults={
                "payer": payer,
                "meter_no": DEMO_METER_NO,
                "tariff_class": "DOMESTIC",
                "status": "ACTIVE",
            },
        )
        if (
            account.payer_id != payer.pk
            or account.meter_no != DEMO_METER_NO
            or account.tariff_class != "DOMESTIC"
        ):
            raise CommandError("The reserved demo water account is already used by other data.")
        other_accounts = WaterAccount.objects.filter(status="ACTIVE").exclude(pk=account.pk)
        if other_accounts.exists():
            raise CommandError(
                "The demo billing cycle runs for every active water account. "
                "Use a development database with no other active accounts."
            )
        return account

    def _ensure_demo_readings(self, account: WaterAccount, actor) -> None:
        """Create chronologically valid synthetic meter readings for the demo month."""
        existing = {
            reading.read_date: reading
            for reading in MeterReading.objects.filter(
                water_account=account,
                read_date__in=[item[0] for item in DEMO_READINGS],
            )
        }
        if existing and len(existing) != len(DEMO_READINGS):
            raise CommandError(
                "Only some reserved demo readings exist; refusing to alter a partial set."
            )
        if existing:
            for read_date, reading_value in DEMO_READINGS:
                reading = existing[read_date]
                if (
                    reading.reading_type != "ACTUAL"
                    or reading.reading_value != reading_value
                ):
                    raise CommandError(
                        f"Reserved demo reading on {read_date} conflicts with existing data."
                    )
            return

        for read_date, reading_value in DEMO_READINGS:
            record_meter_reading(
                account=account,
                read_date=read_date,
                reading_type="ACTUAL",
                reading_value=reading_value,
                note="Demo meter reading",
                actor=actor,
            )

    def _ensure_demo_cycle(self, *, account, water_officer, supervisor) -> BillingCycle:
        """Run, review if needed, and release the demo water bill as separate actors."""
        cycle = BillingCycle.objects.filter(period=DEMO_PERIOD).first()
        if cycle:
            is_demo_cycle = (
                cycle.created_by_id == water_officer.pk
                and cycle.assessments.filter(water_account=account).exists()
            )
            if not is_demo_cycle or cycle.status != "RELEASED":
                raise CommandError(
                    "A billing cycle already exists for the demo period; refusing to "
                    "change a cycle that is not this released demo cycle."
                )
            return cycle

        cycle = run_monthly_billing(period=DEMO_PERIOD, actor=water_officer)
        if cycle.status == "REVIEW":
            cycle = review_billing_cycle(
                cycle=cycle,
                actor=supervisor,
                note="Demo cycle review",
            )
        return release_billing_cycle(cycle=cycle, actor=supervisor)
