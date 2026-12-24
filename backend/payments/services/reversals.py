"""Segregated payment reversal requests and FMIS reversal journals."""
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from audit.services.events import record_audit_event
from backendcore.validation import is_valid_text_length
from billing.models import Assessment
from dashboard.services.reporting_cache import invalidate_revenue_summary_cache
from payments.models import Payment, PaymentReversalRequest
from reconciliation.models import FmisJournalBatch
from django.db.models import Sum


@transaction.atomic
def request_payment_reversal(*, payment_id: int, actor, reason: str) -> PaymentReversalRequest:
    """Create one reversal request while preventing self-reversal and unposted changes."""
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.reversed_at is not None or payment.fmis_status == "REVERSED":
        raise ValueError("This payment has already been reversed.")
    if payment.fmis_status != "POSTED":
        raise ValueError("Only FMIS-posted payments can be reversed.")
    if payment.recorded_by_id == actor.pk:
        raise ValueError("The payment recorder cannot request its reversal.")
    if not is_valid_text_length(reason):
        raise ValueError("A reversal reason of 5 to 20 characters is required.")
    if PaymentReversalRequest.objects.filter(payment=payment, status="PENDING").exists():
        raise ValueError("A pending reversal request already exists for this payment.")
    reversal = PaymentReversalRequest.objects.create(
        payment=payment,
        requested_by=actor,
        reason=reason.strip(),
    )
    record_audit_event(
        actor=actor,
        action="payment.reversal_requested",
        entity=reversal,
        after={"payment_id": payment.pk, "status": reversal.status, "reason": reversal.reason},
    )
    return reversal


def _recalculate_assessment_after_reversal(payment: Payment, actor) -> None:
    """Restore the assessment balance, including any later bill that carried its arrears."""
    assessment = payment.assessment
    if assessment is None:
        return
    assessment = Assessment.objects.select_for_update().get(pk=assessment.pk)
    if assessment.status == "ROLLED_OVER" and assessment.superseded_by_id:
        visited = set()
        while assessment.superseded_by_id:
            if assessment.pk in visited:
                raise ValueError("Assessment supersession history contains a cycle.")
            visited.add(assessment.pk)
            assessment = Assessment.objects.select_for_update().get(
                pk=assessment.superseded_by_id
            )
        before = {
            "amount_due": str(assessment.amount_due),
            "arrears_amount": str(assessment.arrears_amount),
            "status": assessment.status,
        }
        assessment.amount_due += payment.amount
        assessment.arrears_amount += payment.amount
    else:
        before = {
            "amount_due": str(assessment.amount_due),
            "arrears_amount": str(assessment.arrears_amount),
            "status": assessment.status,
        }
    paid = Payment.objects.filter(
        assessment=assessment,
        provider_status="CONFIRMED",
        reversed_at__isnull=True,
    ).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    total_due = assessment.amount_due + assessment.penalty_amount
    assessment.status = (
        "PAID" if paid >= total_due else "PART_PAID" if paid > 0 else "OPEN"
    )
    assessment.save(update_fields=["amount_due", "arrears_amount", "status"])
    record_audit_event(
        actor=actor,
        action="assessment.balance_restored_by_reversal",
        entity=assessment,
        before=before,
        after={
            "amount_due": str(assessment.amount_due),
            "arrears_amount": str(assessment.arrears_amount),
            "status": assessment.status,
        },
        metadata={"reversed_payment_id": payment.pk},
    )


