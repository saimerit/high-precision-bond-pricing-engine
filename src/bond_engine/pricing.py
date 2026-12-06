"""Deterministic present-value pricing, accrued interest, and parallel-shift risk."""

from __future__ import annotations

from decimal import Context, Decimal, localcontext

from .curve import DiscountCurve
from .daycount import year_fraction
from .domain import (
    BondTerms,
    CashFlow,
    CouponPeriod,
    DayCountConvention,
    PriceResult,
    ValuationMode,
)
from .schedule import add_months, generate_schedule

ONE_BASIS_POINT = Decimal("0.01")
CURVE_SHOCK_BASIS_POINTS = Decimal("1")


def price_bond(
    terms: BondTerms,
    *,
    yield_percent: Decimal | None = None,
    curve: DiscountCurve | None = None,
) -> PriceResult:
    if (yield_percent is None) == (curve is None):
        raise ValueError("provide exactly one of yield_percent or curve")
    if yield_percent is not None and not yield_percent.is_finite():
        raise ValueError("yield_percent must be finite")
    # A fresh context prevents caller precision, rounding, or thread-local
    # settings from changing contractual amounts, accrued interest, or PVs.
    with localcontext(Context(prec=34)):
        if yield_percent is not None and Decimal(1) + yield_percent / Decimal(100) / terms.frequency <= 0:
            raise ValueError("yield must be greater than -100 times coupon frequency")
        schedule = generate_schedule(terms)
        cashflows = _build_cashflows(terms, schedule)
        accrued = _accrued_interest(terms, schedule)
        if curve is None:
            dirty = _present_value_flat_yield(terms, schedule, cashflows, yield_percent)
            down = _present_value_flat_yield(
                terms, schedule, cashflows, yield_percent - ONE_BASIS_POINT
            )
            up = _present_value_flat_yield(
                terms, schedule, cashflows, yield_percent + ONE_BASIS_POINT
            )
            mode = ValuationMode.FLAT_YIELD
        else:
            if curve.as_of_date > terms.settlement_date:
                raise ValueError("market curve date cannot be after settlement date")
            settlement_df = curve.discount_factor_at(terms.settlement_date)
            dirty = _present_value_curve(terms, cashflows, curve, settlement_df)
            down_curve = curve.shifted(-CURVE_SHOCK_BASIS_POINTS)
            up_curve = curve.shifted(CURVE_SHOCK_BASIS_POINTS)
            down = _present_value_curve(
                terms, cashflows, down_curve, down_curve.discount_factor_at(terms.settlement_date)
            )
            up = _present_value_curve(
                terms, cashflows, up_curve, up_curve.discount_factor_at(terms.settlement_date)
            )
            mode = ValuationMode.TREASURY_CURVE
        if dirty <= 0:
            raise ValueError("present value must be positive")
        clean = dirty - accrued
        dv01 = (down - up) / Decimal(2)
        duration = (down - up) / (Decimal(2) * dirty * Decimal("0.0001"))
        convexity = (down + up - Decimal(2) * dirty) / (
            dirty * Decimal("0.0001") ** 2
        )
        return PriceResult(
            mode=mode,
            clean_price=clean,
            dirty_price=dirty,
            accrued_interest=accrued,
            dv01=dv01,
            modified_duration=duration,
            convexity=convexity,
            cashflows=cashflows,
        )


def _build_cashflows(terms: BondTerms, schedule: tuple[CouponPeriod, ...]) -> tuple[CashFlow, ...]:
    flows: list[CashFlow] = []
    annual_coupon = terms.coupon_rate_percent / Decimal(100)
    for period in schedule:
        if period.end <= terms.settlement_date:
            continue
        if period.is_stub:
            coupon_fraction = _coupon_fraction(terms, period, period.start, period.end)
            coupon = terms.face_value * annual_coupon * coupon_fraction
        else:
            coupon = terms.face_value * annual_coupon / terms.frequency
        principal = terms.face_value if period.end == terms.maturity_date else Decimal(0)
        flows.append(CashFlow(period.end, coupon, principal))
    return tuple(flows)


