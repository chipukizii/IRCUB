"""
Question 4: FMIS Posting Integration Service

- Groups a day's PENDING successful collections by revenue type & GL code.
- Builds a double-entry journal (Debit collection bank GL, Credit revenue GLs).
- Verifies total debits == total credits before posting.
- Posts to a mock FMIS REST endpoint with exponential backoff (max 3 attempts).
- Marks batch POSTED (with FMIS reference) or FAILED for manual review.
"""
from datetime import date
from collections import defaultdict
from decimal import Decimal
import time
from typing import Callable, Optional

from django.conf import settings
from django.db import transaction
from django.db.models import Sum

from audit.services.events import record_audit_event
from payments.models import Payment
from reconciliation.models import FmisJournalBatch
from reconciliation.serializers import serialize_journal_batch


def _journal_is_balanced(lines: list[dict]) -> bool:
    """Confirm debit and credit totals match independently for every currency."""
    totals: dict[str, dict[str, Decimal]] = defaultdict(
        lambda: {"DEBIT": Decimal("0.00"), "CREDIT": Decimal("0.00")}
    )
    for line in lines:
        currency = line.get("currency")
        entry_type = line.get("type")
        if not currency or entry_type not in {"DEBIT", "CREDIT"}:
            return False
        try:
            amount = Decimal(str(line["amount"]))
        except (KeyError, ArithmeticError, ValueError):
            return False
        if not amount.is_finite() or amount <= 0:
            return False
        totals[currency][entry_type] += amount
    return bool(totals) and all(
        amounts["DEBIT"] == amounts["CREDIT"] for amounts in totals.values()
    )


def default_mock_fmis_post(payload: dict) -> dict:
    """Default mock FMIS REST client returning a simulated FMIS reference."""
    return {
        "status": "ACCEPTED",
        "fmis_reference": f"FMIS-{payload['batch_date']}-{payload['batch_id']}",
    }


def build_daily_journal(batch_date: date, *, actor=None) -> FmisJournalBatch | None:
    """
    Aggregate PENDING payments for `batch_date` by revenue type / GL code
    and construct a balanced journal batch (debits == credits).
    """
    with transaction.atomic():
        pending_payments = list(
            Payment.objects.select_for_update()
            .filter(
                paid_at__date=batch_date,
                fmis_status="PENDING",
                provider_status="CONFIRMED",
                reversed_at__isnull=True,
            )
            .order_by("id")
        )
        if not pending_payments:
            return None
        payment_ids = [payment.id for payment in pending_payments]
        if any(payment.base_amount_kes is None for payment in pending_payments):
            raise ValueError("A payment is missing its immutable KES exchange-rate snapshot.")
        grouped = (
            Payment.objects.filter(id__in=payment_ids)
            .values(
                "revenue_type__revenue_code",
                "revenue_type__gl_code",
                "currency",
            )
            .annotate(total=Sum("amount"))
            .order_by("revenue_type__revenue_code", "currency")
        )

        lines: list[dict] = []
        total_credits_kes = sum(
            (payment.base_amount_kes or Decimal("0.00") for payment in pending_payments),
            Decimal("0.00"),
        )
        currency_totals: dict[str, Decimal] = {}
        for row in grouped:
            amount = Decimal(str(row["total"]))
            if amount <= 0:
                continue
            currency = row["currency"]
            currency_totals[currency] = currency_totals.get(currency, Decimal("0.00")) + amount
            lines.append(
                {
                    "type": "CREDIT",
                    "gl_code": row["revenue_type__gl_code"],
                    "revenue_code": row["revenue_type__revenue_code"],
                    "currency": currency,
                    "amount": str(amount),
                }
            )
        if not lines:
            return None

        total_debits_kes = Decimal("0.00")
        debit_lines = []
        for currency, amount in sorted(currency_totals.items()):
            currency_payments = [
                payment for payment in pending_payments if payment.currency == currency
            ]
            total_debits_kes += sum(
                (payment.base_amount_kes or Decimal("0.00") for payment in currency_payments),
                Decimal("0.00"),
            )
            debit_lines.append(
                {
                    "type": "DEBIT",
                    "gl_code": settings.FMIS_CONFIG["COLLECTION_BANK_GL"],
                    "revenue_code": "COLLECTION_BANK",
                    "currency": currency,
                    "amount": str(amount),
                }
            )
        if total_debits_kes != total_credits_kes or not _journal_is_balanced(
            debit_lines + lines
        ):
            raise ValueError("Unbalanced journal: total debits must equal total credits.")
        lines = debit_lines + lines

        batch = FmisJournalBatch.objects.create(
            batch_date=batch_date,
            total_debits=total_debits_kes,
            total_credits=total_credits_kes,
            currency_totals={currency: str(amount) for currency, amount in currency_totals.items()},
            journal_lines=lines,
            status="PENDING",
            payment_ids=payment_ids,
        )
        Payment.objects.filter(id__in=payment_ids).update(
            fmis_status="PROCESSING",
            fmis_batch_ref=str(batch.pk),
        )
        record_audit_event(
            actor=actor,
            action="fmis.journal_batch_created",
            entity=batch,
            after={
                "status": batch.status,
                "payment_ids": payment_ids,
                "currency_totals": batch.currency_totals,
            },
        )
        return batch


