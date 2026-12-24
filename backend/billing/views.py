"""Water account, assessment, reading, monthly billing, and statement APIs."""
import csv
import io
import re
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.http import HttpRequest, JsonResponse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST

from audit.services.events import record_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import permission_required, write_permission_required
from backendcore.request_parsing import read_json_object
from billing.models import Assessment, BillingCycle, MeterReading, WaterAccount
from billing.serializers import (
    serialize_assessment,
    serialize_billing_cycle,
    serialize_meter_reading,
    serialize_water_account,
)
from billing.services.cycles import (
    record_meter_reading,
    release_billing_cycle,
    review_billing_cycle,
    run_monthly_billing,
)
from payments.models import Payment
from payments.serializers import serialize_payment_list_item
from payers.models import Payer
from revenue.models import RevenueType


def _validate_amount(value, *, field_name: str, allow_zero: bool = False) -> Decimal:
    """Parse bounded decimal money input with no signs, exponent, or excess precision."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be a decimal amount.")
    text = str(value).strip()
    if len(text) > 15 or re.fullmatch(r"\d+(?:\.\d{1,2})?", text) is None:
        raise ValueError(f"{field_name} must contain digits and at most 2 decimal places.")
    try:
        amount = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"{field_name} must be a valid decimal amount.") from exc
    if not amount.is_finite() or amount.adjusted() > 11:
        raise ValueError(f"{field_name} is outside the supported amount range.")
    if amount < 0 or (amount == 0 and not allow_zero):
        raise ValueError(f"{field_name} must be {'non-negative' if allow_zero else 'greater than zero'}.")
    return amount.quantize(Decimal("0.01"))


def _get_payer_and_revenue(payer_id, revenue_code):
    """Resolve an active payer and revenue type or return an explicit validation error."""
    if isinstance(payer_id, bool):
        raise ValueError("payer_id must be an integer.")
    if not isinstance(payer_id, (int, str)) or (
        isinstance(payer_id, str) and not payer_id.strip().isdigit()
    ):
        raise ValueError("payer_id must be an integer.")
    payer_id = int(payer_id)
    payer = Payer.objects.filter(pk=payer_id).first()
    if payer is None:
        raise ValueError("Payer does not exist.")
    if not isinstance(revenue_code, str) or not revenue_code.strip():
        raise ValueError("revenue_code is required.")
    revenue = RevenueType.objects.filter(
        revenue_code=revenue_code.strip(),
        is_active=True,
    ).first()
    if revenue is None:
        raise ValueError("Revenue type is invalid or inactive.")
    return payer, revenue


def _create_assessment(payload: dict, *, actor) -> Assessment:
    """Validate and persist one manual assessment with an immutable audit snapshot."""
    allowed_fields = {
        "payer_id", "revenue_code", "amount_due", "due_date",
        "penalty_amount", "currency", "control_number",
    }
    if set(payload) - allowed_fields:
        raise ValueError(f"Unknown fields: {', '.join(sorted(set(payload) - allowed_fields))}.")
    payer, revenue = _get_payer_and_revenue(
        payload.get("payer_id"),
        payload.get("revenue_code"),
    )
    amount_due = _validate_amount(payload.get("amount_due"), field_name="amount_due")
    penalty_amount = _validate_amount(
        payload.get("penalty_amount", "0"),
        field_name="penalty_amount",
        allow_zero=True,
    )
    due_date = parse_date(str(payload.get("due_date", "")))
    if due_date is None:
        raise ValueError("due_date must use YYYY-MM-DD format.")
    currency = payload.get("currency", "KES")
    if not isinstance(currency, str) or currency.strip().upper() not in settings.SUPPORTED_CURRENCIES:
        raise ValueError(f"currency must be one of {', '.join(settings.SUPPORTED_CURRENCIES)}.")
    currency = currency.strip().upper()
    control_number = payload.get("control_number")
    if control_number is not None and (
        not isinstance(control_number, str)
        or re.fullmatch(r"[A-Za-z0-9._-]{1,40}", control_number.strip()) is None
    ):
        raise ValueError("control_number may contain letters, numbers, periods, underscores, and hyphens.")
    assessment_values = {
        "payer": payer,
        "revenue_type": revenue,
        "amount_due": amount_due,
        "penalty_amount": penalty_amount,
        "due_date": due_date,
        "currency": currency,
        "status": "OPEN",
        "bill_status": "RELEASED",
    }
    if control_number:
        assessment_values["control_number"] = control_number.strip()
    try:
        with transaction.atomic():
            assessment = Assessment.objects.create(**assessment_values)
            record_audit_event(
                actor=actor,
                action="assessment.created",
                entity=assessment,
                after={
                    "payer_id": payer.pk,
                    "revenue_code": revenue.revenue_code,
                    "amount_due": str(amount_due),
                    "currency": currency,
                    "due_date": due_date.isoformat(),
                },
            )
    except IntegrityError as exc:
        raise ValueError("control_number is already in use.") from exc
    return assessment


def _csv_rows(request: HttpRequest, required_fields: set[str], allowed_fields: set[str]):
    """Read a small UTF-8 CSV upload and validate its header and row limit."""
    uploaded = request.FILES.get("file")
    if uploaded is None:
        raise ValueError("Upload a CSV file using the 'file' field.")
    if uploaded.size > 2 * 1024 * 1024:
        raise ValueError("CSV file must not exceed 2 MiB.")
    try:
        content = uploaded.read().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("CSV file must be UTF-8 encoded.") from exc
    reader = csv.DictReader(io.StringIO(content))
    fieldnames = reader.fieldnames or []
    headers = set(fieldnames)
    missing = required_fields - headers
    unknown = headers - allowed_fields
    if len(fieldnames) != len(headers):
        raise ValueError("CSV header names must be unique.")
    if missing:
        raise ValueError(f"CSV is missing required columns: {', '.join(sorted(missing))}.")
    if unknown:
        raise ValueError(f"CSV contains unsupported columns: {', '.join(sorted(unknown))}.")
    rows = list(reader)
    if len(rows) > 500:
        raise ValueError("A CSV upload cannot contain more than 500 data rows.")
    return rows


@require_GET
@permission_required("billing.view_wateraccount")
def water_account_list_view(request: HttpRequest) -> JsonResponse:
    """Return a paginated, searchable list of water utility accounts."""
    queryset = WaterAccount.objects.select_related("payer").order_by("id")
    query = request.GET.get("q", "").strip()
    if len(query) > 100:
        return JsonResponse({"error": "q must be at most 100 characters."}, status=400)
    if query:
        queryset = queryset.filter(
            Q(account_no__icontains=query)
            | Q(meter_no__icontains=query)
            | Q(payer__full_name__icontains=query)
            | Q(payer__tin__icontains=query)
        )
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [serialize_water_account(account) for account in page["results"]]
    return JsonResponse(page, status=200)


@require_POST
@write_permission_required("billing.add_wateraccount")
def water_account_create_view(request: HttpRequest) -> JsonResponse:
    """Create a water account after validating payer, meter, and tariff details."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    account_no = payload.get("account_no")
    meter_no = payload.get("meter_no")
    tariff_class = payload.get("tariff_class")
    if not isinstance(account_no, str) or re.fullmatch(r"[A-Za-z0-9._-]{1,30}", account_no.strip()) is None:
        return JsonResponse({"error": "account_no is invalid."}, status=400)
    if not isinstance(meter_no, str) or re.fullmatch(r"[A-Za-z0-9._-]{1,30}", meter_no.strip()) is None:
        return JsonResponse({"error": "meter_no is invalid."}, status=400)
    if not isinstance(tariff_class, str) or tariff_class not in {
        choice[0] for choice in WaterAccount.TARIFF_CLASSES
    }:
        return JsonResponse({"error": "tariff_class is not supported."}, status=400)
    payer_id = payload.get("payer_id")
    if isinstance(payer_id, bool) or not isinstance(payer_id, (int, str)) or (
        isinstance(payer_id, str) and not payer_id.strip().isdigit()
    ):
        return JsonResponse({"error": "payer_id must be an integer."}, status=400)
    payer = Payer.objects.filter(pk=int(payer_id)).first()
    if payer is None:
        return JsonResponse({"error": "payer_id does not identify a payer."}, status=400)
    try:
        with transaction.atomic():
            account = WaterAccount.objects.create(
                account_no=account_no.strip(),
                meter_no=meter_no.strip(),
                payer=payer,
                tariff_class=tariff_class,
                status="ACTIVE",
            )
            record_audit_event(
                actor=request.user,
                action="water.account_created",
                entity=account,
                after={
                    "payer_id": payer.pk,
                    "account_no": account.account_no,
                    "tariff_class": account.tariff_class,
                },
            )
    except IntegrityError:
        return JsonResponse({"error": "account_no or meter_no is already in use."}, status=409)
    return JsonResponse({"account": serialize_water_account(account)}, status=201)


