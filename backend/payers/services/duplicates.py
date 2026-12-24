"""Flag likely duplicate payer records for human review without merging them."""
import re

from django.db import transaction

from audit.services.events import record_audit_event
from payers.models import Payer, PayerDuplicateReview


def _normalize_phone(value: str) -> str:
    """Keep only digits so common phone formatting differences still match."""
    return re.sub(r"\D", "", value)


@transaction.atomic
def flag_duplicate_candidates(payer: Payer, actor=None) -> list[PayerDuplicateReview]:
    """Create review records for matching national IDs, phone numbers, or emails."""
    national_id = payer.national_id.strip().casefold()
    phone = _normalize_phone(payer.phone)
    email = payer.email.strip().casefold()
    reviews = []

    candidates = Payer.objects.exclude(pk=payer.pk).only(
        "id", "national_id", "phone", "email"
    )
    for candidate in candidates:
        matching_fields = []
        if national_id and national_id == candidate.national_id.strip().casefold():
            matching_fields.append("national_id")
        if phone and phone == _normalize_phone(candidate.phone):
            matching_fields.append("phone")
        if email and email == candidate.email.strip().casefold():
            matching_fields.append("email")
        if not matching_fields:
            continue

        first_id, second_id = sorted((payer.pk, candidate.pk))
        review, created = PayerDuplicateReview.objects.get_or_create(
            payer_id=first_id,
            candidate_id=second_id,
            defaults={"matching_fields": matching_fields},
        )
        if not created and review.status == "OPEN" and review.matching_fields != matching_fields:
            review.matching_fields = matching_fields
            review.save(update_fields=["matching_fields"])
        if created:
            record_audit_event(
                actor=actor,
                action="payer.duplicate_flagged",
                entity=review,
                after={"matching_fields": matching_fields},
                metadata={"payer_id": first_id, "candidate_id": second_id},
            )
        reviews.append(review)
    return reviews
