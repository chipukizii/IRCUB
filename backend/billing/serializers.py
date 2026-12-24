"""Response serialization for water accounts and assessments."""


def serialize_water_account(account) -> dict:
    """Return the public account details used by customer self-service."""
    return {
        "account_no": account.account_no,
        "meter_no": account.meter_no,
        "payer_id": account.payer_id,
        "payer_name": account.payer.full_name,
        "tariff_class": account.tariff_class,
        "status": account.status,
    }


def serialize_assessment(assessment) -> dict:
    """Return the bill and balance fields visible to the linked payer."""
    return {
        "id": assessment.id,
        "control_number": assessment.control_number,
        "amount_due": assessment.amount_due,
        "current_charge": assessment.current_charge,
        "arrears_amount": assessment.arrears_amount,
        "penalty_amount": assessment.penalty_amount,
        "due_date": assessment.due_date,
        "status": assessment.status,
        "bill_status": assessment.bill_status,
        "currency": assessment.currency,
        "billing_period": assessment.billing_period,
        "water_account_id": assessment.water_account_id,
        "consumption_m3": assessment.consumption_m3,
        "is_estimated": assessment.is_estimated,
        "anomaly_flag": assessment.anomaly_flag,
    }


def serialize_meter_reading(reading) -> dict:
    """Return a water reading without exposing unrelated account or user data."""
    return {
        "id": reading.id,
        "account_no": reading.water_account.account_no,
        "read_date": reading.read_date,
        "reading_value": reading.reading_value,
        "reading_type": reading.reading_type,
        "note": reading.note,
        "entered_by_id": reading.entered_by_id,
    }


def serialize_billing_cycle(cycle) -> dict:
    """Return a billing cycle's status, review metadata, and run summary."""
    return {
        "id": cycle.id,
        "period": cycle.period,
        "status": cycle.status,
        "summary": cycle.summary,
        "created_by_id": cycle.created_by_id,
        "reviewed_by_id": cycle.reviewed_by_id,
        "released_by_id": cycle.released_by_id,
        "review_note": cycle.review_note,
        "created_at": cycle.created_at,
        "reviewed_at": cycle.reviewed_at,
        "released_at": cycle.released_at,
    }
