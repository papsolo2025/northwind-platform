"""Decision tree analysis (Lab 5, part c+): which Savings Plan to buy, if any.

A Savings Plan is a bet on future usage: you commit to an hourly amount for one or three years
and pay it whether you use it or not. So it is modelled as a decision tree:

- a decision node: the commitment options (none, 1 year at 75% or 100% of the compute floor,
  3 years at 75% of the floor);
- a chance node under each option: usage over the term grows, stays the same or falls;
- an outcome on each branch: the monthly saving, which turns negative when usage falls far
  enough below the commitment that the unused part costs more than the discount saves.

Rolling the tree back gives each option's expected monetary value (EMV): the sum of
probability x outcome. EMV alone favours bets with a painful worst case, so the recommendation
is the option with the best EMV whose worst case stays within the risk threshold, the most the
company is willing to lose in a month.

The saving per hour, for usage U and commitment K (both in on-demand dollars an hour) at
discount d: min(U, K) - K x (1 - d). The first term is the on-demand cost the plan covers;
the second is what the plan costs. When U >= K it is simply K x d.
"""
from __future__ import annotations

from finops.assistant.forecast import ForecastRejected

HOURS_PER_MONTH = 720            # 24 x 30, as in finops/sql/gap_queries.sql#g04_commitment_opportunity
ONE_YEAR_DISCOUNT = 0.26         # the 1-year, no-upfront rate assumed in that query
THREE_YEAR_DISCOUNT = 0.40       # assumed; real rates vary by instance family and region
DEFAULT_SCENARIOS = [
    {"name": "usage grows", "probability": 0.3, "usage_change_pct": 20},
    {"name": "usage stays the same", "probability": 0.5, "usage_change_pct": 0},
    {"name": "usage falls", "probability": 0.2, "usage_change_pct": -30},
]


# ---------- a general decision tree ----------

def rollback(node: dict) -> dict:
    """Evaluate a tree, from the leaves back to the root. Returns a copy with an "emv" on
    every node, and the "best" choice on every decision node.

    A leaf has a "value". A chance node has "children" with a "probability" each (they must
    add up to 1). A decision node has "children" and takes the one with the highest EMV."""
    if "value" in node:
        return {**node, "emv": node["value"]}
    kind = node.get("type")
    children = [rollback(c) for c in node.get("children", [])]
    if not children:
        raise ForecastRejected(f"Node '{node.get('name', '?')}' has no branches.")
    if kind == "chance":
        total_p = sum(c["probability"] for c in children)
        if abs(total_p - 1) > 1e-6:
            raise ForecastRejected(f"The probabilities under '{node.get('name', '?')}' add up to "
                                   f"{total_p:.3f}, not 1.")
        emv = sum(c["probability"] * c["emv"] for c in children)
        return {**node, "children": children, "emv": emv}
    if kind == "decision":
        best = max(children, key=lambda c: c["emv"])
        return {**node, "children": children, "emv": best["emv"], "best": best["name"]}
    raise ForecastRejected(f"Unknown node type '{kind}'.")


# ---------- the Savings Plan tree ----------

def saving_per_hour(usage: float, commitment: float, discount: float) -> float:
    return min(usage, commitment) - commitment * (1 - discount)


def over_term(scenarios: list[dict], years: int) -> list[dict]:
    """Scenario probabilities are for one year. Over several years, a fall is more likely:
    if each year carries the same chance of one, the chance of at least one is 1 - (1 - p)^years.
    The other scenarios share what's left, in their original proportions."""
    p_fall = sum(s["probability"] for s in scenarios if s["usage_change_pct"] < 0)
    if years == 1 or p_fall in (0, 1):
        return [dict(s) for s in scenarios]
    p_fall_term = 1 - (1 - p_fall) ** years
    out = []
    for s in scenarios:
        share = p_fall_term / p_fall if s["usage_change_pct"] < 0 else (1 - p_fall_term) / (1 - p_fall)
        out.append({**s, "probability": s["probability"] * share})
    return out


