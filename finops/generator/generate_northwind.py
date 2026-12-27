"""Generate Northwind's synthetic bill in FOCUS format, with the case's gaps planted.

Output (in --out):
  northwind_focus_<YYYY-MM>.csv   one file per month, daily rows, FOCUS columns
  vpc_flow_summary.csv            where NAT gateway bytes go (as VPC Flow Logs would show)
  orders.csv                      monthly orders (the business driver)
  control_totals.json             expected totals, used by the quality check

Same config + same seed = identical files, so the numbers in the docs never drift.
"""
from __future__ import annotations

import argparse
import calendar
import json
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import yaml

PROD_WEEKEND_FACTOR = 0.85  # production traffic dips at weekends; non-prod should too, but doesn't (G10)


def build_accounts(teams: list[str]) -> list[dict]:
    """About 30 AWS accounts: prod and non-prod per team, plus shared, sandbox and orphan accounts."""
    accounts = []
    for t in teams:
        accounts.append({"name": f"{t}-prod", "team": t, "env": "prod", "weight": 3.0})
        accounts.append({"name": f"{t}-nonprod", "team": t, "env": "nonprod", "weight": 0.8})
    for name in ["log-archive", "security", "network-shared", "shared-services"]:
        accounts.append({"name": name, "team": "platform", "env": "shared", "weight": 0.8})
    accounts.append({"name": "data-lake", "team": "data", "env": "prod", "weight": 2.0})
    for i in range(1, 4):
        accounts.append({"name": f"sandbox-{i}", "team": None, "env": "sandbox", "weight": 0.3})
    accounts.append({"name": "dr-standby", "team": "platform", "env": "dr", "weight": 0.6})
    for i in range(1, 6):
        accounts.append({"name": f"orphan-{i}", "team": None, "env": "unknown", "weight": 0.25})
    return accounts


def month_days(ym: str) -> list[date]:
    y, m = map(int, ym.split("-"))
    return [date(y, m, d) for d in range(1, calendar.monthrange(y, m)[1] + 1)]


def add_months(ym: str, n: int) -> str:
    y, m = map(int, ym.split("-"))
    m += n
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}"


def day_factor(env: str, d: date, nonprod_weekend_ratio: float) -> float:
    weekend = d.weekday() >= 5
    if not weekend:
        return 1.0
    return nonprod_weekend_ratio if env in ("nonprod", "sandbox") else PROD_WEEKEND_FACTOR


