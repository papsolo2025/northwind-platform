"""Lab 5e: control-chart anomalies become incidents someone will act on, with false alarms controlled."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant import anomaly
from finops.assistant.server import build_server
from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def day(d, cost=900.0, baseline=300.0, account="a-prod", service="EC2", sigmas=10.0):
    return {"sub_account_name": account, "service_name": service, "charge_date": d,
            "cost": cost, "baseline": baseline, "sigmas_above": sigmas}


UNIT = [{"orders": 1000, "cost_per_1000_orders": 100.0}, {"orders": 1010, "cost_per_1000_orders": 101.0}]
RULES = anomaly.load_rules()


def test_consecutive_days_are_one_incident():
    inc = anomaly.group([day("2026-11-18"), day("2026-11-19"), day("2026-11-25")])
    assert [(i["start"], i["end"], i["day_count"]) for i in inc] == [
        ("2026-11-18", "2026-11-19", 2), ("2026-11-25", "2026-11-25", 1)]
    assert inc[0]["excess_cost"] == 1200.0


def test_different_services_are_separate_incidents():
    assert len(anomaly.group([day("2026-11-18"), day("2026-11-18", service="RDS")])) == 2


def test_known_events_are_suppressed():
    rules = {**RULES, "suppress": [{"account": "a-prod", "service": "EC2", "from": "2026-11-17",
                                    "to": "2026-11-20", "reason": "load test, CHG-1"}]}
    out = anomaly.build_alerts([day("2026-11-18")], {}, UNIT, 90, rules)
    assert out["alerts"] == [] and out["suppressed"][0]["reason"] == "load test, CHG-1"


def test_routing_and_severity():
    out = anomaly.build_alerts([day("2026-11-18", cost=500, baseline=300)], {"a-prod": "checkout"}, UNIT, 90, RULES)
    assert out["alerts"][0]["route_to"] == "checkout" and out["alerts"][0]["severity"] == "medium"
    unowned = anomaly.build_alerts([day("2026-11-18")], {}, UNIT, 90, RULES)["alerts"][0]
    assert unowned["route_to"] == "finops-triage"


def test_demand_can_explain_a_small_rise():
    unit = [{"orders": 1000, "cost_per_1000_orders": 100.0}, {"orders": 1200, "cost_per_1000_orders": 100.0}]
    a = anomaly.build_alerts([day("2026-11-18", cost=330, baseline=300)], {}, unit, 90, RULES)["alerts"][0]
    assert a["demand_explains_it"] and "could explain" in a["explanation"]


def test_driver_check_and_team_checks_switch():
    low = anomaly.build_alerts([], {}, UNIT, 45.3, RULES)["driver_check"]
    assert not low["alert"] and low["team_checks"].startswith("off")
    rising = [{"orders": 1000, "cost_per_1000_orders": 100.0}, {"orders": 1000, "cost_per_1000_orders": 105.0}]
    high = anomaly.build_alerts([], {}, rising, 85, RULES)["driver_check"]
    assert high["alert"] and high["route_to"] == "finops-triage" and high["team_checks"] == "on"


def test_datadog_event_shape():
    a = anomaly.build_alerts([day("2026-11-18", cost=1500)], {"a-prod": "checkout"}, UNIT, 90, RULES)["alerts"][0]
    e = anomaly.to_datadog_event(a)  # $1,200 over normal: high severity, so an error event
    assert {"title", "text", "alert_type", "tags", "aggregation_key"} <= set(e)
    assert e["alert_type"] == "error" and "team:checkout" in e["tags"]


def test_northwind_finds_the_spike_and_nothing_else(tools):
    a = tools.anomaly_alerts(datadog=True)
    alerts = a["derived"]["alerts"]
    assert len(alerts) == 1
    x = alerts[0]
    assert (x["account"], x["start"], x["end"]) == ("checkout-prod", "2026-11-18", "2026-11-19")
    assert x["route_to"] == "checkout" and x["severity"] == "high" and not x["demand_explains_it"]
    dc = a["derived"]["driver_check"]
    assert dc["alert"] and dc["team_checks"].startswith("off")      # unit cost +2.9%, tags 45%
    assert a["derived"]["datadog_events"]["dry_run"] is True
    assert len(a["derived"]["datadog_events"]["events"]) == 1


def test_anomaly_alerts_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            return await client.call_tool("anomaly_alerts", {"datadog": True})
    r = asyncio.run(run())
    assert not r.is_error and "checkout-prod" in r.content[0].text and "dry_run" in r.content[0].text
