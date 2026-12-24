"""Water-reading validation, monthly billing, review, and release workflows."""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from audit.services.events import record_audit_event
from backendcore.validation import is_valid_text_length
from dashboard.services.reporting_cache import invalidate_dashboard_summary_cache
from billing.models import Assessment, BillingCycle, MeterReading, WaterAccount
from billing.services.water_billing import calculate_water_bill
from payments.models import Payment
from revenue.models import RevenueType


def _meter_limit(account: WaterAccount) -> int:
    """Return the configured rollover boundary for an account tariff."""
    tariff = settings.WATER_TARIFF_CONFIG.get(account.tariff_class)
    if not tariff:
        raise ValueError(f"No water tariff is configured for {account.tariff_class}.")
    return int(tariff["meter_max_value"])


@transaction.atomic
def record_meter_reading(
    *,
    account: WaterAccount,
    read_date: date,
    reading_type: str,
    reading_value=None,
    note: str = "",
    actor=None,
) -> MeterReading:
    """Validate a dated reading, requiring explicit rollover or replacement labels."""
    if not isinstance(read_date, date) or isinstance(read_date, datetime):
        raise ValueError("read_date must be a date.")
    if not isinstance(reading_type, str) or reading_type not in {
        choice[0] for choice in MeterReading.READING_TYPES
    }:
        raise ValueError("reading_type is not supported.")
    if not is_valid_text_length(note, allow_blank=True):
        raise ValueError("note must be empty or between 5 and 20 characters.")
    previous = MeterReading.objects.filter(
        water_account=account,
        read_date__lt=read_date,
        reading_value__isnull=False,
    ).order_by("-read_date").first()
    later_reading = MeterReading.objects.filter(
        water_account=account,
        read_date__gte=read_date,
    ).order_by("read_date").first()
    if later_reading is not None:
        raise ValueError("Readings must be entered in chronological order for each account.")
    value = None
    if reading_type == "ESTIMATED":
        if reading_value not in (None, ""):
            raise ValueError("Estimated readings must not include a meter reading value.")
    else:
        try:
            value = Decimal(str(reading_value))
        except (InvalidOperation, TypeError, ValueError) as exc:
            raise ValueError("reading_value must be a valid number.") from exc
        if not value.is_finite() or value < 0:
            raise ValueError("reading_value must be a finite non-negative number.")
        if value >= _meter_limit(account):
            raise ValueError("reading_value must be below the configured meter rollover limit.")
        if reading_type == "ACTUAL" and previous and value < previous.reading_value:
            raise ValueError("A decreasing reading must be marked ROLLOVER or REPLACEMENT.")
        if reading_type == "ROLLOVER" and previous is None:
            raise ValueError("A rollover reading requires a previous meter reading.")
        if reading_type == "ROLLOVER" and previous and value >= previous.reading_value:
            raise ValueError("A rollover reading must be lower than the previous reading.")
    try:
        with transaction.atomic():
            reading = MeterReading.objects.create(
                water_account=account,
                read_date=read_date,
                reading_type=reading_type,
                reading_value=value,
                note=note.strip(),
                entered_by=actor if getattr(actor, "is_authenticated", False) else None,
            )
    except IntegrityError as exc:
        raise ValueError("A reading already exists for this account and date.") from exc
    record_audit_event(
        actor=actor,
        action="water.reading_recorded",
        entity=reading,
        after={
            "read_date": read_date.isoformat(),
            "reading_type": reading_type,
            "reading_value": str(value) if value is not None else None,
        },
        metadata={"water_account_id": account.pk},
    )
    return reading


def _recent_actual_consumptions(
    account: WaterAccount,
    before_date: date,
    meter_limit: int,
) -> list[Decimal]:
    """Calculate the three latest usable actual intervals before the bill period."""
    readings = list(
        MeterReading.objects.filter(
            water_account=account,
            read_date__lt=before_date,
            reading_value__isnull=False,
        ).order_by("read_date", "id")
    )
    consumptions = []
    for previous, current in zip(readings, readings[1:]):
        if current.reading_type == "REPLACEMENT":
            continue
        if current.reading_value >= previous.reading_value:
            consumption = current.reading_value - previous.reading_value
        elif current.reading_type == "ROLLOVER":
            consumption = (
                Decimal(meter_limit) - previous.reading_value + current.reading_value
            )
        else:
            continue
        consumptions.append(consumption)
    return consumptions[-3:]


