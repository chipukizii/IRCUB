"""
Question 1: Water Bill Calculation Service (Python / Django)

Calculates a monthly water bill using a configurable tiered tariff:
- Reads tariff tiers, fixed service charge, and meter rollover max from
  `settings.WATER_TARIFF_CONFIG`.
- Handles 5-digit meter rollover (e.g., 99,990 -> 00,015 = 25 m3).
- Handles estimated readings using the average of the last 3 actual readings.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable, Optional
from django.conf import settings


def _as_decimal(value: int | float | Decimal, field_name: str) -> Decimal:
    """Convert an input reading to a finite Decimal or raise a clear validation error."""
    try:
        converted = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"{field_name} must be a valid number.") from None
    if not converted.is_finite():
        raise ValueError(f"{field_name} must be a finite number.")
    return converted


def calculate_consumption(
    previous_reading: int | float | Decimal,
    current_reading: Optional[int | float | Decimal] = None,
    *,
    is_estimated: bool = False,
    last_three_actual_consumptions: Optional[Iterable[int | float | Decimal]] = None,
    meter_max_value: int = 100000,
) -> Decimal:
    """
    Determine monthly water consumption in cubic metres.

    - If `is_estimated` is True, consumption is the average of the last 3
      actual monthly consumptions (readings).
    - Otherwise, consumption = current_reading - previous_reading, handling
      meter rollover when current_reading < previous_reading.
    """
    if meter_max_value <= 0:
        raise ValueError("meter_max_value must be greater than zero.")

    if is_estimated:
        if last_three_actual_consumptions is None:
            raise ValueError("last_three_actual_consumptions is required for estimated readings.")
        values = [
            _as_decimal(value, "Actual consumption")
            for value in last_three_actual_consumptions
        ]
        if len(values) < 3 or any(value < 0 for value in values):
            raise ValueError("Three non-negative actual consumptions are required.")
        avg = sum(values[-3:]) / Decimal(3)
        return avg.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    if current_reading is None:
        raise ValueError("current_reading is required when reading is not estimated.")

    prev_val = _as_decimal(previous_reading, "previous_reading")
    curr_val = _as_decimal(current_reading, "current_reading")
    if prev_val < 0 or curr_val < 0:
        raise ValueError("Meter readings cannot be negative.")
    if prev_val >= meter_max_value or curr_val >= meter_max_value:
        raise ValueError(f"Meter readings must be less than meter_max_value ({meter_max_value}).")

    if curr_val >= prev_val:
        consumption = curr_val - prev_val
    else:
        consumption = (Decimal(meter_max_value) - prev_val) + curr_val

    return consumption.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_water_bill(
    previous_reading: int | float | Decimal,
    current_reading: Optional[int | float | Decimal] = None,
    *,
    tariff_class: str = "DOMESTIC",
    is_estimated: bool = False,
    last_three_actual_consumptions: Optional[Iterable[int | float | Decimal]] = None,
) -> dict[str, Any]:
    """
    Calculate the monthly water bill from configured tiered rates.

    Returns a breakdown dict with `consumption_m3`, `usage_charge`,
    `fixed_service_charge`, and `total_bill`.
    """
    config_map = settings.WATER_TARIFF_CONFIG
    if tariff_class not in config_map:
        raise ValueError(f"Unknown tariff_class: {tariff_class}")

    tariff = config_map[tariff_class]
    if not tariff.get("tiers") or Decimal(str(tariff["fixed_service_charge"])) < 0:
        raise ValueError(f"Tariff configuration for {tariff_class} is invalid.")
    consumption = calculate_consumption(
        previous_reading=previous_reading,
        current_reading=current_reading,
        is_estimated=is_estimated,
        last_three_actual_consumptions=last_three_actual_consumptions,
        meter_max_value=tariff["meter_max_value"],
    )

    remaining = consumption
    prev_cap = Decimal("0")
    usage_charge = Decimal("0.00")

    for upper_bound, rate in tariff["tiers"]:
        if remaining <= 0:
            break
        if upper_bound is None:
            billable_units = remaining
        else:
            band_width = Decimal(str(upper_bound)) - prev_cap
            billable_units = min(remaining, band_width)
            prev_cap = Decimal(str(upper_bound))

        usage_charge += billable_units * Decimal(str(rate))
        remaining -= billable_units

    fixed_charge = Decimal(str(tariff["fixed_service_charge"]))
    total_bill = (usage_charge + fixed_charge).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "tariff_class": tariff_class,
        "is_estimated": is_estimated,
        "consumption_m3": consumption,
        "usage_charge": usage_charge.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "fixed_service_charge": fixed_charge.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "total_bill": total_bill,
    }
