"""Serialization for FMIS journal requests."""


def serialize_journal_batch(batch) -> dict:
    """Build the provider payload from a validated, balanced journal batch."""
    return {
        "batch_id": batch.id,
        "batch_date": batch.batch_date.isoformat(),
        "total_debits": str(batch.total_debits),
        "total_credits": str(batch.total_credits),
        "total_currency": "KES",
        "currency_totals": batch.currency_totals,
        "lines": batch.journal_lines,
    }
