"""Payment capture, provider callback, and payment-list endpoints."""
import hashlib
import hmac
import csv
import io
import logging
import re
import time
import uuid
from collections import defaultdict
from datetime import datetime, time as datetime_time
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from audit.services.events import record_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import (
    is_read_only_auditor,
    permission_required,
    write_permission_required,
)
from backendcore.request_parsing import read_json_payload
from payments.models import (
    ChannelStatement,
    ChannelStatementEntry,
    IdempotencyRecord,
    Payment,
    PaymentReversalRequest,
)
from payments.serializers import serialize_payment_list_item
from payments.services.payment_processor import MAX_BATCH_SIZE, process_payment_batch
from payments.services.reversals import (
    decide_payment_reversal,
    post_reversal_journal,
    request_payment_reversal,
)
from payments.services.status_checks import check_payment_status
from payers.models import Payer, PayerUser
from revenue.models import RevenueType

logger = logging.getLogger(__name__)


def verify_hmac_signature(
    raw_body: bytes,
    provided_signature: str | None,
    timestamp: str | None,
) -> bool:
    """Validate a time-bounded HMAC-SHA256 signature using constant-time comparison."""
    if not provided_signature or not timestamp:
        return False
    if not timestamp.isascii() or not timestamp.isdigit():
        return False
    if len(provided_signature.strip()) != 64:
        return False
    try:
        signed_at = int(timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - signed_at) > 300:
        return False
    signed_payload = timestamp.encode("ascii") + b"." + raw_body
    expected = hmac.new(
        settings.PAYMENT_WEBHOOK_SECRET.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()
    signature = provided_signature.strip().lower()
    if any(character not in "0123456789abcdef" for character in signature):
        return False
    return hmac.compare_digest(expected, signature)


def _handle_payment_intake(request: HttpRequest, *, expect_list: bool) -> JsonResponse:
    """Authenticate, deduplicate, validate, and summarize a signed provider request."""
    if len(request.body) > settings.DATA_UPLOAD_MAX_MEMORY_SIZE:
        return JsonResponse({"error": "Request body is too large."}, status=413)
    signature = request.headers.get("X-Signature")
    timestamp = request.headers.get("X-Timestamp")
    if not verify_hmac_signature(request.body, signature, timestamp):
        return JsonResponse({"error": "Invalid, expired, or missing payment signature."}, status=401)

    idempotency_key = request.headers.get("Idempotency-Key", "").strip()
    if not idempotency_key or len(idempotency_key) > 120:
        return JsonResponse(
            {"error": "Idempotency-Key is required and must be at most 120 characters."},
            status=400,
        )
    request_hash = hashlib.sha256(request.body).hexdigest()

    try:
        with transaction.atomic():
            record = IdempotencyRecord.objects.create(
                key=idempotency_key,
                request_hash=request_hash,
                status="PROCESSING",
            )
    except IntegrityError:
        record = IdempotencyRecord.objects.filter(key=idempotency_key).first()
        if record is None:
            return JsonResponse({"error": "Unable to reserve this idempotency key."}, status=503)
        if record.request_hash != request_hash:
            return JsonResponse(
                {"error": "Idempotency-Key was already used with a different request body."},
                status=409,
            )
        if record.status == "COMPLETED" and record.response_payload is not None:
            return JsonResponse(
                {**record.response_payload, "idempotent_replay": True},
                status=200,
            )
        return JsonResponse(
            {"error": "A request with this Idempotency-Key is already being processed."},
            status=409,
        )

    payload = read_json_payload(request)
    if payload is None:
        record.status = "FAILED"
        record.save(update_fields=["status"])
        return JsonResponse({"error": "Invalid JSON body."}, status=400)
    if expect_list:
        if not isinstance(payload, list):
            record.status = "FAILED"
            record.save(update_fields=["status"])
            return JsonResponse({"error": "Expected a JSON array of payments."}, status=400)
        records = payload
    else:
        if not isinstance(payload, dict):
            record.status = "FAILED"
            record.save(update_fields=["status"])
            return JsonResponse({"error": "Expected a JSON payment object."}, status=400)
        records = [payload]
    if len(records) > MAX_BATCH_SIZE:
        record.status = "FAILED"
        record.save(update_fields=["status"])
        return JsonResponse(
            {"error": f"A request cannot contain more than {MAX_BATCH_SIZE} records."},
            status=400,
        )

    try:
        summary = process_payment_batch(records)
    except ValueError as exc:
        record.status = "FAILED"
        record.save(update_fields=["status"])
        return JsonResponse({"error": str(exc)}, status=400)
    except Exception:
        record.status = "FAILED"
        record.save(update_fields=["status"])
        logger.exception("Payment intake failed for idempotency key %s", idempotency_key)
        raise
    summary.pop("accepted_refs", None)
    record.status = "COMPLETED"
    record.response_payload = summary
    record.save(update_fields=["status", "response_payload"])
    return JsonResponse(summary, status=200)


@csrf_exempt
@require_POST
def payment_callback_view(request: HttpRequest) -> JsonResponse:
    """Receive one signed bank or mobile-money callback without browser session auth."""
    return _handle_payment_intake(request, expect_list=False)


@csrf_exempt
@require_POST
def payment_bulk_upload_view(request: HttpRequest) -> JsonResponse:
    """Receive a bounded, signed JSON array of provider payment notifications."""
    return _handle_payment_intake(request, expect_list=True)


@require_POST
def payment_capture_view(request: HttpRequest) -> JsonResponse:
    """Validate an officer or linked-customer payment form and return receipt details."""
    payload = read_json_payload(request)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication is required."}, status=401)

    is_officer = request.user.is_superuser or request.user.has_perm("payments.add_payment")
    if is_read_only_auditor(request.user):
        return JsonResponse({"error": "Auditor accounts are read-only."}, status=403)
    is_customer = request.user.has_perm("payers.make_own_payment")
    if not is_officer and not is_customer:
        return JsonResponse({"error": "You do not have permission to capture payments."}, status=403)

    payer_id = payload.get("payer_id")
    try:
        if isinstance(payer_id, bool) or not isinstance(payer_id, (int, str)):
            raise ValueError
        if isinstance(payer_id, str) and not payer_id.strip().isdigit():
            raise ValueError
        payer_id = int(payer_id)
    except (TypeError, ValueError):
        return JsonResponse({"error": "payer_id must be an integer."}, status=400)
    payer = Payer.objects.filter(id=payer_id).first()
    if payer is None:
        return JsonResponse({"error": "Selected payer does not exist."}, status=400)
    if is_customer and not is_officer and not PayerUser.objects.filter(
        user=request.user, payer=payer
    ).exists():
        return JsonResponse({"error": "You can only pay for a linked payer profile."}, status=403)

    revenue_code = payload.get("revenue_code")
    if not isinstance(revenue_code, str):
        return JsonResponse({"error": "revenue_code must be a string."}, status=400)
    revenue_code = revenue_code.strip()
    revenue = RevenueType.objects.filter(revenue_code=revenue_code, is_active=True).first()
    if revenue is None:
        return JsonResponse({"error": "Selected revenue type is invalid or inactive."}, status=400)
    lines = payload.get("lines")
    if not isinstance(lines, list) or not lines:
        return JsonResponse({"error": "At least one payment line is required."}, status=400)
    if len(lines) > 100:
        return JsonResponse({"error": "A capture request cannot contain more than 100 lines."}, status=400)

    records = []
    capture_currencies = set()
    for line_number, line in enumerate(lines, start=1):
        if not isinstance(line, dict):
            return JsonResponse({"error": f"Line {line_number} must be an object."}, status=400)
        currency = line.get("currency", "KES")
        if isinstance(currency, str):
            capture_currencies.add(currency.strip().upper())
        records.append(
            {
                "payer_id": payer.id,
                "revenue_code": revenue.revenue_code,
                "amount": line.get("amount"),
                "channel": line.get("channel"),
                "external_ref": line.get("external_ref"),
                "currency": currency,
                "assessment_id": line.get("assessment_id"),
            }
        )
    if len(capture_currencies) > 1:
        return JsonResponse(
            {"error": "A single capture request cannot mix currencies."},
            status=400,
        )

    try:
        summary = process_payment_batch(records, actor=request.user)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    accepted_refs = summary.pop("accepted_refs", [])
    saved_payments = list(
        Payment.objects.filter(external_ref__in=accepted_refs)
        .order_by("id")
        .values(
            "id", "amount", "currency", "channel", "external_ref", "paid_at",
            "fx_rate_to_kes", "base_amount_kes", "fx_rate_as_of",
        )
    )
    total_amount = sum(
        (Decimal(str(payment["amount"])) for payment in saved_payments),
        Decimal("0.00"),
    )
    return JsonResponse(
        {
            "receipt_no": f"RCP-{uuid.uuid4().hex[:8].upper()}",
            "captured_at": timezone.now().isoformat(),
            "payer": {
                "payer_id": payer.id,
                "full_name": payer.full_name,
                "tin": payer.tin,
                "phone": payer.phone,
            },
            "revenue_type": {
                "revenue_code": revenue.revenue_code,
                "name": revenue.name,
                "category": revenue.category,
            },
            "total_amount": str(total_amount.quantize(Decimal("0.01"))),
            "accepted_lines": saved_payments,
            **summary,
        },
        status=200 if summary["accepted"] else 400,
    )


@require_GET
@permission_required("payments.view_payment")
def payment_list_view(request: HttpRequest) -> JsonResponse:
    """Filter payments by common reporting dimensions and return a bounded result page."""
    queryset = Payment.objects.select_related("payer", "revenue_type").order_by("-paid_at", "-id")
    search = request.GET.get("q", "").strip()
    if len(search) > 100:
        return JsonResponse({"error": "q must be at most 100 characters."}, status=400)
    if search:
        queryset = queryset.filter(
            Q(external_ref__icontains=search)
            | Q(payer__full_name__icontains=search)
            | Q(payer__tin__icontains=search)
        )
    filters = {
        "payer_id": ("payer_id", int),
        "revenue_code": ("revenue_type_id", str),
        "channel": ("channel", str),
        "status": ("fmis_status", str),
    }
    for parameter, (field, converter) in filters.items():
        value = request.GET.get(parameter)
        if value:
            try:
                normalized = (
                    converter(value)
                    if converter is int
                    else value.strip().upper()
                    if parameter in {"channel", "status"}
                    else value.strip()
                )
            except ValueError:
                return JsonResponse({"error": f"{parameter} has an invalid value."}, status=400)
            if parameter == "channel" and normalized not in {
                choice[0] for choice in Payment.CHANNELS
            }:
                return JsonResponse({"error": "channel is not supported."}, status=400)
            if parameter == "status" and normalized not in {
                choice[0] for choice in Payment.FMIS_STATUSES
            }:
                return JsonResponse({"error": "status is not supported."}, status=400)
            queryset = queryset.filter(**{field: normalized})
    currency = request.GET.get("currency", "").strip().upper()
    if currency:
        if currency not in settings.SUPPORTED_CURRENCIES:
            return JsonResponse({"error": "currency is not supported."}, status=400)
        queryset = queryset.filter(currency=currency)

    amount_bounds: dict[str, Decimal] = {}
    for parameter, lookup in (("min_amount", "amount__gte"), ("max_amount", "amount__lte")):
        value = request.GET.get(parameter)
        if value:
            try:
                amount = Decimal(value)
                if (
                    not amount.is_finite()
                    or amount < 0
                    or amount != amount.quantize(Decimal("0.01"))
                    or amount.adjusted() > 11
                ):
                    raise ValueError
            except (InvalidOperation, ValueError):
                return JsonResponse(
                    {"error": f"{parameter} must be a non-negative decimal."},
                    status=400,
                )
            amount_bounds[parameter] = amount
            queryset = queryset.filter(**{lookup: amount})
    if amount_bounds.get("min_amount") is not None and amount_bounds.get("max_amount") is not None:
        if amount_bounds["min_amount"] > amount_bounds["max_amount"]:
            return JsonResponse({"error": "min_amount cannot exceed max_amount."}, status=400)

    date_bounds = {}
    for parameter, lookup in (("from_date", "paid_at__date__gte"), ("to_date", "paid_at__date__lte")):
        value = request.GET.get(parameter)
        if value:
            parsed_date = parse_date(value)
            if parsed_date is None:
                return JsonResponse(
                    {"error": f"{parameter} must use YYYY-MM-DD format."},
                    status=400,
                )
            date_bounds[parameter] = parsed_date
            queryset = queryset.filter(**{lookup: parsed_date})
    if date_bounds.get("from_date") and date_bounds.get("to_date"):
        if date_bounds["from_date"] > date_bounds["to_date"]:
            return JsonResponse({"error": "from_date cannot be after to_date."}, status=400)

    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [
        serialize_payment_list_item(payment) for payment in page["results"]
    ]
    return JsonResponse(page, status=200)


@require_GET
@permission_required("payments.view_payment")
def exchange_rate_list_view(request: HttpRequest) -> JsonResponse:
    """Expose configured demonstration conversion rates with their non-production source."""
    base = request.GET.get("base", "KES").strip().upper()
    if base != "KES":
        return JsonResponse({"error": "Only KES base rates are configured."}, status=400)
    return JsonResponse(
        {
            "base_currency": "KES",
            "source": "MOCK",
            "rates_to_kes": {
                currency: str(rate)
                for currency, rate in sorted(settings.MOCK_EXCHANGE_RATES_TO_KES.items())
            },
            "warning": "Demonstration rates only; do not use for live settlement.",
        },
        status=200,
    )


@require_POST
@permission_required("payments.approve_payment")
def payment_status_check_view(request: HttpRequest, payment_id: int) -> JsonResponse:
    """Retry an unresolved provider-status check at most three times."""
    payment = Payment.objects.filter(pk=payment_id).first()
    if payment is None:
        return JsonResponse({"error": "Payment does not exist."}, status=404)
    try:
        payment, attempts = check_payment_status(
            payment_id=payment_id,
            actor=request.user,
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse(
        {
            "payment": serialize_payment_list_item(payment),
            "new_attempts": [
                {
                    "attempt_number": attempt.attempt_number,
                    "status": attempt.status,
                    "error_message": attempt.error_message,
                    "checked_at": attempt.checked_at,
                }
                for attempt in attempts
            ],
        },
        status=200,
    )


@require_POST
@write_permission_required("payments.reverse_payment")
def payment_reversal_request_view(request: HttpRequest, payment_id: int) -> JsonResponse:
    """Request a traceable payment reversal without changing or deleting the payment."""
    payload = read_json_payload(request)
    if not isinstance(payload, dict):
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    try:
        reversal = request_payment_reversal(
            payment_id=payment_id,
            actor=request.user,
            reason=payload.get("reason"),
        )
    except Payment.DoesNotExist:
        return JsonResponse({"error": "Payment does not exist."}, status=404)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse(
        {
            "id": reversal.pk,
            "payment_id": reversal.payment_id,
            "status": reversal.status,
            "reason": reversal.reason,
            "requested_by_id": reversal.requested_by_id,
            "created_at": reversal.created_at,
        },
        status=201,
    )


@require_GET
@permission_required("payments.view_paymentreversalrequest")
def payment_reversal_list_view(request: HttpRequest) -> JsonResponse:
    """List pending and completed reversal decisions for supervisors and auditors."""
    queryset = PaymentReversalRequest.objects.select_related(
        "payment", "requested_by", "approved_by"
    ).order_by("-created_at", "-id")
    status = request.GET.get("status", "").strip().upper()
    if status:
        if status not in {choice[0] for choice in PaymentReversalRequest.STATUSES}:
            return JsonResponse({"error": "status is not supported."}, status=400)
        queryset = queryset.filter(status=status)
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [
        {
            "id": reversal.pk,
            "payment_id": reversal.payment_id,
            "external_ref": reversal.payment.external_ref,
            "amount": str(reversal.payment.amount),
            "currency": reversal.payment.currency,
            "status": reversal.status,
            "reason": reversal.reason,
            "decision_note": reversal.decision_note,
            "requested_by_id": reversal.requested_by_id,
            "approved_by_id": reversal.approved_by_id,
            "created_at": reversal.created_at,
            "decided_at": reversal.decided_at,
        }
        for reversal in page["results"]
    ]
    return JsonResponse(page, status=200)


@require_POST
@write_permission_required("payments.approve_payment_reversal")
def payment_reversal_decision_view(request: HttpRequest, reversal_id: int) -> JsonResponse:
    """Approve or reject a reversal and post its balanced FMIS journal."""
    payload = read_json_payload(request)
    if not isinstance(payload, dict) or not isinstance(payload.get("approve"), bool):
        return JsonResponse({"error": "approve must be a boolean."}, status=400)
    try:
        reversal, batch = decide_payment_reversal(
            reversal_id=reversal_id,
            actor=request.user,
            approve=payload["approve"],
            decision_note=payload.get("decision_note", ""),
        )
    except PaymentReversalRequest.DoesNotExist:
        return JsonResponse({"error": "Reversal request does not exist."}, status=404)
    except (Payment.DoesNotExist, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    if batch is not None:
        batch = post_reversal_journal(
            batch=batch,
            sleep_fn=time.sleep,
            actor=request.user,
        )
    return JsonResponse(
        {
            "reversal_id": reversal.pk,
            "status": reversal.status,
            "payment_id": reversal.payment_id,
            "fmis_batch_id": batch.pk if batch else None,
            "fmis_status": batch.status if batch else None,
            "fmis_reference": batch.fmis_reference if batch else "",
            "fmis_error": batch.last_error if batch else "",
        },
        status=200,
    )


def _serialize_channel_statement(statement: ChannelStatement) -> dict:
    """Return a daily statement's identification and match summary."""
    return {
        "id": statement.pk,
        "statement_date": statement.statement_date,
        "channel": statement.channel,
        "source_file_name": statement.source_file_name,
        "summary": statement.summary,
        "uploaded_by_id": statement.uploaded_by_id,
        "created_at": statement.created_at,
    }


@require_POST
@write_permission_required("payments.add_payment")
def channel_statement_upload_view(request: HttpRequest) -> JsonResponse:
    """Upload a bounded daily channel CSV and match each row to an IRCUB payment."""
    channel = request.POST.get("channel", "").strip().upper()
    if channel not in {choice[0] for choice in Payment.CHANNELS}:
        return JsonResponse({"error": "channel must be BANK, MOBILE_MONEY, or CASH."}, status=400)
    statement_date = parse_date(request.POST.get("statement_date", ""))
    if statement_date is None:
        return JsonResponse({"error": "statement_date must use YYYY-MM-DD format."}, status=400)
    uploaded = request.FILES.get("file")
    if uploaded is None or uploaded.size > 2 * 1024 * 1024:
        return JsonResponse({"error": "Upload a CSV file no larger than 2 MiB."}, status=400)
    try:
        content = uploaded.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return JsonResponse({"error": "CSV file must be UTF-8 encoded."}, status=400)
    reader = csv.DictReader(io.StringIO(content))
    fieldnames = reader.fieldnames or []
    headers = set(fieldnames)
    required = {"external_ref", "amount", "currency"}
    if (
        len(fieldnames) != len(headers)
        or not required.issubset(headers)
        or headers - (required | {"paid_at"})
    ):
        return JsonResponse(
            {
                "error": "CSV headers must include external_ref, amount, currency, and optional paid_at."
            },
            status=400,
        )
    rows = list(reader)
    if len(rows) > 1000:
        return JsonResponse({"error": "A statement cannot contain more than 1000 rows."}, status=400)
    try:
        with transaction.atomic():
            statement = ChannelStatement.objects.create(
                statement_date=statement_date,
                channel=channel,
                source_file_name=uploaded.name[:255],
                uploaded_by=request.user,
            )
            duplicate_refs = set()
            counts = defaultdict(int)
            for row_number, row in enumerate(rows, start=2):
                if None in row:
                    raise ValueError(f"CSV row {row_number}: more values than header columns.")
                external_ref = (row.get("external_ref") or "").strip()
                amount_text = (row.get("amount") or "").strip()
                currency = (row.get("currency") or "").strip().upper()
                paid_at_text = (row.get("paid_at") or "").strip()
                if (
                    not external_ref
                    or len(external_ref) > 80
                    or re.fullmatch(r"[A-Za-z0-9!@#_.-]+", external_ref) is None
                ):
                    raise ValueError(f"CSV row {row_number}: external_ref is invalid.")
                if external_ref in duplicate_refs:
                    raise ValueError(f"CSV row {row_number}: duplicate external_ref.")
                duplicate_refs.add(external_ref)
                if re.fullmatch(r"\d+(?:\.\d{1,2})?", amount_text) is None:
                    raise ValueError(f"CSV row {row_number}: amount is invalid.")
                amount = Decimal(amount_text)
                if amount <= 0 or amount.adjusted() > 11:
                    raise ValueError(f"CSV row {row_number}: amount must be positive and supported.")
                if currency not in settings.SUPPORTED_CURRENCIES:
                    raise ValueError(f"CSV row {row_number}: currency is not supported.")
                paid_at = None
                if paid_at_text:
                    paid_at = parse_datetime(paid_at_text)
                    if paid_at is None:
                        parsed_date = parse_date(paid_at_text)
                        if parsed_date:
                            paid_at = timezone.make_aware(datetime.combine(parsed_date, datetime_time.min))
                        else:
                            raise ValueError(f"CSV row {row_number}: paid_at is invalid.")
                    if timezone.is_naive(paid_at):
                        paid_at = timezone.make_aware(paid_at)
                payment = Payment.objects.filter(external_ref=external_ref).first()
                match_status = "UNMATCHED"
                reason = "No IRCUB payment uses this external reference."
                if payment is not None:
                    matched = (
                        payment.channel == channel
                        and payment.amount == amount
                        and payment.currency == currency
                    )
                    match_status = "MATCHED" if matched else "MISMATCH"
                    reason = "" if matched else "Channel, amount, or currency does not match."
                entry = ChannelStatementEntry.objects.create(
                    statement=statement,
                    external_ref=external_ref,
                    amount=amount,
                    currency=currency,
                    paid_at=paid_at,
                    matched_payment=payment,
                    match_status=match_status,
                    reason=reason,
                    raw_row={key: value for key, value in row.items() if key is not None},
                )
                counts[entry.match_status] += 1
            statement.summary = {
                "received": len(rows),
                "matched": counts["MATCHED"],
                "unmatched": counts["UNMATCHED"],
                "mismatched": counts["MISMATCH"],
            }
            statement.save(update_fields=["summary"])
            record_audit_event(
                actor=request.user,
                action="payment.channel_statement_uploaded",
                entity=statement,
                after={"channel": channel, "statement_date": statement_date.isoformat(),
                       "summary": statement.summary},
            )
    except IntegrityError:
        return JsonResponse({"error": "A statement for this channel and date already exists."}, status=409)
    except (InvalidOperation, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"statement": _serialize_channel_statement(statement)}, status=201)


@require_GET
@permission_required("payments.view_payment")
def channel_statement_list_view(request: HttpRequest) -> JsonResponse:
    """List uploaded channel statements with bounded pagination."""
    queryset = ChannelStatement.objects.order_by("-statement_date", "-id")
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [_serialize_channel_statement(item) for item in page["results"]]
    return JsonResponse(page, status=200)


@require_GET
@permission_required("payments.view_payment")
def channel_statement_detail_view(request: HttpRequest, statement_id: int) -> JsonResponse:
    """Show every statement line and its exact match or exception reason."""
    statement = ChannelStatement.objects.filter(pk=statement_id).first()
    if statement is None:
        return JsonResponse({"error": "Channel statement does not exist."}, status=404)
    entries = [
        {
            "id": entry.pk,
            "external_ref": entry.external_ref,
            "amount": str(entry.amount),
            "currency": entry.currency,
            "paid_at": entry.paid_at,
            "match_status": entry.match_status,
            "matched_payment_id": entry.matched_payment_id,
            "reason": entry.reason,
        }
        for entry in statement.entries.order_by("id")
    ]
    return JsonResponse(
        {"statement": _serialize_channel_statement(statement), "entries": entries},
        status=200,
    )


@require_GET
@permission_required("payments.view_payment")
def daily_payment_reconciliation_view(request: HttpRequest) -> JsonResponse:
    """Compare statement lines to IRCUB channel collections without mixing currencies."""
    day_value = request.GET.get("date", "")
    statement_date = parse_date(day_value)
    if statement_date is None:
        return JsonResponse({"error": "date must use YYYY-MM-DD format."}, status=400)
    channel = request.GET.get("channel", "").strip().upper()
    if channel not in {choice[0] for choice in Payment.CHANNELS}:
        return JsonResponse({"error": "channel is not supported."}, status=400)
    statement = ChannelStatement.objects.filter(
        statement_date=statement_date,
        channel=channel,
    ).first()
    if statement is None:
        return JsonResponse({"error": "No statement exists for this channel and date."}, status=404)
    entries = list(statement.entries.all())
    refs = {entry.external_ref for entry in entries}
    system_payments = Payment.objects.filter(
        channel=channel,
        paid_at__date=statement_date,
        provider_status="CONFIRMED",
        reversed_at__isnull=True,
    ).order_by("id")
    statement_totals = defaultdict(Decimal)
    system_totals = defaultdict(Decimal)
    for entry in entries:
        statement_totals[entry.currency] += entry.amount
    for payment in system_payments:
        system_totals[payment.currency] += payment.amount
    missing_from_statement = [
        {"payment_id": payment.pk, "external_ref": payment.external_ref,
         "amount": str(payment.amount), "currency": payment.currency}
        for payment in system_payments if payment.external_ref not in refs
    ]
    currencies = sorted(set(statement_totals) | set(system_totals))
    return JsonResponse(
        {
            "statement": _serialize_channel_statement(statement),
            "currency_totals": [
                {
                    "currency": currency,
                    "statement_total": str(statement_totals[currency].quantize(Decimal("0.01"))),
                    "ircub_total": str(system_totals[currency].quantize(Decimal("0.01"))),
                    "difference": str(
                        (system_totals[currency] - statement_totals[currency]).quantize(
                            Decimal("0.01")
                        )
                    ),
                }
                for currency in currencies
            ],
            "missing_from_statement": missing_from_statement,
            "unmatched_count": statement.summary.get("unmatched", 0),
            "mismatch_count": statement.summary.get("mismatched", 0),
        },
        status=200,
    )
