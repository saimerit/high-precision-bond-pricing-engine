"""Coupon schedule generation with anchored month rolls and front-stub policies."""

from __future__ import annotations

import calendar
from datetime import date

from .domain import BondTerms, CouponPeriod, StubRule


def add_months(anchor: date, months: int, *, preserve_end_of_month: bool) -> date:
    month_index = anchor.year * 12 + anchor.month - 1 + months
    year, month0 = divmod(month_index, 12)
    month = month0 + 1
    last_day = calendar.monthrange(year, month)[1]
    day = last_day if preserve_end_of_month and _is_month_end(anchor) else min(anchor.day, last_day)
    return date(year, month, day)


def generate_schedule(terms: BondTerms) -> tuple[CouponPeriod, ...]:
    months_per_period = 12 // terms.frequency
    candidates: list[date] = []
    index = 1
    while True:
        candidate = add_months(
            terms.maturity_date,
            -months_per_period * index,
            preserve_end_of_month=terms.end_of_month,
        )
        if candidate <= terms.issue_date:
            aligned_issue = candidate == terms.issue_date
            break
        candidates.append(candidate)
        index += 1
    # Derive reference periods from the original maturity-anchored dates. A
    # February clip must never become the anchor for the next month operation.
    nominal_dates = [candidate, *reversed(candidates), terms.maturity_date]
    nominal_start_by_end = {
        end: start for start, end in zip(nominal_dates, nominal_dates[1:])
    }
    boundaries = [terms.issue_date, *reversed(candidates), terms.maturity_date]
    has_front_stub = not aligned_issue
    if terms.stub_rule == StubRule.LONG_FIRST and has_front_stub and len(boundaries) >= 3:
        boundaries.pop(1)

    periods: list[CouponPeriod] = []
    for start, end in zip(boundaries, boundaries[1:]):
        periods.append(
            CouponPeriod(
                start=start,
                end=end,
                is_stub=(start == terms.issue_date and has_front_stub),
                reference_start=nominal_start_by_end[end],
                reference_end=end,
            )
        )
    if not periods or periods[-1].end != terms.maturity_date:
        raise AssertionError("schedule must terminate at maturity")
    if any(left.end != right.start for left, right in zip(periods, periods[1:])):
        raise AssertionError("coupon periods must be contiguous")
    return tuple(periods)


def _is_month_end(value: date) -> bool:
    return value.day == calendar.monthrange(value.year, value.month)[1]
