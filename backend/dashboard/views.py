"""Dashboard reporting endpoints."""
import re
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest, JsonResponse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.services.events import record_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import permission_required, write_permission_required
from backendcore.request_parsing import read_json_object
from dashboard.serializers import serialize_revenue_summary
from dashboard.models import DashboardAlert, RevenueTarget
from dashboard.services.analytics import (
    acknowledge_dashboard_alert,
    get_revenue_forecast,
    refresh_dashboard_alerts,
)
from dashboard.services.reporting_cache import (
    get_dashboard_summary_report,
    get_revenue_summary_report,
    invalidate_dashboard_summary_cache,
)
from revenue.models import RevenueType


@require_GET
@permission_required("payments.view_payment")
def revenue_summary_view(request: HttpRequest) -> JsonResponse:
    """Return the cached revenue summary to users authorized to view payments."""
    return JsonResponse(
        serialize_revenue_summary(get_revenue_summary_report()),
        status=200,
    )


@require_GET
@permission_required("payments.view_payment")
def dashboard_summary_view(request: HttpRequest) -> JsonResponse:
    """Return revenue, channel, target, water-billing, and arrears summaries."""
    return JsonResponse(get_dashboard_summary_report(), status=200)


def _serialize_target(target: RevenueTarget) -> dict:
    """Return one monthly target with the revenue label used in admin tables."""
    return {
        "id": target.pk,
        "revenue_code": target.revenue_type_id,
        "revenue_name": target.revenue_type.name,
        "target_month": target.target_month.isoformat(),
        "currency": target.currency,
        "amount": str(target.amount),
        "updated_at": target.updated_at,
    }


def _target_fields(payload: dict, instance: RevenueTarget | None = None) -> dict:
    """Validate a revenue target payload and resolve its active revenue type."""
    allowed = {"revenue_code", "target_month", "currency", "amount"}
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(f"Unknown fields: {', '.join(sorted(unknown))}.")
    values = {
        "revenue_code": instance.revenue_type_id if instance else "",
        "target_month": instance.target_month if instance else None,
        "currency": instance.currency if instance else "KES",
        "amount": instance.amount if instance else None,
    }
    values.update(payload)
    if not isinstance(values["revenue_code"], str) or not values["revenue_code"].strip():
        raise ValueError("revenue_code is required.")
    revenue_type = RevenueType.objects.filter(
        pk=values["revenue_code"].strip(),
        is_active=True,
    ).first()
    if revenue_type is None:
        raise ValueError("An active revenue type is required.")

    month_value = values["target_month"]
    if isinstance(month_value, str) and re.fullmatch(r"\d{4}-\d{2}", month_value):
        month_value = parse_date(f"{month_value}-01")
    elif isinstance(month_value, str):
        month_value = parse_date(month_value)
    if month_value is None or not hasattr(month_value, "day") or month_value.day != 1:
        raise ValueError("target_month must be a month in YYYY-MM format.")

    currency = values["currency"]
    if not isinstance(currency, str) or currency.strip().upper() not in settings.SUPPORTED_CURRENCIES:
        raise ValueError(f"currency must be one of {', '.join(settings.SUPPORTED_CURRENCIES)}.")
    amount_text = str(values["amount"]).strip()
    if re.fullmatch(r"\d+(?:\.\d{1,2})?", amount_text) is None:
        raise ValueError("amount must be a positive decimal with at most 2 decimal places.")
    try:
        amount = Decimal(amount_text)
    except InvalidOperation as exc:
        raise ValueError("amount must be a valid decimal.") from exc
    if not amount.is_finite() or amount <= 0 or amount.adjusted() > 11:
        raise ValueError("amount must be positive and within the supported range.")
    return {
        "revenue_type": revenue_type,
        "target_month": month_value,
        "currency": currency.strip().upper(),
        "amount": amount.quantize(Decimal("0.01")),
    }


