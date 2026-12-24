"""Focused tests for dashboard date-window helpers."""
import json
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings
from redis.exceptions import RedisError

from audit.models import AuditEvent
from dashboard.models import RevenueTarget
from dashboard.services.analytics import _shift_month
from dashboard.services.reporting_cache import (
    DASHBOARD_SUMMARY_CACHE_KEY,
    get_dashboard_summary_report,
    get_revenue_summary_report,
    invalidate_dashboard_summary_cache,
    invalidate_revenue_summary_cache,
)
from revenue.models import RevenueType


class DashboardMonthWindowTests(SimpleTestCase):
    """Verify month arithmetic across year boundaries."""

    def test_shift_month_handles_year_boundaries_and_leap_dates(self):
        """Month offsets always produce a valid first-of-month date."""
        self.assertEqual(_shift_month(date(2024, 1, 31), -1), date(2023, 12, 1))
        self.assertEqual(_shift_month(date(2024, 2, 29), 10), date(2024, 12, 1))
        self.assertEqual(_shift_month(date(2024, 12, 15), 1), date(2025, 1, 1))


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "dashboard-report-cache-tests",
        }
    }
)
class DashboardReportCacheTests(TestCase):
    """Verify reporting cache hits, targeted invalidation, and Redis outage fallback."""

    def setUp(self):
        """Start each cache test with empty local report keys."""
        cache.clear()

    @patch("dashboard.services.reporting_cache.get_dashboard_summary")
    @patch("dashboard.services.reporting_cache._build_revenue_summary_report")
    def test_reports_are_cached_and_invalidated_by_their_write_scopes(
        self,
        build_revenue_summary,
        build_dashboard_summary,
    ):
        """Repeated reports use cached aggregates until the matching invalidator runs."""
        build_revenue_summary.return_value = [{"total_collected": "10.00"}]
        build_dashboard_summary.return_value = {"period": "2026-12-01"}

        self.assertEqual(get_revenue_summary_report(), get_revenue_summary_report())
        self.assertEqual(get_dashboard_summary_report(), get_dashboard_summary_report())
        build_revenue_summary.assert_called_once()
        build_dashboard_summary.assert_called_once()

        invalidate_dashboard_summary_cache()
        get_dashboard_summary_report()
        self.assertEqual(build_dashboard_summary.call_count, 2)

        invalidate_revenue_summary_cache()
        get_revenue_summary_report()
        self.assertEqual(build_revenue_summary.call_count, 2)

    @patch("backendcore.cache_utils.cache.get", side_effect=RedisError("Redis unavailable"))
    @patch("dashboard.services.reporting_cache.get_dashboard_summary")
    def test_dashboard_report_falls_back_to_database_when_redis_is_unavailable(
        self,
        build_dashboard_summary,
        _cache_get,
    ):
        """A Redis read outage is logged and the aggregate is still returned."""
        build_dashboard_summary.return_value = {"period": "2026-12-01"}

        self.assertEqual(get_dashboard_summary_report(), {"period": "2026-12-01"})
        build_dashboard_summary.assert_called_once()


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "revenue-target-cache-tests",
        }
    }
)
class RevenueTargetApiTests(TestCase):
    """Verify target creation, filtering, duplicate protection, and input validation."""

    def setUp(self):
        """Create an administrator and an active revenue stream for target tests."""
        cache.clear()
        self.user = get_user_model().objects.create_superuser(
            username="target-admin",
            email="target-admin@example.test",
            password="Secure-test-Password-123",
        )
        self.client = Client()
        self.client.force_login(self.user)
        self.revenue_type = RevenueType.objects.create(
            revenue_code="WATER_TARGET",
            name="Water tariff",
            category="WATER",
            gl_code="GL_5100",
        )

    def test_create_filter_and_reject_duplicate_monthly_target(self):
        """Targets retain their currency, support month filters, and prevent duplicates."""
        cache.set(DASHBOARD_SUMMARY_CACHE_KEY, {"stale": True}, timeout=30)
        payload = {
            "revenue_code": self.revenue_type.revenue_code,
            "target_month": "2026-05",
            "currency": "KES",
            "amount": "12500.00",
        }
        created = self.client.post(
            "/api/dashboard/targets/",
            data=json.dumps(payload),
            content_type="application/json",
        )

        self.assertEqual(created.status_code, 201)
        self.assertIsNone(cache.get(DASHBOARD_SUMMARY_CACHE_KEY))
        self.assertEqual(created.json()["target"]["target_month"], "2026-05-01")
        self.assertEqual(AuditEvent.objects.filter(action="dashboard.revenue_target_created").count(), 1)

        filtered = self.client.get("/api/dashboard/targets/?target_month=2026-05")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(filtered.json()["count"], 1)
        self.assertEqual(filtered.json()["results"][0]["currency"], "KES")

        cache.set(DASHBOARD_SUMMARY_CACHE_KEY, {"stale": True}, timeout=30)
        updated = self.client.patch(
            f"/api/dashboard/targets/{created.json()['target']['id']}/",
            data=json.dumps({"amount": "13000.00"}),
            content_type="application/json",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertIsNone(cache.get(DASHBOARD_SUMMARY_CACHE_KEY))
        self.assertEqual(updated.json()["target"]["amount"], "13000.00")

        duplicate = self.client.post(
            "/api/dashboard/targets/",
            data=json.dumps(payload),
            content_type="application/json",
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(RevenueTarget.objects.count(), 1)

    def test_invalid_target_inputs_are_rejected(self):
        """Invalid month, unsupported currency, and non-positive amounts are rejected."""
        for field_values in (
            {"target_month": "2026-13"},
            {"currency": "EUR"},
            {"amount": "0"},
        ):
            payload = {
                "revenue_code": self.revenue_type.revenue_code,
                "target_month": "2026-05",
                "currency": "KES",
                "amount": "100.00",
                **field_values,
            }
            response = self.client.post(
                "/api/dashboard/targets/",
                data=json.dumps(payload),
                content_type="application/json",
            )
            self.assertEqual(response.status_code, 400)

        self.assertEqual(RevenueTarget.objects.count(), 0)
