"""Payer lookup and authenticated customer self-service endpoints."""
import re

from django.db import transaction
from django.db.models import Prefetch, Q, Sum
from django.http import HttpRequest, JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from audit.services.events import record_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import permission_required, write_permission_required
from backendcore.request_parsing import read_json_object
from backendcore.validation import is_valid_text_length
from billing.models import Assessment, WaterAccount
from payments.models import Payment
from payers.models import Payer, PayerDuplicateReview, PayerUser
from payers.serializers import (
    serialize_duplicate_review,
    serialize_payer_search_result,
    serialize_self_service_profile,
    validate_payer_payload,
)
from payers.services.duplicates import flag_duplicate_candidates


@require_POST
@write_permission_required("payers.add_payer")
def payer_create_view(request: HttpRequest) -> JsonResponse:
    """Create a payer and flag matching identity records for human review."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    fields, errors = validate_payer_payload(payload)
    if errors:
        return JsonResponse({"errors": errors}, status=400)
    with transaction.atomic():
        payer = Payer.objects.create(**fields)
        record_audit_event(
            actor=request.user,
            action="payer.created",
            entity=payer,
            after={
                "payer_type": payer.payer_type,
                "full_name": payer.full_name,
                "tin_present": bool(payer.tin),
                "national_id_present": bool(payer.national_id),
            },
        )
        reviews = flag_duplicate_candidates(payer, request.user)
    return JsonResponse(
        {
            "payer": serialize_payer_search_result(payer),
            "duplicate_review_required": bool(reviews),
            "duplicate_reviews": [serialize_duplicate_review(review) for review in reviews],
        },
        status=201,
    )


@require_http_methods(["PATCH"])
@write_permission_required("payers.change_payer")
def payer_update_view(request: HttpRequest, payer_id: int) -> JsonResponse:
    """Update a payer and refresh open duplicate flags without merging records."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    try:
        payer = Payer.objects.get(pk=payer_id)
    except Payer.DoesNotExist:
        return JsonResponse({"error": "Payer does not exist."}, status=404)
    fields, errors = validate_payer_payload(payload, instance=payer)
    if errors:
        return JsonResponse({"errors": errors}, status=400)
    before = {
        "payer_type": payer.payer_type,
        "full_name": payer.full_name,
        "tin_present": bool(payer.tin),
        "national_id_present": bool(payer.national_id),
    }
    with transaction.atomic():
        for field, value in fields.items():
            setattr(payer, field, value)
        payer.save()
        record_audit_event(
            actor=request.user,
            action="payer.updated",
            entity=payer,
            before=before,
            after={
                "payer_type": payer.payer_type,
                "full_name": payer.full_name,
                "tin_present": bool(payer.tin),
                "national_id_present": bool(payer.national_id),
            },
        )
        reviews = flag_duplicate_candidates(payer, request.user)
    return JsonResponse(
        {
            "payer": serialize_payer_search_result(payer),
            "duplicate_review_required": bool(reviews),
            "duplicate_reviews": [serialize_duplicate_review(review) for review in reviews],
        },
        status=200,
    )


@require_GET
@permission_required("payers.review_payer_duplicates")
def payer_duplicate_review_list_view(request: HttpRequest) -> JsonResponse:
    """List potential payer duplicates for a human review queue."""
    queryset = PayerDuplicateReview.objects.select_related("payer", "candidate", "reviewed_by")
    status = request.GET.get("status", "OPEN").strip().upper()
    if status not in {choice[0] for choice in PayerDuplicateReview.STATUSES}:
        return JsonResponse({"error": "status is not supported."}, status=400)
    queryset = queryset.filter(status=status)
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [serialize_duplicate_review(review) for review in page["results"]]
    return JsonResponse(page, status=200)


