"""Demonstration exchange-rate provider used until an external integration is configured."""
from decimal import Decimal

from django.conf import settings
from django.utils import timezone


def get_mock_exchange_rate_to_kes(currency: str) -> tuple[Decimal, object, str]:
    """Return a timestamped demonstration rate and fail for unconfigured currencies."""
    normalized = currency.strip().upper()
    rate = settings.MOCK_EXCHANGE_RATES_TO_KES.get(normalized)
    if rate is None:
        raise ValueError(f"No exchange rate is configured for {normalized}.")
    rate = Decimal(str(rate))
    if not rate.is_finite() or rate <= 0:
        raise ValueError(f"The configured exchange rate for {normalized} is invalid.")
    return rate, timezone.now(), "MOCK"
