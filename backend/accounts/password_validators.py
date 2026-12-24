"""Password composition rules shared by Django auth forms and API-created users."""
import re

from django.core.exceptions import ValidationError


class PasswordCompositionValidator:
    """Require at least one ASCII lowercase letter, uppercase letter, and digit."""

    def validate(self, password: str, user=None) -> None:
        """Reject passwords missing any required letter case or numeric character."""
        if (
            re.search(r"[a-z]", password) is None
            or re.search(r"[A-Z]", password) is None
            or re.search(r"[0-9]", password) is None
        ):
            raise ValidationError(
                "Password must include at least one lowercase letter, one uppercase letter, and one number.",
                code="password_not_complex",
            )

    def get_help_text(self) -> str:
        """Describe the password composition requirement to Django forms."""
        return "Your password must include at least one lowercase letter, one uppercase letter, and one number."
