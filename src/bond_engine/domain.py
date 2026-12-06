"""Immutable domain types shared by schedules, curves, and pricing services."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, localcontext
from enum import Enum


class DayCountConvention(str, Enum):
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    THIRTY_360_US = "30/360 US"
    THIRTY_E_360 = "30E/360"


class StubRule(str, Enum):
    SHORT_FIRST = "short_first"
    LONG_FIRST = "long_first"


class ValuationMode(str, Enum):
    FLAT_YIELD = "flat_yield"
    TREASURY_CURVE = "treasury_curve"


@dataclass(frozen=True, slots=True)
class BondTerms:
    issue_date: date
    maturity_date: date
    settlement_date: date
    coupon_rate_percent: Decimal
    face_value: Decimal = Decimal("100")
    frequency: int = 2
    day_count: DayCountConvention = DayCountConvention.ACT_ACT_ICMA
    end_of_month: bool = True
    stub_rule: StubRule = StubRule.SHORT_FIRST

    def __post_init__(self) -> None:
        if not self.face_value.is_finite():
            raise ValueError("face_value must be finite")
        if not self.coupon_rate_percent.is_finite():
            raise ValueError("coupon_rate_percent must be finite")
        if self.maturity_date <= self.issue_date:
            raise ValueError("maturity_date must be after issue_date")
        if not self.issue_date <= self.settlement_date < self.maturity_date:
            raise ValueError("settlement_date must be on/after issue and before maturity")
        if self.frequency not in (1, 2, 4, 12):
            raise ValueError("frequency must be one of 1, 2, 4, or 12 payments per year")
        if self.face_value <= 0:
            raise ValueError("face_value must be positive")
        if self.coupon_rate_percent < 0:
            raise ValueError("coupon_rate_percent cannot be negative")


@dataclass(frozen=True, slots=True)
class CouponPeriod:
    start: date
    end: date
    is_stub: bool
    reference_start: date
    reference_end: date


@dataclass(frozen=True, slots=True)
class CashFlow:
    payment_date: date
    coupon: Decimal
    principal: Decimal

    @property
    def amount(self) -> Decimal:
        with localcontext(Context(prec=34)):
            return self.coupon + self.principal


@dataclass(frozen=True, slots=True)
class PriceResult:
    mode: ValuationMode
    clean_price: Decimal
    dirty_price: Decimal
    accrued_interest: Decimal
    dv01: Decimal
    modified_duration: Decimal
    convexity: Decimal
    cashflows: tuple[CashFlow, ...]


@dataclass(frozen=True, slots=True)
class CurveNode:
    time_years: Decimal
    discount_factor: Decimal


@dataclass(frozen=True, slots=True)
class ParQuote:
    tenor_months: int
    yield_percent: Decimal
