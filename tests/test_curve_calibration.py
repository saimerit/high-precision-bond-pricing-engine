from datetime import date
from decimal import Decimal, ROUND_DOWN, ROUND_UP, localcontext
from pathlib import Path

import pytest

from bond_engine.curve import TENOR_MONTHS, _add_months, bootstrap_par_curve
from bond_engine.domain import BondTerms, ParQuote
from bond_engine.market_data import load_market_data
from bond_engine.pricing import price_bond


def _assert_all_coupon_pillars_reprice_at_par(as_of, quotes):
    curve = bootstrap_par_curve(as_of, quotes)
    for quote in quotes:
        if quote.tenor_months < 12:
            continue
        terms = BondTerms(
            issue_date=as_of,
            maturity_date=_add_months(as_of, quote.tenor_months),
            settlement_date=as_of,
            coupon_rate_percent=quote.yield_percent,
            face_value=Decimal("100"),
            frequency=2,
        )
        value = price_bond(terms, curve=curve)
        assert abs(value.dirty_price - Decimal("100")) < Decimal("1e-20"), (
            quote.tenor_months,
            value.dirty_price,
        )


@pytest.mark.parametrize("as_of", [date(2024, 1, 31), date(2024, 2, 29), date(2025, 6, 17)])
@pytest.mark.parametrize("shape", ["rising", "falling", "humped"])
def test_generated_curve_reprices_every_par_pillar(as_of, shape):
    quotes = []
    for months in TENOR_MONTHS:
        if shape == "rising":
            rate = Decimal("1.20") + Decimal(months) / Decimal(100)
        elif shape == "falling":
            rate = Decimal("5.50") - Decimal(months) / Decimal(100)
        else:
            rate = Decimal("2.50") + (Decimal("1.10") if 24 <= months <= 120 else Decimal("0"))
        quotes.append(ParQuote(months, rate))
    _assert_all_coupon_pillars_reprice_at_par(as_of, tuple(quotes))


def test_actual_public_snapshot_reprices_every_par_pillar():
    source = Path(__file__).resolve().parents[1] / "data/market/daily_treasury_par_yields.csv"
    rows = load_market_data(source)
    selected = (rows[0], rows[len(rows) // 2], rows[-1])
    for observation in selected:
        _assert_all_coupon_pillars_reprice_at_par(observation.observation_date, observation.quotes())


def test_calibration_does_not_depend_on_callers_decimal_precision_or_rounding():
    quotes = tuple(ParQuote(months, Decimal("2.75") + Decimal(months) / 100) for months in TENOR_MONTHS)
    curves = []
    for precision, rounding in ((12, ROUND_DOWN), (28, ROUND_UP), (45, ROUND_DOWN)):
        with localcontext() as context:
            context.prec = precision
            context.rounding = rounding
            curves.append(bootstrap_par_curve(date(2025, 1, 2), quotes))
    assert all(curve == curves[0] for curve in curves)


def test_curve_lookup_and_shift_ignore_callers_decimal_context():
    quotes = tuple(ParQuote(months, Decimal("2.75") + Decimal(months) / 100) for months in TENOR_MONTHS)
    curve = bootstrap_par_curve(date(2025, 1, 2), quotes)
    results = []
    for precision, rounding in ((12, ROUND_DOWN), (28, ROUND_UP), (45, ROUND_DOWN)):
        with localcontext() as context:
            context.prec = precision
            context.rounding = rounding
            results.append((
                curve.discount_factor_at(date(2029, 7, 3)),
                curve.discount_factor_at(date(2055, 1, 2)),
                curve.shifted(Decimal("1")),
            ))
            assert context.prec == precision
            assert context.rounding == rounding
    assert all(result == results[0] for result in results)


def test_duplicate_tenors_are_rejected_instead_of_silently_overwritten():
    with pytest.raises(ValueError, match="duplicate"):
        bootstrap_par_curve(
            date(2025, 1, 2),
            (ParQuote(12, Decimal("3")), ParQuote(12, Decimal("4"))),
        )


@pytest.mark.parametrize("rate", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_par_quotes_are_rejected(rate):
    with pytest.raises(ValueError, match="finite"):
        bootstrap_par_curve(date(2025, 1, 2), (ParQuote(12, Decimal(rate)),))


def test_sparse_negative_curve_keeps_positive_discount_factors():
    curve = bootstrap_par_curve(
        date(2025, 1, 2),
        (ParQuote(12, Decimal("-0.50")), ParQuote(60, Decimal("-0.25"))),
    )
    assert all(node.discount_factor > 0 for node in curve.nodes)
    assert curve.nodes[-1].discount_factor > 1