def _unpaid_assessments(account: WaterAccount, *, for_update: bool = False):
    """Return released, not-yet-superseded water bills with a current balance."""
    queryset = Assessment.objects.filter(
        water_account=account,
        bill_status="RELEASED",
        status__in=["OPEN", "PART_PAID"],
        superseded_by__isnull=True,
    ).order_by("id")
    if for_update:
        queryset = queryset.select_for_update()
    return queryset


def _outstanding_amount(assessment: Assessment) -> Decimal:
    """Calculate a single assessment's unpaid amount from its linked collections."""
    paid = Payment.objects.filter(
        assessment=assessment,
        provider_status="CONFIRMED",
        reversed_at__isnull=True,
    ).aggregate(total=Sum("amount"))["total"]
    return max(assessment.amount_due + assessment.penalty_amount - (paid or Decimal("0.00")), Decimal("0.00"))


@transaction.atomic
def run_monthly_billing(*, period: date, actor=None) -> BillingCycle:
    """Create one draft bill per active water account and flag missing/outlier readings."""
    if not isinstance(period, date) or isinstance(period, datetime) or period.day != 1:
        raise ValueError("period must be the first day of a month.")
    water_revenues = list(
        RevenueType.objects.filter(category="WATER", is_active=True).order_by("revenue_code")
    )
    if len(water_revenues) != 1:
        raise ValueError("Exactly one active WATER revenue type is required to run billing.")
    try:
        cycle, created = BillingCycle.objects.get_or_create(
            period=period,
            defaults={
                "status": "DRAFT",
                "created_by": actor if getattr(actor, "is_authenticated", False) else None,
            },
        )
    except IntegrityError as exc:
        raise ValueError("A billing cycle already exists for this month.") from exc
    if not created:
        raise ValueError("A billing cycle already exists for this month.")

    next_month = date(period.year + (period.month == 12), 1 if period.month == 12 else period.month + 1, 1)
    period_end = next_month - timedelta(days=1)
    due_date = period_end + timedelta(days=14)
    exceptions = []
    skipped = []
    billed_count = 0
    base_total = Decimal("0.00")
    for account in WaterAccount.objects.filter(status="ACTIVE").select_related("payer").order_by("id"):
        current = MeterReading.objects.filter(
            water_account=account,
            read_date__gte=period,
            read_date__lte=period_end,
        ).order_by("-read_date", "-id").first()
        if current is None:
            skipped.append({"account_no": account.account_no, "reason": "No reading for billing month."})
            continue

        previous = MeterReading.objects.filter(
            water_account=account,
            read_date__lt=period,
            reading_value__isnull=False,
        ).order_by("-read_date", "-id").first()
        if current.reading_type not in {"ESTIMATED", "REPLACEMENT"} and previous is None:
            skipped.append({"account_no": account.account_no, "reason": "No previous reading is available."})
            continue
        try:
            meter_limit = _meter_limit(account)
            actuals = _recent_actual_consumptions(account, period, meter_limit)
            if current.reading_type == "REPLACEMENT":
                consumption = current.reading_value
                bill = calculate_water_bill(
                    previous_reading=0,
                    current_reading=consumption,
                    tariff_class=account.tariff_class,
                )
            elif current.reading_type == "ESTIMATED":
                if len(actuals) < 3:
                    raise ValueError("Three prior actual readings are required for an estimate.")
                bill = calculate_water_bill(
                    previous_reading=0,
                    is_estimated=True,
                    last_three_actual_consumptions=actuals,
                    tariff_class=account.tariff_class,
                )
                consumption = bill["consumption_m3"]
            else:
                bill = calculate_water_bill(
                    previous_reading=previous.reading_value,
                    current_reading=current.reading_value,
                    tariff_class=account.tariff_class,
                )
                consumption = bill["consumption_m3"]
        except ValueError as exc:
            skipped.append({"account_no": account.account_no, "reason": str(exc)})
            continue

        is_anomaly = (
            current.reading_type in {"ACTUAL", "ROLLOVER"}
            and len(actuals) == 3
            and consumption > sum(actuals, Decimal("0.00")) / Decimal(3)
            * Decimal(str(settings.WATER_ANOMALY_MULTIPLIER))
        )
        if is_anomaly:
            average = sum(actuals, Decimal("0.00")) / Decimal(3)
            exceptions.append(
                {
                    "account_no": account.account_no,
                    "reason": "Consumption exceeds the configured historical average threshold.",
                    "consumption_m3": str(consumption),
                    "three_month_average_m3": str(average.quantize(Decimal("0.01"))),
                }
            )
        arrears = sum(
            (_outstanding_amount(item) for item in _unpaid_assessments(account)),
            Decimal("0.00"),
        )
        current_charge = bill["total_bill"]
        assessment = Assessment.objects.create(
            payer=account.payer,
            revenue_type=water_revenues[0],
            water_account=account,
            billing_cycle=cycle,
            billing_period=period,
            amount_due=current_charge + arrears,
            current_charge=current_charge,
            arrears_amount=arrears,
            consumption_m3=consumption,
            is_estimated=current.reading_type == "ESTIMATED",
            anomaly_flag=is_anomaly,
            currency="KES",
            due_date=due_date,
            status="OPEN",
            bill_status="REVIEW" if is_anomaly else "DRAFT",
        )
        billed_count += 1
        base_total += current_charge
    if skipped:
        exceptions.extend(
            {
                "account_no": item["account_no"],
                "reason": item["reason"],
            }
            for item in skipped
        )
    cycle.status = "REVIEW" if exceptions else "DRAFT"
    cycle.summary = {
        "period": period.isoformat(),
        "billed_count": billed_count,
        "current_charges_kes": str(base_total.quantize(Decimal("0.01"))),
        "exception_count": len(exceptions),
        "skipped_count": len(skipped),
        "exceptions": exceptions,
        "skipped_accounts": skipped,
    }
    cycle.save(update_fields=["status", "summary"])
    record_audit_event(
        actor=actor,
        action="water.billing_cycle_created",
        entity=cycle,
        after={"status": cycle.status, "summary": cycle.summary},
    )
    return cycle


