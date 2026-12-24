"""Tests for administrator role-choice caching."""
from datetime import date
from io import StringIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings

from accounts.role_cache import (
    ROLE_COLLECTION_CACHE_KEY,
    get_role_collection,
)


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "administrator-role-cache-tests",
        }
    }
)
class RoleCollectionCacheTests(TestCase):
    """Verify role choices are cached and refreshed after role changes."""

    def setUp(self):
        """Clear cached role data before each test."""
        cache.clear()

    @patch("accounts.role_cache._build_role_collection")
    def test_role_collection_uses_the_cached_result(self, build_collection):
        """A repeated role-choice request does not rebuild the database payload."""
        expected = {"results": [], "available_permissions": ["auth.view_group"]}
        build_collection.return_value = expected

        self.assertEqual(get_role_collection(), expected)
        self.assertEqual(get_role_collection(), expected)
        build_collection.assert_called_once()

    def test_role_api_invalidates_cached_choices_after_creating_a_role(self):
        """Creating a role makes the next dropdown load include its current permissions."""
        administrator = get_user_model().objects.create_superuser(
            username="role-cache-admin",
            email="role-cache-admin@example.test",
            password="Secure-test-Password-123",
        )
        client = Client()
        client.force_login(administrator)
        cache.set(
            ROLE_COLLECTION_CACHE_KEY,
            {"results": [], "available_permissions": []},
            timeout=300,
        )

        response = client.post(
            "/api/admin/roles/",
            data=json.dumps({"name": "Cache Test Role", "permissions": ["auth.view_group"]}),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            any(role["name"] == "Cache Test Role" for role in get_role_collection()["results"])
        )


class UserPasswordPolicyTests(TestCase):
    """Verify user creation enforces length and mixed-case digit requirements."""

    def setUp(self):
        """Create an administrator allowed to create test user accounts."""
        self.administrator = get_user_model().objects.create_superuser(
            username="password-policy-admin",
            email="password-policy-admin@example.test",
            password="Secure-test-Password-123",
        )
        self.client = Client()
        self.client.force_login(self.administrator)

    def create_user(self, password: str):
        """Submit a new account request using the provided password."""
        return self.client.post(
            "/api/admin/users/",
            data=json.dumps(
                {
                    "username": "password-policy-user",
                    "email": "password-policy-user@example.test",
                    "password": password,
                    "roles": [],
                    "payer_ids": [],
                }
            ),
            content_type="application/json",
        )

    def test_password_must_be_eight_characters_with_mixed_case_and_a_number(self):
        """Reject short passwords and passwords missing any required character class."""
        for password in ("Aa1", "QX7NV4MP", "qxmvbzte47", "Qxmvbzte"):
            with self.subTest(password=password):
                self.assertEqual(self.create_user(password).status_code, 400)

        response = self.create_user("Qx4mvz8P")
        self.assertEqual(response.status_code, 201)
        user = get_user_model().objects.get(username="password-policy-user")
        self.assertTrue(user.check_password("Qx4mvz8P"))


class LoginIdentifierTests(TestCase):
    """Verify login supports usernames and unambiguous email addresses."""

    def setUp(self):
        """Create a user with a valid password for authentication tests."""
        self.user = get_user_model().objects.create_user(
            username="login-test-user",
            email="login-test@example.test",
            password="Secure-test-Password-123",
        )
        self.client = Client()

    def login(self, identifier: str):
        """Submit a login request using the supplied username or email."""
        return self.client.post(
            "/api/auth/login/",
            data=json.dumps(
                {"username": identifier, "password": "Secure-test-Password-123"}
            ),
            content_type="application/json",
        )

    def test_login_accepts_username(self):
        """The existing username login behavior continues to work."""
        self.assertEqual(self.login("login-test-user").status_code, 200)

    def test_login_accepts_case_insensitive_unique_email(self):
        """A unique email address can be used as the login identifier."""
        self.assertEqual(self.login("LOGIN-TEST@EXAMPLE.TEST").status_code, 200)

    def test_login_rejects_an_email_shared_by_multiple_users(self):
        """Ambiguous email addresses never select an account arbitrarily."""
        get_user_model().objects.create_user(
            username="second-login-test-user",
            email="login-test@example.test",
            password="Another-secure-Password-456",
        )
        self.assertEqual(self.login("login-test@example.test").status_code, 401)


