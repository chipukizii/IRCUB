"""Read-only audit history API."""
from django.http import HttpRequest, JsonResponse
from django.views.decorators.http import require_GET

from audit.models import AuditEvent
from audit.serializers import serialize_audit_event
from backendcore.pagination import paginate_queryset
from backendcore.permissions import permission_required


@require_GET
@permission_required("audit.view_auditevent")
def audit_event_list_view(request: HttpRequest) -> JsonResponse:
    """List audit events with bounded filtering for authorized auditors."""
    queryset = AuditEvent.objects.select_related("actor")
    entity_type = request.GET.get("entity_type", "").strip()
    entity_id = request.GET.get("entity_id", "").strip()
    if entity_type:
        if len(entity_type) > 80:
            return JsonResponse({"error": "entity_type must be at most 80 characters."}, status=400)
        queryset = queryset.filter(entity_type=entity_type)
    if entity_id:
        if len(entity_id) > 80:
            return JsonResponse({"error": "entity_id must be at most 80 characters."}, status=400)
        queryset = queryset.filter(entity_id=entity_id)
    try:
        page = paginate_queryset(request, queryset)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    page["results"] = [serialize_audit_event(event) for event in page["results"]]
    return JsonResponse(page, status=200)
