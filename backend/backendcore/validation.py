"""Reusable validation helpers for human-entered text fields."""


def is_valid_text_length(
    value: object,
    *,
    minimum: int = 5,
    maximum: int = 20,
    allow_blank: bool = False,
) -> bool:
    """Check trimmed text length, optionally allowing an empty optional field."""
    if not isinstance(value, str):
        return False
    normalized = value.strip()
    if allow_blank and not normalized:
        return True
    return minimum <= len(normalized) <= maximum
