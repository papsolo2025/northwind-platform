"""Lab 5a: the driver-based forecast does the right arithmetic, states its limits, and refuses
what it can't do honestly."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant.forecast import ForecastRejected, growth_rate, next_month, project
from finops.assistant.server import build_server
from finops.assistant.tools import DataNotTrusted, FinOpsTools
from finops.common.athena import LocalRunner

# Simple history with known answers: orders +10% a month, cost per 1,000 orders flat at $100.
SIMPLE = [
    {"charge_month": "2026-10", "spend": 100.0, "orders": 1000},
    {"charge_month": "2026-11", "spend": 110.0, "orders": 1100},
    {"charge_month": "2026-12", "spend": 121.0, "orders": 1210},
]


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_growth_rate_is_compound():
    assert growth_rate(100, 121, 2) == pytest.approx(0.10)


def test_months_roll_over_the_year():
    assert next_month("2026-11", 1) == "2026-12"
    assert next_month("2026-11", 2) == "2027-01"
    assert next_month("2026-12", 13) == "2028-01"


def test_flat_unit_cost_means_low_equals_high():
    f = project(SIMPLE, 2)
    assert f["order_growth_per_month"] == pytest.approx(0.10)
    assert f["unit_cost_growth_per_month"] == pytest.approx(0.0, abs=1e-9)
    assert [m["month"] for m in f["months"]] == ["2027-01", "2027-02"]
    assert f["months"][0]["low_unit_cost_held"] == pytest.approx(133.10)
    assert f["efficiency_gap"] == pytest.approx(0.0, abs=0.01)


def test_rising_unit_cost_opens_a_gap():
    history = [dict(r) for r in SIMPLE]
    history[-1]["spend"] = 145.2  # unit cost 100 -> 120 over two months
    f = project(history, 1)
    assert f["unit_cost_growth_per_month"] == pytest.approx(1.2 ** 0.5 - 1, abs=1e-4)  # rounded to 4 places
    assert f["months"][0]["high_trends_continue"] > f["months"][0]["low_unit_cost_held"]
    assert f["efficiency_gap"] > 0


def test_far_horizons_are_flagged_indicative():
    assert project(SIMPLE, 3)["indicative_only"] is False
    assert project(SIMPLE, 4)["indicative_only"] is True
    assert project(SIMPLE[:2], 1)["indicative_only"] is True  # less than 3 months of history


@pytest.mark.parametrize("months", [0, 13, -1])
def test_out_of_range_horizons_are_refused(months):
    with pytest.raises(ForecastRejected):
        project(SIMPLE, months)


def test_one_month_of_history_is_refused():
    with pytest.raises(ForecastRejected):
        project(SIMPLE[:1], 1)


def test_northwind_forecast_matches_its_drivers(tools):
    answer = tools.forecast_spend(3)
    forecast, (history,) = answer["derived"], answer["results"]  # derived figures kept apart from query results
    assert len(forecast["rows"]) == 3
    assert forecast["totals"]["total_low"] < forecast["totals"]["total_high"]
    # High end, month 1 = latest spend grown by the spend trend (orders trend x unit-cost trend)
    rows = history["rows"]
    spend_growth = (rows[-1]["spend"] / rows[0]["spend"]) ** 0.5 - 1
    assert forecast["rows"][0]["high_trends_continue"] == pytest.approx(rows[-1]["spend"] * (1 + spend_growth), rel=1e-6)
    assert "projection" in answer["summary"] and "not a result" in answer["summary"]
    assert "unit_cost" in history["source"] and history["sql"]


def test_forecast_refuses_untrusted_data(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    control[sorted(control)[0]]["billed_cost"] *= 1.10
    with pytest.raises(DataNotTrusted):
        FinOpsTools(LocalRunner(northwind_dir), control).forecast_spend(3)


def test_forecast_over_mcp_refuses_a_bad_horizon(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            ok = await client.call_tool("forecast_spend", {"months": 2})
            bad = await client.call_tool("forecast_spend", {"months": 24})
            return ok, bad
    ok, bad = asyncio.run(run())
    assert not ok.is_error and "Projected spend" in ok.content[0].text
    assert bad.is_error and "between 1 and 12" in bad.content[0].text
