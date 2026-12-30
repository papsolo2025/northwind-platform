"""Lab 5 part c+: decision tree analysis for Savings Plan commitments."""
import asyncio

import pytest
from mcp import Client

from finops.assistant import decision
from finops.assistant.forecast import ForecastRejected
from finops.assistant.server import build_server
import json

from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_rollback_textbook_tree():
    # Choose between a launch (60%: +100, 40%: -50) and doing nothing (0): EMV 40 vs 0.
    tree = {"name": "launch?", "type": "decision", "children": [
        {"name": "launch", "type": "chance", "children": [
            {"name": "works", "probability": 0.6, "value": 100},
            {"name": "fails", "probability": 0.4, "value": -50}]},
        {"name": "wait", "value": 0}]}
    out = decision.rollback(tree)
    assert out["children"][0]["emv"] == pytest.approx(40)
    assert out["best"] == "launch" and out["emv"] == pytest.approx(40)


def test_rollback_nested_decision():
    inner = {"name": "then", "type": "decision", "children": [{"name": "a", "value": 5}, {"name": "b", "value": 9}]}
    tree = {"name": "root", "type": "chance", "children": [
        {"name": "x", "probability": 0.5, **inner}, {"name": "y", "probability": 0.5, "value": 1}]}
    assert decision.rollback(tree)["emv"] == pytest.approx(5)  # 0.5 x 9 + 0.5 x 1


def test_probabilities_must_add_up_to_one():
    bad = {"name": "c", "type": "chance", "children": [
        {"name": "a", "probability": 0.5, "value": 1}, {"name": "b", "probability": 0.4, "value": 1}]}
    with pytest.raises(ForecastRejected, match="add up to"):
        decision.rollback(bad)


def test_full_discount_when_usage_covers_the_commitment():
    assert decision.saving_per_hour(usage=120, commitment=100, discount=0.26) == pytest.approx(26)


def test_unused_commitment_is_waste():
    # Usage $60/h against a $100/h commitment costing $74/h: a $14/h loss.
    assert decision.saving_per_hour(usage=60, commitment=100, discount=0.26) == pytest.approx(-14)


def test_a_fall_is_likelier_over_three_years():
    s = decision.over_term(decision.DEFAULT_SCENARIOS, 3)
    fall = next(x for x in s if x["usage_change_pct"] < 0)
    assert fall["probability"] == pytest.approx(1 - 0.8 ** 3)
    assert sum(x["probability"] for x in s) == pytest.approx(1)
    assert decision.over_term(decision.DEFAULT_SCENARIOS, 1) == decision.DEFAULT_SCENARIOS


def test_break_even_drop():
    d = decision.commitment_tree(100)
    drops = {b["name"]: b["break_even_usage_drop"] for b in d["tree"]["children"]}
    assert drops["1-year plan at 75% of the floor"] == pytest.approx(1 - 0.75 * 0.74)
    assert drops["no commitment (stay on demand)"] is None


def test_risk_threshold_rules_out_a_painful_worst_case():
    # Only 1-year options (3-year discount barely better), and a steep fall: 100% has the best
    # EMV but loses money if usage falls, so with no loss allowed it is not recommended.
    sc = [{"name": "steady", "probability": 0.8, "usage_change_pct": 0},
          {"name": "falls", "probability": 0.2, "usage_change_pct": -30}]
    d = decision.commitment_tree(100, sc, three_year_discount=0.27)
    b = {x["name"]: x for x in d["tree"]["children"]}
    assert b["1-year plan at 100% of the floor"]["worst_case"] < 0
    assert b["1-year plan at 100% of the floor"]["emv"] > b["1-year plan at 75% of the floor"]["emv"]
    assert d["recommended"] != "1-year plan at 100% of the floor"
    allowed = decision.commitment_tree(100, sc, three_year_discount=0.27, max_monthly_loss=5000)
    assert allowed["recommended"] == allowed["best_emv"]


def test_no_commitment_is_always_zero_and_acceptable():
    d = decision.commitment_tree(100)
    none = d["tree"]["children"][0]
    assert none["emv"] == 0 and none["worst_case"] == 0 and none["within_risk_threshold"]


@pytest.mark.parametrize("kwargs", [
    {"scenarios": [{"name": "a", "probability": 0.5, "usage_change_pct": 0}]},
    {"scenarios": [{"name": "a", "probability": 1.0, "usage_change_pct": -150}]},
    {"one_year_discount": 1.2}, {"max_monthly_loss": -1},
])
def test_bad_inputs_are_refused(kwargs):
    with pytest.raises(ForecastRejected):
        decision.commitment_tree(100, **kwargs)


def test_northwind_commitment_decision(tools):
    a = tools.commitment_decision()
    d = a["derived"]
    assert a["results"][0]["source"].endswith("#g04_commitment_opportunity")
    assert len(d["tree"]["children"]) == 4 and d["recommended"]
    one_year = next(b for b in d["tree"]["children"] if b["name"] == "1-year plan at 75% of the floor")
    assert one_year["worst_case"] > 0  # 75% of the floor survives a 30% fall
    assert "inputs, not facts" in a["summary"] and "from the data" in a["summary"]


def test_new_tools_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            tree = await client.call_tool("commitment_decision", {"max_monthly_loss": 1000})
            outlook = await client.call_tool("year_end_outlook", {"period_months": 6})
            pareto = await client.call_tool("cost_pareto", {"by": "account"})
            bad = await client.call_tool("commitment_decision", {"scenarios": [
                {"name": "a", "probability": 0.5, "usage_change_pct": 0}]})
            return tree, outlook, pareto, bad
    tree, outlook, pareto, bad = asyncio.run(run())
    assert not tree.is_error and "Recommended:" in tree.content[0].text
    assert not outlook.is_error and "6 months" in outlook.content[0].text
    assert not pareto.is_error and "accounts" in pareto.content[0].text
    assert bad.is_error and "add up to" in bad.content[0].text