@require_GET
@permission_required("billing.view_meterreading")
def meter_reading_list_view(request: HttpRequest) -> JsonResponse:
    """Return a bounded list of water readings, optionally filtered by account."""
    queryset = MeterReading.objects.select_related("water_account", "entered_by").order_by(
        "-read_date", "-id"
    )
    account_no = request.GET.get("account_no", "").strip()
    if account_no:
        queryset = queryset.filter(water_account__account_no=account_no)
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [serialize_meter_reading(reading) for reading in page["results"]]
    return JsonResponse(page, status=200)


def _record_reading_payload(payload: dict, actor) -> MeterReading:
    """Resolve a water account and delegate all meter arithmetic rules to the service."""
    account_no = payload.get("account_no")
    if not isinstance(account_no, str) or not account_no.strip():
        raise ValueError("account_no is required.")
    account = WaterAccount.objects.filter(account_no=account_no.strip(), status="ACTIVE").first()
    if account is None:
        raise ValueError("Active water account does not exist.")
    read_date = parse_date(str(payload.get("read_date", "")))
    if read_date is None:
        raise ValueError("read_date must use YYYY-MM-DD format.")
    return record_meter_reading(
        account=account,
        read_date=read_date,
        reading_type=payload.get("reading_type", "ACTUAL"),
        reading_value=payload.get("reading_value"),
        note=payload.get("note", ""),
        actor=actor,
    )


