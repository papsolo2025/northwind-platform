"""Budgets (Lab 5, part b): budget vs actual by team, and a driver-based budget plan.

Budget vs actual compares each team's spend with the monthly budget in finops/budgets.yaml.
Spend with no owner tag has no budget, so it's reported as unbudgeted rather than hidden.

The budget plan is driver-based: expected orders x cost per 1,000 orders. Orders grow at
their historical rate unless a growth rate is given; cost per order stays at the latest
month's level unless a target is given. Comparing the plan with "trends continue" shows
what an efficiency target is worth.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from finops.assistant.forecast import MAX_MONTHS, RELIABLE_MONTHS, ForecastRejected, growth_rate, next_month

BUDGETS = Path(__file__).resolve().parents[1] / "budgets.yaml"
UNTAGGED = "untagged"


def load_budgets(path: Path = BUDGETS) -> dict:
    data = yaml.safe_load(path.read_text())
    if not data.get("monthly"):
        raise ForecastRejected(f"{path.name} has no monthly budgets.")
    return data


def status(actual: float, budget: float, at_risk_share: float) -> str:
    share = actual / budget
    if share > 1:
        return "over"
    if share >= at_risk_share:
        return "at risk"
    return "on track"


def compare(actuals: dict[str, float], budgets: dict) -> dict:
    """actuals: spend by owner for one month. Returns one row per team, plus what's unbudgeted."""
    at_risk = budgets.get("at_risk_share", 0.9)
    rows = []
    for team, budget in sorted(budgets["monthly"].items()):
        actual = actuals.get(team, 0.0)
        rows.append({
            "team": team,
            "budget": budget,
            "actual": actual,
            "variance": round(actual - budget, 2),
            "pct_of_budget": round(actual / budget * 100, 1),
            "status": status(actual, budget, at_risk),
        })
    no_budget = {t: v for t, v in actuals.items() if t not in budgets["monthly"] and t != UNTAGGED}
    total = sum(actuals.values())
    untagged = actuals.get(UNTAGGED, 0.0)
    return {
        "teams": rows,
        "over": [r["team"] for r in rows if r["status"] == "over"],
        "at_risk": [r["team"] for r in rows if r["status"] == "at risk"],
        "untagged_spend": untagged,
        "untagged_share_pct": round(untagged / total * 100, 1) if total else 0.0,
        "teams_without_budget": no_budget,
        "total_budget": sum(budgets["monthly"].values()),
        "total_spend": total,
    }


def plan(history: list[dict], months: int, order_growth: float | None = None,
         target_cost_per_1000: float | None = None) -> dict:
    """Driver-based budget for the next `months` months. Rates are per month (0.015 = 1.5%)."""
    if not 1 <= months <= MAX_MONTHS:
        raise ForecastRejected(f"Plan between 1 and {MAX_MONTHS} months ahead; {months} was asked for.")
    if order_growth is not None and not -0.5 <= order_growth <= 0.5:
        raise ForecastRejected("Order growth must be between -50% and +50% a month.")
    if target_cost_per_1000 is not None and target_cost_per_1000 <= 0:
        raise ForecastRejected("The target cost per 1,000 orders must be positive.")
    if len(history) < 2:
        raise ForecastRejected("A budget plan needs at least two months of history.")

    last = history[-1]
    latest_unit = last["spend"] / last["orders"] * 1000
    growth = order_growth if order_growth is not None else growth_rate(
        history[0]["orders"], last["orders"], len(history) - 1)
    unit = target_cost_per_1000 if target_cost_per_1000 is not None else latest_unit

    # The "do nothing" line uses the SAME orders as the plan, with cost per order still rising
    # at its historical rate, so the saving is purely about cost per order, not volume.
    unit_growth = growth_rate(history[0]["spend"] / history[0]["orders"] * 1000, latest_unit, len(history) - 1)
    rows = []
    for k in range(1, months + 1):
        orders = last["orders"] * (1 + growth) ** k
        rows.append({"month": next_month(last["charge_month"], k), "orders": round(orders),
                     "budget": round(orders * unit / 1000, 2),
                     "if_trends_continue": round(orders * latest_unit * (1 + unit_growth) ** k / 1000, 2)})
    total = round(sum(r["budget"] for r in rows), 2)
    trend_total = round(sum(r["if_trends_continue"] for r in rows), 2)
    return {
        "months": rows,
        "total": total,
        "order_growth_per_month": round(growth, 4),
        "order_growth_from": "given" if order_growth is not None else "history",
        "cost_per_1000_orders": round(unit, 2),
        "cost_per_1000_from": "target" if target_cost_per_1000 is not None else "latest month (held)",
        "latest_cost_per_1000_orders": round(latest_unit, 2),
        "trends_continue_total": trend_total,
        "saving_vs_trends": round(trend_total - total, 2),
        "indicative_only": months > RELIABLE_MONTHS or len(history) < RELIABLE_MONTHS,
    }
