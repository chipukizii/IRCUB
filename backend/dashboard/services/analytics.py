"""Server-side revenue, target, water, forecast, and anomaly calculations."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from audit.services.events import record_audit_event
from billing.models import Assessment
from dashboard.models import DashboardAlert, RevenueTarget
from payments.models import Payment


def _confirmed_payments():
    """Return only successful, non-reversed collections for aggregate reports."""
    return Payment.objects.filter(
        provider_status="CONFIRMED",
        reversed_at__isnull=True,
    )


def _first_day_of_month(value: date) -> date:
    """Return the calendar-month start for a date."""
    return date(value.year, value.month, 1)


def _shift_month(value: date, offset: int) -> date:
    """Return the first day of a month offset from the date's month."""
    month_index = value.year * 12 + value.month - 1 + offset
    year, month_index = divmod(month_index, 12)
    return date(year, month_index + 1, 1)


def _next_month(value: date) -> date:
    """Return the first calendar day after the month containing a date."""
    return _shift_month(value, 1)


def get_dashboard_summary() -> dict:
    """Aggregate collections, targets, water balances, and channels without currency mixing."""
    today = timezone.localdate()
    month_start = _first_day_of_month(today)
    month_end = _next_month(month_start)
    payments = _confirmed_payments()

    revenue_by_channel = list(
        payments.values(
            "revenue_type__revenue_code",
            "revenue_type__name",
            "revenue_type__category",
            "channel",
            "currency",
        )
        .annotate(total=Sum("amount"), count=Count("id"))
        .order_by("revenue_type__revenue_code", "channel", "currency")
    )
    trend_start = _shift_month(month_start, -11)
    monthly_trend = list(
        payments.filter(paid_at__date__gte=trend_start, paid_at__date__lt=month_end)
        .annotate(month=TruncMonth("paid_at"))
        .values(
            "month",
            "revenue_type__revenue_code",
            "revenue_type__name",
            "channel",
            "currency",
        )
        .annotate(total=Sum("amount"))
        .order_by("month", "revenue_type__revenue_code", "channel", "currency")
    )
    monthly_collections = list(
        payments.filter(paid_at__date__gte=month_start, paid_at__date__lt=month_end)
        .values("revenue_type__revenue_code", "currency")
        .annotate(total=Sum("amount"))
    )
    collection_map = {
        (row["revenue_type__revenue_code"], row["currency"]): row["total"] or Decimal("0.00")
        for row in monthly_collections
    }
    targets = [
        {
            "revenue_code": target.revenue_type_id,
            "revenue_name": target.revenue_type.name,
            "currency": target.currency,
            "target": str(target.amount),
            "collected": str(
                collection_map.get((target.revenue_type_id, target.currency), Decimal("0.00"))
            ),
        }
        for target in RevenueTarget.objects.filter(target_month=month_start)
        .select_related("revenue_type")
        .order_by("revenue_type_id", "currency")
    ]

    water_current = Assessment.objects.filter(
        water_account__isnull=False,
        billing_period=month_start,
        bill_status="RELEASED",
    )
    billed_by_currency = {
        row["currency"]: row["total"] or Decimal("0.00")
        for row in water_current.values("currency").annotate(total=Sum("amount_due"))
    }
    water_payment_rows = payments.filter(
        assessment__water_account__isnull=False,
        assessment__billing_period=month_start,
    ).values("currency").annotate(total=Sum("amount"))
    collected_by_currency = {
        row["currency"]: row["total"] or Decimal("0.00") for row in water_payment_rows
    }
    outstanding_assessments = Assessment.objects.filter(
        water_account__isnull=False,
        bill_status="RELEASED",
        status__in=["OPEN", "PART_PAID"],
        superseded_by__isnull=True,
    )
    outstanding_by_currency = {
        row["currency"]: row["total"] or Decimal("0.00")
        for row in outstanding_assessments.values("currency").annotate(
            total=Sum("amount_due") + Sum("penalty_amount")
        )
    }
    paid_by_currency = {
        row["currency"]: row["total"] or Decimal("0.00")
        for row in payments.filter(assessment__in=outstanding_assessments)
        .values("currency")
        .annotate(total=Sum("amount"))
    }
    water_currencies = sorted(
        set(billed_by_currency) | set(collected_by_currency) | set(outstanding_by_currency)
    )
    water_summary = [
        {
            "currency": currency,
            "billed": str(billed_by_currency.get(currency, Decimal("0.00"))),
            "collected": str(collected_by_currency.get(currency, Decimal("0.00"))),
            "arrears": str(
                max(
                    outstanding_by_currency.get(currency, Decimal("0.00"))
                    - paid_by_currency.get(currency, Decimal("0.00")),
                    Decimal("0.00"),
                )
            ),
        }
        for currency in water_currencies
    ]
    return {
        "period": month_start.isoformat(),
        "revenue_by_channel": [
            {
                "revenue_code": row["revenue_type__revenue_code"],
                "revenue_name": row["revenue_type__name"],
                "category": row["revenue_type__category"],
                "channel": row["channel"],
                "currency": row["currency"],
                "total": str(row["total"] or Decimal("0.00")),
                "payment_count": row["count"],
            }
            for row in revenue_by_channel
        ],
        "monthly_trend": [
            {
                "month": row["month"].date().replace(day=1).isoformat(),
                "revenue_code": row["revenue_type__revenue_code"],
                "revenue_name": row["revenue_type__name"],
                "channel": row["channel"],
                "currency": row["currency"],
                "total": str(row["total"] or Decimal("0.00")),
            }
            for row in monthly_trend
        ],
        "targets": targets,
        "water": water_summary,
    }


