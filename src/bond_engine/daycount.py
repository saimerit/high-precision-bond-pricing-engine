"""Explicit date-count conventions; all returned fractions use Decimal."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from .domain import DayCountConvention


def year_fraction(
    start: date,
    end: date,
    convention: DayCountConvention,
    *,
    reference_start: date | None = None,
    reference_end: date | None = None,
    frequency: int = 2,
) -> Decimal:
    if end < start:
        return -year_fraction(
            end,
            start,
            convention,
            reference_start=reference_start,
            reference_end=reference_end,
            frequency=frequency,
        )
    days = (end - start).days
    if convention == DayCountConvention.ACT_360:
        return Decimal(days) / Decimal(360)
    if convention == DayCountConvention.ACT_365F:
        return Decimal(days) / Decimal(365)
    if convention == DayCountConvention.ACT_ACT_ICMA:
        if reference_start is None or reference_end is None or frequency <= 0:
            raise ValueError("ACT/ACT ICMA requires a reference coupon period and frequency")
        reference_days = (reference_end - reference_start).days
        if reference_days <= 0:
            raise ValueError("reference coupon period must have positive length")
        return Decimal(days) / Decimal(reference_days * frequency)
    if convention == DayCountConvention.ACT_ACT_ISDA:
        total = Decimal(0)
        cursor = start
        while cursor < end:
            year_end = date(cursor.year + 1, 1, 1)
            segment_end = min(end, year_end)
            denominator = 366 if _is_leap_year(cursor.year) else 365
            total += Decimal((segment_end - cursor).days) / Decimal(denominator)
            cursor = segment_end
        return total
    if convention == DayCountConvention.THIRTY_E_360:
        d1 = min(start.day, 30)
        d2 = min(end.day, 30)
        return _thirty_360_fraction(start, end, d1, d2)
    if convention == DayCountConvention.THIRTY_360_US:
        start_is_feb_eom = _is_february_end(start)
        end_is_feb_eom = _is_february_end(end)
        d1 = 30 if start.day == 31 or start_is_feb_eom else start.day
        d2 = end.day
        if end_is_feb_eom and start_is_feb_eom:
            d2 = 30
        if d2 == 31 and d1 == 30:
            d2 = 30
        return _thirty_360_fraction(start, end, d1, d2)
    raise ValueError(f"unsupported day-count convention: {convention}")


def _thirty_360_fraction(start: date, end: date, d1: int, d2: int) -> Decimal:
    days = 360 * (end.year - start.year) + 30 * (end.month - start.month) + d2 - d1
    return Decimal(days) / Decimal(360)


def _is_leap_year(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _is_february_end(value: date) -> bool:
    return value.month == 2 and value.day == (29 if _is_leap_year(value.year) else 28)
