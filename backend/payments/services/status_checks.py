"""Provider payment-status checks with a strict three-attempt ceiling."""
from django.db import transaction
from django.utils import timezone

from audit.services.events import record_audit_event
from dashboard.services.reporting_cache import invalidate_revenue_summary_cache
from payments.models import Payment, PaymentStatusAttempt


def _mock_provider_status(payment: Payment) -> dict:
    """Return a deterministic confirmation from the local provider simulator."""
    return {"status": "CONFIRMED" if payment.provider_status == "UNVERIFIED" else payment.provider_status}


@transaction.atomic
def check_payment_status(
    *,
    payment_id: int,
    provider_client=None,
    actor=None,
) -> tuple[Payment, list[PaymentStatusAttempt]]:
    """Check an unresolved payment until resolved or three lifetime attempts are recorded."""
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    if payment.provider_status in {"CONFIRMED", "FAILED"}:
        raise ValueError(f"Payment provider status is already {payment.provider_status}.")
    if payment.provider_check_attempts >= 3:
        raise ValueError("The maximum of three provider-status attempts has been reached.")
    client = provider_client or _mock_provider_status
    attempts = []
    while payment.provider_check_attempts < 3:
        attempt_number = payment.provider_check_attempts + 1
        error_message = ""
        response_data = {}
        status = "CHECK_ERROR"
        try:
            provider_response = client(payment)
            if not isinstance(provider_response, dict):
                raise ValueError("Provider status response must be an object.")
            status_value = provider_response.get("status")
            if not isinstance(status_value, str) or status_value not in {"CONFIRMED", "FAILED"}:
                raise ValueError("Provider did not return a terminal payment status.")
            status = status_value
            response_data = {"status": status_value}
        except (TimeoutError, ConnectionError, ValueError) as exc:
            error_message = str(exc)[:500]
            response_data = {}
        attempt = PaymentStatusAttempt.objects.create(
            payment=payment,
            attempt_number=attempt_number,
            status=status,
            response_data=response_data if isinstance(response_data, dict) else {},
            error_message=error_message,
        )
        attempts.append(attempt)
        payment.provider_check_attempts = attempt_number
        payment.provider_last_error = error_message
        if status in {"CONFIRMED", "FAILED"}:
            payment.provider_status = status
            payment.provider_last_error = ""
            payment.save(
                update_fields=[
                    "provider_status",
                    "provider_check_attempts",
                    "provider_last_error",
                ]
            )
            break
        payment.save(update_fields=["provider_check_attempts", "provider_last_error"])
    if payment.provider_status == "UNVERIFIED" and payment.provider_check_attempts >= 3:
        payment.provider_status = "CHECK_ERROR"
        payment.save(update_fields=["provider_status"])
    record_audit_event(
        actor=actor,
        action="payment.provider_status_checked",
        entity=payment,
        after={
            "provider_status": payment.provider_status,
            "attempts": payment.provider_check_attempts,
            "last_error": payment.provider_last_error,
        },
    )
    if payment.provider_status == "CONFIRMED":
        transaction.on_commit(invalidate_revenue_summary_cache)
    return payment, attempts
