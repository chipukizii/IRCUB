"""Unit tests for payer field validation and duplicate candidate detection."""
from django.test import TestCase

from payers.models import Payer, PayerDuplicateReview
from payers.serializers import validate_payer_payload
from payers.services.duplicates import flag_duplicate_candidates


class PayerPayloadValidationTests(TestCase):
    """Cover payer name, TIN, national-ID, and phone boundaries."""

    def test_accepts_valid_phone_and_identifier_boundaries(self):
        """Accept both ends of the TIN, national-ID, and phone boundaries."""
        for tin, national_id, phone in (
            ("A", "12345678", "0123456789"),
            ("T" * 10, "1234567890", "1" * 13),
        ):
            with self.subTest(tin=tin, national_id=national_id, phone=phone):
                _values, errors = validate_payer_payload(
                    {
                        "full_name": "Amina Hassan",
                        "tin": tin,
                        "national_id": national_id,
                        "phone": phone,
                        "email": "amina@example.test",
                    }
                )

                self.assertEqual(errors, {})

    def test_rejects_invalid_lengths_and_formatted_nondigit_values(self):
        """Reject overlong TINs, short National IDs, and phone punctuation."""
        for field, value in (
            ("tin", "T" * 11),
            ("national_id", "1234567"),
            ("national_id", "12345678901"),
            ("national_id", "1234-6789"),
            ("phone", "123456789"),
            ("phone", "12345678901234"),
            ("phone", "+12345678901"),
            ("full_name", "Name"),
            ("full_name", "N" * 21),
        ):
            with self.subTest(field=field, value=value):
                _values, errors = validate_payer_payload(
                    {
                        "full_name": "Valid Name",
                        "tin": "TIN1",
                        field: value,
                    }
                )
                self.assertIn(field, errors)

    def test_duplicate_tin_remains_case_insensitive(self):
        """Reject a new payer whose TIN differs only by letter case."""
        Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Existing Person",
            tin="Tin123",
        )

        _values, errors = validate_payer_payload(
            {"full_name": "Another Person", "tin": "tin123"}
        )

        self.assertIn("tin", errors)


class PayerDuplicateDetectionTests(TestCase):
    """Cover candidate matching and repeat-call idempotency."""

    def test_flags_matching_phone_once_without_merging_payers(self):
        """Create one open review for a shared phone while preserving both payers."""
        first = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="First Test Payer",
            tin="DUP101",
            phone="07123456789",
        )
        second = Payer.objects.create(
            payer_type="INDIVIDUAL",
            full_name="Second Test Payer",
            tin="DUP102",
            phone="07123456789",
        )

        first_result = flag_duplicate_candidates(second)
        repeat_result = flag_duplicate_candidates(second)

        self.assertEqual(len(first_result), 1)
        self.assertEqual(len(repeat_result), 1)
        self.assertEqual(first_result[0].pk, repeat_result[0].pk)
        self.assertEqual(first_result[0].status, "OPEN")
        self.assertEqual(first_result[0].matching_fields, ["phone"])
        self.assertEqual(Payer.objects.count(), 2)
        self.assertEqual(PayerDuplicateReview.objects.count(), 1)
