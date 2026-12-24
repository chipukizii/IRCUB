"""Unit and integration tests for all 5 Backend Programming questions."""
from decimal import Decimal
from datetime import date
import hashlib
import hmac
import json
import time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from dashboard.services.reporting_cache import (
    REVENUE_SUMMARY_CACHE_KEY,
    get_revenue_summary_report,
)
from audit.models import AuditEvent
from billing.models import Assessment, MeterReading, WaterAccount
from billing.services.cycles import (
    record_meter_reading,
    release_billing_cycle,
    review_billing_cycle,
    run_monthly_billing,
)
from payments.models import (
    ChannelStatement,
    ChannelStatementEntry,
    FailedPaymentLog,
    Payment,
)
from payments.services.payment_processor import process_payment_batch
from payments.services.reversals import (
    decide_payment_reversal,
    post_reversal_journal,
    request_payment_reversal,
)
from payments.services.status_checks import check_payment_status
from payers.models import Payer, PayerDuplicateReview, PayerUser
from payers.services.duplicates import flag_duplicate_candidates
from reconciliation.models import FmisJournalBatch
from reconciliation.services.fmis_poster import post_daily_collections_to_fmis
from revenue.models import RevenueType
from billing.services.water_billing import calculate_water_bill


class WaterBillCalculationTests(TestCase):
    """Q1: At least 5 unit tests covering boundaries, rollover, and estimated readings."""

    def test_zero_consumption_charges_only_fixed_service_fee(self):
        """A zero-volume meter period must still incur only the configured fixed charge."""
        result = calculate_water_bill(previous_reading=500, current_reading=500)
        self.assertEqual(result["consumption_m3"], Decimal("0.00"))
        self.assertEqual(result["usage_charge"], Decimal("0.00"))
        self.assertEqual(result["total_bill"], Decimal("200.00"))

    def test_tier_1_upper_boundary_10_m3(self):
        """The first tier applies inclusively through ten cubic metres."""
        # 10 m3 * 50 + 200 = 700
        result = calculate_water_bill(previous_reading=100, current_reading=110)
        self.assertEqual(result["consumption_m3"], Decimal("10.00"))
        self.assertEqual(result["usage_charge"], Decimal("500.00"))
        self.assertEqual(result["total_bill"], Decimal("700.00"))

    def test_tier_2_upper_boundary_30_m3(self):
        """Consumption at thirty cubic metres must stop before the third tier."""
        # (10 * 50) + (20 * 75) + 200 = 500 + 1500 + 200 = 2200
        result = calculate_water_bill(previous_reading=200, current_reading=230)
        self.assertEqual(result["consumption_m3"], Decimal("30.00"))
        self.assertEqual(result["usage_charge"], Decimal("2000.00"))
        self.assertEqual(result["total_bill"], Decimal("2200.00"))

    def test_tier_3_above_30_m3(self):
        """Consumption above thirty cubic metres uses all three progressive tiers."""
        # 45 m3 -> (10*50) + (20*75) + (15*110) + 200 = 500 + 1500 + 1650 + 200 = 3850
        result = calculate_water_bill(previous_reading=1000, current_reading=1045)
        self.assertEqual(result["consumption_m3"], Decimal("45.00"))
        self.assertEqual(result["total_bill"], Decimal("3850.00"))

    def test_5_digit_meter_rollover(self):
        """A five-digit meter reset must calculate the wrapped consumption correctly."""
        # 99,990 -> 00,015 = 25 m3 -> (10*50) + (15*75) + 200 = 1825
        result = calculate_water_bill(previous_reading=99990, current_reading=15)
        self.assertEqual(result["consumption_m3"], Decimal("25.00"))
        self.assertEqual(result["total_bill"], Decimal("1825.00"))

    def test_estimated_reading_uses_average_of_last_3_actuals(self):
        """An estimated reading uses the average of the three most recent actual usages."""
        # Avg of [10, 20, 30] = 20 m3 -> (10*50) + (10*75) + 200 = 1450
        result = calculate_water_bill(
            previous_reading=500,
            is_estimated=True,
            last_three_actual_consumptions=[10, 20, 30],
        )
        self.assertEqual(result["consumption_m3"], Decimal("20.00"))
        self.assertEqual(result["total_bill"], Decimal("1450.00"))

    def test_negative_reading_raises_value_error(self):
        """Negative meter readings are invalid instead of producing a bill."""
        with self.assertRaises(ValueError):
            calculate_water_bill(previous_reading=-5, current_reading=10)

    def test_non_numeric_reading_raises_validation_error(self):
        """Malformed meter readings become clear validation errors, not decimal exceptions."""
        with self.assertRaisesRegex(ValueError, "valid number"):
            calculate_water_bill(previous_reading="not-a-reading", current_reading=10)

    def test_estimate_uses_only_three_most_recent_actuals(self):
        """Older consumption values are ignored when more than three are supplied."""
        result = calculate_water_bill(
            previous_reading=0,
            is_estimated=True,
            last_three_actual_consumptions=[100, 10, 20, 30],
        )
        self.assertEqual(result["consumption_m3"], Decimal("20.00"))