def get_revenue_forecast(month_count: int = 6, forecast_count: int = 3) -> dict:
    """Project the next three months per currency using least-squares linear regression."""
    if not 3 <= month_count <= 24 or not 1 <= forecast_count <= 6:
        raise ValueError("month_count must be 3-24 and forecast_count must be 1-6.")
    today = timezone.localdate()
    current_month = _first_day_of_month(today)
    first_month = _shift_month(current_month, -(month_count - 1))
    monthly_rows = (
        _confirmed_payments()
        .filter(paid_at__date__gte=first_month, paid_at__date__lt=_next_month(current_month))
        .annotate(month=TruncMonth("paid_at"))
        .values("month", "currency")
        .annotate(total=Sum("amount"))
        .order_by("currency", "month")
    )
    rows_by_currency = defaultdict(dict)
    for row in monthly_rows:
        rows_by_currency[row["currency"]][row["month"].date().replace(day=1)] = Decimal(
            str(row["total"] or "0.00")
        )
    history_months = []
    cursor = first_month
    while cursor <= current_month:
        history_months.append(cursor)
        cursor = _next_month(cursor)
    forecast_months = []
    cursor = _next_month(current_month)
    for _ in range(forecast_count):
        forecast_months.append(cursor)
        cursor = _next_month(cursor)
    series = []
    for currency, values in sorted(rows_by_currency.items()):
        history = [values.get(month, Decimal("0.00")) for month in history_months]
        x_values = list(range(len(history)))
        x_mean = sum(x_values) / len(x_values)
        y_values = [float(value) for value in history]
        y_mean = sum(y_values) / len(y_values)
        denominator = sum((x - x_mean) ** 2 for x in x_values)
        slope = (
            sum((x - x_mean) * (y - y_mean) for x, y in zip(x_values, y_values))
            / denominator
            if denominator
            else 0.0
        )
        forecasts = []
        for index, forecast_month in enumerate(forecast_months, start=len(history)):
            predicted = max(0.0, y_mean + slope * (index - x_mean))
            forecasts.append(
                {"month": forecast_month.isoformat(), "amount": f"{predicted:.2f}"}
            )
        series.append(
            {
                "currency": currency,
                "method": "linear_regression",
                "history": [
                    {"month": month.isoformat(), "amount": str(amount.quantize(Decimal("0.01")))}
                    for month, amount in zip(history_months, history)
                ],
                "forecast": forecasts,
            }
        )
    return {
        "model": "linear_regression",
        "label": "Demonstration forecast, not an accounting projection",
        "history_month_count": month_count,
        "forecast_month_count": forecast_count,
        "series": series,
        "insufficient_data": not bool(series),
    }


