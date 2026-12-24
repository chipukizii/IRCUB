"""Validation and idempotent persistence for individual and bulk payments."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from decimal import Decimal, InvalidOperation
import logging
import re
import threading
from typing import Any

from django.conf import settings
from django.db import IntegrityError, connections, transaction
from django.db.models import Sum

from audit.services.events import record_audit_event
from payments.models import FailedPaymentLog, Payment
from payments.services.exchange_rates import get_mock_exchange_rate_to_kes
from payers.models import Payer
from revenue.models import RevenueType
from billing.models import Assessment
from dashboard.services.reporting_cache import invalidate_revenue_summary_cache

logger = logging.getLogger(__name__)
MAX_BATCH_SIZE = 500


def _validate_single_record(
    record: Any,
    existing_refs: set[str],
    seen_in_batch: set[str],
    payer_ids: set[int],
    active_revenues: dict[str, RevenueType],
) -> tuple[bool, str, dict[str, Any] | None]:
    """Validate and normalize one untrusted payment record before any writes."""
    if not isinstance(record, dict):
        return False, "Payment record must be a JSON object", None

    raw_external_ref = record.get("external_ref")
    if not isinstance(raw_external_ref, str):
        return False, "external_ref must be a string", None
    external_ref = raw_external_ref.strip()
    if not external_ref:
        return False, "Missing external_ref", None
    if len(external_ref) > 80:
        return False, "external_ref must be at most 80 characters", None
    if re.fullmatch(r"[A-Za-z0-9!@#_-]+", external_ref) is None:
        return False, "external_ref may contain only letters, numbers, !, @, #, _, and -", None
    if external_ref in existing_refs or external_ref in seen_in_batch:
        return False, f"Duplicate external_ref: {external_ref}", None
    seen_in_batch.add(external_ref)

    amount_text = str(record.get("amount")).strip()
    if len(amount_text) > 13:
        return False, "amount must be at most 13 characters", None
    if re.fullmatch(r"-?\d+(\.\d{1,2})?", amount_text) is None:
        return False, "amount must contain digits and at most 2 decimal places", None
    try:
        amount = Decimal(amount_text)
        if not amount.is_finite():
            raise InvalidOperation
        normalized_amount = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return False, "amount must be a valid finite decimal with at most 2 decimal places", None
    if amount != normalized_amount:
        return False, "amount must have no more than 2 decimal places", None
    if normalized_amount <= 0 or normalized_amount.adjusted() > 11:
        return False, "amount must be greater than 0 and within the supported range", None

    raw_payer_id = record.get("payer_id")
    try:
        if isinstance(raw_payer_id, bool) or not isinstance(raw_payer_id, (int, str)):
            raise ValueError
        if isinstance(raw_payer_id, str) and not raw_payer_id.strip().isdigit():
            raise ValueError
        payer_id = int(raw_payer_id)
    except (TypeError, ValueError):
        return False, "payer_id must be an integer", None
    if payer_id not in payer_ids:
        return False, f"payer_id {payer_id} does not exist", None

    raw_revenue_code = record.get("revenue_code")
    if not isinstance(raw_revenue_code, str):
        return False, "revenue_code must be a string", None
    revenue_code = raw_revenue_code.strip()
    revenue = active_revenues.get(revenue_code)
    if revenue is None:
        return False, f"revenue_code '{revenue_code}' is invalid or inactive", None

    channel_value = record.get("channel")
    if not isinstance(channel_value, str) or not channel_value.strip():
        return False, "channel is required", None
    channel = channel_value.strip().upper()
    if channel not in {choice[0] for choice in Payment.CHANNELS}:
        return False, "channel must be BANK, MOBILE_MONEY, or CASH", None
    raw_currency = record.get("currency", "KES")
    if not isinstance(raw_currency, str):
        return False, "currency must be a string", None
    currency = raw_currency.strip().upper()
    if currency not in settings.SUPPORTED_CURRENCIES:
        return False, f"currency must be one of {', '.join(settings.SUPPORTED_CURRENCIES)}", None
    try:
        fx_rate, fx_rate_as_of, fx_rate_source = get_mock_exchange_rate_to_kes(currency)
    except ValueError as exc:
        return False, str(exc), None
    base_amount_kes = (normalized_amount * fx_rate).quantize(Decimal("0.01"))
    if not base_amount_kes.is_finite() or base_amount_kes.adjusted() > 11:
        return False, "amount converted to KES is outside the supported range", None

    assessment_id = record.get("assessment_id")
    if assessment_id not in (None, ""):
        try:
            if (
                isinstance(assessment_id, bool)
                or not isinstance(assessment_id, (int, str))
                or (isinstance(assessment_id, str) and not assessment_id.strip().isdigit())
            ):
                raise ValueError
            assessment_id = int(assessment_id)
        except (TypeError, ValueError):
            return False, "assessment_id must be an integer", None
        assessment = Assessment.objects.filter(id=assessment_id).first()
        if assessment is None:
            return False, f"assessment_id {assessment_id} does not exist", None
        if assessment.payer_id != payer_id or assessment.revenue_type_id != revenue.revenue_code:
            return False, "assessment must belong to this payer and revenue type", None
        if assessment.currency != currency:
            return False, "payment currency must match the assessment currency", None
        if assessment.status in {"PAID", "ROLLED_OVER"}:
            return False, "assessment is already paid", None
        if assessment.bill_status != "RELEASED":
            return False, "assessment has not been released for payment", None
        already_paid = Payment.objects.filter(
            assessment=assessment,
            currency=currency,
            provider_status="CONFIRMED",
            reversed_at__isnull=True,
        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        if already_paid + normalized_amount > assessment.amount_due + assessment.penalty_amount:
            return False, "payment exceeds the assessment's outstanding balance", None
    else:
        assessment_id = None

    return True, "", {
        "payer_id": payer_id,
        "revenue_type": revenue,
        "amount": normalized_amount,
        "currency": currency,
        "fx_rate_to_kes": fx_rate,
        "base_amount_kes": base_amount_kes,
        "fx_rate_as_of": fx_rate_as_of,
        "fx_rate_source": fx_rate_source,
        "channel": channel,
        "external_ref": external_ref,
        "assessment_id": assessment_id,
        "raw_payload": record,
    }


def _process_category_group(
    items: list[dict[str, Any]],
    db_write_lock: threading.Lock,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Persist one revenue-category group while protecting uniqueness and balances."""
    accepted_refs: list[str] = []
    failures: list[dict[str, Any]] = []
    try:
        for item in items:
            try:
                write_lock = (
                    db_write_lock
                    if connections["default"].vendor == "sqlite"
                    else nullcontext()
                )
                with write_lock, transaction.atomic():
                    assessment = None
                    if item["assessment_id"] is not None:
                        assessment = Assessment.objects.select_for_update().get(
                            pk=item["assessment_id"]
                        )
                        amount_paid = Payment.objects.filter(
                            assessment_id=assessment.pk,
                            currency=item["currency"],
                            provider_status="CONFIRMED",
                            reversed_at__isnull=True,
                        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
                        if amount_paid + item["amount"] > assessment.amount_due + assessment.penalty_amount:
                            reason = "payment exceeds the assessment's outstanding balance"
                            FailedPaymentLog.objects.create(
                                external_ref=item["external_ref"],
                                raw_payload=item["raw_payload"],
                                reason=reason,
                            )
                            failures.append(
                                {
                                    "record_index": item["record_index"],
                                    "external_ref": item["external_ref"],
                                    "reason": reason,
                                }
                            )
                            continue
                    payment = Payment.objects.create(
                        payer_id=item["payer_id"],
                        assessment_id=item["assessment_id"],
                        revenue_type=item["revenue_type"],
                        amount=item["amount"],
                        currency=item["currency"],
                        channel=item["channel"],
                        external_ref=item["external_ref"],
                        fx_rate_to_kes=item["fx_rate_to_kes"],
                        base_amount_kes=item["base_amount_kes"],
                        fx_rate_as_of=item["fx_rate_as_of"],
                        fx_rate_source=item["fx_rate_source"],
                        provider_status="CONFIRMED",
                        recorded_by=item.get("recorded_by"),
                    )
                    record_audit_event(
                        actor=payment.recorded_by,
                        action="payment.recorded",
                        entity=payment,
                        after={
                            "amount": str(payment.amount),
                            "currency": payment.currency,
                            "channel": payment.channel,
                            "external_ref": payment.external_ref,
                            "assessment_id": payment.assessment_id,
                        },
                    )
                    if assessment is not None:
                        previous_status = assessment.status
                        amount_paid = Payment.objects.filter(
                            assessment_id=assessment.pk,
                            currency=item["currency"],
                            provider_status="CONFIRMED",
                            reversed_at__isnull=True,
                        ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
                        assessment.status = (
                            "PAID"
                            if amount_paid >= assessment.amount_due + assessment.penalty_amount
                            else "PART_PAID"
                        )
                        assessment.save(update_fields=["status"])
                        record_audit_event(
                            actor=payment.recorded_by,
                            action="assessment.payment_applied",
                            entity=assessment,
                            before={"status": previous_status},
                            after={"status": assessment.status, "amount_paid": str(amount_paid)},
                            metadata={"payment_id": payment.pk},
                        )
                accepted_refs.append(item["external_ref"])
            except IntegrityError:
                reason = f"Duplicate external_ref (concurrent): {item['external_ref']}"
                logger.warning("Rejected payment reference %s: %s", item["external_ref"], reason)
                FailedPaymentLog.objects.create(
                    external_ref=item["external_ref"],
                    raw_payload=item["raw_payload"],
                    reason=reason,
                )
                failures.append(
                    {
                        "record_index": item["record_index"],
                        "external_ref": item["external_ref"],
                        "reason": reason,
                    }
                )
    finally:
        connections.close_all()
    return accepted_refs, failures


def process_payment_batch(records: list[dict[str, Any]], *, actor=None) -> dict[str, Any]:
    """Validate a bounded payment batch, record rejection reasons, and save valid entries."""
    if len(records) > MAX_BATCH_SIZE:
        raise ValueError(f"A batch cannot contain more than {MAX_BATCH_SIZE} records.")

    refs = {
        str(record.get("external_ref") or "").strip()
        for record in records
        if isinstance(record, dict) and record.get("external_ref")
    }
    existing_refs = set(
        Payment.objects.filter(external_ref__in=refs).values_list("external_ref", flat=True)
    )
    payer_ids_requested: set[int] = set()
    for record in records:
        if isinstance(record, dict):
            try:
                payer_ids_requested.add(int(record.get("payer_id")))
            except (TypeError, ValueError):
                continue
    payer_ids = set(Payer.objects.filter(id__in=payer_ids_requested).values_list("id", flat=True))
    codes = {
        str(record.get("revenue_code") or "").strip()
        for record in records
        if isinstance(record, dict)
    }
    active_revenues = {
        revenue.revenue_code: revenue
        for revenue in RevenueType.objects.filter(is_active=True, revenue_code__in=codes)
    }

    by_category: dict[str, list[dict[str, Any]]] = defaultdict(list)
    rejection_reasons: list[dict[str, Any]] = []
    seen_in_batch: set[str] = set()

    for record_index, record in enumerate(records, start=1):
        is_valid, reason, normalized = _validate_single_record(
            record, existing_refs, seen_in_batch, payer_ids, active_revenues
        )
        if not is_valid or normalized is None:
            external_ref = (
                str(record.get("external_ref") or "")[:80]
                if isinstance(record, dict)
                else ""
            )
            logger.warning("Rejected payment reference %s: %s", external_ref, reason)
            FailedPaymentLog.objects.create(
                external_ref=external_ref,
                raw_payload=record if isinstance(record, dict) else {"value": record},
                reason=reason,
            )
            rejection_reasons.append(
                {"record_index": record_index, "external_ref": external_ref, "reason": reason}
            )
            continue
        normalized["recorded_by"] = (
            actor if getattr(actor, "is_authenticated", False) else None
        )
        normalized["record_index"] = record_index
        by_category[normalized["revenue_type"].category].append(normalized)

    accepted_refs: list[str] = []
    if by_category:
        db_write_lock = threading.Lock()
        with ThreadPoolExecutor(max_workers=len(by_category)) as executor:
            futures = [
                executor.submit(_process_category_group, group, db_write_lock)
                for group in by_category.values()
            ]
            for future in futures:
                category_accepted_refs, failures = future.result()
                accepted_refs.extend(category_accepted_refs)
                rejection_reasons.extend(failures)

    if accepted_refs:
        invalidate_revenue_summary_cache()

    return {
        "received": len(records),
        "accepted": len(accepted_refs),
        "rejected": len(rejection_reasons),
        "reasons": rejection_reasons,
        "accepted_refs": accepted_refs,
    }
