"""Lab 5 part c+: year-end outlook (EAC, VAC, TCPI), reserves, benefit-cost ratio and Pareto."""
import pytest

from finops.assistant import budget, business_case
from finops.assistant.forecast import ForecastRejected
import json

from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)

BUDGETS = {"monthly": {"a": 100, "b": 100}}
SPEND = {"2026-09": {"a": 110, "b": 80, "untagged": 50},
         "2026-10": {"a": 110, "b": 80, "untagged": 50},
         "2026-11": {"a": 110, "b": 80, "untagged": 50}}


def test_outlook_eac_vac_tcpi():
    o = budget.outlook(SPEND, BUDGETS, 12)
    a, b = o["teams"]
    assert a["bac"] == 1200 and a["actual_to_date"] == 330 and a["eac"] == 1320 and a["vac"] == -120
    assert a["tcpi"] == pytest.approx(round(110 * 9 / 870, 2))  # above 1: must slow down
    assert a["required_monthly_spend"] == pytest.approx(round(870 / 9, 2))
    assert b["vac"] == 240 and b["tcpi"] < 1
    assert o["over_at_year_end"] == ["a"] and o["untagged_eac"] == 600
    assert o["period"] == {"from": "2026-09", "to": "2027-08", "months": 12, "elapsed": 3, "left": 9}


def test_outlook_at_the_end_of_the_period_has_no_tcpi():
    o = budget.outlook(SPEND, BUDGETS, 3)
    assert all(t["tcpi"] is None and t["etc"] == 0 for t in o["teams"])


@pytest.mark.parametrize("months", [2, 13])
def test_outlook_period_must_fit(months):
    with pytest.raises(ForecastRejected):
        budget.outlook(SPEND, BUDGETS, months)


def test_reserve_is_a_separate_line():
    history = [{"charge_month": "2026-09", "spend": 250000, "orders": 500000},
               {"charge_month": "2026-10", "spend": 260000, "orders": 507500}]
    p = budget.plan(history, 3, reserve_share=0.10)
    assert p["reserve"] == pytest.approx(p["total"] * 0.10, abs=0.01)
    assert p["budget_with_reserve"] == pytest.approx(p["total"] + p["reserve"], abs=0.01)
    with pytest.raises(ForecastRejected, match="reserve"):
        budget.plan(history, 3, reserve_share=0.5)


def test_benefit_cost_ratio():
    b = business_case.evaluate(1000, 100, 12, discount_rate=0.0)
    assert b["benefit_cost_ratio"] == pytest.approx(1.2)  # $1,200 of savings for $1,000 of cost
    assert business_case.evaluate(0, 100, 12)["benefit_cost_ratio"] is None  # nothing to divide by


def test_northwind_year_end_outlook(tools):
    a = tools.year_end_outlook()
    d = a["derived"]
    assert {t["team"] for t in d["teams"]} == set(budget.load_budgets()["monthly"])
    assert d["untagged_eac"] > 0 and "not a forecast" in a["summary"]
    for t in d["teams"]:
        assert t["vac"] == pytest.approx(t["bac"] - t["eac"], abs=0.02)


def test_northwind_pareto(tools):
    for by in ("service", "account"):
        a = tools.cost_pareto(by)
        rows = a["results"][0]["rows"]
        assert rows[-1]["cumulative_pct"] == pytest.approx(100, abs=0.2)
        assert [r["cost"] for r in rows] == sorted((r["cost"] for r in rows), reverse=True)
        assert rows[a["derived"]["items_to_80_pct"] - 1]["cumulative_pct"] >= 80
    with pytest.raises(ForecastRejected):
        tools.cost_pareto("region")
