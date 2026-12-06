"""Release regressions for anchored ICMA periods and deterministic precision."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from decimal import Decimal, ROUND_DOWN, ROUND_UP, localcontext

import pytest

from bond_engine.domain import BondTerms, StubRule
from bond_engine.pricing import price_bond
from bond_engine.schedule import generate_schedule


@pytest.mark.parametrize("frequency", (1, 2, 4, 12))
@pytest.mark.parametrize("end_of_month", (False, True))
@pytest.mark.parametrize("roll_day", (30, 31))
def test_regular_icma_coupon_equals_yield_prices_at_par_across_february(
    frequency, end_of_month, roll_day
):
    terms = BondTerms(
        issue_date=date(2024, 8, roll_day),
        settlement_date=date(2024, 8, roll_day),
        maturity_date=date(2026, 8, roll_day),
        coupon_rate_percent=Decimal("6"),
        frequency=frequency,
        end_of_month=end_of_month,
    )
    schedule = generate_schedule(terms)
    assert not any(period.is_stub for period in schedule)
    assert all(period.reference_start == period.start for period in schedule)
    result = price_bond(terms, yield_percent=Decimal("6"))
    assert abs(result.dirty_price - terms.face_value) < Decimal("1e-27")
    assert result.accrued_interest == 0


@pytest.mark.parametrize("end_of_month", (False, True))
@pytest.mark.parametrize("stub_rule", (StubRule.SHORT_FIRST, StubRule.LONG_FIRST))
def test_front_stub_quasi_periods_keep_the_maturity_roll(end_of_month, stub_rule):
    issue = date(2024, 11, 15)
    split = date(2025, 2, 28)
    next_coupon = date(2025, 8, 30)
    prior_coupon = date(2024, 8, 30)
    settlement = date(2024, 12, 15) if stub_rule == StubRule.SHORT_FIRST else date(2025, 3, 15)
    terms = BondTerms(
        issue_date=issue,
        settlement_date=settlement,
        maturity_date=date(2026, 8, 30),
        coupon_rate_percent=Decimal("6"),
        frequency=2,
        end_of_month=end_of_month,
        stub_rule=stub_rule,
    )
    result = price_bond(terms, yield_percent=Decimal("6"))
    with localcontext() as context:
        context.prec = 50
        prior_denominator = Decimal((split - prior_coupon).days * 2)
        next_denominator = Decimal((next_coupon - split).days * 2)
        first_partial_fraction = Decimal((split - issue).days) / prior_denominator
        if stub_rule == StubRule.SHORT_FIRST:
            expected_coupon = Decimal("6") * first_partial_fraction
            expected_accrued = Decimal("6") * Decimal((settlement - issue).days) / prior_denominator
            assert result.cashflows[0].payment_date == split
        else:
            expected_coupon = Decimal("6") * (first_partial_fraction + Decimal("0.5"))
            expected_accrued = Decimal("6") * (
                first_partial_fraction + Decimal((settlement - split).days) / next_denominator
            )
            assert result.cashflows[0].payment_date == next_coupon
        assert abs(result.cashflows[0].coupon - expected_coupon) < Decimal("1e-31")
        assert abs(result.accrued_interest - expected_accrued) < Decimal("1e-31")


def _precision_sensitive_terms():
    return BondTerms(
        issue_date=date(2024, 1, 1),
        settlement_date=date(2025, 2, 1),
        maturity_date=date(2027, 1, 1),
        coupon_rate_percent=Decimal("4.1234567891234567891234567891234567"),
        face_value=Decimal("1000000.123456789123456789123456789"),
    )


def _value_with_external_context(settings):
    precision, rounding = settings
    with localcontext() as context:
        context.prec = precision
        context.rounding = rounding
        return price_bond(_precision_sensitive_terms(), yield_percent=Decimal("4.5"))


def test_pricing_ignores_external_precision_and_rounding():
    settings = [(12, ROUND_DOWN), (28, ROUND_UP), (50, ROUND_DOWN)]
    results = [_value_with_external_context(item) for item in settings]
    assert all(result == results[0] for result in results)


def test_parallel_pricing_is_deterministic_with_different_thread_contexts():
    settings = [(12, ROUND_DOWN), (28, ROUND_UP), (50, ROUND_DOWN)] * 5
    expected = _value_with_external_context((34, ROUND_DOWN))
    with ThreadPoolExecutor(max_workers=3) as executor:
        results = list(executor.map(_value_with_external_context, settings))
    assert all(result == expected for result in results)


@pytest.mark.parametrize("value", ("NaN", "Infinity", "-Infinity"))
@pytest.mark.parametrize("field", ("face_value", "coupon_rate_percent"))
def test_nonfinite_domain_amounts_are_rejected(field, value):
    with pytest.raises(ValueError, match="finite"):
        replace(_precision_sensitive_terms(), **{field: Decimal(value)})


@pytest.mark.parametrize("value", ("NaN", "Infinity", "-Infinity"))
def test_nonfinite_yield_is_rejected(value):
    with pytest.raises(ValueError, match="finite"):
        price_bond(_precision_sensitive_terms(), yield_percent=Decimal(value))
