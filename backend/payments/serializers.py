"""Response serialization for payment records and capture receipts."""


def serialize_payment_list_item(payment) -> dict:
    """Convert a payment into the established paginated response shape."""
    return {
        "payment_id": payment.id,
        "payer_id": payment.payer_id,
        "payer_name": payment.payer.full_name,
        "revenue_code": payment.revenue_type_id,
        "amount": str(payment.amount),
        "currency": payment.currency,
        "fx_rate_to_kes": payment.fx_rate_to_kes,
        "base_amount_kes": payment.base_amount_kes,
        "fx_rate_as_of": payment.fx_rate_as_of,
        "fx_rate_source": payment.fx_rate_source,
        "channel": payment.channel,
        "external_ref": payment.external_ref,
        "paid_at": payment.paid_at,
        "fmis_status": payment.fmis_status,
        "provider_status": payment.provider_status,
        "provider_check_attempts": payment.provider_check_attempts,
        "provider_last_error": payment.provider_last_error,
        "reversed_at": payment.reversed_at,
    }
