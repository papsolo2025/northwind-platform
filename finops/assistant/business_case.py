"""Business cases (Lab 5, part c): is a saving worth the investment, and when does it pay back?

Cash flows are monthly: month 0 is the upfront cost (a negative), months 1..n are the
monthly saving minus any running cost. The discount rate is a yearly rate, the company's
cost of capital, turned into its monthly equivalent.

- NPV: every cash flow discounted to today and added up. Positive = worth more than it costs.
- IRR: the yearly rate at which NPV is zero, the investment's own return. Compare it with
  the hurdle rate. With no upfront cost there is nothing to earn a return on, so it's None.
- Payback: months until the savings, added up, cover the upfront cost; the discounted
  version uses discounted savings, so it is never shorter.
- ROI: total net saving over the period, minus the upfront cost, divided by the upfront cost.
- Benefit-cost ratio (BCR): the present value of the savings divided by the present value of
  the costs (upfront plus running). Above 1, the benefits outweigh the costs; it's a simple way
  to rank several savings side by side. With no costs at all there is nothing to divide by.
"""
from __future__ import annotations

from finops.assistant.forecast import ForecastRejected

MAX_MONTHS = 60
DEFAULT_DISCOUNT_RATE = 0.08  # a typical cost of capital; always shown, always changeable


def monthly_rate(yearly: float) -> float:
    return (1 + yearly) ** (1 / 12) - 1


def npv(cash_flows: list[float], rate_per_month: float) -> float:
    return sum(cf / (1 + rate_per_month) ** t for t, cf in enumerate(cash_flows))


def irr_monthly(cash_flows: list[float]) -> float | None:
    """The monthly rate where NPV is zero, by bisection. None when it isn't defined:
    no upfront cost, or savings that never cover it."""
    if cash_flows[0] >= 0 or sum(cash_flows) <= 0:
        return None
    low, high = -0.99, 10.0  # NPV falls as the rate rises, so the root is bracketed here
    for _ in range(200):
        mid = (low + high) / 2
        if npv(cash_flows, mid) > 0:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def payback_months(cash_flows: list[float], rate_per_month: float = 0.0) -> int | None:
    """First month in which the (discounted) running total reaches zero; None if never."""
    total = cash_flows[0]
    if total >= 0:
        return 0
    for t, cf in enumerate(cash_flows[1:], start=1):
        total += cf / (1 + rate_per_month) ** t
        if total >= 0:
            return t
    return None


def evaluate(upfront_cost: float, monthly_saving: float, months: int,
             monthly_running_cost: float = 0.0, discount_rate: float = DEFAULT_DISCOUNT_RATE) -> dict:
    if not 1 <= months <= MAX_MONTHS:
        raise ForecastRejected(f"Evaluate over 1 to {MAX_MONTHS} months; {months} was asked for.")
    if upfront_cost < 0 or monthly_running_cost < 0:
        raise ForecastRejected("Costs can't be negative.")
    if monthly_saving <= 0:
        raise ForecastRejected("The monthly saving must be positive.")
    if not 0 <= discount_rate <= 0.5:
        raise ForecastRejected("The discount rate must be between 0% and 50% a year.")

    net_monthly = monthly_saving - monthly_running_cost
    flows = [-upfront_cost] + [net_monthly] * months
    r = monthly_rate(discount_rate)
    irr_m = irr_monthly(flows)
    total_net = net_monthly * months
    annuity = npv([0.0] + [1.0] * months, r)  # present value of $1 a month for `months` months
    pv_costs = upfront_cost + monthly_running_cost * annuity
    return {
        "upfront_cost": round(upfront_cost, 2),
        "monthly_saving": round(monthly_saving, 2),
        "monthly_running_cost": round(monthly_running_cost, 2),
        "months": months,
        "discount_rate_per_year": discount_rate,
        "npv": round(npv(flows, r), 2),
        "irr_per_month": None if irr_m is None else round(irr_m, 6),
        "irr_per_year": None if irr_m is None else round((1 + irr_m) ** 12 - 1, 4),
        "payback_months": payback_months(flows),
        "discounted_payback_months": payback_months(flows, r),
        "roi": None if upfront_cost == 0 else round((total_net - upfront_cost) / upfront_cost, 4),
        "total_net_saving": round(total_net - upfront_cost, 2),
        "benefit_cost_ratio": None if pv_costs == 0 else round(monthly_saving * annuity / pv_costs, 2),
    }
