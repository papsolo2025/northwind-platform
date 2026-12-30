"""Budgets (Lab 5, parts b and c+): budget vs actual, a driver-based plan, and the year-end outlook.

Budget vs actual compares each team's spend with the monthly budget in finops/budgets.yaml.
Spend with no owner tag has no budget, so it's reported as unbudgeted rather than hidden.

The budget plan is driver-based: expected orders x cost per 1,000 orders. Orders grow at
their historical rate unless a growth rate is given; cost per order stays at the latest
month's level unless a target is given. Comparing the plan with "trends continue" shows
what an efficiency target is worth. A reserve can sit on top of the plan, as its own line:
in project terms the plan is the cost baseline, and baseline plus reserve is the budget.

The year-end outlook borrows earned-value terms from project management, adapted to a run cost:
- BAC (budget at completion): the monthly budget x the months in the budget period.
- AC (actual cost): what has been spent so far in the period.
- EAC (estimate at completion) = AC + months left x the average month so far: the pace to
  date continues. It's the same as PMP's "typical" EAC, BAC / CPI, with the budget to date
  as the planned value.
- VAC (variance at completion) = BAC - EAC: positive means under budget at year end.
- TCPI (to-complete performance index) = spend at the current pace for the months left /
  budget left. Above 1, the team must spend less than its current pace to finish on budget.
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


MAX_RESERVE = 0.20


def plan(history: list[dict], months: int, order_growth: float | None = None,
         target_cost_per_1000: float | None = None, reserve_share: float = 0.0) -> dict:
    """Driver-based budget for the next `months` months. Rates are per month (0.015 = 1.5%);
    reserve_share is a share of the plan (0.05 = 5%) kept as a separate line."""
    if not 1 <= months <= MAX_MONTHS:
        raise ForecastRejected(f"Plan between 1 and {MAX_MONTHS} months ahead; {months} was asked for.")
    if order_growth is not None and not -0.5 <= order_growth <= 0.5:
        raise ForecastRejected("Order growth must be between -50% and +50% a month.")
    if target_cost_per_1000 is not None and target_cost_per_1000 <= 0:
        raise ForecastRejected("The target cost per 1,000 orders must be positive.")
    if not 0 <= reserve_share <= MAX_RESERVE:
        raise ForecastRejected(f"The reserve must be between 0% and {MAX_RESERVE:.0%} of the plan.")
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
        "reserve_share": reserve_share,
        "reserve": round(total * reserve_share, 2),
        "budget_with_reserve": round(total * (1 + reserve_share), 2),
        "indicative_only": months > RELIABLE_MONTHS or len(history) < RELIABLE_MONTHS,
    }


def outlook(spend_by_month: dict[str, dict[str, float]], budgets: dict, period_months: int = 12) -> dict:
    """Year-end outlook per team. spend_by_month: {"2026-09": {"catalog": 10667.0, ...}, ...}.
    The budget period starts at the first month of data and runs `period_months` months."""
    months = sorted(spend_by_month)
    elapsed = len(months)
    if not elapsed:
        raise ForecastRejected("There is no spend data for an outlook.")
    if not elapsed <= period_months <= MAX_MONTHS:
        raise ForecastRejected(f"The budget period must be {elapsed} to {MAX_MONTHS} months "
                               f"({elapsed} month(s) of it have already passed).")
    left = period_months - elapsed
    rows = []
    for team, monthly_budget in sorted(budgets["monthly"].items()):
        ac = sum(spend_by_month[m].get(team, 0.0) for m in months)
        bac = monthly_budget * period_months
        pace = ac / elapsed
        eac = ac + pace * left
        budget_left = bac - ac
        rows.append({
            "team": team,
            "bac": round(bac, 2),
            "actual_to_date": round(ac, 2),
            "eac": round(eac, 2),
            "etc": round(eac - ac, 2),
            "vac": round(bac - eac, 2),
            # TCPI isn't defined once the budget is used up or the period is over
            "tcpi": round(pace * left / budget_left, 2) if left and budget_left > 0 else None,
            "required_monthly_spend": round(budget_left / left, 2) if left else None,
            "current_monthly_pace": round(pace, 2),
            "budget_used_up": budget_left <= 0,
        })
    untagged = sum(spend_by_month[m].get(UNTAGGED, 0.0) for m in months)
    total = {k: round(sum(r[k] for r in rows), 2) for k in ("bac", "actual_to_date", "eac", "vac")}
    return {
        "period": {"from": months[0], "to": next_month(months[0], period_months - 1),
                   "months": period_months, "elapsed": elapsed, "left": left},
        "teams": rows,
        "over_at_year_end": [r["team"] for r in rows if r["vac"] < 0],
        "total_budgeted_teams": total,
        "untagged_to_date": round(untagged, 2),
        "untagged_eac": round(untagged / elapsed * period_months, 2),
        "indicative_only": elapsed < RELIABLE_MONTHS,
    }
