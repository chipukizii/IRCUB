"""API tests for revenue-type configuration and its audit trail."""
import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from audit.models import AuditEvent
from revenue.models import RevenueType


class RevenueTypeConfigurationApiTests(TestCase):
    """Verify authorized revenue-type configuration and validation behavior."""

    def setUp(self):
        """Create an administrator session for configuration endpoint tests."""
        self.user = get_user_model().objects.create_superuser(
            username="revenue-admin",
            email="admin@example.test",
            password="Secure-test-Password-123",
        )
        self.client = Client()
        self.client.force_login(self.user)

    def test_create_and_update_revenue_type_records_audit_events(self):
        """A valid configuration can be updated and each mutation is audited."""
        created = self.client.post(
            "/api/revenue-types/",
            data=json.dumps({
                "revenue_code": "LICENCE_1",
                "name": "Business licence",
                "category": "TAX",
                "gl_code": "GL_4010",
                "rate_type": "FLAT",
                "rate": "25.0000",
            }),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["revenue_type"]["revenue_code"], "LICENCE_1")
        self.assertEqual(AuditEvent.objects.filter(action="revenue.type_created").count(), 1)

        updated = self.client.patch(
            "/api/revenue-types/LICENCE_1/",
            data=json.dumps({"gl_code": "GL_4020", "is_active": False}),
            content_type="application/json",
        )

        self.assertEqual(updated.status_code, 200, updated.content)
        self.assertEqual(updated.json()["revenue_type"]["gl_code"], "GL_4020")
        self.assertFalse(updated.json()["revenue_type"]["is_active"])
        self.assertEqual(AuditEvent.objects.filter(action="revenue.type_updated").count(), 1)

    def test_invalid_revenue_type_fields_are_rejected(self):
        """Unknown and malformed revenue fields never create a database record."""
        response = self.client.post(
            "/api/revenue-types/",
            data=json.dumps({
                "revenue_code": "INVALID",
                "name": "Invalid",
                "category": "OTHER",
                "gl_code": "GL_1",
            }),
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(RevenueType.objects.filter(pk="INVALID").exists())

    def test_revenue_name_must_be_five_to_twenty_characters(self):
        """Reject display names outside the shared human-text length range."""
        for name in ("Tax", "R" * 21):
            with self.subTest(name=name):
                response = self.client.post(
                    "/api/revenue-types/",
                    data=json.dumps({
                        "revenue_code": "LENGTH_TEST",
                        "name": name,
                        "category": "TAX",
                        "gl_code": "GL_4010",
                        "rate_type": "FLAT",
                    }),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertIn("5 and 20", response.json()["error"])
        self.assertFalse(RevenueType.objects.filter(pk="LENGTH_TEST").exists())
