"""Unit tests for shared request parsing, validation, and pagination helpers."""
from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase

from backendcore.pagination import paginate_queryset
from backendcore.request_parsing import read_json_object, read_json_payload
from backendcore.validation import is_valid_text_length


class SharedTextValidationTests(SimpleTestCase):
    """Cover inclusive text boundaries, whitespace trimming, and optional blanks."""

    def test_accepts_trimmed_text_at_both_boundaries(self):
        """Accept values containing five through twenty non-whitespace characters."""
        self.assertTrue(is_valid_text_length(" abcde "))
        self.assertTrue(is_valid_text_length("x" * 20))

    def test_rejects_short_long_and_non_string_values(self):
        """Reject invalid length and non-string values instead of coercing them."""
        self.assertFalse(is_valid_text_length("abcd"))
        self.assertFalse(is_valid_text_length("x" * 21))
        self.assertFalse(is_valid_text_length(12345))

    def test_optional_blank_is_allowed_but_nonblank_values_still_need_five(self):
        """Allow an empty optional field while validating any supplied text."""
        self.assertTrue(is_valid_text_length("  ", allow_blank=True))
        self.assertFalse(is_valid_text_length("abcd", allow_blank=True))


class RequestParsingTests(SimpleTestCase):
    """Cover malformed JSON and JSON object shape handling."""

    def setUp(self):
        """Provide a request factory for small JSON parsing cases."""
        self.factory = RequestFactory()

    def test_malformed_json_returns_none(self):
        """Malformed JSON is reported as an invalid payload without raising."""
        request = self.factory.post("/", data=b'{"bad":', content_type="application/json")
        self.assertIsNone(read_json_payload(request))

    def test_json_array_is_not_accepted_as_an_object(self):
        """Object-only parsing rejects valid JSON arrays."""
        request = self.factory.post("/", data="[1, 2]", content_type="application/json")
        self.assertIsNone(read_json_object(request))


class PaginationTests(TestCase):
    """Cover page slicing and rejection of malformed pagination bounds."""

    def setUp(self):
        """Create three users so pagination has a deterministic result set."""
        user_model = get_user_model()
        for username in ("page-user-1", "page-user-2", "page-user-3"):
            user_model.objects.create_user(username=username, password="unused")
        self.factory = RequestFactory()

    def test_returns_requested_page_and_stable_metadata(self):
        """Return the requested slice and correct next/previous page indicators."""
        request = self.factory.get("/", {"page": "2", "page_size": "2"})
        page = paginate_queryset(
            request,
            get_user_model().objects.order_by("username"),
        )
        self.assertEqual(page["count"], 3)
        self.assertEqual(page["page"], 2)
        self.assertEqual(page["next"], None)
        self.assertEqual(page["previous"], 1)
        self.assertEqual(len(page["results"]), 1)

    def test_rejects_page_zero(self):
        """Reject page numbers below the first page."""
        request = self.factory.get("/", {"page": "0"})
        with self.assertRaisesRegex(ValueError, "at least 1"):
            paginate_queryset(request, get_user_model().objects.all())
