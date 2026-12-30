"""Anomaly alerts (Lab 5, part e): from flagged days to incidents someone will act on.

The control chart (finops/sql/05_anomaly.sql#control_chart) flags days outside the control
limits. This module turns those days into alerts, applying the false-alarm controls in
finops/anomaly_rules.yaml:

- consecutive flagged days for the same account and service become one incident;
- known events (planned load tests, launches) are suppressed, and every rule has an end date;
- each incident goes to the team that owns the account's cost, or to FinOps triage if no one does;
- each incident says whether demand explains it, using orders, the business driver. Orders are
  monthly, so the check is coarse: a spike no more than twice the month's order growth could be
  demand; anything bigger isn't;
- an organization-wide driver check flags cost per 1,000 orders rising faster than allowed.
  Team-level driver checks stay off until tag coverage is high enough for team totals to mean
  something.

Alerts can be formatted as Datadog events. Nothing is sent from here: the payloads are returned
for a pipeline to post, so the assistant stays read-only.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import yaml

RULES = Path(__file__).resolve().parents[1] / "anomaly_rules.yaml"


def load_rules(path: Path = RULES) -> dict:
    return yaml.safe_load(path.read_text())


def group(days: list[dict]) -> list[dict]:
    """Merge flagged days for the same account and service that are no more than a day apart."""
    incidents: list[dict] = []
    for d in sorted(days, key=lambda r: (r["sub_account_name"], r["service_name"], r["charge_date"])):
        day = date.fromisoformat(d["charge_date"])
        last = incidents[-1] if incidents else None
        if (last and last["account"] == d["sub_account_name"] and last["service"] == d["service_name"]
                and day - date.fromisoformat(last["end"]) <= timedelta(days=1)):
            last["end"] = d["charge_date"]
            last["days"].append(d)
        else:
            incidents.append({"account": d["sub_account_name"], "service": d["service_name"],
                              "start": d["charge_date"], "end": d["charge_date"], "days": [d]})
    for i in incidents:
        i["excess_cost"] = round(sum(d["cost"] - d["baseline"] for d in i["days"]), 2)
        peak = max(i["days"], key=lambda d: d["cost"])
        i["peak_cost"], i["baseline"] = peak["cost"], peak["baseline"]
        i["peak_pct_above"] = round((peak["cost"] / peak["baseline"] - 1) * 100, 0)
        i["max_sigmas"] = max(d["sigmas_above"] for d in i["days"])
        i["day_count"] = len(i["days"])
        del i["days"]
    return sorted(incidents, key=lambda i: (i["start"], i["account"]))


def suppressed_by(incident: dict, rules: list[dict]) -> dict | None:
    for r in rules or []:
        if (r["account"] == incident["account"] and r["service"] == incident["service"]
                and r["from"] <= incident["start"] and incident["end"] <= r["to"]):
            return r
    return None


def unit_cost_growth(unit_rows: list[dict]) -> tuple[float, float]:
    """Latest month-on-month growth of orders and of cost per 1,000 orders, in percent."""
    prev, last = unit_rows[-2], unit_rows[-1]
    orders = (last["orders"] / prev["orders"] - 1) * 100
    unit = (last["cost_per_1000_orders"] / prev["cost_per_1000_orders"] - 1) * 100
    return round(orders, 1), round(unit, 1)


def build_alerts(days: list[dict], owners: dict[str, str], unit_rows: list[dict],
                 tag_coverage_pct: float, rules: dict) -> dict:
    orders_growth, unit_growth = unit_cost_growth(unit_rows)
    unowned = rules["routing"]["unowned"]
    alerts, suppressed = [], []
    incidents = (group(days) if rules.get("group_consecutive_days", True)
                 else [g for d in days for g in group([d])])
    for i in incidents:
        rule = suppressed_by(i, rules.get("suppress"))
        if rule:
            suppressed.append({**i, "reason": rule["reason"]})
            continue
        i["route_to"] = owners.get(i["account"], unowned)
        i["severity"] = "high" if i["excess_cost"] >= rules["high_severity_dollars"] else "medium"
        i["demand_explains_it"] = i["peak_pct_above"] <= max(orders_growth, 0) * 2
        i["explanation"] = (
            f"{i['service']} in {i['account']} ran {i['peak_pct_above']:.0f}% above its usual "
            f"${i['baseline']:,.0f} a day ({i['max_sigmas']} standard deviations), costing "
            f"${i['excess_cost']:,.0f} more over {i['day_count']} day(s). Orders grew "
            f"{orders_growth:+.1f}% this month, so "
            + ("demand could explain it." if i["demand_explains_it"] else "demand doesn't explain it.")
        )
        alerts.append(i)

    driver = rules["driver"]
    org_alert = unit_growth > driver["max_unit_cost_growth_pct"]
    team_checks_on = tag_coverage_pct >= driver["team_checks_min_tag_coverage_pct"]
    return {
        "alerts": alerts,
        "suppressed": suppressed,
        "driver_check": {
            "orders_growth_pct": orders_growth,
            "unit_cost_growth_pct": unit_growth,
            "limit_pct": driver["max_unit_cost_growth_pct"],
            "alert": org_alert,
            "route_to": unowned if org_alert else None,
            "team_checks": "on" if team_checks_on else (
                f"off: tag coverage is {tag_coverage_pct}%, below {driver['team_checks_min_tag_coverage_pct']}%, "
                "so a team's monthly change would mostly measure tagging, not usage"),
        },
    }


def to_datadog_event(alert: dict) -> dict:
    """A Datadog Events API payload for one alert. Returned, never sent, from the assistant."""
    return {
        "title": f"[FinOps] {alert['service']} cost spike in {alert['account']}",
        "text": alert["explanation"],
        "alert_type": "error" if alert["severity"] == "high" else "warning",
        "priority": "normal",
        "source_type_name": "finops",
        "aggregation_key": f"finops-{alert['account']}-{alert['service']}-{alert['start']}",
        "tags": [f"team:{alert['route_to']}", f"account:{alert['account']}",
                 f"severity:{alert['severity']}", "source:northwind-finops"],
    }
