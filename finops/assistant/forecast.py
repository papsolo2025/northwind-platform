"""Driver-based spend forecast (Lab 5a): spend = orders x cost per 1,000 orders.

Projecting the two parts separately says *why* spend moves: the business growing (orders)
or efficiency changing (cost per order). Two scenarios make the range:

- trends continue: orders keep their growth rate and cost per order keeps rising at its
  rate (the high end)
- unit cost held: orders keep growing, but cost per order stays at the latest month's
  level (the low end)

The gap between them is what the efficiency trend costs if nothing changes.

Growth rates are compound monthly rates from the first to the last month of history.
With only a few months of history there is no seasonality in this, so the further ahead,
the less it can be trusted; the caller is told when that applies.
"""
from __future__ import annotations

MAX_MONTHS = 12
RELIABLE_MONTHS = 3  # beyond this, with 3 months of history, a projection is indicative only


class ForecastRejected(ValueError):
    """Raised when a forecast can't be made honestly: the caller is told why."""


def growth_rate(first: float, last: float, periods: int) -> float:
    """Compound growth per period: first x (1 + rate) ** periods == last."""
    if first <= 0 or periods < 1:
        raise ForecastRejected("Growth needs a positive starting value and at least two months of history.")
    return (last / first) ** (1 / periods) - 1


def next_month(month: str, k: int) -> str:
    """'2026-11', 2 -> '2027-01'."""
    year, mon = (int(x) for x in month.split("-"))
    index = year * 12 + (mon - 1) + k
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def project(history: list[dict], months: int) -> dict:
    """history: rows of charge_month, spend, orders (oldest first). Returns the projection."""
    if not 1 <= months <= MAX_MONTHS:
        raise ForecastRejected(f"Forecast between 1 and {MAX_MONTHS} months ahead; {months} was asked for.")
    if len(history) < 2:
        raise ForecastRejected("A forecast needs at least two months of history.")

    first, last = history[0], history[-1]
    periods = len(history) - 1
    unit_first = first["spend"] / first["orders"] * 1000
    unit_last = last["spend"] / last["orders"] * 1000
    order_growth = growth_rate(first["orders"], last["orders"], periods)
    unit_growth = growth_rate(unit_first, unit_last, periods)

    rows = []
    for k in range(1, months + 1):
        orders = last["orders"] * (1 + order_growth) ** k
        trend_unit = unit_last * (1 + unit_growth) ** k
        rows.append({
            "month": next_month(last["charge_month"], k),
            "orders": round(orders),
            "low_unit_cost_held": round(orders * unit_last / 1000, 2),
            "high_trends_continue": round(orders * trend_unit / 1000, 2),
            "cost_per_1000_orders_if_trend": round(trend_unit, 2),
        })

    low = round(sum(r["low_unit_cost_held"] for r in rows), 2)
    high = round(sum(r["high_trends_continue"] for r in rows), 2)
    return {
        "history_months": len(history),
        "from_month": last["charge_month"],
        "order_growth_per_month": round(order_growth, 4),
        "unit_cost_growth_per_month": round(unit_growth, 4),
        "latest_cost_per_1000_orders": round(unit_last, 2),
        "months": rows,
        "total_low": low,
        "total_high": high,
        "efficiency_gap": round(high - low, 2),
        "indicative_only": months > RELIABLE_MONTHS or len(history) < RELIABLE_MONTHS,
    }


def project_by(spend_rows: list[dict], key: str, unit_rows: list[dict], months: int) -> dict:
    """The same driver-based projection for each team or product. spend_rows: charge_month,
    <key>, effective_cost. unit_rows: the unit_cost query (charge_month, orders). Every group
    shares the company's orders, its business driver; each has its own cost per 1,000 orders.
    When a group's cost per order is falling, "trends continue" is the low end, so each range
    is reported as low and high whichever way it runs."""
    orders = {r["charge_month"]: r["orders"] for r in unit_rows}
    groups: dict[str, list[dict]] = {}
    for r in spend_rows:
        groups.setdefault(r[key], []).append(
            {"charge_month": r["charge_month"], "spend": r["effective_cost"], "orders": orders[r["charge_month"]]})
    out = []
    for name, history in sorted(groups.items()):
        history.sort(key=lambda h: h["charge_month"])
        if len(history) < 2 or any(h["spend"] <= 0 for h in history):
            continue  # too little history to project: left out, and listed below
        p = project(history, months)
        out.append({
            key: name,
            "low": min(p["total_low"], p["total_high"]),
            "high": max(p["total_low"], p["total_high"]),
            "latest_month_spend": history[-1]["spend"],
            "cost_per_1000_orders": p["latest_cost_per_1000_orders"],
            "unit_cost_growth_per_month": p["unit_cost_growth_per_month"],
            "indicative_only": p["indicative_only"],
        })
    skipped = sorted(set(groups) - {g[key] for g in out})
    return {"groups": out, "skipped": skipped,
            "total_low": round(sum(g["low"] for g in out), 2),
            "total_high": round(sum(g["high"] for g in out), 2)}
