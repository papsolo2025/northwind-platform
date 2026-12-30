"""FinOps for AI: what Amazon Bedrock costs, who uses it, and what model routing would save.

AI spend behaves differently from servers: it scales with tokens, not hours, and the biggest
lever is which model does the work. A large model for every request is like running every
workload on the biggest instance. So the analysis gives:

- spend by model and by team, with month-on-month growth and its share of the cloud bill;
- estimated tokens, from the cost and each model's price (finops/ai_models.yaml, modelled);
- AI cost per 1,000 orders, the same unit economics as the rest of the platform;
- the routing saving: if a share of large-model traffic is routine and moves to the small
  model, saving = large-model spend x that share x (1 - small price / large price).
"""
from __future__ import annotations

from pathlib import Path

import yaml

from finops.assistant.forecast import ForecastRejected

MODELS = Path(__file__).resolve().parents[1] / "ai_models.yaml"


def load_models(path: Path = MODELS) -> dict:
    return yaml.safe_load(path.read_text())


def analyse(rows: list[dict], orders_by_month: dict[str, float], total_by_month: dict[str, float],
            catalog: dict, routine_share: float | None = None) -> dict:
    if not rows:
        raise ForecastRejected("There is no Amazon Bedrock spend in the bill.")
    share = catalog["routing"]["routine_share_of_large"] if routine_share is None else routine_share
    if not 0 <= share <= 1:
        raise ForecastRejected("The routine share must be between 0 and 1.")
    models = catalog["models"]
    unknown = sorted({r["model"] for r in rows} - set(models))
    if unknown:
        raise ForecastRejected(f"No price for model(s) {', '.join(unknown)} in finops/ai_models.yaml.")

    months = sorted({r["charge_month"] for r in rows})
    latest, prev = months[-1], (months[-2] if len(months) > 1 else None)
    month_total = {m: sum(r["effective_cost"] for r in rows if r["charge_month"] == m) for m in months}
    now = [r for r in rows if r["charge_month"] == latest]

    by_model: dict[str, float] = {}
    by_team: dict[str, float] = {}
    for r in now:
        by_model[r["model"]] = by_model.get(r["model"], 0) + r["effective_cost"]
        by_team[r["owner"]] = by_team.get(r["owner"], 0) + r["effective_cost"]

    small = catalog["routing"]["small_model"]
    large = [m for m, v in models.items() if v["tier"] == "large"]
    large_spend = sum(by_model.get(m, 0) for m in large)
    saving = sum(by_model.get(m, 0) * share * (1 - models[small]["usd_per_1k_tokens"] / models[m]["usd_per_1k_tokens"])
                 for m in large)
    return {
        "month": latest,
        "spend": round(month_total[latest], 2),
        "growth_pct": round((month_total[latest] / month_total[prev] - 1) * 100, 1) if prev else None,
        "share_of_cloud_bill_pct": round(month_total[latest] / total_by_month[latest] * 100, 2),
        "per_1000_orders": round(month_total[latest] / orders_by_month[latest] * 1000, 2),
        "by_model": [{"model": m, "spend": round(v, 2), "tier": models[m]["tier"],
                      "est_million_tokens": round(v / models[m]["usd_per_1k_tokens"] / 1000, 1)}
                     for m, v in sorted(by_model.items(), key=lambda kv: -kv[1])],
        "by_team": [{"team": t, "spend": round(v, 2)} for t, v in sorted(by_team.items(), key=lambda kv: -kv[1])],
        "large_model_share_pct": round(large_spend / month_total[latest] * 100, 1),
        "routing": {"routine_share_of_large": share, "small_model": small,
                    "est_monthly_saving": round(saving, 2)},
    }