def generate(cfg: dict) -> tuple[pd.DataFrame, dict]:
    rng = random.Random(cfg["seed"])
    gaps = cfg["gaps"]
    accounts = build_accounts(cfg["teams"])
    total_weight = sum(a["weight"] for a in accounts)
    # Accounts with no team can never carry an owner tag, so raise the tagging chance elsewhere
    # to land the overall tagged share on the G01 target.
    owned_share = sum(a["weight"] for a in accounts if a["team"]) / total_weight
    aws_share = 1 - cfg["azure"]["share_of_total"]
    owned_cost_share = owned_share * aws_share + cfg["azure"]["share_of_total"]
    tag_probability = min(1.0, gaps["G01_tagged_share"] / owned_cost_share)
    mix_total = sum(s["share"] for s in cfg["service_mix"])
    rows, control = [], {}
    spike = cfg.get("spike")
    # Lab 15: fixes teams made (the savings ledger's rows). From its start date, the account's
    # service costs that much less a month, so the ledger's verification has a real step to find.
    savings = {(e["account"], e["service"]): e for e in cfg.get("savings_events") or []}

    for mi in range(cfg["months"]):
        ym = add_months(cfg["start_month"], mi)
        days = month_days(ym)
        month_total = cfg["spend"]["first_month_usd"] * (1 + cfg["spend"]["monthly_growth"]) ** mi
        aws_total = month_total * (1 - cfg["azure"]["share_of_total"])
        azure_total = month_total - aws_total

        def emit(provider, account_name, account_id, team, env, svc, category, usage_type, base_daily):
            # Spread the account-service budget over the days, honouring the weekend pattern
            factors = [day_factor(env, d, gaps["G10_nonprod_weekend_ratio"]) for d in days]
            norm = len(days) / sum(factors)
            for d, f in zip(days, factors):
                cost = base_daily * f * norm * rng.uniform(0.93, 1.07)
                if spike and account_name == spike["account"] and svc == spike["service"]:
                    start = date.fromisoformat(spike["start"])
                    if start <= d < start + timedelta(days=spike["days"]):
                        cost *= spike["multiplier"]
                fix = savings.get((account_name, svc))
                if fix and d >= date.fromisoformat(fix["start"]):
                    cost *= max(0.0, 1 - fix["monthly_saving_usd"] / (base_daily * len(days)))
                tagged = rng.random() < tag_probability
                tags = {"environment": env}
                if tagged and team:
                    tags["owner"] = team
                rows.append({
                    "BillingAccountId": cfg["billing_account_id"],
                    "ProviderName": provider,
                    "SubAccountId": account_id,
                    "SubAccountName": account_name,
                    "ServiceName": svc,
                    "ServiceCategory": category,
                    "ChargeCategory": "Usage",
                    "PricingCategory": "Standard",          # G04: everything on-demand
                    "CommitmentDiscountId": "",
                    "ChargePeriodStart": f"{d.isoformat()} 00:00:00",
                    "ChargePeriodEnd": f"{(d + timedelta(days=1)).isoformat()} 00:00:00",
                    "BilledCost": round(cost, 6),
                    "EffectiveCost": round(cost, 6),          # no commitments, so billed = effective
                    "ListCost": round(cost, 6),
                    "BillingCurrency": "USD",
                    "RegionId": "us-west-2" if provider == "AWS" else "canadacentral",
                    "x_UsageType": usage_type,
                    "Tags": json.dumps(tags, sort_keys=True),
                })

        for ai, a in enumerate(accounts):
            acct_share = a["weight"] / total_weight
            for s in cfg["service_mix"]:
                monthly = aws_total * acct_share * s["share"] / mix_total
                emit("AWS", a["name"], f"2000000000{ai:02d}", a["team"], a["env"],
                     s["service"], s["category"], s["usage_type"], monthly / len(days))

        subs = cfg["azure"]["subscriptions"]
        for si, sub in enumerate(subs):
            env = "prod" if sub.endswith("prod") else ("nonprod" if sub.endswith("dev") else "shared")
            for s in cfg["azure"]["services"]:
                monthly = azure_total / len(subs) * s["share"]
                emit("Microsoft", sub, f"sub-0000-{si}", "data", env, s["service"], s["category"], "", monthly / len(days))

        month_rows = [r for r in rows if r["ChargePeriodStart"].startswith(ym)]
        control[ym] = {
            "rows": len(month_rows),
            "billed_cost": round(sum(r["BilledCost"] for r in month_rows), 2),
            "orders": round(cfg["orders"]["first_month"] * (1 + cfg["orders"]["monthly_growth"]) ** mi),
        }

    return pd.DataFrame(rows), control


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="finops/generator/northwind_config.yaml")
    ap.add_argument("--out", default="data/northwind")
    ap.add_argument("--savings", help="Lab 15: YAML of fixes to apply (finops/engagement/savings_events.yaml)")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text())
    if args.savings:
        cfg["savings_events"] = yaml.safe_load(Path(args.savings).read_text())["savings_events"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    df, control = generate(cfg)
    for ym in control:
        part = df[df["ChargePeriodStart"].str.startswith(ym)]
        part.to_csv(out / f"northwind_focus_{ym}.csv", index=False)

    nat = cfg["gaps"]["G19_nat_destination_share"]
    pd.DataFrame([{"destination": k, "share_of_nat_bytes": v} for k, v in nat.items()]).to_csv(out / "vpc_flow_summary.csv", index=False)
    pd.DataFrame([{"month": ym, "orders": c["orders"]} for ym, c in control.items()]).to_csv(out / "orders.csv", index=False)
    (out / "control_totals.json").write_text(json.dumps(control, indent=2))

    for ym, c in control.items():
        print(f"{ym}: {c['rows']:>6} rows  billed ${c['billed_cost']:>12,.2f}  orders {c['orders']:,}")


if __name__ == "__main__":
    main()
