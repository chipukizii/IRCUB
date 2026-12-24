"""Unit tests for FMIS journal balance verification."""
from django.test import SimpleTestCase

from reconciliation.services.fmis_poster import _journal_is_balanced


class JournalBalanceTests(SimpleTestCase):
    """Ensure debit and credit equality is checked separately by currency."""

    def test_accepts_balanced_lines_in_each_currency(self):
        """Accept a balanced multi-currency journal with equal currency totals."""
        lines = [
            {"type": "DEBIT", "currency": "KES", "amount": "150.00"},
            {"type": "CREDIT", "currency": "KES", "amount": "150.00"},
            {"type": "DEBIT", "currency": "USD", "amount": "1.00"},
            {"type": "CREDIT", "currency": "USD", "amount": "1.00"},
        ]
        self.assertTrue(_journal_is_balanced(lines))

    def test_does_not_allow_one_currency_to_offset_another(self):
        """Reject a numerically net-zero journal whose currencies do not balance."""
        lines = [
            {"type": "DEBIT", "currency": "KES", "amount": "100.00"},
            {"type": "CREDIT", "currency": "USD", "amount": "100.00"},
        ]
        self.assertFalse(_journal_is_balanced(lines))

    def test_rejects_empty_invalid_or_nonpositive_journal_lines(self):
        """Reject missing lines, unknown entry types, and nonpositive amounts."""
        self.assertFalse(_journal_is_balanced([]))
        self.assertFalse(
            _journal_is_balanced(
                [{"type": "DEBIT", "currency": "KES", "amount": "0"}]
            )
        )
        self.assertFalse(
            _journal_is_balanced(
                [{"type": "UNKNOWN", "currency": "KES", "amount": "10"}]
            )
        )
