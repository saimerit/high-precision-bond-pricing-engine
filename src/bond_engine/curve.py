"""Bootstrapping and interpolation for public Treasury par-yield observations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, localcontext

from .daycount import year_fraction
from .domain import CurveNode, DayCountConvention, ParQuote

TENOR_MONTHS = (1, 2, 3, 4, 6, 12, 24, 36, 60, 84, 120, 240, 360)


@dataclass(frozen=True, slots=True)
class DiscountCurve:
    as_of_date: date
    nodes: tuple[CurveNode, ...]

    def __post_init__(self) -> None:
        if not self.nodes or self.nodes[0].time_years != 0:
            raise ValueError("curve must include an origin node at time zero")
        if self.nodes[0].discount_factor != 1:
            raise ValueError("origin discount factor must equal one")
        if any(not node.discount_factor.is_finite() or node.discount_factor <= 0 for node in self.nodes):
            raise ValueError("discount factors must be positive and finite")
        if any(not node.time_years.is_finite() or node.time_years < 0 for node in self.nodes):
            raise ValueError("curve node times must be finite and nonnegative")
        if any(a.time_years >= b.time_years for a, b in zip(self.nodes, self.nodes[1:])):
            raise ValueError("curve node times must be strictly increasing")

    @property
    def max_time(self) -> Decimal:
        return self.nodes[-1].time_years

    def discount_factor(self, time_years: Decimal, *, allow_extrapolation: bool = False) -> Decimal:
        if not time_years.is_finite() or time_years < 0:
            raise ValueError("time_years must be finite and nonnegative")
        if time_years == 0:
            return Decimal(1)
        for left, right in zip(self.nodes, self.nodes[1:]):
            if left.time_years <= time_years <= right.time_years:
                return _log_linear(left, right, time_years)
        if allow_extrapolation and time_years > self.nodes[-1].time_years:
            return _log_linear(self.nodes[-2], self.nodes[-1], time_years)
        raise ValueError(
            f"cash flow at {time_years} years exceeds curve horizon {self.max_time} years"
        )

    def discount_factor_at(self, target_date: date) -> Decimal:
        time = _act365f_time(self.as_of_date, target_date)
        return self.discount_factor(time)

    def shifted(self, basis_points: Decimal) -> "DiscountCurve":
        if not basis_points.is_finite():
            raise ValueError("curve shift must be finite")
        with localcontext(Context(prec=34)):
            shift = basis_points / Decimal(10_000)
            shifted_nodes = tuple(
                CurveNode(
                    node.time_years,
                    node.discount_factor * (-shift * node.time_years).exp(),
                )
                for node in self.nodes
            )
        return DiscountCurve(self.as_of_date, shifted_nodes)


def bootstrap_par_curve(as_of_date: date, quotes: tuple[ParQuote, ...]) -> DiscountCurve:
    """Convert par quotes to discount factors using documented semiannual assumptions.

    Tenors through six months are treated as single-period, simply compounded par
    instruments. One-year and longer points use semiannual coupon bonds. Coupon
    dates are anchored to the curve date. The terminal discount factor at every
    new pillar is solved together with all intervening log-linear discount
    factors, so adding that pillar preserves its par-instrument valuation.
    """
    with localcontext(Context(prec=34)):
        return _bootstrap_par_curve(as_of_date, quotes)


def _bootstrap_par_curve(as_of_date: date, quotes: tuple[ParQuote, ...]) -> DiscountCurve:
    nodes: list[CurveNode] = [CurveNode(Decimal(0), Decimal(1))]
    if not quotes:
        raise ValueError("at least one Treasury par quote is required")
    seen_tenors: set[int] = set()
    for quote in quotes:
        if quote.tenor_months in seen_tenors:
            raise ValueError(f"duplicate Treasury tenor: {quote.tenor_months} months")
        if not quote.yield_percent.is_finite():
            raise ValueError("Treasury par quotes must be finite")
        seen_tenors.add(quote.tenor_months)
    normalized = sorted(quotes, key=lambda q: q.tenor_months)
    for quote in normalized:
        months = quote.tenor_months
        if months not in TENOR_MONTHS:
            raise ValueError(f"unsupported Treasury tenor: {months} months")
        yield_rate = quote.yield_percent / Decimal(100)
        maturity_date = _add_months(as_of_date, months)
        maturity_time = _act365f_time(as_of_date, maturity_date)
        if months <= 6:
            denominator = Decimal(1) + yield_rate * maturity_time
            if denominator <= 0:
                raise ValueError("par quote implies a non-positive short-term discount denominator")
            terminal_df = Decimal(1) / denominator
        else:
            coupon = yield_rate / Decimal(2)
            coupon_times = tuple(
                _act365f_time(as_of_date, _add_months(as_of_date, coupon_month))
                for coupon_month in range(6, months, 6)
            )
            terminal_df = _solve_terminal_discount(nodes, maturity_time, coupon_times, coupon)
        if terminal_df <= 0:
            raise ValueError(f"par quote at {months} months implies non-positive discount factor")
        if maturity_time <= nodes[-1].time_years:
            raise ValueError("Treasury tenors did not map to strictly increasing dates")
        nodes.append(CurveNode(maturity_time, terminal_df))
    return DiscountCurve(as_of_date, tuple(nodes))


def _solve_terminal_discount(
    nodes: list[CurveNode],
    maturity_time: Decimal,
    coupon_times: tuple[Decimal, ...],
    coupon: Decimal,
) -> Decimal:
    """Safeguarded Newton solve for a positive final log-linear discount node."""
    terminal_payment = Decimal(1) + coupon
    if terminal_payment <= 0:
        raise ValueError("par quote implies a non-positive terminal bond payment")
    left = nodes[-1]
    fixed_pv = Decimal(0)
    interpolated_terms: list[tuple[Decimal, Decimal]] = []
    left_log_df = left.discount_factor.ln()
    for coupon_time in coupon_times:
        if coupon_time <= left.time_years:
            fixed_pv += coupon * _interpolate_nodes(nodes, coupon_time, extrapolate=False)
        else:
            weight = (coupon_time - left.time_years) / (maturity_time - left.time_years)
            coefficient = coupon * ((Decimal(1) - weight) * left_log_df).exp()
            interpolated_terms.append((coefficient, weight))
    if not interpolated_terms:
        return (Decimal(1) - fixed_pv) / terminal_payment

    def residual_and_derivative(candidate: Decimal) -> tuple[Decimal, Decimal]:
        residual = fixed_pv + terminal_payment * candidate - Decimal(1)
        derivative = terminal_payment
        log_candidate = candidate.ln()
        for coefficient, weight in interpolated_terms:
            present_value = coefficient * (weight * log_candidate).exp()
            residual += present_value
            derivative += weight * present_value / candidate
        return residual, derivative

    lower = Decimal("1e-40")
    upper = max(Decimal(1), left.discount_factor)
    lower_residual, _ = residual_and_derivative(lower)
    if lower_residual >= 0:
        raise ValueError("par quote is inconsistent with a positive terminal discount factor")
    upper_residual, _ = residual_and_derivative(upper)
    for _ in range(128):
        if upper_residual >= 0:
            break
        upper *= 2
        upper_residual, _ = residual_and_derivative(upper)
    else:
        raise ValueError("could not bracket a positive terminal discount factor")

    candidate = (lower + upper) / Decimal(2)
    for _ in range(128):
        residual, derivative = residual_and_derivative(candidate)
        if abs(residual) <= Decimal("1e-31"):
            return candidate
        if residual < 0:
            lower = candidate
        else:
            upper = candidate
        proposed = candidate - residual / derivative if derivative > 0 else lower
        candidate = proposed if lower < proposed < upper else (lower + upper) / Decimal(2)
    raise ValueError("terminal discount factor calibration did not converge")


def _interpolate_nodes(
    nodes: list[CurveNode], time_years: Decimal, *, extrapolate: bool
) -> Decimal:
    for left, right in zip(nodes, nodes[1:]):
        if left.time_years <= time_years <= right.time_years:
            return _log_linear(left, right, time_years)
    if extrapolate and time_years > nodes[-1].time_years:
        if len(nodes) == 1:
            return Decimal(1)
        return _log_linear(nodes[-2], nodes[-1], time_years)
    raise ValueError("cannot interpolate before curve origin")


def _log_linear(left: CurveNode, right: CurveNode, target: Decimal) -> Decimal:
    with localcontext(Context(prec=34)):
        weight = (target - left.time_years) / (right.time_years - left.time_years)
        log_df = left.discount_factor.ln() + weight * (
            right.discount_factor.ln() - left.discount_factor.ln()
        )
        return log_df.exp()


def _act365f_time(start: date, end: date) -> Decimal:
    # Use the same precision in calibration and lookup so a cash flow exactly at
    # a pillar cannot drift just outside it due to Decimal context differences.
    with localcontext(Context(prec=34)):
        return year_fraction(start, end, DayCountConvention.ACT_365F)


def _add_months(anchor: date, months: int) -> date:
    import calendar

    month_index = anchor.year * 12 + anchor.month - 1 + months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    last_day = calendar.monthrange(year, month)[1]
    day = last_day if anchor.day == calendar.monthrange(anchor.year, anchor.month)[1] else min(anchor.day, last_day)
    return date(year, month, day)
