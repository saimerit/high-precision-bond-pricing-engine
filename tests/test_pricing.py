from datetime import date
from decimal import Decimal

import pytest

from bond_engine.curve import bootstrap_par_curve
from bond_engine.domain import (
    BondTerms,
    DayCountConvention,
    ParQuote,
    StubRule,
    ValuationMode,
)
from bond_engine.pricing import price_bond


def _bond(
    *,
    issue=date(2024, 1, 1),
    settlement=date(2024, 1, 1),
    maturity=date(2027, 1, 1),
    coupon=Decimal("4.0"),
    frequency=2,
    day_count=DayCountConvention.ACT_ACT_ICMA,
):
    return BondTerms(
        issue_date=issue,
        maturity_date=maturity,
        settlement_date=settlement,
        coupon_rate_percent=coupon,
        face_value=Decimal("100"),
        frequency=frequency,
        day_count=day_count,
        end_of_month=True,
    )


def test_zero_coupon_price_matches_semiannual_closed_form():
    terms = _bond(maturity=date(2025, 1, 1), coupon=Decimal("0"))
    result = price_bond(terms, yield_percent=Decimal("5.0"))
    expected = Decimal("100") / (Decimal("1.025") ** 2)
    assert abs(result.dirty_price - expected) < Decimal("1e-26")
    assert result.clean_price == result.dirty_price
    assert result.accrued_interest == 0


def test_clean_price_plus_accrued_interest_equals_dirty_price():
    terms = _bond(
        issue=date(2023, 1, 31),
        settlement=date(2024, 4, 30),
        maturity=date(2025, 1, 31),
        coupon=Decimal("5.25"),
    )
    result = price_bond(terms, yield_percent=Decimal("4.8"))
    assert result.accrued_interest > 0
    assert abs(result.clean_price + result.accrued_interest - result.dirty_price) < Decimal("1e-25")


def test_settlement_on_coupon_date_has_zero_accrued_interest():
    terms = _bond(
        issue=date(2024, 1, 31),
        settlement=date(2024, 7, 31),
        maturity=date(2025, 1, 31),
    )
    result = price_bond(terms, yield_percent=Decimal("4.0"))
    assert result.accrued_interest == 0
    assert result.clean_price == result.dirty_price


def test_long_first_icma_stub_accumulates_nominal_coupon_periods():
    terms = BondTerms(
        issue_date=date(2024, 3, 1),
        settlement_date=date(2024, 9, 1),
        maturity_date=date(2026, 1, 1),
        coupon_rate_percent=Decimal("6"),
        face_value=Decimal("100"),
        frequency=2,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        stub_rule=StubRule.LONG_FIRST,
    )
    result = price_bond(terms, yield_percent=Decimal("6"))
    first_coupon = result.cashflows[0].coupon
    full_stub = Decimal(122) / Decimal(182 * 2) + Decimal("0.5")
    elapsed_stub = Decimal(122) / Decimal(182 * 2) + Decimal(62) / Decimal(184 * 2)
    assert abs(first_coupon - Decimal("100") * Decimal("0.06") * full_stub) < Decimal("1e-26")
    assert abs(result.accrued_interest - Decimal("100") * Decimal("0.06") * elapsed_stub) < Decimal("1e-26")


def test_maturity_principal_is_paid_exactly_once():
    terms = _bond(maturity=date(2025, 1, 1))
    result = price_bond(terms, yield_percent=Decimal("4.0"))
    principal_flows = [flow for flow in result.cashflows if flow.principal]
    assert len(principal_flows) == 1
    assert principal_flows[0].payment_date == terms.maturity_date
    assert principal_flows[0].principal == terms.face_value


def test_price_falls_as_yield_rises_and_convexity_is_positive():
    terms = _bond()
    low = price_bond(terms, yield_percent=Decimal("3.0"))
    mid = price_bond(terms, yield_percent=Decimal("4.0"))
    high = price_bond(terms, yield_percent=Decimal("5.0"))
    assert low.dirty_price > mid.dirty_price > high.dirty_price
    assert mid.convexity > 0
    assert mid.dv01 > 0
    assert mid.modified_duration > 0


def test_negative_yield_is_supported_but_invalid_periodic_base_is_rejected():
    terms = _bond(maturity=date(2025, 1, 1))
    result = price_bond(terms, yield_percent=Decimal("-0.5"))
    assert result.dirty_price > terms.face_value
    with pytest.raises(ValueError, match="yield"):
        price_bond(terms, yield_percent=Decimal("-200"))


def test_bootstrapped_par_curve_reprices_one_year_par_bond_at_par():
    as_of = date(2024, 1, 1)
    curve = bootstrap_par_curve(
        as_of,
        (ParQuote(6, Decimal("4.0")), ParQuote(12, Decimal("4.0"))),
    )
    terms = _bond(
        issue=as_of,
        settlement=as_of,
        maturity=date(2025, 1, 1),
        coupon=Decimal("4.0"),
    )
    result = price_bond(terms, curve=curve)
    assert result.mode == ValuationMode.TREASURY_CURVE
    assert abs(result.dirty_price - terms.face_value) < Decimal("1e-24")


def test_curve_risk_metrics_use_a_true_one_basis_point_shift():
    as_of = date(2024, 1, 1)
    curve = bootstrap_par_curve(
        as_of,
        (
            ParQuote(6, Decimal("4.0")),
            ParQuote(12, Decimal("4.0")),
            ParQuote(24, Decimal("4.0")),
            ParQuote(36, Decimal("4.0")),
            ParQuote(60, Decimal("4.0")),
        ),
    )
    terms = _bond(issue=as_of, settlement=as_of, maturity=date(2029, 1, 1))
    result = price_bond(terms, curve=curve)
    assert Decimal("3.5") < result.modified_duration < Decimal("5.5")
    assert abs(
        result.dv01 - result.dirty_price * result.modified_duration * Decimal("0.0001")
    ) < Decimal("1e-18")


def test_cashflow_beyond_curve_horizon_fails_closed():
    as_of = date(2024, 1, 1)
    curve = bootstrap_par_curve(as_of, (ParQuote(12, Decimal("4.0")),))
    terms = _bond(
        issue=as_of,
        settlement=as_of,
        maturity=date(2026, 1, 1),
        coupon=Decimal("4.0"),
    )
    with pytest.raises(ValueError, match="exceeds curve horizon"):
        price_bond(terms, curve=curve)
