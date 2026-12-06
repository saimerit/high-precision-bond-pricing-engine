"""Descriptive price elasticity from caller-supplied price/quantity observations."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, localcontext
from typing import Sequence


@dataclass(frozen=True, slots=True)
class PriceQuantityObservation:
    price: Decimal
    quantity: Decimal

    def __post_init__(self) -> None:
        if not self.price.is_finite() or self.price <= 0:
            raise ValueError("price observations must be positive and finite")
        if not self.quantity.is_finite() or self.quantity <= 0:
            raise ValueError("quantity observations must be positive and finite")


@dataclass(frozen=True, slots=True)
class ElasticityEstimate:
    price_elasticity: Decimal
    r_squared: Decimal
    observations: int
    minimum_price: Decimal
    maximum_price: Decimal
    minimum_quantity: Decimal
    maximum_quantity: Decimal


def estimate_price_elasticity(
    observations: Sequence[PriceQuantityObservation],
) -> ElasticityEstimate:
    """Fit log(quantity) = intercept + elasticity*log(price).

    This is descriptive association, not a causal demand estimate. The input
    should be comparable observations with an appropriate market design/control
    strategy before the slope is interpreted as a structural elasticity.
    """
    if len(observations) < 3:
        raise ValueError("at least three paired price/quantity observations are required")
    prices = [item.price for item in observations]
    quantities = [item.quantity for item in observations]
    if len(set(prices)) < 2:
        raise ValueError("price observations must contain at least two distinct values")
    with localcontext() as context:
        context.prec = 34
        x = [price.ln() for price in prices]
        y = [quantity.ln() for quantity in quantities]
        x_bar = sum(x, Decimal(0)) / len(x)
        y_bar = sum(y, Decimal(0)) / len(y)
        sxx = sum(((value - x_bar) ** 2 for value in x), Decimal(0))
        sxy = sum(
            ((x_value - x_bar) * (y_value - y_bar) for x_value, y_value in zip(x, y)),
            Decimal(0),
        )
        if sxx == 0:
            raise ValueError("price observations must vary")
        elasticity = sxy / sxx
        intercept = y_bar - elasticity * x_bar
        sst = sum(((value - y_bar) ** 2 for value in y), Decimal(0))
        sse = sum(
            ((y_value - (intercept + elasticity * x_value)) ** 2 for x_value, y_value in zip(x, y)),
            Decimal(0),
        )
        r_squared = Decimal(0) if sst == 0 else Decimal(1) - sse / sst
    return ElasticityEstimate(
        price_elasticity=elasticity,
        r_squared=r_squared,
        observations=len(observations),
        minimum_price=min(prices),
        maximum_price=max(prices),
        minimum_quantity=min(quantities),
        maximum_quantity=max(quantities),
    )
