"""Unit tests for configured mock exchange-rate handling."""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings

from payers.models import Payer
from payments.models import Payment, PaymentReversalRequest
from payments.services.exchange_rates import get_mock_exchange_rate_to_kes
from payments.services.reversals import request_payment_reversal
from revenue.models import RevenueType


class MockExchangeRateTests(SimpleTestCase):
    """Cover currency normalization and rejection of missing or invalid rates."""

    @override_settings(MOCK_EXCHANGE_RATES_TO_KES={"KES": "1.0", "USD": "150.25"})
    def test_normalizes_currency_and_returns_mock_source(self):
        """Normalize the currency code and preserve the configured positive rate."""
        rate, quoted_at, source = get_mock_exchange_rate_to_kes(" usd ")

        self.assertEqual(rate, Decimal("150.25"))
        self.assertIsNotNone(quoted_at)
        self.assertEqual(source, "MOCK")

    @override_settings(MOCK_EXCHANGE_RATES_TO_KES={"KES": "1.0"})
    def test_rejects_unconfigured_currency(self):
        """Fail explicitly when a currency lacks a configured demonstration rate."""
        with self.assertRaisesRegex(ValueError, "No exchange rate"):
            get_mock_exchange_rate_to_kes("USD")

    @override_settings(MOCK_EXCHANGE_RATES_TO_KES={"USD": "-1"})
    def test_rejects_nonpositive_configured_rate(self):
        """Reject zero or negative configured exchange rates."""
        with self.assertRaisesRegex(ValueError, "is invalid"):
            get_mock_exchange_rate_to_kes("USD")


class PaymentReversalValidationTests(TestCase):
    """Ensure reversal requests enforce the approved reason length."""

    def setUp(self):
        """Create an already-posted payment and a different requester."""
        self.recorder = get_user_model().objects.create_user(username="payment-recorder")
        self.requester = get_user_model().objects.create_user(username="payment-requester")
        payer = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Payment Test Payer",
            tin="PAYT1",
        )
        revenue = RevenueType.objects.create(
            revenue_code="PAYTAX",
            name="Payment Tax",
            category="TAX",
            gl_code="GL-PAYTAX",
        )
        self.payment = Payment.objects.create(
            payer=payer,
            revenue_type=revenue,
            amount=Decimal("10.00"),
            channel="BANK",
            external_ref="PAYMENT-TEST-1",
            fmis_status="POSTED",
            recorded_by=self.recorder,
        )

    def test_reason_length_is_validated_before_request_creation(self):
        """Reject a short reason and accept a trimmed reason within the allowed range."""
        with self.assertRaisesRegex(ValueError, "5 to 20"):
            request_payment_reversal(
                payment_id=self.payment.pk,
                actor=self.requester,
                reason="tiny",
            )
        self.assertEqual(PaymentReversalRequest.objects.count(), 0)

        reversal = request_payment_reversal(
            payment_id=self.payment.pk,
            actor=self.requester,
            reason="  Duplicate charge  ",
        )

        self.assertEqual(reversal.reason, "Duplicate charge")
        self.assertEqual(PaymentReversalRequest.objects.count(), 1)