@require_POST
@write_permission_required("billing.add_meterreading")
def meter_reading_create_view(request: HttpRequest) -> JsonResponse:
    """Record one validated meter reading."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    try:
        reading = _record_reading_payload(payload, request.user)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"reading": serialize_meter_reading(reading)}, status=201)


@require_POST
@write_permission_required("billing.add_meterreading")
def meter_reading_bulk_upload_view(request: HttpRequest) -> JsonResponse:
    """Validate each row in a bounded CSV meter-reading upload independently."""
    try:
        rows = _csv_rows(
            request,
            {"account_no", "read_date", "reading_type", "reading_value"},
            {"account_no", "read_date", "reading_type", "reading_value", "note"},
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    accepted = []
    rejected = []
    for row_number, row in enumerate(rows, start=2):
        if None in row:
            rejected.append({"row": row_number, "reason": "Row has more columns than the CSV header."})
            continue
        try:
            reading = _record_reading_payload(row, request.user)
        except ValueError as exc:
            rejected.append({"row": row_number, "account_no": row.get("account_no", ""), "reason": str(exc)})
            continue
        accepted.append({"row": row_number, "reading_id": reading.pk})
    return JsonResponse(
        {"received": len(rows), "accepted": len(accepted), "rejected": len(rejected),
         "accepted_rows": accepted, "rejected_rows": rejected},
        status=200,
    )


@require_GET
@permission_required("billing.view_billingcycle")
def billing_cycle_list_view(request: HttpRequest) -> JsonResponse:
    """List monthly billing cycles in reverse chronological order."""
    queryset = BillingCycle.objects.select_related("created_by", "reviewed_by", "released_by").order_by(
        "-period", "-id"
    )
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [serialize_billing_cycle(cycle) for cycle in page["results"]]
    return JsonResponse(page, status=200)


@require_POST
@write_permission_required("billing.add_billingcycle")
def billing_cycle_run_view(request: HttpRequest) -> JsonResponse:
    """Run a single monthly water-billing cycle from recorded readings."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    period = payload.get("period")
    if not isinstance(period, str):
        return JsonResponse({"error": "period must use YYYY-MM format."}, status=400)
    period_date = parse_date(f"{period}-01") if re.fullmatch(r"\d{4}-\d{2}", period) else None
    if period_date is None:
        return JsonResponse({"error": "period must use YYYY-MM format."}, status=400)
    try:
        cycle = run_monthly_billing(period=period_date, actor=request.user)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse({"cycle": serialize_billing_cycle(cycle)}, status=201)


