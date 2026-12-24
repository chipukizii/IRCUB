"""Revenue type API endpoints."""
import re
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest, JsonResponse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_http_methods

from audit.services.events import record_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import permission_required, write_permission_required
from backendcore.request_parsing import read_json_object
from backendcore.validation import is_valid_text_length
from dashboard.services.reporting_cache import invalidate_revenue_summary_cache
from revenue.models import RevenueType
from revenue.serializers import serialize_revenue_type


def _validate_revenue_type(payload: dict, instance: RevenueType | None = None) -> dict:
    """Validate editable revenue configuration and return normalized model fields."""
    allowed = {
        "revenue_code",
        "name",
        "category",
        "gl_code",
        "rate_type",
        "rate",
        "effective_from",
        "effective_to",
        "is_active",
    }
    unknown = set(payload) - allowed
    if unknown:
        raise ValueError(f"Unknown fields: {', '.join(sorted(unknown))}.")

    fields = {
        "revenue_code": instance.revenue_code if instance else "",
        "name": instance.name if instance else "",
        "category": instance.category if instance else "TAX",
        "gl_code": instance.gl_code if instance else "",
        "rate_type": instance.rate_type if instance else "FLAT",
        "rate": instance.rate if instance else None,
        "effective_from": instance.effective_from if instance else None,
        "effective_to": instance.effective_to if instance else None,
        "is_active": instance.is_active if instance else True,
    }
    fields.update(payload)
    if not isinstance(fields["revenue_code"], str) or re.fullmatch(
        r"[A-Za-z0-9._-]{1,30}", fields["revenue_code"].strip()
    ) is None:
        raise ValueError("revenue_code must contain 1-30 letters, numbers, periods, underscores, or hyphens.")
    fields["revenue_code"] = fields["revenue_code"].strip()
    if not is_valid_text_length(fields["name"]):
        raise ValueError("name must be between 5 and 20 characters.")
    fields["name"] = fields["name"].strip()
    for field, maximum in (("gl_code", 30),):
        value = fields[field]
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
            raise ValueError(f"{field} is required and must be at most {maximum} characters.")
        fields[field] = value.strip()
    if not isinstance(fields["category"], str) or fields["category"] not in {
        choice[0] for choice in RevenueType.CATEGORIES
    }:
        raise ValueError("category must be TAX or WATER.")
    if not isinstance(fields["rate_type"], str) or fields["rate_type"] not in {
        choice[0] for choice in RevenueType.RATE_TYPES
    }:
        raise ValueError("rate_type is not supported.")
    if instance and "revenue_code" in payload and fields["revenue_code"] != instance.revenue_code:
        raise ValueError("revenue_code cannot be changed after creation.")
    if fields["rate"] not in (None, ""):
        rate_text = str(fields["rate"]).strip()
        if re.fullmatch(r"\d+(?:\.\d{1,4})?", rate_text) is None:
            raise ValueError("rate must be a non-negative decimal with at most 4 decimal places.")
        try:
            rate = Decimal(rate_text)
        except InvalidOperation as exc:
            raise ValueError("rate must be a valid decimal.") from exc
        if not rate.is_finite() or rate.adjusted() > 9:
            raise ValueError("rate is outside the supported range.")
        fields["rate"] = rate
    else:
        fields["rate"] = None
    for field in ("effective_from", "effective_to"):
        value = fields[field]
        if value in (None, ""):
            fields[field] = None
        elif isinstance(value, str):
            fields[field] = parse_date(value)
            if fields[field] is None:
                raise ValueError(f"{field} must use YYYY-MM-DD format.")
        elif not hasattr(value, "isoformat"):
            raise ValueError(f"{field} must use YYYY-MM-DD format.")
    if not isinstance(fields["is_active"], bool):
        raise ValueError("is_active must be a boolean.")
    revenue_type = RevenueType(**fields)
    try:
        revenue_type.full_clean(
            validate_unique=instance is None,
            validate_constraints=instance is None,
        )
    except ValidationError as exc:
        raise ValueError("; ".join(exc.messages)) from exc
    return fields


def _revenue_audit_state(revenue_type: RevenueType) -> dict:
    """Return non-sensitive revenue fields for before/after audit snapshots."""
    return {
        "revenue_code": revenue_type.revenue_code,
        "name": revenue_type.name,
        "category": revenue_type.category,
        "gl_code": revenue_type.gl_code,
        "rate_type": revenue_type.rate_type,
        "rate": str(revenue_type.rate) if revenue_type.rate is not None else None,
        "effective_from": revenue_type.effective_from.isoformat()
        if revenue_type.effective_from
        else None,
        "effective_to": revenue_type.effective_to.isoformat()
        if revenue_type.effective_to
        else None,
        "is_active": revenue_type.is_active,
    }


@require_http_methods(["GET", "POST"])
@permission_required("revenue.view_revenuetype")
def revenue_types_view(request: HttpRequest) -> JsonResponse:
    """List active revenue types or create a configured revenue type."""
    if request.method == "POST":
        if not request.user.is_superuser and not request.user.has_perm("revenue.add_revenuetype"):
            return JsonResponse({"error": "Revenue-type configuration permission is required."}, status=403)
        payload = read_json_object(request)
        if payload is None:
            return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
        try:
            fields = _validate_revenue_type(payload)
            with transaction.atomic():
                revenue_type = RevenueType.objects.create(**fields)
                record_audit_event(
                    actor=request.user,
                    action="revenue.type_created",
                    entity=revenue_type,
                    after=_revenue_audit_state(revenue_type),
                )
        except IntegrityError:
            return JsonResponse({"error": "revenue_code is already in use."}, status=409)
        except ValueError as exc:
            return JsonResponse({"error": str(exc)}, status=400)
        invalidate_revenue_summary_cache()
        return JsonResponse({"revenue_type": serialize_revenue_type(revenue_type)}, status=201)

    include_inactive = request.GET.get("include_inactive", "").lower() == "true"
    if include_inactive and not (
        request.user.is_superuser
        or request.user.has_perm("revenue.change_revenuetype")
        or request.user.has_perm("revenue.add_revenuetype")
    ):
        return JsonResponse({"error": "Revenue-type configuration permission is required."}, status=403)
    queryset = RevenueType.objects.all()
    if not include_inactive:
        queryset = queryset.filter(is_active=True)
    queryset = queryset.order_by("category", "name", "revenue_code")
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [
        serialize_revenue_type(item) for item in page["results"]
    ]
    return JsonResponse(page, status=200)


@require_http_methods(["PATCH"])
@write_permission_required("revenue.change_revenuetype")
def revenue_type_detail_view(request: HttpRequest, revenue_code: str) -> JsonResponse:
    """Update an existing revenue type while recording its previous and new values."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    revenue_type = RevenueType.objects.filter(pk=revenue_code).first()
    if revenue_type is None:
        return JsonResponse({"error": "Revenue type does not exist."}, status=404)
    try:
        fields = _validate_revenue_type(payload, instance=revenue_type)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    before = _revenue_audit_state(revenue_type)
    with transaction.atomic():
        for field, value in fields.items():
            setattr(revenue_type, field, value)
        try:
            revenue_type.full_clean(validate_unique=False)
            revenue_type.save()
        except ValidationError as exc:
            return JsonResponse({"error": "; ".join(exc.messages)}, status=400)
        record_audit_event(
            actor=request.user,
            action="revenue.type_updated",
            entity=revenue_type,
            before=before,
            after=_revenue_audit_state(revenue_type),
        )
    invalidate_revenue_summary_cache()
    return JsonResponse({"revenue_type": serialize_revenue_type(revenue_type)}, status=200)