def _accrued_interest(terms: BondTerms, schedule: tuple[CouponPeriod, ...]) -> Decimal:
    settlement = terms.settlement_date
    period = next((p for p in schedule if p.start <= settlement < p.end), None)
    if period is None:
        raise ValueError("settlement date is not covered by the coupon schedule")
    if settlement == period.start or terms.coupon_rate_percent == 0:
        return Decimal(0)
    full_fraction = _coupon_fraction(terms, period, period.start, period.end)
    elapsed_fraction = _coupon_fraction(terms, period, period.start, settlement)
    if full_fraction <= 0:
        raise ValueError("coupon period accrual fraction must be positive")
    if period.is_stub:
        return terms.face_value * terms.coupon_rate_percent / Decimal(100) * elapsed_fraction
    period_coupon = terms.face_value * terms.coupon_rate_percent / Decimal(100) / terms.frequency
    return period_coupon * elapsed_fraction / full_fraction


def _coupon_fraction(terms: BondTerms, period: CouponPeriod, start, end) -> Decimal:
    """Accrual fraction, decomposing long ICMA stubs across nominal periods."""
    if end <= start:
        return Decimal(0)
    if terms.day_count != DayCountConvention.ACT_ACT_ICMA:
        return year_fraction(start, end, terms.day_count)
    if not period.is_stub:
        return year_fraction(
            start,
            end,
            terms.day_count,
            reference_start=period.start,
            reference_end=period.end,
            frequency=terms.frequency,
        )
    months_per_period = 12 // terms.frequency
    total = Decimal(0)
    reference_periods = []
    months_from_maturity = (
        (terms.maturity_date.year - period.end.year) * 12
        + terms.maturity_date.month - period.end.month
    )
    reference_index = months_from_maturity // months_per_period
    reference_end = period.end
    while reference_end > period.start:
        reference_start = add_months(
            terms.maturity_date,
            -(reference_index + 1) * months_per_period,
            preserve_end_of_month=terms.end_of_month,
        )
        reference_periods.append((reference_start, reference_end))
        reference_end = reference_start
        reference_index += 1
    for reference_start, reference_end in reversed(reference_periods):
        segment_start = max(start, reference_start)
        segment_end = min(end, reference_end)
        if segment_start < segment_end:
            total += year_fraction(
                segment_start,
                segment_end,
                terms.day_count,
                reference_start=reference_start,
                reference_end=reference_end,
                frequency=terms.frequency,
            )
    return total


def _period_fraction(
    start, end, schedule: tuple[CouponPeriod, ...], terms: BondTerms
) -> Decimal:
    if terms.day_count != DayCountConvention.ACT_ACT_ICMA:
        return year_fraction(start, end, terms.day_count)
    result = Decimal(0)
    cursor = start
    for period in schedule:
        segment_start = max(start, period.start)
        segment_end = min(end, period.end)
        if segment_start < segment_end:
            result += _coupon_fraction(terms, period, segment_start, segment_end)
            cursor = segment_end
    if cursor < end:
        raise ValueError("ACT/ACT ICMA valuation interval is not covered by the coupon schedule")
    return result


def _present_value_flat_yield(
    terms: BondTerms,
    schedule: tuple[CouponPeriod, ...],
    cashflows: tuple[CashFlow, ...],
    yield_percent: Decimal,
) -> Decimal:
    periodic_base = Decimal(1) + yield_percent / Decimal(100 * terms.frequency)
    if periodic_base <= 0:
        raise ValueError("yield implies a non-positive periodic discount base")
    total = Decimal(0)
    for flow in cashflows:
        time = _period_fraction(terms.settlement_date, flow.payment_date, schedule, terms)
        exponent = -Decimal(terms.frequency) * time
        discount = (periodic_base.ln() * exponent).exp()
        total += flow.amount * discount
    return total


def _present_value_curve(
    terms: BondTerms,
    cashflows: tuple[CashFlow, ...],
    curve: DiscountCurve,
    settlement_discount_factor: Decimal,
) -> Decimal:
    if settlement_discount_factor <= 0:
        raise ValueError("settlement discount factor must be positive")
    total = Decimal(0)
    for flow in cashflows:
        payment_df = curve.discount_factor_at(flow.payment_date)
        total += flow.amount * payment_df / settlement_discount_factor
    return total