class SeedRolePermissionTests(TestCase):
    """Verify seeded operational roles include permissions required by their pages."""

    def test_water_billing_officer_can_read_assessments_and_revenue_types(self):
        """The water billing workflow can load both assessment and revenue data."""
        call_command("seed_roles")
        role = Group.objects.get(name="Water Billing Officer")
        user = get_user_model().objects.create_user(
            username="water-billing-role-test",
            password="Secure-test-Password-123",
        )
        user.groups.add(role)

        self.assertTrue(user.has_perm("billing.view_assessment"))
        self.assertTrue(user.has_perm("revenue.view_revenuetype"))

    def test_revenue_supervisor_can_read_revenue_types_for_target_management(self):
        """Target managers can load the revenue choices required by their form."""
        call_command("seed_roles")
        role = Group.objects.get(name="Revenue Supervisor")
        user = get_user_model().objects.create_user(
            username="revenue-supervisor-role-test",
            password="Secure-test-Password-123",
        )
        user.groups.add(role)

        self.assertTrue(user.has_perm("dashboard.view_revenuetarget"))
        self.assertTrue(user.has_perm("revenue.view_revenuetype"))
        self.assertTrue(user.has_perm("billing.view_wateraccount"))
        self.assertTrue(user.has_perm("billing.approve_waterbillingcycle"))
        self.assertTrue(user.has_perm("billing.release_waterbillingcycle"))

    def test_system_administrator_can_view_and_post_fmis_batches(self):
        """The administrator can open Reconciliation as well as post batches."""
        call_command("seed_roles")
        role = Group.objects.get(name="System Administrator")
        user = get_user_model().objects.create_user(
            username="system-admin-role-test",
            password="Secure-test-Password-123",
        )
        user.groups.add(role)

        self.assertTrue(user.has_perm("reconciliation.view_fmisjournalbatch"))
        self.assertTrue(user.has_perm("reconciliation.post_fmisjournalbatch"))


class RoleNameValidationTests(TestCase):
    """Verify custom role labels use the shared 5–20 character text rule."""

    def setUp(self):
        """Create an administrator session for role-configuration validation."""
        self.admin = get_user_model().objects.create_superuser(
            username="role-name-admin",
            email="role-admin@example.test",
            password="Secure-test-Password-123",
        )
        self.client = Client()
        self.client.force_login(self.admin)

    def test_rejects_role_names_outside_five_to_twenty_characters(self):
        """Reject too-short and overlong custom role names before creating groups."""
        for name in ("Four", "R" * 21):
            with self.subTest(name=name):
                response = self.client.post(
                    "/api/admin/roles/",
                    data=json.dumps({"name": name, "permissions": []}),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("5 and 20", response.json()["error"])


@override_settings(DEBUG=True)
class DemoSeedCommandTests(TestCase):
    """Verify the guarded demo command creates a repeatable, released bill."""

    def test_demo_seed_is_safe_to_rerun(self):
        """Create demo access and water data once without duplicating them on rerun."""
        with patch.dict(
            "os.environ",
            {"DEMO_USER_PASSWORD": "T8m!qV2xP9rK6sW4"},
        ):
            call_command("seed_demo_data", stdout=StringIO())
            call_command("seed_demo_data", stdout=StringIO())

        from billing.models import Assessment, BillingCycle, MeterReading, WaterAccount
        from payers.models import Payer, PayerUser

        self.assertEqual(
            get_user_model().objects.filter(username__startswith="ircub_demo_").count(),
            6,
        )
        self.assertEqual(Payer.objects.filter(tin="DEMO-IRCUB-2026-001").count(), 1)
        self.assertEqual(WaterAccount.objects.filter(account_no="DEMO-WATER-001").count(), 1)
        self.assertEqual(
            MeterReading.objects.filter(water_account__account_no="DEMO-WATER-001").count(),
            5,
        )
        cycle = BillingCycle.objects.get(period=date(2026, 12, 1))
        self.assertEqual(cycle.status, "RELEASED")
        bill = Assessment.objects.get(
            billing_cycle=cycle,
            water_account__account_no="DEMO-WATER-001",
        )
        self.assertEqual(bill.bill_status, "RELEASED")
        customer = get_user_model().objects.get(username="ircub_demo_customer")
        self.assertTrue(PayerUser.objects.filter(user=customer, payer=bill.payer).exists())
        self.assertTrue(customer.has_perm("payers.view_own_account"))
