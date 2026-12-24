"""Response serialization for revenue type choices."""


def serialize_revenue_type(revenue_type) -> dict:
    """Convert an active revenue type into the payment-form response shape."""
    return {
        "revenue_code": revenue_type.revenue_code,
        "name": revenue_type.name,
        "category": revenue_type.category,
        "gl_code": revenue_type.gl_code,
        "rate_type": revenue_type.rate_type,
        "rate": revenue_type.rate,
        "effective_from": revenue_type.effective_from,
        "effective_to": revenue_type.effective_to,
        "is_active": revenue_type.is_active,
    }
