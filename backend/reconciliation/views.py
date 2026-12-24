"""FMIS batch listing, drill-down, and authorized posting endpoints."""
from django.http import HttpRequest, JsonResponse
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_GET, require_POST

from backendcore.pagination import paginate_queryset
from backendcore.permissions import permission_required
from backendcore.request_parsing import read_json_object
from payments.models import Payment
from payments.serializers import serialize_payment_list_item
from reconciliation.models import FmisJournalBatch
from reconciliation.serializers import serialize_journal_batch
from reconciliation.services.fmis_poster import post_daily_collections_to_fmis


@require_GET
@permission_required("reconciliation.view_fmisjournalbatch")
def fmis_batch_list_view(request: HttpRequest) -> JsonResponse:
    """List FMIS batches with safe date and status filters."""
    queryset = FmisJournalBatch.objects.order_by("-batch_date", "-id")
    for parameter, lookup in (("from_date", "batch_date__gte"), ("to_date", "batch_date__lte")):
        value = request.GET.get(parameter, "")
        if value:
            parsed = parse_date(value)
            if parsed is None:
                return JsonResponse({"error": f"{parameter} must use YYYY-MM-DD format."}, status=400)
            queryset = queryset.filter(**{lookup: parsed})
    status = request.GET.get("status", "").strip().upper()
    if status:
        if status not in {choice[0] for choice in FmisJournalBatch.STATUSES}:
            return JsonResponse({"error": "status is not supported."}, status=400)
        queryset = queryset.filter(status=status)
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [
        {
            **serialize_journal_batch(batch),
            "id": batch.pk,
            "status": batch.status,
            "attempts": batch.attempts,
            "fmis_reference": batch.fmis_reference,
            "is_reversal": batch.is_reversal,
            "payment_count": len(batch.payment_ids),
            "last_error": batch.last_error,
        }
        for batch in page["results"]
    ]
    return JsonResponse(page, status=200)


@require_GET
@permission_required("reconciliation.view_fmisjournalbatch")
def fmis_batch_detail_view(request: HttpRequest, batch_id: int) -> JsonResponse:
    """Show the balanced journal and linked payment transactions for a batch."""
    batch = FmisJournalBatch.objects.filter(pk=batch_id).first()
    if batch is None:
        return JsonResponse({"error": "FMIS batch does not exist."}, status=404)
    payments = Payment.objects.filter(pk__in=batch.payment_ids).select_related(
        "payer", "revenue_type"
    ).order_by("id")
    return JsonResponse(
        {
            "batch": {
                **serialize_journal_batch(batch),
                "status": batch.status,
                "attempts": batch.attempts,
                "fmis_reference": batch.fmis_reference,
                "last_error": batch.last_error,
                "is_reversal": batch.is_reversal,
                "reversal_of_id": batch.reversal_of_id,
                "payment_ids": batch.payment_ids,
            },
            "payments": [serialize_payment_list_item(payment) for payment in payments],
        },
        status=200,
    )


@require_POST
@permission_required("reconciliation.post_fmisjournalbatch")
def fmis_post_daily_view(request: HttpRequest) -> JsonResponse:
    """Build and post the requested daily journal through the configured mock adapter."""
    payload = read_json_object(request)
    if payload is None:
        return JsonResponse({"error": "Request body must be a valid JSON object."}, status=400)
    batch_date = parse_date(str(payload.get("date", "")))
    if batch_date is None:
        return JsonResponse({"error": "date must use YYYY-MM-DD format."}, status=400)
    try:
        batch = post_daily_collections_to_fmis(batch_date, actor=request.user)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    if batch is None:
        return JsonResponse({"message": "No eligible collections exist for this date."}, status=200)
    return JsonResponse(
        {
            "batch_id": batch.pk,
            "status": batch.status,
            "fmis_reference": batch.fmis_reference,
            "attempts": batch.attempts,
            "last_error": batch.last_error,
            "currency_totals_kes": {
                "debits": str(batch.total_debits),
                "credits": str(batch.total_credits),
            },
        },
        status=200 if batch.status == "POSTED" else 502,
    )
