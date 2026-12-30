"""Lab 5b: budget vs actual flags the right teams and reports untagged spend as unbudgeted;
the budget plan is driver-based, honest about its assumptions, and refuses bad inputs."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant.budget import compare, load_budgets, plan, status
from finops.assistant.forecast import ForecastRejected, project
from finops.assistant.server import build_server
from finops.assistant.tools import DataNotTrusted, FinOpsTools
from finops.common.athena import LocalRunner

SIMPLE = [  # orders +10% a month; cost per 1,000 orders 100 -> 120 (about +9.5% a month)
    {"charge_month": "2026-10", "spend": 100.0, "orders": 1000},
    {"charge_month": "2026-11", "spend": 120.0, "orders": 1100},
    {"charge_month": "2026-12", "spend": 145.2, "orders": 1210},
]
BUDGETS = {"at_risk_share": 0.9, "monthly": {"alpha": 100, "beta": 100, "gamma": 100}}


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


@pytest.mark.parametrize("actual,expected", [(101, "over"), (100, "at risk"), (90, "at risk"), (89.9, "on track")])
def test_status_thresholds(actual, expected):
    assert status(actual, 100, 0.9) == expected


def test_compare_reports_untagged_and_unknown_teams():
    c = compare({"alpha": 120, "beta": 95, "gamma": 50, "untagged": 200, "delta": 30}, BUDGETS)
    assert c["over"] == ["alpha"] and c["at_risk"] == ["beta"]
    assert c["teams"][0]["variance"] == 20 and c["teams"][0]["pct_of_budget"] == 120.0
    assert c["untagged_spend"] == 200 and c["untagged_share_pct"] == pytest.approx(200 / 495 * 100, abs=0.1)
    assert c["teams_without_budget"] == {"delta": 30}  # spends but has no budget: surfaced, not hidden


def test_budget_file_is_valid():
    b = load_budgets()
    assert b["currency"] == "USD" and 0 < b["at_risk_share"] < 1
    assert all(v > 0 for v in b["monthly"].values()) and "untagged" not in b["monthly"]


def test_plan_holds_unit_cost_by_default():
    p = plan(SIMPLE, 1)
    assert p["cost_per_1000_orders"] == pytest.approx(120.0) and p["cost_per_1000_from"] == "latest month (held)"
    assert p["months"][0]["budget"] == pytest.approx(1331 * 120 / 1000)


def test_plan_with_a_target_saves_against_trends():
    p = plan(SIMPLE, 2, target_cost_per_1000=100)
    assert p["cost_per_1000_from"] == "target"
    assert p["saving_vs_trends"] > 0 and p["total"] < p["trends_continue_total"]


def test_plan_compares_like_with_like_when_growth_is_given():
    # Same orders on both lines: with cost per order held, the saving is only the unit-cost trend.
    p = plan(SIMPLE, 1, order_growth=0.0)
    assert p["months"][0]["orders"] == 1210
    assert p["months"][0]["if_trends_continue"] == pytest.approx(1210 * 120 * (1.2 ** 0.5) / 1000, abs=0.01)  # rounded to cents


def test_default_plan_matches_the_forecast_low_end():
    assert plan(SIMPLE, 3)["total"] == pytest.approx(project(SIMPLE, 3)["total_low"], abs=0.05)


@pytest.mark.parametrize("kwargs", [{"months": 0}, {"months": 13}, {"months": 3, "order_growth": 0.9},
                                    {"months": 3, "target_cost_per_1000": 0}])
def test_bad_plan_inputs_are_refused(kwargs):
    with pytest.raises(ForecastRejected):
        plan(SIMPLE, **kwargs)


def test_northwind_budget_vs_actual(tools):
    a = tools.budget_vs_actual()
    d = a["derived"]
    assert d["month"] == "2026-11" and set(d["over"]) == {"checkout", "payments"}
    assert 54 <= d["untagged_share_pct"] <= 58 and "no owner tag" in a["summary"]
    assert a["results"][0]["source"].endswith("#spend_by_team")
    assert "Closest to its budget" in tools.budget_vs_actual("2026-09")["summary"]  # nobody over in September


def test_unknown_month_is_refused(tools):
    with pytest.raises(ForecastRejected):
        tools.budget_vs_actual("2025-01")


def test_budget_tools_refuse_untrusted_data(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    control[sorted(control)[0]]["billed_cost"] *= 1.10
    broken = FinOpsTools(LocalRunner(northwind_dir), control)
    with pytest.raises(DataNotTrusted):
        broken.budget_vs_actual()
    with pytest.raises(DataNotTrusted):
        broken.plan_budget()


def test_budget_tools_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            vs = await client.call_tool("budget_vs_actual", {})
            ok = await client.call_tool("plan_budget", {"months": 3, "target_cost_per_1000": 500})
            bad = await client.call_tool("plan_budget", {"months": 3, "order_growth_pct": 90})
            return vs, ok, bad
    vs, ok, bad = asyncio.run(run())
    assert not vs.is_error and "over budget" in vs.content[0].text
    assert not ok.is_error and "$500.00 per 1,000 orders (target)" in ok.content[0].text
    assert bad.is_error and "between -50% and +50%" in bad.content[0].text