def refresh_dashboard_alerts() -> list[DashboardAlert]:
    """Persist deduplicated collection-drop and reversal-spike alerts for the last week."""
    today = timezone.localdate()
    current_start = today - timedelta(days=6)
    previous_start = today - timedelta(days=13)
    previous_end = current_start
    current_totals = {
        row["currency"]: row["total"] or Decimal("0.00")
        for row in _confirmed_payments()
        .filter(paid_at__date__gte=current_start, paid_at__date__lte=today)
        .values("currency")
        .annotate(total=Sum("amount"))
    }
    previous_totals = {
        row["currency"]: row["total"] or Decimal("0.00")
        for row in _confirmed_payments()
        .filter(paid_at__date__gte=previous_start, paid_at__date__lt=previous_end)
        .values("currency")
        .annotate(total=Sum("amount"))
    }
    alerts = []
    for currency in sorted(set(current_totals) | set(previous_totals)):
        current = current_totals.get(currency, Decimal("0.00"))
        previous = previous_totals.get(currency, Decimal("0.00"))
        if previous > 0 and current < previous * Decimal("0.70"):
            key = f"COLLECTION_DROP:{currency}:{today.isoformat()}"
            alert, created = DashboardAlert.objects.get_or_create(
                alert_key=key,
                defaults={
                    "alert_type": "COLLECTION_DROP",
                    "severity": "WARNING",
                    "message": f"{currency} collections dropped by more than 30% week over week.",
                    "details": {
                        "currency": currency,
                        "current_week": str(current),
                        "previous_week": str(previous),
                        "change_percent": str(
                            ((current - previous) / previous * Decimal("100")).quantize(
                                Decimal("0.01")
                            )
                        ),
                    },
                },
            )
            if created:
                record_audit_event(
                    actor=None,
                    action="dashboard.alert_generated",
                    entity=alert,
                    after={"alert_type": alert.alert_type, "details": alert.details},
                )
            alerts.append(alert)

    current_reversals = Payment.objects.filter(
        reversed_at__date__gte=current_start,
        reversed_at__date__lte=today,
    ).count()
    previous_reversals = Payment.objects.filter(
        reversed_at__date__gte=previous_start,
        reversed_at__date__lt=previous_end,
    ).count()
    if current_reversals >= max(3, previous_reversals * 2):
        key = f"REVERSAL_SPIKE:{today.isoformat()}"
        alert, created = DashboardAlert.objects.get_or_create(
            alert_key=key,
            defaults={
                "alert_type": "REVERSAL_SPIKE",
                "severity": "WARNING",
                "message": "Payment reversals spiked compared with the previous seven days.",
                "details": {
                    "current_week": current_reversals,
                    "previous_week": previous_reversals,
                },
            },
        )
        if created:
            record_audit_event(
                actor=None,
                action="dashboard.alert_generated",
                entity=alert,
                after={"alert_type": alert.alert_type, "details": alert.details},
            )
        alerts.append(alert)
    return alerts


@transaction.atomic
def acknowledge_dashboard_alert(*, alert_id: int, actor) -> DashboardAlert:
    """Record an independent acknowledgement while preserving alert history."""
    alert = DashboardAlert.objects.select_for_update().get(pk=alert_id)
    if alert.acknowledged_at is not None:
        raise ValueError("This dashboard alert has already been acknowledged.")
    alert.acknowledged_by = actor
    alert.acknowledged_at = timezone.now()
    alert.save(update_fields=["acknowledged_by", "acknowledged_at"])
    record_audit_event(
        actor=actor,
        action="dashboard.alert_acknowledged",
        entity=alert,
        before={"acknowledged_at": None},
        after={"acknowledged_by_id": actor.pk, "acknowledged_at": alert.acknowledged_at.isoformat()},
    )
    return alert
