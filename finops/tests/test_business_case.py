"""Lab 5c: NPV, IRR, payback and ROI match textbook results, edge cases say what they mean,
and savings named by a finding come from the data."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant.business_case import evaluate, irr_monthly, monthly_rate, npv, payback_months
from finops.assistant.forecast import ForecastRejected
from finops.assistant.server import build_server
from finops.assistant.tools import DataNotTrusted, FinOpsTools
from finops.common.athena import LocalRunner

ANNUITY = [-1000] + [100] * 12  # $1,000 upfront, $100 a month for 12 months


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_npv_at_zero_rate_is_the_plain_sum():
    assert npv(ANNUITY, 0.0) == pytest.approx(200)


def test_irr_textbook_one_period():
    assert irr_monthly([-1000, 1100]) == pytest.approx(0.10, abs=1e-9)


def test_irr_textbook_annuity():
    # 12 payments of 100 worth 1,000 today: the annuity factor is 10, at about 2.9229% a period
    r = irr_monthly(ANNUITY)
    assert r == pytest.approx(0.029229, abs=1e-5)
    assert npv(ANNUITY, r) == pytest.approx(0, abs=1e-6)


def test_monthly_rate_compounds_to_the_yearly_rate():
    assert (1 + monthly_rate(0.08)) ** 12 == pytest.approx(1.08)


def test_payback_plain_and_discounted():
    assert payback_months(ANNUITY) == 10
    assert payback_months(ANNUITY, 0.01) == 11  # discounting can only make payback later
    assert payback_months([-1000] + [10] * 12) is None


def test_no_upfront_cost_means_no_irr_and_no_roi():
    b = evaluate(0, 500, 12)
    assert b["irr_per_year"] is None and b["roi"] is None and b["payback_months"] == 0


def test_a_loss_is_reported_as_a_loss():
    b = evaluate(5000, 100, 12)
    assert b["npv"] < 0 and b["irr_per_year"] is None and b["payback_months"] is None and b["roi"] < 0


def test_running_costs_reduce_the_saving():
    assert evaluate(1000, 150, 12, monthly_running_cost=50)["npv"] == pytest.approx(evaluate(1000, 100, 12)["npv"])


@pytest.mark.parametrize("args", [(1000, 100, 0), (1000, 100, 61), (-1, 100, 12), (1000, 0, 12)])
def test_bad_inputs_are_refused(args):
    with pytest.raises(ForecastRejected):
        evaluate(*args)


def test_bad_discount_rate_is_refused():
    with pytest.raises(ForecastRejected):
        evaluate(1000, 100, 12, discount_rate=0.9)


def test_finding_saving_comes_from_the_data(tools):
    a = tools.evaluate_investment("nat_endpoint", upfront_cost=2000, months=24)
    query = a["results"][0]
    assert query["source"].endswith("#g19_nat_to_s3")
    assert a["derived"]["monthly_saving"] == pytest.approx(query["rows"][0]["avoidable_usd"])
    assert "from the data" in a["summary"] and "estimate to validate" in a["summary"]


def test_savings_plan_states_the_commitment_risk(tools):
    s = tools.evaluate_investment("savings_plan")["summary"]
    assert "commitment" in s and "IRR isn't meaningful" in s


def test_huge_irr_points_to_payback(tools):
    s = tools.evaluate_investment("schedule", upfront_cost=8000, months=12)["summary"]
    assert "over 1,000% a year" in s and "pays back in 1 month " in s


def test_finding_or_amount_not_both_and_known_names_only(tools):
    with pytest.raises(ForecastRejected):
        tools.evaluate_investment()
    with pytest.raises(ForecastRejected):
        tools.evaluate_investment("schedule", monthly_saving=100)
    with pytest.raises(ForecastRejected):
        tools.evaluate_investment("rightsizing")


def test_finding_refuses_untrusted_data(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    control[sorted(control)[0]]["billed_cost"] *= 1.10
    with pytest.raises(DataNotTrusted):
        FinOpsTools(LocalRunner(northwind_dir), control).evaluate_investment("schedule", upfront_cost=1000)


def test_business_case_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            ok = await client.call_tool("evaluate_investment", {"monthly_saving": 100, "upfront_cost": 1000,
                                                                "months": 12, "discount_rate_pct": 0})
            bad = await client.call_tool("evaluate_investment", {"finding": "rightsizing"})
            return ok, bad
    ok, bad = asyncio.run(run())
    assert not ok.is_error and "NPV $200" in ok.content[0].text and "pays back in 10 months" in ok.content[0].text
    assert bad.is_error and "Unknown finding" in bad.content[0].text