def check_scenarios(scenarios: list[dict]) -> None:
    if not scenarios:
        raise ForecastRejected("Give at least one usage scenario.")
    for s in scenarios:
        if not 0 <= s["probability"] <= 1:
            raise ForecastRejected(f"The probability of '{s['name']}' must be between 0 and 1.")
        if not -100 <= s["usage_change_pct"] <= 200:
            raise ForecastRejected(f"The usage change for '{s['name']}' must be between -100% and +200%.")
    total = sum(s["probability"] for s in scenarios)
    if abs(total - 1) > 1e-6:
        raise ForecastRejected(f"The scenario probabilities add up to {total:.3f}, not 1.")


def options(one_year_discount: float, three_year_discount: float) -> list[dict]:
    return [
        {"name": "no commitment (stay on demand)", "share_of_floor": 0.0, "years": 0, "discount": 0.0},
        {"name": "1-year plan at 75% of the floor", "share_of_floor": 0.75, "years": 1, "discount": one_year_discount},
        {"name": "1-year plan at 100% of the floor", "share_of_floor": 1.0, "years": 1, "discount": one_year_discount},
        {"name": "3-year plan at 75% of the floor", "share_of_floor": 0.75, "years": 3, "discount": three_year_discount},
    ]


def commitment_tree(floor_per_hour: float, scenarios: list[dict] | None = None,
                    one_year_discount: float = ONE_YEAR_DISCOUNT,
                    three_year_discount: float = THREE_YEAR_DISCOUNT,
                    max_monthly_loss: float = 0.0) -> dict:
    """floor_per_hour: the lowest hourly on-demand compute spend (on-demand dollars an hour)."""
    scenarios = scenarios or DEFAULT_SCENARIOS
    check_scenarios(scenarios)
    if floor_per_hour <= 0:
        raise ForecastRejected("The compute floor must be positive.")
    for d in (one_year_discount, three_year_discount):
        if not 0 < d < 1:
            raise ForecastRejected("Discounts must be between 0% and 100%.")
    if max_monthly_loss < 0:
        raise ForecastRejected("The risk threshold is the most you'd lose in a month: zero or more.")

    branches = []
    for o in options(one_year_discount, three_year_discount):
        commit = floor_per_hour * o["share_of_floor"]
        children = []
        for s in over_term(scenarios, max(o["years"], 1)):
            usage = floor_per_hour * (1 + s["usage_change_pct"] / 100)
            monthly = saving_per_hour(usage, commit, o["discount"]) * HOURS_PER_MONTH
            children.append({"name": s["name"], "probability": round(s["probability"], 4),
                             "usage_per_hour": round(usage, 2), "value": round(monthly, 2)})
        branches.append({
            "name": o["name"], "type": "chance", "children": children,
            "commitment_per_hour": round(commit, 2), "term_months": o["years"] * 12,
            "discount": o["discount"],
            # how far usage can fall below the floor before this option loses money
            "break_even_usage_drop": None if commit == 0 else round(1 - o["share_of_floor"] * (1 - o["discount"]), 4),
        })
    tree = rollback({"name": "Which Savings Plan?", "type": "decision", "children": branches})

    for b in tree["children"]:
        b["worst_case"] = min(c["emv"] for c in b["children"])
        b["within_risk_threshold"] = b["worst_case"] >= -max_monthly_loss
        b["emv_over_term"] = round(b["emv"] * b["term_months"], 2) if b["term_months"] else 0.0
        b["emv"] = round(b["emv"], 2)
    acceptable = [b for b in tree["children"] if b["within_risk_threshold"]]
    recommended = max(acceptable, key=lambda b: b["emv"])  # "no commitment" is always acceptable
    return {
        "tree": tree,
        "best_emv": tree["best"],
        "recommended": recommended["name"],
        "max_monthly_loss": max_monthly_loss,
        "assumptions": {
            "floor_per_hour": round(floor_per_hour, 2),
            "hours_per_month": HOURS_PER_MONTH,
            "one_year_discount": one_year_discount,
            "three_year_discount": three_year_discount,
            "scenarios_per_year": scenarios,
        },
    }
