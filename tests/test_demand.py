from decimal import Decimal

import pytest

from bond_engine.demand import PriceQuantityObservation, estimate_price_elasticity


def test_log_log_elasticity_recovers_power_law_slope():
    observations = tuple(
        PriceQuantityObservation(Decimal(price), Decimal(quantity))
        for price, quantity in (("1", "100"), ("2", "50"), ("4", "25"), ("8", "12.5"))
    )
    estimate = estimate_price_elasticity(observations)
    assert abs(estimate.price_elasticity - Decimal("-1")) < Decimal("1e-28")
    assert estimate.r_squared == Decimal(1)


def test_elasticity_rejects_insufficient_or_nonpositive_data():
    with pytest.raises(ValueError, match="three"):
        estimate_price_elasticity(
            (
                PriceQuantityObservation(Decimal("1"), Decimal("1")),
                PriceQuantityObservation(Decimal("2"), Decimal("2")),
            )
        )
    with pytest.raises(ValueError, match="positive"):
        PriceQuantityObservation(Decimal("0"), Decimal("1"))
