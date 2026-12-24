"""Cache shared reporting aggregates while leaving payer-specific data uncached."""
from decimal import Decimal

from django.db.models import Count, Sum

from backendcore.cache_utils import get_or_build_cached_value, invalidate_cache_keys
from dashboard.services.analytics import get_dashboard_summary
from payments.models import Payment

REVENUE_SUMMARY_CACHE_KEY = "ircub:reports:revenue_summary:v3"
DASHBOARD_SUMMARY_CACHE_KEY = "ircub:dashboard:summary:v1"
REVENUE_SUMMARY_CACHE_TTL_SECONDS = 300
DASHBOARD_SUMMARY_CACHE_TTL_SECONDS = 30


def _build_revenue_summary_report() -> list[dict]:
    """Aggregate confirmed, non-reversed collections by revenue type and currency."""
    rows = (
        Payment.objects.filter(
            provider_status="CONFIRMED",
            reversed_at__isnull=True,
        )
        .values(
            "revenue_type__revenue_code",
            "revenue_type__name",
            "revenue_type__category",
            "currency",
        )
        .annotate(total_collected=Sum("amount"), payment_count=Count("id"))
        .order_by("revenue_type__revenue_code", "currency")
    )
    return [
        {
            "revenue_code": row["revenue_type__revenue_code"],
            "name": row["revenue_type__name"],
            "category": row["revenue_type__category"],
            "currency": row["currency"],
            "total_collected": str(
                Decimal(str(row["total_collected"] or "0.00")).quantize(Decimal("0.01"))
            ),
            "payment_count": row["payment_count"],
        }
        for row in rows
    ]


def get_revenue_summary_report() -> list[dict]:
    """Return the shared revenue report, caching its aggregate for five minutes."""
    return get_or_build_cached_value(
        REVENUE_SUMMARY_CACHE_KEY,
        _build_revenue_summary_report,
        REVENUE_SUMMARY_CACHE_TTL_SECONDS,
    )


def get_dashboard_summary_report() -> dict:
    """Return the shared dashboard aggregate, caching it briefly for fresh reporting."""
    return get_or_build_cached_value(
        DASHBOARD_SUMMARY_CACHE_KEY,
        get_dashboard_summary,
        DASHBOARD_SUMMARY_CACHE_TTL_SECONDS,
    )


def invalidate_dashboard_summary_cache() -> None:
    """Invalidate dashboard aggregates after target or water-bill changes."""
    invalidate_cache_keys([DASHBOARD_SUMMARY_CACHE_KEY])


def invalidate_revenue_summary_cache() -> None:
    """Invalidate revenue and dashboard aggregates after payment or revenue changes."""
    invalidate_cache_keys([REVENUE_SUMMARY_CACHE_KEY, DASHBOARD_SUMMARY_CACHE_KEY])