@require_POST
@write_permission_required("billing.approve_waterbillingcycle")
def billing_cycle_review_view(request: HttpRequest, cycle_id: int) -> JsonResponse:
    """Record an independent supervisor decision for a cycle with exceptions."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    note = payload.get("note", "")
    cycle = BillingCycle.objects.filter(pk=cycle_id).first()
    if cycle is None:
        return JsonResponse({"error": "Billing cycle does not exist."}, status=404)
    try:
        cycle = review_billing_cycle(cycle=cycle, actor=request.user, note=note)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse({"cycle": serialize_billing_cycle(cycle)}, status=200)


@require_POST
@write_permission_required("billing.release_waterbillingcycle")
def billing_cycle_release_view(request: HttpRequest, cycle_id: int) -> JsonResponse:
    """Release approved bills and carry outstanding balances forward."""
    cycle = BillingCycle.objects.filter(pk=cycle_id).first()
    if cycle is None:
        return JsonResponse({"error": "Billing cycle does not exist."}, status=404)
    try:
        cycle = release_billing_cycle(cycle=cycle, actor=request.user)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse({"cycle": serialize_billing_cycle(cycle)}, status=200)


@require_GET
@permission_required("billing.view_assessment")
def water_statement_view(request: HttpRequest, payer_id: int) -> JsonResponse:
    """Return water accounts, released bills, payments, and outstanding balances for a payer."""
    payer = Payer.objects.filter(pk=payer_id).first()
    if payer is None:
        return JsonResponse({"error": "Payer does not exist."}, status=404)
    assessments = list(
        Assessment.objects.filter(payer=payer, water_account__isnull=False)
        .select_related("water_account", "revenue_type")
        .order_by("-billing_period", "-id")
    )
    payments = Payment.objects.filter(
        payer=payer,
        assessment__water_account__isnull=False,
        provider_status="CONFIRMED",
        reversed_at__isnull=True,
    ).select_related("payer", "revenue_type").order_by("-paid_at", "-id")
    paid_by_assessment = {
        row["assessment_id"]: row["total"] or Decimal("0.00")
        for row in Payment.objects.filter(
            assessment__in=assessments,
            provider_status="CONFIRMED",
            reversed_at__isnull=True,
        )
        .values("assessment_id")
        .annotate(total=Sum("amount"))
    }
    return JsonResponse(
        {
            "payer_id": payer.pk,
            "payer_name": payer.full_name,
            "accounts": [
                serialize_water_account(account)
                for account in WaterAccount.objects.filter(payer=payer).order_by("id")
            ],
            "bills": [
                {
                    **serialize_assessment(assessment),
                    "revenue_code": assessment.revenue_type_id,
                    "outstanding_amount": max(
                        assessment.amount_due
                        + assessment.penalty_amount
                        - paid_by_assessment.get(assessment.pk, Decimal("0.00")),
                        Decimal("0.00"),
                    ),
                }
                for assessment in assessments
            ],
            "payments": [serialize_payment_list_item(payment) for payment in payments],
        },
        status=200,
    )


@require_POST
@write_permission_required("billing.add_assessment")
def assessment_create_view(request: HttpRequest) -> JsonResponse:
    """Create a manually issued assessment after field-by-field validation."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    try:
        assessment = _create_assessment(payload, actor=request.user)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"assessment": serialize_assessment(assessment)}, status=201)