@require_http_methods(["GET", "POST"])
@permission_required("dashboard.view_revenuetarget")
def revenue_target_collection_view(request: HttpRequest) -> JsonResponse:
    """List monthly targets or create one for an active revenue stream."""
    if request.method == "POST":
        if not request.user.is_superuser and not request.user.has_perm("dashboard.add_revenuetarget"):
            return JsonResponse({"error": "Revenue-target creation permission is required."}, status=403)
        payload = read_json_object(request)
        if payload is None:
            return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
        try:
            fields = _target_fields(payload)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        target = RevenueTarget(**fields, created_by=request.user)
        try:
            target.full_clean(validate_unique=False, validate_constraints=False)
            with transaction.atomic():
                target.save()
                record_audit_event(
                    actor=request.user,
                    action="dashboard.revenue_target_created",
                    entity=target,
                    after={
                        "revenue_code": target.revenue_type_id,
                        "target_month": target.target_month.isoformat(),
                        "currency": target.currency,
                        "amount": str(target.amount),
                    },
                )
        except IntegrityError:
            return JsonResponse({"error": "A target already exists for this revenue, month, and currency."}, status=409)
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        invalidate_dashboard_summary_cache()
        return JsonResponse({"target": _serialize_target(target)}, status=201)

    queryset = RevenueTarget.objects.select_related("revenue_type").order_by(
        "-target_month", "revenue_type_id", "currency"
    )
    month_value = request.GET.get("target_month", "")
    if month_value:
        parsed_month = parse_date(
            f"{month_value}-01" if re.fullmatch(r"\d{4}-\d{2}", month_value) else month_value
        )
        if parsed_month is None or parsed_month.day != 1:
            return JsonResponse({"error": "target_month must use YYYY-MM format."}, status=400)
        queryset = queryset.filter(target_month=parsed_month)
    currency = request.GET.get("currency", "").strip().upper()
    if currency:
        if currency not in settings.SUPPORTED_CURRENCIES:
            return JsonResponse({"error": "currency is not supported."}, status=400)
        queryset = queryset.filter(currency=currency)
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [_serialize_target(item) for item in page["results"]]
    return JsonResponse(page, status=200)


@require_http_methods(["PATCH"])
@write_permission_required("dashboard.change_revenuetarget")
def revenue_target_detail_view(request: HttpRequest, target_id: int) -> JsonResponse:
    """Update an existing monthly target and retain a before/after audit event."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    target = RevenueTarget.objects.select_related("revenue_type").filter(pk=target_id).first()
    if target is None:
        return JsonResponse({"error": "Revenue target does not exist."}, status=404)
    try:
        fields = _target_fields(payload, instance=target)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    before = {
        "revenue_code": target.revenue_type_id,
        "target_month": target.target_month.isoformat(),
        "currency": target.currency,
        "amount": str(target.amount),
    }
    for field, value in fields.items():
        setattr(target, field, value)
    try:
        target.full_clean(validate_unique=False, validate_constraints=False)
        with transaction.atomic():
            target.save()
            record_audit_event(
                actor=request.user,
                action="dashboard.revenue_target_updated",
                entity=target,
                before=before,
                after={
                    "revenue_code": target.revenue_type_id,
                    "target_month": target.target_month.isoformat(),
                    "currency": target.currency,
                    "amount": str(target.amount),
                },
            )
    except IntegrityError:
        return JsonResponse({"error": "A target already exists for this revenue, month, and currency."}, status=409)
    except ValidationError as exc:
        return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
    invalidate_dashboard_summary_cache()
    return JsonResponse({"target": _serialize_target(target)}, status=200)


@require_GET
@permission_required("payments.view_payment")
def revenue_forecast_view(request: HttpRequest) -> JsonResponse:
    """Return the labelled demonstration linear-regression forecast."""
    try:
        month_count = int(request.GET.get("month_count", "6"))
        forecast_count = int(request.GET.get("forecast_count", "3"))
        forecast = get_revenue_forecast(month_count, forecast_count)
    except (TypeError, ValueError) as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse(forecast, status=200)


def _serialize_alert(alert: DashboardAlert) -> dict:
    """Serialize alert details without including unrelated user profile data."""
    return {
        "id": alert.pk,
        "type": alert.alert_type,
        "severity": alert.severity,
        "message": alert.message,
        "details": alert.details,
        "created_at": alert.created_at,
        "acknowledged_by_id": alert.acknowledged_by_id,
        "acknowledged_at": alert.acknowledged_at,
    }


@require_GET
@permission_required("payments.view_payment")
def dashboard_alert_list_view(request: HttpRequest) -> JsonResponse:
    """Refresh and list collection-drop and reversal-spike alerts."""
    refresh_dashboard_alerts()
    queryset = DashboardAlert.objects.select_related("acknowledged_by").order_by(
        "-created_at", "-id"
    )
    acknowledged = request.GET.get("acknowledged", "").strip().lower()
    if acknowledged:
        if acknowledged not in {"true", "false"}:
            return JsonResponse({"error": "acknowledged must be true or false."}, status=400)
        queryset = queryset.filter(acknowledged_at__isnull=acknowledged == "false")
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [_serialize_alert(alert) for alert in page["results"]]
    return JsonResponse(page, status=200)


@require_POST
@write_permission_required("dashboard.acknowledge_dashboardalert")
def dashboard_alert_acknowledge_view(request: HttpRequest, alert_id: int) -> JsonResponse:
    """Acknowledge an anomaly alert while retaining its original record."""
    payload = read_json_object(request)
    if payload is None or set(payload):
        return JsonResponse({"error": "Request body must be an empty JSON object."}, status=400)
    try:
        alert = acknowledge_dashboard_alert(alert_id=alert_id, actor=request.user)
    except DashboardAlert.DoesNotExist:
        return JsonResponse({"error": "Dashboard alert does not exist."}, status=404)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=409)
    return JsonResponse({"alert": _serialize_alert(alert)}, status=200)
