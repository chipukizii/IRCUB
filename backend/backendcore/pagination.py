"""Small bounded pagination helper for list endpoints."""
from django.http import HttpRequest
from django.db.models import QuerySet


def paginate_queryset(request: HttpRequest, queryset: QuerySet, *, default_size: int = 25) -> dict:
    """Slice a queryset and return stable page metadata, rejecting malformed bounds."""
    try:
        page = int(request.GET.get("page", "1"))
        page_size = int(request.GET.get("page_size", str(default_size)))
    except (TypeError, ValueError):
        raise ValueError("page and page_size must be integers.") from None

    if page < 1:
        raise ValueError("page must be at least 1.")
    if page > 1_000_000:
        raise ValueError("page must not exceed 1000000.")
    if page_size < 1 or page_size > 100:
        raise ValueError("page_size must be between 1 and 100.")

    count = queryset.count()
    total_pages = (count + page_size - 1) // page_size
    start = (page - 1) * page_size
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "next": page + 1 if page < total_pages else None,
        "previous": page - 1 if page > 1 and page <= total_pages else None,
        "results": list(queryset[start : start + page_size]),
    }
