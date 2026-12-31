"""Lab 3: the FinOps assistant gives the tested answers, shows its SQL, and refuses untrusted data."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant.server import build_server
from finops.assistant.tools import DataNotTrusted, FinOpsTools
from finops.common.athena import LocalRunner

TOOL_NAMES = {
    "data_quality", "monthly_spend", "cost_by_team", "spend_by_cloud",
    "unit_cost", "tag_coverage", "savings_opportunities", "cost_anomalies",
    "describe_data", "run_query", "forecast_spend", "budget_vs_actual", "plan_budget",
    "evaluate_investment", "year_end_outlook", "cost_pareto", "commitment_decision",
    "commitment_utilization", "anomaly_alerts", "ai_spend",
    "cost_review",
}


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


@pytest.fixture(scope="module")
def broken_tools(northwind_dir):
    """Same data, but the control total for one month is wrong: the gate must fail."""
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    first = sorted(control)[0]
    control[first]["billed_cost"] *= 1.10
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_gate_passes_on_good_data(tools):
    gate = tools.data_quality()
    assert gate["passed"] and gate["passed_checks"] == gate["total_checks"] == 11


def test_every_answer_shows_its_sql_and_source(tools):
    for name in TOOL_NAMES - {"data_quality", "describe_data", "run_query", "evaluate_investment"}:
        answer = getattr(tools, name)()
        assert answer["summary"] and answer["data_quality"] == "passed 11 of 11 checks"
        for result in answer["results"]:
            code = [ln for ln in result["sql"].splitlines() if ln.strip() and not ln.lstrip().startswith("--")]
            assert code[0].lstrip().upper().startswith(("SELECT", "WITH"))  # read-only query
            assert result["source"].startswith("finops/sql/") and "#" in result["source"]


def test_tag_coverage_is_about_45_percent(tools):
    pct = tools.tag_coverage()["results"][0]["rows"][0]["pct_allocated"]
    assert 43 <= pct <= 47


def test_unit_cost_has_three_months_around_500(tools):
    rows = tools.unit_cost()["results"][0]["rows"]
    assert len(rows) == 3
    assert all(480 <= r["cost_per_1000_orders"] <= 550 for r in rows)


def test_savings_lists_three_positive_estimates(tools):
    answer = tools.savings_opportunities()
    assert "Three opportunities" in answer["summary"]
    assert "not results" in answer["summary"]


def test_anomalies_find_the_planted_spike(tools):
    rows = tools.cost_anomalies()["results"][0]["rows"]
    assert rows and rows[0]["sub_account_name"] == "checkout-prod"
    assert rows[0]["charge_date"] == "2026-11-18"


def test_monthly_spend_covers_both_clouds(tools):
    rows = tools.monthly_spend()["results"][0]["rows"]
    assert {"AWS", "Microsoft"} <= {r["provider_name"] for r in rows}


def test_refuses_when_data_fails_the_gate(broken_tools):
    assert not broken_tools.data_quality()["passed"]
    with pytest.raises(DataNotTrusted, match="billed total"):
        broken_tools.unit_cost()


def test_server_offers_only_read_only_tools(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            return (await client.list_tools()).tools
    listed = asyncio.run(run())
    assert {t.name for t in listed} == TOOL_NAMES
    assert all(t.annotations.read_only_hint for t in listed)


def test_server_answers_and_refuses_over_mcp(tools, broken_tools):
    async def call(t, name):
        async with Client(build_server(t)) as client:
            return await client.call_tool(name, {})
    good = asyncio.run(call(tools, "tag_coverage"))
    assert not good.is_error and "owner tag" in json.loads(good.content[0].text)["summary"]
    bad = asyncio.run(call(broken_tools, "tag_coverage"))
    assert bad.is_error and "quality checks" in bad.content[0].text


def test_open_query_works_and_is_guarded_over_mcp(tools):
    async def call(sql):
        async with Client(build_server(tools)) as client:
            return await client.call_tool("run_query", {"sql": sql})
    good = asyncio.run(call("SELECT COUNT(*) AS n FROM orders"))
    assert not good.is_error and json.loads(good.content[0].text)["results"][0]["rows"] == [{"n": 3}]
    bad = asyncio.run(call("DROP TABLE orders"))
    assert bad.is_error and "Only SELECT" in bad.content[0].text


class _BrokenRunner:
    """A runner whose AWS sign-in has expired."""

    def query(self, sql, timeout_s=0):
        from botocore.exceptions import NoCredentialsError
        raise NoCredentialsError()

    query_table = query


def test_expired_sign_in_gives_a_clear_message(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())

    async def call():
        async with Client(build_server(FinOpsTools(_BrokenRunner(), control))) as client:
            return await client.call_tool("data_quality", {})
    result = asyncio.run(call())
    assert result.is_error and "aws sso login" in result.content[0].text


def test_unexpected_errors_mask_account_numbers():
    from finops.assistant.server import explain_error
    message = explain_error(RuntimeError("denied for arn:aws:iam::123456789012:role/x"))
    assert "123456789012" not in message and "RuntimeError" in message
