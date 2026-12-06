from datetime import date
from decimal import Decimal

from bond_engine.daycount import year_fraction
from bond_engine.domain import DayCountConvention as DC


def test_act_act_isda_splits_leap_and_non_leap_calendar_years():
    value = year_fraction(date(2019, 7, 1), date(2020, 7, 1), DC.ACT_ACT_ISDA)
    expected = Decimal(184) / 365 + Decimal(182) / 366
    assert abs(value - expected) < Decimal("1e-28")


def test_act_act_icma_uses_reference_coupon_period():
    reference_start = date(2023, 1, 31)
    reference_end = date(2023, 7, 31)
    value = year_fraction(
        reference_start,
        reference_end,
        DC.ACT_ACT_ICMA,
        reference_start=reference_start,
        reference_end=reference_end,
        frequency=2,
    )
    assert value == Decimal("0.5")


def test_thirty_e_360_caps_both_day_numbers():
    value = year_fraction(date(2024, 1, 31), date(2024, 2, 29), DC.THIRTY_E_360)
    # Plain 30E/360 caps 31 to 30; it does not special-case February month-end.
    assert value == Decimal(29) / Decimal(360)


def test_thirty_360_us_handles_february_end_to_month_end():
    value = year_fraction(date(2024, 2, 29), date(2024, 3, 31), DC.THIRTY_360_US)
    assert value == Decimal(30) / Decimal(360)


def test_actual_fixed_bases_and_reverse_interval():
    start, end = date(2024, 1, 1), date(2024, 7, 1)
    assert year_fraction(start, end, DC.ACT_360) == Decimal(182) / 360
    assert year_fraction(start, end, DC.ACT_365F) == Decimal(182) / 365
    assert year_fraction(end, start, DC.ACT_365F) == -Decimal(182) / 365
