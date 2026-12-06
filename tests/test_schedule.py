from datetime import date
from decimal import Decimal

from bond_engine.domain import BondTerms, DayCountConvention, StubRule
from bond_engine.schedule import generate_schedule


def _terms(issue, maturity, *, stub=StubRule.SHORT_FIRST, eom=True, frequency=2):
    return BondTerms(
        issue_date=issue,
        maturity_date=maturity,
        settlement_date=issue,
        coupon_rate_percent=Decimal("5.0"),
        frequency=frequency,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        end_of_month=eom,
        stub_rule=stub,
    )


def test_eom_schedule_preserves_leap_day_and_contiguity():
    periods = generate_schedule(_terms(date(2023, 2, 28), date(2024, 2, 29)))
    assert [period.end for period in periods] == [date(2023, 8, 31), date(2024, 2, 29)]
    assert periods[0].start == date(2023, 2, 28)
    assert all(left.end == right.start for left, right in zip(periods, periods[1:]))
    assert periods[-1].end == date(2024, 2, 29)


def test_short_and_long_front_stub_policies_differ_as_requested():
    issue, maturity = date(2024, 4, 15), date(2025, 1, 31)
    short = generate_schedule(_terms(issue, maturity, stub=StubRule.SHORT_FIRST))
    long = generate_schedule(_terms(issue, maturity, stub=StubRule.LONG_FIRST))
    assert short[0].is_stub and short[0].end == date(2024, 7, 31)
    assert long[0].is_stub and long[0].end == date(2025, 1, 31)
    assert len(short) == 2
    assert len(long) == 1


def test_schedule_has_no_duplicate_coupon_dates_and_ends_at_maturity():
    periods = generate_schedule(_terms(date(2022, 1, 15), date(2025, 1, 31), frequency=4))
    coupon_dates = [period.end for period in periods]
    assert coupon_dates == sorted(set(coupon_dates))
    assert coupon_dates[-1] == date(2025, 1, 31)