def post_daily_collections_to_fmis(
    batch_date: date,
    fmis_client: Optional[Callable[[dict], dict]] = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    *,
    actor=None,
) -> FmisJournalBatch | None:
    """
    Build and post the daily FMIS journal with exponential backoff (max 3 attempts).
    """
    max_retries = settings.FMIS_CONFIG["MAX_RETRIES"]
    base_backoff = settings.FMIS_CONFIG["BASE_BACKOFF_SECONDS"]
    if not isinstance(max_retries, int) or not 1 <= max_retries <= 3:
        raise ValueError("FMIS_MAX_RETRIES must be an integer from 1 through 3.")
    if base_backoff < 0:
        raise ValueError("FMIS_BASE_BACKOFF_SECONDS cannot be negative.")

    batch = build_daily_journal(batch_date, actor=actor)
    if batch is None:
        return None

    # Double-check balance before sending over HTTP
    if batch.total_debits != batch.total_credits or not _journal_is_balanced(
        batch.journal_lines
    ):
        batch.status = "FAILED"
        batch.last_error = "Debits do not equal credits"
        with transaction.atomic():
            batch.save(update_fields=["status", "last_error", "updated_at"])
            Payment.objects.filter(
                fmis_status="PROCESSING",
                fmis_batch_ref=str(batch.pk),
            ).update(fmis_status="FAILED")
            record_audit_event(
                actor=actor,
                action="fmis.journal_batch_failed",
                entity=batch,
                before={"status": "PENDING"},
                after={"status": batch.status, "error": batch.last_error},
            )
        raise ValueError(batch.last_error)

    client = fmis_client or default_mock_fmis_post

    payload = serialize_journal_batch(batch)

    for attempt in range(1, max_retries + 1):
        batch.attempts = attempt
        try:
            response = client(payload)
            if not isinstance(response, dict):
                raise ValueError("FMIS response must be an object.")
            fmis_ref = response.get("fmis_reference")
            if not isinstance(fmis_ref, str) or not fmis_ref.strip():
                raise ValueError("FMIS response did not contain a valid fmis_reference.")
            if response.get("status") not in (None, "ACCEPTED", "POSTED"):
                raise ValueError(f"FMIS rejected the journal with status {response['status']}.")
            with transaction.atomic():
                batch.status = "POSTED"
                batch.fmis_reference = fmis_ref
                batch.last_error = ""
                batch.save(
                    update_fields=["attempts", "status", "fmis_reference", "last_error", "updated_at"]
                )
                Payment.objects.filter(
                    fmis_status="PROCESSING",
                    fmis_batch_ref=str(batch.pk),
                ).update(fmis_status="POSTED", fmis_batch_ref=fmis_ref)
                record_audit_event(
                    actor=actor,
                    action="fmis.journal_batch_posted",
                    entity=batch,
                    before={"status": "PENDING"},
                    after={"status": batch.status, "fmis_reference": fmis_ref},
                )
            return batch
        except (RuntimeError, TimeoutError, ConnectionError, OSError, ValueError) as exc:
            batch.last_error = str(exc)
            if attempt < max_retries:
                # Exponential backoff: 0.5s, 1.0s, ...
                sleep_fn(base_backoff * (2 ** (attempt - 1)))
            else:
                with transaction.atomic():
                    batch.status = "FAILED"
                    batch.save(update_fields=["attempts", "status", "last_error", "updated_at"])
                    Payment.objects.filter(
                        fmis_status="PROCESSING",
                        fmis_batch_ref=str(batch.pk),
                    ).update(fmis_status="FAILED")
                    record_audit_event(
                        actor=actor,
                        action="fmis.journal_batch_failed",
                        entity=batch,
                        before={"status": "PENDING"},
                        after={"status": batch.status, "error": batch.last_error},
                    )

    return batch
