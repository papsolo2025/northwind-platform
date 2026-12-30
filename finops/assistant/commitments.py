"""Commitments (Lab 5d): how well the reservations and Savings Plans already bought are used.

Two views, both measured from the bill, never from the register's own claims:
- Utilization, per commitment: used / (used + unused). Unused is commitment paid for with
  nothing running on it, which is pure waste. The net saving is what the covered usage would
  have cost on demand, minus everything paid for the commitment, used or not.
- Coverage, per compute or database family: the share of on-demand-equivalent cost that a
  commitment covered. Low coverage on steady usage is a buying opportunity; high coverage on
  usage that is shrinking is a risk.

The register (finops/commitments.yaml) adds what the bill can't show: the term and end date,
so renewals are decided before a commitment lapses, not after.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

from finops.assistant.forecast import ForecastRejected

REGISTER = Path(__file__).resolve().parents[1] / "commitments.yaml"
UNDER_USED = 0.80          # below this utilization, a commitment needs action
RENEWAL_WINDOW_DAYS = 90   # decide renewals this far ahead


def load_register(path: Path = REGISTER) -> dict[str, dict]:
    data = yaml.safe_load(path.read_text()) or {}
    # The `simulate` block only plants the synthetic data; the assistant never uses it.
    return {c["id"]: {k: v for k, v in c.items() if k != "simulate"} for c in data.get("commitments", [])}


def analyse(rows: list[dict], register: dict[str, dict], as_of: date) -> dict:
    """rows: the commitment_utilization query. as_of: the last day in the data."""
    found, out = set(), []
    for r in rows:
        cid = r["commitment_discount_id"]
        found.add(cid)
        paid = r["used_cost"] + r["unused_cost"]
        if paid <= 0:
            raise ForecastRejected(f"Commitment {cid} has no cost in the latest month.")
        reg = register.get(cid)
        end = date.fromisoformat(reg["end"]) if reg else None
        days_left = (end - as_of).days if end else None
        utilization = r["used_cost"] / paid
        actions = []
        if utilization < UNDER_USED:
            actions.append("under-used: move matching workloads onto it, or exchange it if the terms allow; "
                           "don't renew at this size")
        if days_left is not None and days_left <= RENEWAL_WINDOW_DAYS:
            actions.append(f"renewal decision due: it ends {reg['end']}, in {days_left} days. Size any renewal "
                           "on today's steady usage, not the old commitment")
        if reg is None:
            actions.append("not in the commitment register: find its owner and add it")
        out.append({
            "id": cid,
            "type": reg["type"] if reg else "unknown",
            "provider": r["provider_name"],
            "service": r["service_name"],
            "account": r["sub_account_name"],
            "family": r["family"],
            "utilization_pct": round(utilization * 100, 1),
            "used_cost": r["used_cost"],
            "unused_cost": r["unused_cost"],
            "on_demand_equivalent": r["on_demand_equivalent"],
            "net_saving": round(r["on_demand_equivalent"] - paid, 2),
            "ends": reg["end"] if reg else None,
            "days_to_expiry": days_left,
            "actions": actions or ["healthy: no action"],
        })
    missing = sorted(set(register) - found)
    return {
        "commitments": out,
        "total_unused_cost": round(sum(c["unused_cost"] for c in out), 2),
        "total_net_saving": round(sum(c["net_saving"] for c in out), 2),
        "under_used": [c["id"] for c in out if c["utilization_pct"] < UNDER_USED * 100],
        "renewals_due": [c["id"] for c in out if c["days_to_expiry"] is not None
                         and c["days_to_expiry"] <= RENEWAL_WINDOW_DAYS],
        "in_register_but_not_billed": missing,
        "thresholds": {"under_used_below_pct": UNDER_USED * 100, "renewal_window_days": RENEWAL_WINDOW_DAYS},
    }