class PaymentValidationConcurrencyAndApiTests(TransactionTestCase):
    """Q2, Q3, Q4, Q5 integration tests."""

    def setUp(self):
        """Create isolated payer and active/inactive revenue fixtures for API tests."""
        cache.clear()
        self.payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Amina Hassan",
            tin="TIN-10001",
            phone="+252610000001",
        )
        self.tax_rev = RevenueType.objects.create(
            revenue_code="BUS_LIC",
            name="Business License",
            category="TAX",
            gl_code="GL-4100",
            is_active=True,
        )
        self.water_rev = RevenueType.objects.create(
            revenue_code="WATER_BILL",
            name="Water Tariff",
            category="WATER",
            gl_code="GL-5100",
            is_active=True,
        )
        self.inactive_rev = RevenueType.objects.create(
            revenue_code="OLD_FEE",
            name="Inactive Fee",
            category="TAX",
            gl_code="GL-4999",
            is_active=False,
        )

    def _sign(self, body_bytes: bytes, timestamp: str) -> str:
        """Create the documented timestamp-bound test webhook signature."""
        return hmac.new(
            settings.PAYMENT_WEBHOOK_SECRET.encode("utf-8"),
            timestamp.encode("ascii") + b"." + body_bytes,
            hashlib.sha256,
        ).hexdigest()

    def test_parallel_batch_processing_and_rejection_logging(self):
        """Valid records are persisted once while invalid records retain rejection reasons."""
        records = [
            {"payer_id": self.payer.id, "revenue_code": "BUS_LIC", "amount": "150.00", "channel": "BANK", "external_ref": "REF-1"},
            {"payer_id": self.payer.id, "revenue_code": "WATER_BILL", "amount": "80.00", "channel": "BANK", "external_ref": "REF-2"},
            # Duplicate external_ref in same batch
            {"payer_id": self.payer.id, "revenue_code": "WATER_BILL", "amount": "80.00", "channel": "BANK", "external_ref": "REF-2"},
            # Invalid amount
            {"payer_id": self.payer.id, "revenue_code": "BUS_LIC", "amount": "-10.00", "channel": "BANK", "external_ref": "REF-3"},
            # Inactive revenue_code
            {"payer_id": self.payer.id, "revenue_code": "OLD_FEE", "amount": "50.00", "channel": "BANK", "external_ref": "REF-4"},
            # Non-existent payer
            {"payer_id": 999999, "revenue_code": "BUS_LIC", "amount": "50.00", "channel": "BANK", "external_ref": "REF-5"},
        ]
        summary = process_payment_batch(records)
        self.assertEqual(summary["received"], 6)
        self.assertEqual(summary["accepted"], 2)
        self.assertEqual(summary["rejected"], 4)
        self.assertEqual(Payment.objects.count(), 2)
        self.assertEqual(FailedPaymentLog.objects.count(), 4)

    def test_replaying_payment_batch_does_not_create_a_second_payment(self):
        """A repeated external reference is rejected without duplicating its payment."""
        record = {
            "payer_id": self.payer.id,
            "revenue_code": self.tax_rev.revenue_code,
            "amount": "125.00",
            "channel": "BANK",
            "external_ref": "REPLAY-REF-1",
        }

        first = process_payment_batch([record])
        replay = process_payment_batch([record])

        self.assertEqual(first["accepted"], 1)
        self.assertEqual(replay["accepted"], 0)
        self.assertEqual(replay["rejected"], 1)
        self.assertEqual(Payment.objects.filter(external_ref="REPLAY-REF-1").count(), 1)

    def test_replaying_daily_channel_statement_does_not_duplicate_entries(self):
        """A second upload for the same channel and date is rejected atomically."""
        user = get_user_model().objects.create_user(
            username="statement-uploader",
            password="Secure-test-Password-123",
        )
        uploader_role = Group.objects.create(name="Statement uploader")
        uploader_role.permissions.add(
            Permission.objects.get(
                content_type__app_label="payments",
                codename="add_payment",
            )
        )
        user.groups.add(uploader_role)
        client = Client()

        def upload():
            """Submit the same synthetic daily statement as a fresh multipart request."""
            return client.post(
                "/api/payments/statements/upload/",
                {
                    "channel": "BANK",
                    "statement_date": "2025-01-03",
                    "file": SimpleUploadedFile(
                        "bank-statement.csv",
                        b"external_ref,amount,currency\nSTATEMENT-REPLAY,50.00,KES\n",
                        content_type="text/csv",
                    ),
                },
            )

        client.force_login(user)
        first = upload()
        replay = upload()

        self.assertEqual(first.status_code, 201)
        self.assertEqual(replay.status_code, 409)
        self.assertEqual(ChannelStatement.objects.count(), 1)
        self.assertEqual(ChannelStatementEntry.objects.count(), 1)
        self.assertEqual(
            AuditEvent.objects.filter(action="payment.channel_statement_uploaded").count(),
            1,
        )

    def test_api_hmac_verification_and_idempotency_key(self):
        """Signed callbacks are accepted once, replays are stable, and bad signatures fail."""
        client = Client()
        payload = {
            "payer_id": self.payer.id,
            "revenue_code": "BUS_LIC",
            "amount": "200.00",
            "external_ref": "API-REF-100",
            "channel": "MOBILE_MONEY",
        }
        body = json.dumps(payload).encode("utf-8")
        timestamp = str(int(time.time()))

        # Invalid signature -> 401
        bad_resp = client.post(
            "/api/payments/callback/",
            data=body,
            content_type="application/json",
            HTTP_X_SIGNATURE="invalid",
            HTTP_X_TIMESTAMP=timestamp,
            HTTP_IDEMPOTENCY_KEY="idem-1",
        )
        self.assertEqual(bad_resp.status_code, 401)

        # Valid signature -> 200
        sig = self._sign(body, timestamp)
        ok_resp = client.post(
            "/api/payments/callback/",
            data=body,
            content_type="application/json",
            HTTP_X_SIGNATURE=sig,
            HTTP_X_TIMESTAMP=timestamp,
            HTTP_IDEMPOTENCY_KEY="idem-1",
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp.json()["accepted"], 1)

        # Replay with same Idempotency-Key -> does not re-process
        replay_resp = client.post(
            "/api/payments/callback/",
            data=body,
            content_type="application/json",
            HTTP_X_SIGNATURE=sig,
            HTTP_X_TIMESTAMP=timestamp,
            HTTP_IDEMPOTENCY_KEY="idem-1",
        )
        self.assertEqual(replay_resp.status_code, 200)
        self.assertTrue(replay_resp.json()["idempotent_replay"])
        self.assertEqual(Payment.objects.count(), 1)

    def test_fmis_posting_success_and_retry_failure(self):
        """Daily posting balances journals and retries failed FMIS calls three times."""
        today = timezone.now().date()
        Payment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount=Decimal("300.00"),
            external_ref="FMIS-P1",
        )
        Payment.objects.create(
            payer=self.payer,
            revenue_type=self.water_rev,
            amount=Decimal("120.00"),
            external_ref="FMIS-P2",
        )
        Payment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount=Decimal("15.00"),
            currency="SOS",
            external_ref="FMIS-P-SOS",
        )

        # Fail twice, succeed on 3rd attempt
        attempts = {"count": 0}

        def flaky_client(payload):
            """Fail twice before returning a successful simulated FMIS response."""
            attempts["count"] += 1
            if attempts["count"] < 3:
                raise RuntimeError("FMIS timeout")
            return {"fmis_reference": "FMIS-REF-999"}

        batch = post_daily_collections_to_fmis(
            today, fmis_client=flaky_client, sleep_fn=lambda _s: None
        )
        self.assertIsNotNone(batch)
        self.assertEqual(batch.status, "POSTED")
        self.assertEqual(batch.attempts, 3)
        self.assertEqual(batch.total_debits, batch.total_credits)
        self.assertEqual(batch.fmis_reference, "FMIS-REF-999")
        self.assertEqual(Payment.objects.filter(fmis_status="POSTED").count(), 3)
        self.assertEqual(batch.currency_totals, {"KES": "420.00", "SOS": "15.00"})
        self.assertTrue(all(line.get("currency") for line in batch.journal_lines))
        attempts_before_replay = attempts["count"]
        self.assertIsNone(post_daily_collections_to_fmis(today, fmis_client=flaky_client))
        self.assertEqual(attempts["count"], attempts_before_replay)
        self.assertEqual(FmisJournalBatch.objects.filter(batch_date=today).count(), 1)
        self.assertEqual(Payment.objects.filter(fmis_status="POSTED").count(), 3)

        # Now test permanent failure after 3 failed attempts
        Payment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount=Decimal("50.00"),
            external_ref="FMIS-P3",
        )

        def always_fail(_payload):
            """Simulate an FMIS outage for all configured posting attempts."""
            raise RuntimeError("FMIS down")

        failed_batch = post_daily_collections_to_fmis(
            today, fmis_client=always_fail, sleep_fn=lambda _s: None
        )
        self.assertEqual(failed_batch.status, "FAILED")
        self.assertEqual(failed_batch.attempts, 3)
        self.assertEqual(FmisJournalBatch.objects.filter(status="FAILED").count(), 1)
        self.assertIsNone(post_daily_collections_to_fmis(today, fmis_client=always_fail))

    def test_revenue_summary_cache_and_invalidation_on_new_payment(self):
        """Payment creation invalidates the report cache before the next report read."""
        process_payment_batch(
            [{"payer_id": self.payer.id, "revenue_code": "BUS_LIC", "amount": "100.00", "channel": "BANK", "external_ref": "C-1"}]
        )
        first = get_revenue_summary_report()
        self.assertEqual(first[0]["total_collected"], "100.00")
        self.assertIsNotNone(cache.get(REVENUE_SUMMARY_CACHE_KEY))

        # Posting a new payment must invalidate the cache so the next read sees 250.00
        process_payment_batch(
            [{"payer_id": self.payer.id, "revenue_code": "BUS_LIC", "amount": "150.00", "channel": "BANK", "external_ref": "C-2"}]
        )
        self.assertIsNone(cache.get(REVENUE_SUMMARY_CACHE_KEY))
        second = get_revenue_summary_report()
        self.assertEqual(second[0]["total_collected"], "250.00")

    def test_payment_capture_requires_role_and_search_uses_bounded_pagination(self):
        """A view-only role can search paginated payers but cannot capture payments."""
        user_model = Payer._meta.apps.get_model("auth", "User")
        user = user_model.objects.create_user(username="auditor-test", password="test-pass-12345")
        role = Group.objects.create(name="Auditor test")
        permission = Permission.objects.get(
            content_type__app_label="payers",
            codename="view_payer",
        )
        role.permissions.add(permission)
        user.groups.add(role)
        client = Client()
        client.force_login(user)

        search = client.get("/api/payers/search/?q=TIN&page=1&page_size=1")
        self.assertEqual(search.status_code, 200)
        self.assertEqual(search.json()["count"], 1)
        self.assertEqual(search.json()["page_size"], 1)

        capture = client.post(
            "/api/payments/capture/",
            data=json.dumps({"payer_id": self.payer.id}),
            content_type="application/json",
        )
        self.assertEqual(capture.status_code, 403)

        invalid_page = client.get("/api/payers/search/?q=TIN&page=0")
        self.assertEqual(invalid_page.status_code, 400)
        invalid_characters = client.get("/api/payers/search/?q=%27%20OR%201%3D1--")
        self.assertEqual(invalid_characters.status_code, 400)

    def test_webhook_rejects_stale_timestamp_and_idempotency_body_conflict(self):
        """Expired callbacks and reused idempotency keys with different bodies are rejected."""
        client = Client()
        payload = {
            "payer_id": self.payer.id,
            "revenue_code": "BUS_LIC",
            "amount": "10.00",
            "external_ref": "TIMESTAMP-REF",
            "channel": "BANK",
        }
        body = json.dumps(payload).encode("utf-8")
        stale = str(int(time.time()) - 301)
        stale_response = client.post(
            "/api/payments/callback/",
            data=body,
            content_type="application/json",
            HTTP_X_SIGNATURE=self._sign(body, stale),
            HTTP_X_TIMESTAMP=stale,
            HTTP_IDEMPOTENCY_KEY="stale-key",
        )
        self.assertEqual(stale_response.status_code, 401)

        timestamp = str(int(time.time()))
        accepted = client.post(
            "/api/payments/callback/",
            data=body,
            content_type="application/json",
            HTTP_X_SIGNATURE=self._sign(body, timestamp),
            HTTP_X_TIMESTAMP=timestamp,
            HTTP_IDEMPOTENCY_KEY="conflict-key",
        )
        self.assertEqual(accepted.status_code, 200)
        changed_body = json.dumps({**payload, "amount": "11.00"}).encode("utf-8")
        changed_timestamp = str(int(time.time()))
        conflict = client.post(
            "/api/payments/callback/",
            data=changed_body,
            content_type="application/json",
            HTTP_X_SIGNATURE=self._sign(changed_body, changed_timestamp),
            HTTP_X_TIMESTAMP=changed_timestamp,
            HTTP_IDEMPOTENCY_KEY="conflict-key",
        )
        self.assertEqual(conflict.status_code, 409)

    @override_settings(API_RATE_LIMITS={"default": (1, 60)})
    def test_api_rate_limit_returns_429(self):
        """The middleware rejects additional requests in the same fixed-window bucket."""
        cache.clear()
        client = Client()
        first = client.get(
            "/api/auth/me/",
            HTTP_ORIGIN="http://localhost:5173",
        )
        self.assertEqual(first.status_code, 401)
        limited = client.get(
            "/api/auth/me/",
            HTTP_ORIGIN="http://localhost:5173",
        )
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(
            limited["Access-Control-Allow-Origin"],
            "http://localhost:5173",
        )

    def test_assessment_payment_updates_balance_status_and_rejects_overpayment(self):
        """Assessment-linked payments update paid state and never exceed the due amount."""
        assessment = Assessment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount_due=Decimal("100.00"),
            due_date=timezone.now().date(),
        )
        wrong_currency = process_payment_batch(
            [{
                "payer_id": self.payer.id,
                "revenue_code": self.tax_rev.revenue_code,
                "assessment_id": assessment.id,
                "amount": "10.00",
                "channel": "BANK",
                "currency": "SOS",
                "external_ref": "ASSESSMENT-WRONG-CURRENCY",
            }]
        )
        self.assertEqual(wrong_currency["accepted"], 0)
        self.assertIn("currency", wrong_currency["reasons"][0]["reason"])
        partial = process_payment_batch(
            [{
                "payer_id": self.payer.id,
                "revenue_code": self.tax_rev.revenue_code,
                "assessment_id": assessment.id,
                "amount": "40.00",
                "channel": "BANK",
                "external_ref": "ASSESSMENT-PART",
            }]
        )
        assessment.refresh_from_db()
        self.assertEqual(partial["accepted"], 1)
        self.assertEqual(assessment.status, "PART_PAID")
        staff_user = get_user_model().objects.create_superuser(
            username="assessment-viewer",
            email="assessment-viewer@example.test",
            password="Secure-test-Password-123",
        )
        client = Client()
        client.force_login(staff_user)
        assessment_page = client.get("/api/assessments/")
        self.assertEqual(assessment_page.status_code, 200)
        self.assertEqual(assessment_page.json()["results"][0]["outstanding_amount"], "60.00")

        final = process_payment_batch(
            [{
                "payer_id": self.payer.id,
                "revenue_code": self.tax_rev.revenue_code,
                "assessment_id": assessment.id,
                "amount": "60.00",
                "channel": "BANK",
                "external_ref": "ASSESSMENT-FINAL",
            }]
        )
        assessment.refresh_from_db()
        self.assertEqual(final["accepted"], 1)
        self.assertEqual(assessment.status, "PAID")

        excess = process_payment_batch(
            [{
                "payer_id": self.payer.id,
                "revenue_code": self.tax_rev.revenue_code,
                "assessment_id": assessment.id,
                "amount": "1.00",
                "channel": "BANK",
                "external_ref": "ASSESSMENT-EXCESS",
            }]
        )
        self.assertEqual(excess["accepted"], 0)
        self.assertEqual(excess["rejected"], 1)

    def test_payment_rejections_include_record_index_and_field_reason(self):
        """Invalid channels and unsafe references report indexed reasons without writing payments."""
        summary = process_payment_batch(
            [
                {
                    "payer_id": self.payer.id,
                    "revenue_code": self.tax_rev.revenue_code,
                    "amount": "10.00",
                    "channel": "WIRE",
                    "external_ref": "INVALID-CHANNEL",
                },
                {
                    "payer_id": self.payer.id,
                    "revenue_code": self.tax_rev.revenue_code,
                    "amount": "10.00",
                    "channel": "BANK",
                    "external_ref": "INVALID;REF",
                },
                {
                    "payer_id": self.payer.id,
                    "revenue_code": self.tax_rev.revenue_code,
                    "amount": "12345678901.23",
                    "channel": "BANK",
                    "external_ref": "AMOUNT-LONG",
                },
            ]
        )
        self.assertEqual(summary["rejected"], 3)
        self.assertEqual(summary["reasons"][0]["record_index"], 1)
        self.assertIn("channel", summary["reasons"][0]["reason"])
        self.assertEqual(summary["reasons"][1]["record_index"], 2)
        self.assertIn("external_ref", summary["reasons"][1]["reason"])
        self.assertEqual(summary["reasons"][2]["record_index"], 3)
        self.assertIn("13 characters", summary["reasons"][2]["reason"])

    def test_customer_can_only_see_and_pay_linked_payers(self):
        """Self-service access is restricted to payer profiles explicitly linked to the user."""
        user = get_user_model().objects.create_user(
            username="customer-test",
            password="Secure-test-Password-123",
        )
        customer_role = Group.objects.create(name="Customer test")
        for codename in ("view_own_account", "make_own_payment", "view_revenuetype"):
            customer_role.permissions.add(
                Permission.objects.get(
                    content_type__app_label=(
                        "revenue" if codename == "view_revenuetype" else "payers"
                    ),
                    codename=codename,
                )
            )
        user.groups.add(customer_role)
        PayerUser.objects.create(user=user, payer=self.payer)
        bill = Assessment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount_due=Decimal("100.00"),
            due_date=date(2025, 1, 1),
            status="PART_PAID",
            bill_status="RELEASED",
        )
        Payment.objects.create(
            payer=self.payer,
            assessment=bill,
            revenue_type=self.tax_rev,
            amount=Decimal("25.00"),
            currency="KES",
            channel="BANK",
            external_ref="CUSTOMER-PARTIAL",
        )
        Assessment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount_due=Decimal("50.00"),
            due_date=date(2025, 1, 1),
            status="OPEN",
            bill_status="DRAFT",
        )
        other_payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Other Customer",
            tin="TIN-OTHER",
        )
        client = Client()
        client.force_login(user)

        own_summary = client.get("/api/payers/me/")
        self.assertEqual(own_summary.status_code, 200)
        self.assertEqual(
            [payer["payer_id"] for payer in own_summary.json()["payers"]],
            [self.payer.id],
        )
        own_bill = own_summary.json()["payers"][0]["assessments"][0]
        self.assertEqual(own_bill["revenue_code"], self.tax_rev.revenue_code)
        self.assertEqual(own_bill["outstanding_amount"], "75.00")
        self.assertEqual(
            own_summary.json()["payers"][0]["payments"][0]["external_ref"],
            "CUSTOMER-PARTIAL",
        )
        own_payment = client.post(
            "/api/payments/capture/",
            data=json.dumps({
                "payer_id": self.payer.id,
                "revenue_code": self.tax_rev.revenue_code,
                "lines": [{
                    "amount": "25.00",
                    "channel": "MOBILE_MONEY",
                    "currency": "KES",
                    "external_ref": "CUSTOMER-OWN",
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(own_payment.status_code, 200)
        self.assertEqual(Payment.objects.get(external_ref="CUSTOMER-OWN").currency, "KES")
        other_payment = client.post(
            "/api/payments/capture/",
            data=json.dumps({
                "payer_id": other_payer.id,
                "revenue_code": self.tax_rev.revenue_code,
                "lines": [{
                    "amount": "25.00",
                    "channel": "MOBILE_MONEY",
                    "external_ref": "CUSTOMER-OTHER",
                }],
            }),
            content_type="application/json",
        )
        self.assertEqual(other_payment.status_code, 403)

    def test_self_service_query_count_does_not_scale_with_linked_payers(self):
        """Self-service fetches related collections in batches across linked payers."""
        user = get_user_model().objects.create_user(
            username="customer-query-count",
            password="Secure-test-Password-123",
        )
        customer_role = Group.objects.create(name="Customer query-count test")
        customer_role.permissions.add(
            Permission.objects.get(
                content_type__app_label="payers",
                codename="view_own_account",
            )
        )
        user.groups.add(customer_role)
        PayerUser.objects.create(user=user, payer=self.payer)
        WaterAccount.objects.create(
            account_no="QUERY-ACCOUNT-1",
            payer=self.payer,
            meter_no="QUERY-METER-1",
            tariff_class="DOMESTIC",
        )
        first_assessment = Assessment.objects.create(
            payer=self.payer,
            revenue_type=self.tax_rev,
            amount_due=Decimal("100.00"),
            due_date=date(2025, 1, 1),
            status="OPEN",
            bill_status="RELEASED",
        )
        Payment.objects.create(
            payer=self.payer,
            assessment=first_assessment,
            revenue_type=self.tax_rev,
            amount=Decimal("25.00"),
            channel="BANK",
            external_ref="QUERY-COUNT-PAYMENT-1",
        )
        second_payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Second Linked Customer",
            tin="TIN-SECOND-LINKED",
        )
        WaterAccount.objects.create(
            account_no="QUERY-ACCOUNT-2",
            payer=second_payer,
            meter_no="QUERY-METER-2",
            tariff_class="DOMESTIC",
        )
        second_assessment = Assessment.objects.create(
            payer=second_payer,
            revenue_type=self.tax_rev,
            amount_due=Decimal("200.00"),
            due_date=date(2025, 2, 1),
            status="OPEN",
            bill_status="RELEASED",
        )
        Payment.objects.create(
            payer=second_payer,
            assessment=second_assessment,
            revenue_type=self.tax_rev,
            amount=Decimal("50.00"),
            channel="BANK",
            external_ref="QUERY-COUNT-PAYMENT-2",
        )
        client = Client()
        client.force_login(user)

        with CaptureQueriesContext(connection) as one_payer_queries:
            one_payer_response = client.get("/api/payers/me/")
        PayerUser.objects.create(user=user, payer=second_payer)
        with CaptureQueriesContext(connection) as two_payer_queries:
            two_payer_response = client.get("/api/payers/me/")

        self.assertEqual(one_payer_response.status_code, 200)
        self.assertEqual(two_payer_response.status_code, 200)
        self.assertEqual(
            len(two_payer_queries),
            len(one_payer_queries),
            "Loading a second linked payer should not add per-payer database queries.",
        )
        self.assertEqual(len(two_payer_response.json()["payers"]), 2)
        self.assertEqual(
            sum(len(payer["water_accounts"]) for payer in two_payer_response.json()["payers"]),
            2,
        )

    def test_session_login_and_role_management(self):
        """CSRF-protected login establishes a session and admins can configure roles."""
        user_model = get_user_model()
        password = "Strong-Login-Password-456"
        user_model.objects.create_user(username="login-test", password=password)
        client = Client(enforce_csrf_checks=True)
        csrf = client.get("/api/auth/csrf/")
        self.assertEqual(csrf.status_code, 200)
        login_response = client.post(
            "/api/auth/login/",
            data=json.dumps({"username": "login-test", "password": password}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf.json()["csrf_token"],
        )
        self.assertEqual(login_response.status_code, 200)
        self.assertEqual(client.get("/api/auth/me/").status_code, 200)
        self.assertEqual(
            client.post(
                "/api/auth/logout/",
                data="{}",
                content_type="application/json",
                HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value,
            ).status_code,
            200,
        )

        administrator = user_model.objects.create_superuser(
            username="admin-test",
            email="admin@example.test",
            password=password,
        )
        client.force_login(administrator)
        admin_csrf = client.get("/api/auth/csrf/")
        role_response = client.post(
            "/api/admin/roles/",
            data=json.dumps({
                "name": "Custom Finance Auditor",
                "permissions": ["payments.view_payment"],
            }),
            content_type="application/json",
            HTTP_X_CSRFTOKEN=admin_csrf.json()["csrf_token"],
        )
        self.assertEqual(role_response.status_code, 200)
        self.assertTrue(
            Group.objects.get(name="Custom Finance Auditor").permissions.filter(
                codename="view_payment"
            ).exists()
        )


class PayerDuplicateWorkflowTests(TestCase):
    """Verify likely duplicate detection creates review flags without merging records."""

    def test_matching_contact_details_create_one_open_review(self):
        """Phone and email matches produce a stable review record for the pair."""
        first = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="First Payer",
            tin="DUP-1",
            phone="+254 700 100 200",
            email="same@example.test",
        )
        second = Payer.objects.create(
            payer_type="BUSINESS",
            full_name="Second Payer",
            tin="DUP-2",
            phone="254700100200",
            email="SAME@example.test",
        )

        flagged = flag_duplicate_candidates(second)
        repeated = flag_duplicate_candidates(second)

        self.assertEqual(len(flagged), 1)
        self.assertEqual(len(repeated), 1)
        self.assertCountEqual(flagged[0].matching_fields, ["phone", "email"])
        self.assertEqual(flagged[0].status, "OPEN")
        self.assertEqual(Payer.objects.count(), 2)
        self.assertEqual(PayerDuplicateReview.objects.count(), 1)
        self.assertTrue(
            AuditEvent.objects.filter(action="payer.duplicate_flagged").exists()
        )


class WaterBillingWorkflowTests(TestCase):
    """Verify monthly billing review, arrears carry-forward, and explicit rollover rules."""

    def setUp(self):
        """Create a payer, water account, revenue type, and separate staff actors."""
        self.creator = get_user_model().objects.create_user(
            username="water-creator",
            password="Secure-water-Password-123",
        )
        self.supervisor = get_user_model().objects.create_user(
            username="water-supervisor",
            password="Secure-supervisor-Password-123",
        )
        self.payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Water Payer",
            tin="WATER-TIN",
        )
        self.revenue = RevenueType.objects.create(
            revenue_code="WATER-WORKFLOW",
            name="Water Tariff",
            category="WATER",
            gl_code="GL-WATER",
        )
        self.account = WaterAccount.objects.create(
            account_no="WATER-ACCOUNT",
            payer=self.payer,
            meter_no="WATER-METER",
            tariff_class="DOMESTIC",
        )

    def test_monthly_cycle_releases_a_bill_only_after_separate_review(self):
        """A greater-than-200% consumption spike requires a supervisor decision."""
        historic_readings = [
            (date(2023, 10, 1), "100"),
            (date(2023, 11, 1), "110"),
            (date(2023, 12, 1), "120"),
            (date(2024, 1, 1), "130"),
        ]
        for read_date, value in historic_readings:
            record_meter_reading(
                account=self.account,
                read_date=read_date,
                reading_type="ACTUAL",
                reading_value=value,
                actor=self.creator,
            )
        record_meter_reading(
            account=self.account,
            read_date=date(2024, 2, 1),
            reading_type="ACTUAL",
            reading_value="151",
            actor=self.creator,
        )

        cycle = run_monthly_billing(period=date(2024, 2, 1), actor=self.creator)
        assessment = cycle.assessments.get()
        self.assertEqual(cycle.status, "REVIEW")
        self.assertTrue(assessment.anomaly_flag)
        self.assertEqual(assessment.bill_status, "REVIEW")
        with self.assertRaisesRegex(ValueError, "creator cannot approve"):
            review_billing_cycle(cycle=cycle, actor=self.creator, note="Reviewed")
        with self.assertRaisesRegex(ValueError, "5 to 20"):
            review_billing_cycle(cycle=cycle, actor=self.supervisor, note="tiny")

        cycle = review_billing_cycle(
            cycle=cycle,
            actor=self.supervisor,
            note="Inspection completed",
        )
        cycle = release_billing_cycle(cycle=cycle, actor=self.supervisor)
        assessment.refresh_from_db()
        self.assertEqual(cycle.status, "RELEASED")
        self.assertEqual(assessment.bill_status, "RELEASED")
        self.assertEqual(assessment.consumption_m3, Decimal("21.00"))

    def test_replaying_monthly_billing_does_not_create_duplicate_cycle(self):
        """A repeated monthly run leaves the existing cycle and bills untouched."""
        period = date(2024, 2, 1)
        first_cycle = run_monthly_billing(period=period, actor=self.creator)

        with self.assertRaisesRegex(ValueError, "already exists"):
            run_monthly_billing(period=period, actor=self.creator)

        self.assertEqual(first_cycle.__class__.objects.filter(period=period).count(), 1)
        self.assertEqual(first_cycle.assessments.count(), 0)

    def test_reading_decrease_needs_explicit_rollover(self):
        """A declining actual meter value is rejected until marked as rollover."""
        record_meter_reading(
            account=self.account,
            read_date=date(2024, 1, 1),
            reading_type="ACTUAL",
            reading_value="99990",
            actor=self.creator,
        )
        with self.assertRaisesRegex(ValueError, "marked ROLLOVER or REPLACEMENT"):
            record_meter_reading(
                account=self.account,
                read_date=date(2024, 2, 1),
                reading_type="ACTUAL",
                reading_value="15",
                actor=self.creator,
            )
        rollover = record_meter_reading(
            account=self.account,
            read_date=date(2024, 2, 1),
            reading_type="ROLLOVER",
            reading_value="15",
            actor=self.creator,
        )
        self.assertEqual(rollover.reading_type, "ROLLOVER")
        cycle = run_monthly_billing(period=date(2024, 2, 1), actor=self.creator)
        self.assertEqual(
            cycle.assessments.get().consumption_m3,
            Decimal("25.00"),
        )

    def test_meter_note_must_be_blank_or_five_to_twenty_characters(self):
        """Reject short nonblank meter notes and preserve valid optional notes."""
        with self.assertRaisesRegex(ValueError, "empty or between 5 and 20"):
            record_meter_reading(
                account=self.account,
                read_date=date(2024, 1, 1),
                reading_type="ACTUAL",
                reading_value="100",
                note="tiny",
                actor=self.creator,
            )

        reading = record_meter_reading(
            account=self.account,
            read_date=date(2024, 1, 1),
            reading_type="ACTUAL",
            reading_value="100",
            note="Initial check",
            actor=self.creator,
        )

        self.assertEqual(reading.note, "Initial check")

    def test_unpaid_water_balance_rolls_forward_once_on_release(self):
        """The new bill carries only the old unpaid balance and supersedes the prior bill."""
        old_bill = Assessment.objects.create(
            payer=self.payer,
            revenue_type=self.revenue,
            water_account=self.account,
            billing_period=date(2024, 1, 1),
            amount_due=Decimal("1000.00"),
            due_date=date(2024, 1, 31),
            currency="KES",
            status="PART_PAID",
            bill_status="RELEASED",
        )
        Payment.objects.create(
            payer=self.payer,
            assessment=old_bill,
            revenue_type=self.revenue,
            amount=Decimal("200.00"),
            currency="KES",
            channel="CASH",
            external_ref="WATER-ARREARS-PART",
        )
        record_meter_reading(
            account=self.account,
            read_date=date(2024, 1, 1),
            reading_type="ACTUAL",
            reading_value="100",
            actor=self.creator,
        )
        record_meter_reading(
            account=self.account,
            read_date=date(2024, 2, 1),
            reading_type="ACTUAL",
            reading_value="110",
            actor=self.creator,
        )

        cycle = run_monthly_billing(period=date(2024, 2, 1), actor=self.creator)
        new_bill = cycle.assessments.get()
        self.assertEqual(new_bill.arrears_amount, Decimal("800.00"))
        self.assertEqual(new_bill.amount_due, Decimal("1500.00"))
        release_billing_cycle(cycle=cycle, actor=self.supervisor)
        old_bill.refresh_from_db()
        new_bill.refresh_from_db()
        self.assertEqual(old_bill.status, "ROLLED_OVER")
        self.assertEqual(old_bill.superseded_by_id, new_bill.pk)
        self.assertEqual(new_bill.amount_due, Decimal("1500.00"))


class PaymentControlWorkflowTests(TransactionTestCase):
    """Verify FX snapshots, capped status retries, and independent reversal approval."""

    def setUp(self):
        """Create a payer and revenue type for payment workflow tests."""
        self.payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Payment Payer",
            tin="PAYMENT-TIN",
        )
        self.revenue = RevenueType.objects.create(
            revenue_code="PAYMENT-WORKFLOW",
            name="Payment Revenue",
            category="TAX",
            gl_code="GL-PAYMENT",
        )

    def test_payment_keeps_the_exchange_rate_used_at_capture(self):
        """Later mock-rate changes cannot alter a stored payment's FX snapshot."""
        result = process_payment_batch(
            [{
                "payer_id": self.payer.pk,
                "revenue_code": self.revenue.revenue_code,
                "amount": "20.00",
                "currency": "USD",
                "channel": "BANK",
                "external_ref": "FX-SNAPSHOT-1",
            }]
        )
        payment = Payment.objects.get(external_ref="FX-SNAPSHOT-1")
        with override_settings(
            MOCK_EXCHANGE_RATES_TO_KES={
                "KES": Decimal("1.000000"),
                "USD": Decimal("999.000000"),
            }
        ):
            payment.fmis_status = "POSTED"
            payment.save(update_fields=["fmis_status"])
        payment.refresh_from_db()
        self.assertEqual(result["accepted"], 1)
        self.assertEqual(payment.fx_rate_to_kes, Decimal("130.000000"))
        self.assertEqual(payment.base_amount_kes, Decimal("2600.00"))
        self.assertEqual(payment.fx_rate_source, "MOCK")

    def test_provider_status_check_stops_after_three_attempts(self):
        """Unresolved provider results are visible and cannot exceed three lifetime checks."""
        payment = Payment.objects.create(
            payer=self.payer,
            revenue_type=self.revenue,
            amount=Decimal("10.00"),
            channel="BANK",
            external_ref="STATUS-CHECK-1",
            provider_status="UNVERIFIED",
        )
        checked, attempts = check_payment_status(
            payment_id=payment.pk,
            provider_client=lambda _payment: {"status": "PENDING"},
        )
        self.assertEqual(len(attempts), 3)
        self.assertEqual(checked.provider_check_attempts, 3)
        self.assertEqual(checked.provider_status, "CHECK_ERROR")
        with self.assertRaisesRegex(ValueError, "maximum of three"):
            check_payment_status(payment_id=payment.pk)

    def test_reversal_requires_different_requester_and_approver(self):
        """Approved reversals create a reversing FMIS batch and reopen the assessment."""
        collector = get_user_model().objects.create_user(
            username="payment-collector",
            password="Secure-collector-Password-123",
        )
        requester = get_user_model().objects.create_user(
            username="reversal-requester",
            password="Secure-requester-Password-123",
        )
        approver = get_user_model().objects.create_user(
            username="reversal-approver",
            password="Secure-approver-Password-123",
        )
        assessment = Assessment.objects.create(
            payer=self.payer,
            revenue_type=self.revenue,
            amount_due=Decimal("100.00"),
            due_date=date(2024, 1, 31),
            status="PAID",
        )
        payment = Payment.objects.create(
            payer=self.payer,
            assessment=assessment,
            revenue_type=self.revenue,
            amount=Decimal("100.00"),
            channel="BANK",
            external_ref="REVERSAL-FLOW-1",
            fmis_status="POSTED",
            recorded_by=collector,
        )
        with self.assertRaisesRegex(ValueError, "recorder cannot request"):
            request_payment_reversal(
                payment_id=payment.pk,
                actor=collector,
                reason="Duplicate collection",
            )
        reversal = request_payment_reversal(
            payment_id=payment.pk,
            actor=requester,
            reason="Duplicate collection",
        )
        with self.assertRaisesRegex(ValueError, "cannot approve"):
            decide_payment_reversal(
                reversal_id=reversal.pk,
                actor=requester,
                approve=True,
            )
        with self.assertRaisesRegex(ValueError, "decision_note must be between 5 and 20"):
            decide_payment_reversal(
                reversal_id=reversal.pk,
                actor=approver,
                approve=True,
                decision_note="tiny",
            )
        reversal, batch = decide_payment_reversal(
            reversal_id=reversal.pk,
            actor=approver,
            approve=True,
            decision_note="Approved review",
        )
        batch = post_reversal_journal(batch=batch, sleep_fn=lambda _delay: None, actor=approver)
        payment.refresh_from_db()
        assessment.refresh_from_db()
        self.assertEqual(reversal.status, "APPROVED")
        self.assertTrue(batch.is_reversal)
        self.assertEqual(batch.status, "POSTED")
        self.assertEqual(batch.payment_ids, [payment.pk])
        self.assertEqual(payment.fmis_status, "REVERSED")
        self.assertEqual(assessment.status, "OPEN")
