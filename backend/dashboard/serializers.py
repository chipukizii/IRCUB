"""Response serialization for dashboard summary data."""


def serialize_revenue_summary(summary: list[dict]) -> dict:
    """Wrap the revenue summary in the established report response shape."""
    return {"summary": summary}
