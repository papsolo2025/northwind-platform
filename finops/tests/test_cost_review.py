"""The leadership cost review: one page from the other tools, with actions ranked by value."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant.server import build_server
from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_review_covers_every_section(tools):
    s = tools.cost_review()["summary"]
    for words in ("cost per 1,000 orders", "Budgets", "Ownership", "Biggest driver", "Incidents",
                  "Commitments", "AI (Bedrock)", "Top actions", "estimates to validate"):
        assert words in s


def test_actions_are_ranked_and_owned(tools):
    actions = tools.cost_review()["derived"]["actions"]
    values = [a["monthly_value"] for a in actions]
    assert values == sorted(values, reverse=True)
    assert all(a["owner"] for a in actions)
    kinds = {a["kind"] for a in actions}
    assert {"saving (estimate)", "waste", "incident"} <= kinds


def test_every_figure_traces_to_a_query(tools):
    results = tools.cost_review()["results"]
    sources = [r["source"] for r in results]
    assert len(sources) == len(set(sources))                     # each query listed once
    assert all(s.startswith("finops/sql/") and "#" in s for s in sources)


def test_cost_review_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            return await client.call_tool("cost_review", {})
    r = asyncio.run(run())
    assert not r.is_error and "Top actions" in r.content[0].text