@transaction.atomic
def review_billing_cycle(*, cycle: BillingCycle, actor, note: str) -> BillingCycle:
    """Approve a review-required cycle with a documented supervisor decision."""
    if cycle.status != "REVIEW":
        raise ValueError("Only a cycle in REVIEW status can be reviewed.")
    if cycle.created_by_id == getattr(actor, "pk", None):
        raise ValueError("The cycle creator cannot approve their own billing cycle.")
    if not is_valid_text_length(note):
        raise ValueError("A review note of 5 to 20 characters is required.")
    cycle.status = "APPROVED"
    cycle.reviewed_by = actor
    cycle.reviewed_at = timezone.now()
    cycle.review_note = note.strip()
    cycle.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note"])
    cycle.assessments.update(bill_status="DRAFT")
    record_audit_event(
        actor=actor,
        action="water.billing_cycle_approved",
        entity=cycle,
        before={"status": "REVIEW"},
        after={"status": cycle.status, "review_note": cycle.review_note},
    )
    return cycle


@transaction.atomic
def release_billing_cycle(*, cycle: BillingCycle, actor) -> BillingCycle:
    """Recalculate arrears, supersede prior bills, and release approved assessments."""
    if cycle.status not in {"DRAFT", "APPROVED"}:
        raise ValueError("Only DRAFT or APPROVED billing cycles can be released.")
    if cycle.created_by_id == getattr(actor, "pk", None):
        raise ValueError("The cycle creator cannot release their own billing cycle.")
    assessments = list(
        cycle.assessments.select_for_update(of=("self",)).select_related("water_account")
    )
    for assessment in assessments:
        previous_bills = list(_unpaid_assessments(assessment.water_account, for_update=True))
        arrears = sum(
            (_outstanding_amount(item) for item in previous_bills),
            Decimal("0.00"),
        )
        assessment.arrears_amount = arrears
        assessment.amount_due = (assessment.current_charge or assessment.amount_due) + arrears
        assessment.bill_status = "RELEASED"
        assessment.save(update_fields=["arrears_amount", "amount_due", "bill_status"])
        for previous in previous_bills:
            previous.status = "ROLLED_OVER"
            previous.superseded_by = assessment
            previous.save(update_fields=["status", "superseded_by"])
    cycle.status = "RELEASED"
    cycle.released_by = actor
    cycle.released_at = timezone.now()
    cycle.save(update_fields=["status", "released_by", "released_at"])
    record_audit_event(
        actor=actor,
        action="water.billing_cycle_released",
        entity=cycle,
        before={"status": "DRAFT" if cycle.reviewed_by_id is None else "APPROVED"},
        after={"status": cycle.status, "assessment_count": len(assessments)},
    )
    transaction.on_commit(invalidate_dashboard_summary_cache)
    return cycle
