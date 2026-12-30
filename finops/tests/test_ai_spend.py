"""FinOps for AI: Bedrock spend by model and team, tokens from prices, and the routing saving."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant import ai_spend as ai
from finops.assistant.forecast import ForecastRejected
from finops.assistant.server import build_server
from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner

CATALOG = {"models": {"big": {"tier": "large", "usd_per_1k_tokens": 0.01},
                      "small": {"tier": "small", "usd_per_1k_tokens": 0.002}},
           "routing": {"routine_share_of_large": 0.5, "small_model": "small"}}
ROWS = [{"charge_month": "2026-10", "owner": "a", "model": "big", "effective_cost": 100.0},
        {"charge_month": "2026-11", "owner": "a", "model": "big", "effective_cost": 100.0},
        {"charge_month": "2026-11", "owner": "b", "model": "small", "effective_cost": 10.0}]
ORDERS, TOTAL = {"2026-10": 1000, "2026-11": 1000}, {"2026-10": 1000.0, "2026-11": 1100.0}


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_routing_saving_and_tokens():
    a = ai.analyse(ROWS, ORDERS, TOTAL, CATALOG)
    assert a["spend"] == 110 and a["growth_pct"] == 10.0 and a["share_of_cloud_bill_pct"] == 10.0
    assert a["routing"]["est_monthly_saving"] == pytest.approx(100 * 0.5 * (1 - 0.2))   # $40
    big = next(m for m in a["by_model"] if m["model"] == "big")
    assert big["est_million_tokens"] == 10.0      # $100 / $0.01 per 1,000 tokens = 10M tokens


def test_routine_share_can_be_changed_and_is_checked():
    assert ai.analyse(ROWS, ORDERS, TOTAL, CATALOG, 0.0)["routing"]["est_monthly_saving"] == 0
    with pytest.raises(ForecastRejected):
        ai.analyse(ROWS, ORDERS, TOTAL, CATALOG, 1.5)


def test_unpriced_model_is_refused():
    rows = ROWS + [{"charge_month": "2026-11", "owner": "a", "model": "mystery", "effective_cost": 1.0}]
    with pytest.raises(ForecastRejected, match="mystery"):
        ai.analyse(rows, ORDERS, TOTAL, CATALOG)


def test_northwind_ai_spend(tools):
    a = tools.ai_spend()
    d = a["derived"]
    assert {m["model"] for m in d["by_model"]} == set(ai.load_models()["models"])
    assert 0 < d["share_of_cloud_bill_pct"] < 2 and d["routing"]["est_monthly_saving"] > 0
    assert "modelled" in a["summary"] and "assumption" in a["summary"]


def test_ai_spend_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            return await client.call_tool("ai_spend", {"routine_share_pct": 50})
    r = asyncio.run(run())
    assert not r.is_error and "50%" in r.content[0].text