@transaction.atomic
def decide_payment_reversal(
    *,
    reversal_id: int,
    actor,
    approve: bool,
    decision_note: str = "",
) -> tuple[PaymentReversalRequest, FmisJournalBatch | None]:
    """Approve or reject a reversal, requiring a different reviewer and auditable journal."""
    reversal = PaymentReversalRequest.objects.select_for_update().select_related(
        "payment", "requested_by"
    ).get(pk=reversal_id)
    payment = Payment.objects.select_for_update().select_related("revenue_type").get(
        pk=reversal.payment_id
    )
    if reversal.status != "PENDING":
        raise ValueError("This reversal request has already been decided.")
    if reversal.requested_by_id == actor.pk or payment.recorded_by_id == actor.pk:
        raise ValueError("The requester and payment recorder cannot approve the reversal.")
    if not is_valid_text_length(decision_note):
        raise ValueError("decision_note must be between 5 and 20 characters.")
    before = {"status": reversal.status}
    reversal.status = "APPROVED" if approve else "REJECTED"
    reversal.approved_by = actor
    reversal.decided_at = timezone.now()
    reversal.decision_note = decision_note.strip()
    reversal.save(
        update_fields=["status", "approved_by", "decided_at", "decision_note"]
    )

    batch = None
    if approve:
        if payment.fmis_status != "POSTED" or payment.reversed_at is not None:
            raise ValueError("The payment is no longer eligible for reversal.")
        amount = payment.amount
        amount_kes = payment.base_amount_kes
        currency = payment.currency
        batch = FmisJournalBatch.objects.create(
            batch_date=timezone.localdate(),
            total_debits=amount_kes,
            total_credits=amount_kes,
            currency_totals={currency: str(amount)},
            journal_lines=[
                {
                    "type": "DEBIT",
                    "gl_code": payment.revenue_type.gl_code,
                    "revenue_code": payment.revenue_type_id,
                    "currency": currency,
                    "amount": str(amount),
                },
                {
                    "type": "CREDIT",
                    "gl_code": settings.FMIS_CONFIG["COLLECTION_BANK_GL"],
                    "revenue_code": "COLLECTION_BANK",
                    "currency": currency,
                    "amount": str(amount),
                },
            ],
            status="PENDING",
            is_reversal=True,
            reversal_of=FmisJournalBatch.objects.filter(
                fmis_reference=payment.fmis_batch_ref
            ).first(),
            payment_ids=[payment.pk],
        )
        payment.fmis_status = "REVERSED"
        payment.reversed_at = timezone.now()
        payment.reversal_reason = reversal.reason
        payment.save(update_fields=["fmis_status", "reversed_at", "reversal_reason"])
        _recalculate_assessment_after_reversal(payment, actor)
        transaction.on_commit(invalidate_revenue_summary_cache)
    record_audit_event(
        actor=actor,
        action="payment.reversal_decided",
        entity=reversal,
        before=before,
        after={
            "status": reversal.status,
            "payment_id": payment.pk,
            "reversal_batch_id": batch.pk if batch else None,
        },
    )
    return reversal, batch


def post_reversal_journal(
    *,
    batch: FmisJournalBatch,
    fmis_client=None,
    sleep_fn,
    actor=None,
) -> FmisJournalBatch:
    """Post one reversal journal with the configured retry limit and visible final status."""
    from reconciliation.serializers import serialize_journal_batch
    from reconciliation.services.fmis_poster import _journal_is_balanced

    maximum = settings.FMIS_CONFIG["MAX_RETRIES"]
    if not isinstance(maximum, int) or not 1 <= maximum <= 3:
        raise ValueError("FMIS_MAX_RETRIES must be an integer from 1 through 3.")
    if not batch.is_reversal or batch.status != "PENDING":
        raise ValueError("Only a pending reversal batch can be posted.")
    if batch.total_debits != batch.total_credits or not _journal_is_balanced(batch.journal_lines):
        batch.status = "FAILED"
        batch.last_error = "Reversal journal is unbalanced."
        batch.save(update_fields=["status", "last_error", "updated_at"])
        raise ValueError(batch.last_error)

    from reconciliation.services.fmis_poster import default_mock_fmis_post

    client = fmis_client or default_mock_fmis_post
    payload = serialize_journal_batch(batch)
    for attempt in range(1, maximum + 1):
        batch.attempts = attempt
        try:
            response = client(payload)
            if not isinstance(response, dict):
                raise ValueError("FMIS response must be an object.")
            reference = response.get("fmis_reference")
            if not isinstance(reference, str) or not reference.strip():
                raise ValueError("FMIS response did not contain a valid fmis_reference.")
            if response.get("status") not in (None, "ACCEPTED", "POSTED"):
                raise ValueError(f"FMIS rejected the reversal with status {response['status']}.")
            batch.status = "POSTED"
            batch.fmis_reference = reference
            batch.last_error = ""
            batch.save(
                update_fields=[
                    "attempts", "status", "fmis_reference", "last_error", "updated_at"
                ]
            )
            record_audit_event(
                actor=actor,
                action="fmis.reversal_batch_posted",
                entity=batch,
                before={"status": "PENDING"},
                after={"status": batch.status, "fmis_reference": reference},
            )
            return batch
        except (RuntimeError, TimeoutError, ConnectionError, ValueError) as exc:
            batch.last_error = str(exc)[:500]
            if attempt < maximum:
                sleep_fn(settings.FMIS_CONFIG["BASE_BACKOFF_SECONDS"] * (2 ** (attempt - 1)))
    batch.status = "FAILED"
    batch.save(update_fields=["attempts", "status", "last_error", "updated_at"])
    record_audit_event(
        actor=actor,
        action="fmis.reversal_batch_failed",
        entity=batch,
        before={"status": "PENDING"},
        after={"status": batch.status, "error": batch.last_error},
    )
    return batch