@require_GET
@permission_required("billing.view_assessment")
def assessment_list_view(request: HttpRequest) -> JsonResponse:
    """List assessments with bounded filters for payer, revenue, status, and due date."""
    queryset = Assessment.objects.select_related("payer", "revenue_type").order_by(
        "-due_date", "-id"
    )
    payer_id = request.GET.get("payer_id", "")
    if payer_id:
        if not payer_id.isdigit():
            return JsonResponse({"error": "payer_id must be an integer."}, status=400)
        queryset = queryset.filter(payer_id=int(payer_id))
    revenue_code = request.GET.get("revenue_code", "").strip()
    if revenue_code:
        queryset = queryset.filter(revenue_type_id=revenue_code)
    status = request.GET.get("status", "").strip().upper()
    if status:
        if status not in {choice[0] for choice in Assessment.STATUSES}:
            return JsonResponse({"error": "status is not supported."}, status=400)
        queryset = queryset.filter(status=status)
    due_before = request.GET.get("due_before", "")
    due_after = request.GET.get("due_after", "")
    for parameter, value, lookup in (
        ("due_before", due_before, "due_date__lte"),
        ("due_after", due_after, "due_date__gte"),
    ):
        if value:
            parsed = parse_date(value)
            if parsed is None:
                return JsonResponse({"error": f"{parameter} must use YYYY-MM-DD format."}, status=400)
            queryset = queryset.filter(**{lookup: parsed})
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    assessments = page["results"]
    paid_by_assessment = {
        row["assessment_id"]: row["total"] or Decimal("0.00")
        for row in Payment.objects.filter(
            assessment__in=assessments,
            provider_status="CONFIRMED",
            reversed_at__isnull=True,
        )
        .values("assessment_id")
        .annotate(total=Sum("amount"))
    }
    page["results"] = [
        {
            **serialize_assessment(assessment),
            "payer_id": assessment.payer_id,
            "payer_name": assessment.payer.full_name,
            "revenue_code": assessment.revenue_type_id,
            "revenue_name": assessment.revenue_type.name,
            "outstanding_amount": str(
                max(
                    assessment.amount_due
                    + assessment.penalty_amount
                    - paid_by_assessment.get(assessment.pk, Decimal("0.00")),
                    Decimal("0.00"),
                )
            ),
        }
        for assessment in assessments
    ]
    return JsonResponse(page, status=200)


@require_POST
@write_permission_required("billing.add_assessment")
def assessment_bulk_upload_view(request: HttpRequest) -> JsonResponse:
    """Import assessment rows from CSV with per-row validation and error reporting."""
    try:
        rows = _csv_rows(
            request,
            {"payer_tin", "revenue_code", "amount_due", "due_date"},
            {"payer_tin", "revenue_code", "amount_due", "due_date", "currency",
             "penalty_amount", "control_number"},
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    accepted = []
    rejected = []
    for row_number, row in enumerate(rows, start=2):
        payer_tin = row.get("payer_tin")
        payer = Payer.objects.filter(
            tin=payer_tin.strip() if isinstance(payer_tin, str) else ""
        ).first()
        if payer is None:
            rejected.append({"row": row_number, "reason": "payer_tin does not identify a payer."})
            continue
        payload = {
            "payer_id": payer.pk,
            "revenue_code": row.get("revenue_code"),
            "amount_due": row.get("amount_due"),
            "due_date": row.get("due_date"),
            "currency": row.get("currency") or "KES",
            "penalty_amount": row.get("penalty_amount") or "0",
            "control_number": row.get("control_number") or None,
        }
        try:
            assessment = _create_assessment(payload, actor=request.user)
        except ValueError as exc:
            rejected.append({"row": row_number, "payer_tin": row.get("payer_tin", ""), "reason": str(exc)})
            continue
        accepted.append({"row": row_number, "assessment_id": assessment.pk})
    return JsonResponse(
        {"received": len(rows), "accepted": len(accepted), "rejected": len(rejected),
         "accepted_rows": accepted, "rejected_rows": rejected},
        status=200,
    )
