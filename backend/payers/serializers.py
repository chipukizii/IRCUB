"""Response serialization for payer search and customer self-service."""
import re
from decimal import Decimal
from typing import Mapping

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from backendcore.validation import is_valid_text_length
from billing.models import Assessment
from billing.serializers import serialize_assessment, serialize_water_account
from payments.models import Payment
from payers.models import Payer, PayerDuplicateReview


def validate_payer_payload(payload: dict, *, instance: Payer | None = None) -> tuple[dict, dict]:
    """Validate a payer create/update payload and return normalized fields and errors."""
    fields = ("payer_type", "full_name", "tin", "national_id", "phone", "email")
    unknown_fields = sorted(set(payload) - set(fields))
    values = {
        field: getattr(instance, field, "") if instance else ""
        for field in fields
    }
    values["payer_type"] = getattr(instance, "payer_type", "INDIVIDUAL") if instance else "INDIVIDUAL"
    errors = {"fields": f"Unknown fields: {', '.join(unknown_fields)}."} if unknown_fields else {}
    for field in fields:
        if field in payload:
            values[field] = payload[field]
    if not isinstance(values["payer_type"], str) or values["payer_type"] not in {
        choice[0] for choice in Payer.PAYER_TYPES
    }:
        errors["payer_type"] = "Choose INDIVIDUAL or BUSINESS."
    for field, maximum, required in (
        ("full_name", 20, True),
        ("tin", 10, True),
        ("national_id", 10, False),
        ("phone", 13, False),
        ("email", 254, False),
    ):
        value = values[field]
        if not isinstance(value, str):
            errors[field] = "Must be a string."
            continue
        value = value.strip()
        values[field] = value
        if required and not value:
            errors[field] = "This field is required."
        elif len(value) > maximum:
            errors[field] = f"Must be at most {maximum} characters."
    if values["full_name"] and not is_valid_text_length(values["full_name"]):
        errors["full_name"] = "Must be between 5 and 20 characters."
    if values["tin"] and not is_valid_text_length(
        values["tin"],
        minimum=1,
        maximum=10,
    ):
        errors["tin"] = "Must be between 1 and 10 characters."
    if (
        isinstance(values["tin"], str)
        and values["tin"]
        and re.fullmatch(r"[A-Za-z0-9._-]+", values["tin"]) is None
    ):
        errors["tin"] = "Use letters, numbers, periods, underscores, or hyphens."
    if (
        isinstance(values["national_id"], str)
        and values["national_id"]
        and re.fullmatch(r"\d{8,10}", values["national_id"]) is None
    ):
        errors["national_id"] = "Use 8 to 10 digits."
    if (
        isinstance(values["phone"], str)
        and values["phone"]
        and re.fullmatch(r"\d{10,13}", values["phone"]) is None
    ):
        errors["phone"] = "Use 10 to 13 digits."
    if isinstance(values["email"], str) and values["email"]:
        try:
            validate_email(values["email"])
        except ValidationError:
            errors["email"] = "Enter a valid email address."
    if isinstance(values["tin"], str) and values["tin"]:
        duplicate = Payer.objects.filter(tin__iexact=values["tin"])
        if instance:
            duplicate = duplicate.exclude(pk=instance.pk)
        if duplicate.exists():
            errors["tin"] = "A payer with this TIN already exists."
    return values, errors


def serialize_payer_search_result(payer) -> dict:
    """Convert a payer and its water accounts into the established search response."""
    return {
        "payer_id": payer.id,
        "payer_type": payer.payer_type,
        "full_name": payer.full_name,
        "tin": payer.tin,
        "phone": payer.phone,
        "email": payer.email,
        "water_accounts": [
            {
                "account_no": account.account_no,
                "meter_no": account.meter_no,
                "tariff_class": account.tariff_class,
                "status": account.status,
            }
            for account in payer.water_accounts.all()
        ],
    }


def serialize_self_service_profile(
    payer: Payer,
    *,
    assessments: list[Assessment],
    paid_by_assessment: Mapping[int, Decimal],
    payments: list[Payment],
) -> dict:
    """Serialize a linked profile from preloaded bills, balances, payments, and accounts."""
    return {
        "payer_id": payer.id,
        "full_name": payer.full_name,
        "tin": payer.tin,
        "assessments": [
            {
                **serialize_assessment(assessment),
                "revenue_code": assessment.revenue_type_id,
                "revenue_name": assessment.revenue_type.name,
                "outstanding_amount": str(
                    max(
                        assessment.amount_due
                        + assessment.penalty_amount
                        - paid_by_assessment.get(
                            assessment.pk,
                            Decimal("0.00"),
                        ),
                        0,
                    )
                ),
            }
            for assessment in assessments
        ],
        "payments": [
            {
                "id": payment.id,
                "amount": payment.amount,
                "currency": payment.currency,
                "channel": payment.channel,
                "external_ref": payment.external_ref,
                "paid_at": payment.paid_at,
                "provider_status": payment.provider_status,
                "fmis_status": payment.fmis_status,
                "reversed_at": payment.reversed_at,
            }
            for payment in payments
        ],
        "water_accounts": [
            serialize_water_account(account) for account in payer.water_accounts.all()
        ],
    }


def serialize_duplicate_review(review: PayerDuplicateReview) -> dict:
    """Expose the candidate pair and matching reasons without merging records."""
    return {
        "id": review.id,
        "payer": {
            "id": review.payer_id,
            "full_name": review.payer.full_name,
            "tin": review.payer.tin,
        },
        "candidate": {
            "id": review.candidate_id,
            "full_name": review.candidate.full_name,
            "tin": review.candidate.tin,
        },
        "matching_fields": review.matching_fields,
        "status": review.status,
        "review_note": review.review_note,
        "reviewed_by": review.reviewed_by_id,
        "reviewed_at": review.reviewed_at,
        "created_at": review.created_at,
    }
