"""Lab 5d: the enriched bill keeps every total, and commitments are measured from the bill."""
import json
from datetime import date

import pytest

from finops.assistant import commitments
from finops.assistant.forecast import ForecastRejected
from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner
from finops.generator.generate_northwind import split


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


ROW = {"BilledCost": 100.0, "EffectiveCost": 100.0, "ListCost": 100.0, "x_UsageType": "BoxUsage"}


def test_split_adds_up_to_exactly_the_row():
    parts = split({**ROW, "BilledCost": 10.0}, [(1 / 3, {}), (1 / 3, {}), (1 / 3, {})])
    assert sum(p["BilledCost"] for p in parts) == 10.0
    assert all(p["EffectiveCost"] == p["BilledCost"] for p in parts)


def test_enrichment_keeps_the_invoice_totals(northwind_dir):
    # The same billed totals as before families, commitments and Bedrock were added
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    assert [control[m]["billed_cost"] for m in sorted(control)] == [250180.63, 260005.96, 271544.43]


def rows(used, unused, od, cid="c1"):
    return [{"commitment_discount_id": cid, "provider_name": "AWS", "service_name": "RDS",
             "sub_account_name": "a", "family": "db.r6g", "used_cost": used, "unused_cost": unused,
             "on_demand_equivalent": od}]


REGISTER = {"c1": {"id": "c1", "type": "Reserved Instance", "end": "2027-05-31"}}


def test_utilization_and_net_saving():
    a = commitments.analyse(rows(70, 30, 110), REGISTER, date(2026, 11, 30))
    c = a["commitments"][0]
    assert c["utilization_pct"] == 70.0 and c["net_saving"] == 10.0   # 110 on demand - 100 paid
    assert a["under_used"] == ["c1"] and a["renewals_due"] == []


def test_an_under_used_commitment_can_lose_money():
    c = commitments.analyse(rows(40, 60, 60), REGISTER, date(2026, 11, 30))["commitments"][0]
    assert c["net_saving"] == -40.0


def test_renewal_window():
    reg = {"c1": {**REGISTER["c1"], "end": "2027-01-31"}}
    a = commitments.analyse(rows(99, 1, 150), reg, date(2026, 11, 30))
    assert a["renewals_due"] == ["c1"] and a["commitments"][0]["days_to_expiry"] == 62
    assert any("renewal decision due" in x for x in a["commitments"][0]["actions"])


def test_unregistered_and_unbilled_commitments_are_flagged():
    a = commitments.analyse(rows(99, 1, 150, cid="mystery"), REGISTER, date(2026, 11, 30))
    assert "not in the commitment register" in a["commitments"][0]["actions"][0]
    assert a["in_register_but_not_billed"] == ["c1"]


def test_no_cost_is_refused():
    with pytest.raises(ForecastRejected):
        commitments.analyse(rows(0, 0, 0), REGISTER, date(2026, 11, 30))


def test_register_hides_the_simulation_settings():
    assert all("simulate" not in c for c in commitments.load_register().values())


def test_northwind_commitments(tools):
    a = tools.commitment_utilization()
    d = a["derived"]
    by_id = {c["id"]: c for c in d["commitments"]}
    assert set(by_id) == set(commitments.load_register())        # every commitment is billed
    assert d["in_register_but_not_billed"] == []
    assert d["under_used"] == ["ri-rds-r6g-data"]                  # sized before a downsize
    assert d["renewals_due"] == ["azr-vm-dsv5-analytics"]          # ends 2027-01-31
    assert 66 <= by_id["ri-rds-r6g-data"]["utilization_pct"] <= 70
    assert d["total_unused_cost"] > 0
    coverage = a["results"][1]["rows"]
    ec2 = [r for r in coverage if r["service_name"] == "Amazon Elastic Compute Cloud"]
    assert {r["family"] for r in ec2} == {"m7g", "c7g", "r7g", "t3"}
    assert all(r["coverage_pct"] == 0 for r in ec2)                 # G04 still holds: no compute commitments


def test_compute_coverage_gap_is_unchanged(tools):
    # The original G04 finding: AWS compute is 0% covered, so the Savings Plan opportunity stands
    pct = tools._query("finops/sql/gap_queries.sql", "g04_commitment_coverage")["rows"][0]["pct_covered"]
    assert pct == 0