@require_http_methods(["PATCH"])
@write_permission_required("payers.review_payer_duplicates")
def payer_duplicate_review_update_view(request: HttpRequest, review_id: int) -> JsonResponse:
    """Confirm or dismiss a duplicate flag without automatically merging payer records."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    status = payload.get("status")
    note = payload.get("review_note", "")
    if not isinstance(status, str) or status not in {"CONFIRMED", "NOT_DUPLICATE"}:
        return JsonResponse(
            {"error": "status must be CONFIRMED or NOT_DUPLICATE."},
            status=400,
        )
    if not is_valid_text_length(note, allow_blank=True):
        return JsonResponse(
            {"error": "review_note must be empty or between 5 and 20 characters."},
            status=400,
        )
    try:
        review = PayerDuplicateReview.objects.select_related("payer", "candidate").get(pk=review_id)
    except PayerDuplicateReview.DoesNotExist:
        return JsonResponse({"error": "Duplicate review does not exist."}, status=404)
    if review.status != "OPEN":
        return JsonResponse({"error": "This duplicate review has already been resolved."}, status=409)
    with transaction.atomic():
        review.status = status
        review.review_note = note.strip()
        review.reviewed_by = request.user
        review.reviewed_at = timezone.now()
        review.save(update_fields=["status", "review_note", "reviewed_by", "reviewed_at"])
        record_audit_event(
            actor=request.user,
            action="payer.duplicate_reviewed",
            entity=review,
            before={"status": "OPEN"},
            after={"status": review.status, "review_note": review.review_note},
        )
    return JsonResponse({"review": serialize_duplicate_review(review)}, status=200)


@require_GET
@permission_required("payers.view_payer")
def payer_search_view(request: HttpRequest) -> JsonResponse:
    """Search payer identity fields and linked water accounts with bounded pagination."""
    query = (request.GET.get("q") or "").strip()
    if len(query) > 100:
        return JsonResponse({"error": "q must be at most 100 characters."}, status=400)
    if query and re.fullmatch(r"[A-Za-z0-9+!@#._\-\s]+", query) is None:
        return JsonResponse(
            {"error": "q may contain only letters, numbers, spaces, +, !, @, #, ., _, and -."},
            status=400,
        )
    if query:
        payers = (
            Payer.objects.filter(
                Q(tin__icontains=query)
                | Q(phone__icontains=query)
                | Q(full_name__icontains=query)
                | Q(email__icontains=query)
                | Q(national_id__icontains=query)
                | Q(water_accounts__account_no__icontains=query)
            )
            .prefetch_related("water_accounts")
            .distinct()
            .order_by("id")
        )
    else:
        payers = Payer.objects.none()
    try:
        page = paginate_queryset(request, payers)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [
        serialize_payer_search_result(payer) for payer in page["results"]
    ]
    return JsonResponse(page, status=200)


@require_GET
def payer_self_service_view(request: HttpRequest) -> JsonResponse:
    """Return only the bills, payments, and accounts linked to the signed-in customer."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Authentication is required."}, status=401)
    if not request.user.has_perm("payers.view_own_account"):
        return JsonResponse(
            {"error": "Self-service access is not enabled for this account."},
            status=403,
        )
    payer_ids = PayerUser.objects.filter(user=request.user).values_list(
        "payer_id",
        flat=True,
    )
    payers = list(
        Payer.objects.filter(id__in=payer_ids).prefetch_related(
            Prefetch(
                "assessments",
                queryset=Assessment.objects.filter(bill_status="RELEASED")
                .select_related("revenue_type")
                .order_by("-due_date", "-id"),
                to_attr="self_service_assessments",
            ),
            Prefetch(
                "payments",
                queryset=Payment.objects.only(
                    "id",
                    "payer_id",
                    "amount",
                    "currency",
                    "channel",
                    "external_ref",
                    "paid_at",
                    "provider_status",
                    "fmis_status",
                    "reversed_at",
                ).order_by("-paid_at", "-id")[:100],
                to_attr="self_service_payments",
            ),
            Prefetch(
                "water_accounts",
                queryset=WaterAccount.objects.select_related("payer"),
            ),
        )
    )
    assessment_ids = [
        assessment.pk
        for payer in payers
        for assessment in payer.self_service_assessments
    ]
    paid_by_assessment = {}
    if assessment_ids:
        paid_by_assessment = {
            row["assessment_id"]: row["total"]
            for row in Payment.objects.filter(
                assessment_id__in=assessment_ids,
                provider_status="CONFIRMED",
                reversed_at__isnull=True,
            )
            .values("assessment_id")
            .annotate(total=Sum("amount"))
        }
    return JsonResponse(
        {
            "payers": [
                serialize_self_service_profile(
                    payer,
                    assessments=payer.self_service_assessments,
                    paid_by_assessment=paid_by_assessment,
                    payments=payer.self_service_payments,
                )
                for payer in payers
            ]
        },
        status=200,
    )
