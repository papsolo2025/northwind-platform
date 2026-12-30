"""Lab 5 (forecast by team and product): the same driver method for each group, honest about tagging."""
import asyncio
import json

import pytest
from mcp import Client

from finops.assistant.forecast import ForecastRejected, project, project_by
from finops.assistant.server import build_server
from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner

UNIT = [{"charge_month": "2026-10", "orders": 1000}, {"charge_month": "2026-11", "orders": 1100}]


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def spend(rows):
    return [{"charge_month": m, "owner": o, "effective_cost": c} for m, o, c in rows]


def test_each_group_matches_a_single_projection():
    f = project_by(spend([("2026-10", "a", 100), ("2026-11", "a", 120)]), "owner", UNIT, 3)
    p = project([{"charge_month": "2026-10", "spend": 100, "orders": 1000},
                 {"charge_month": "2026-11", "spend": 120, "orders": 1100}], 3)
    g = f["groups"][0]
    assert (g["low"], g["high"]) == (p["total_low"], p["total_high"])


def test_falling_unit_cost_still_gives_low_below_high():
    g = project_by(spend([("2026-10", "a", 120), ("2026-11", "a", 100)]), "owner", UNIT, 3)["groups"][0]
    assert g["unit_cost_growth_per_month"] < 0 and g["low"] <= g["high"]


def test_groups_without_enough_history_are_listed_not_guessed():
    f = project_by(spend([("2026-10", "a", 100), ("2026-11", "a", 120), ("2026-11", "new", 50)]), "owner", UNIT, 3)
    assert [g["owner"] for g in f["groups"]] == ["a"] and f["skipped"] == ["new"]


def test_northwind_by_team_and_product(tools):
    for by, key in (("team", "owner"), ("product", "product")):
        a = tools.forecast_spend(3, by)
        groups = a["derived"]["groups"]
        assert "untagged" in {g[key] for g in groups}
        assert a["derived"]["total_low"] == pytest.approx(sum(g["low"] for g in groups), abs=0.05)
        assert "owner tag" in a["summary"] and a["derived"]["tag_coverage_pct"] < 50
    products = {g["product"] for g in tools.forecast_spend(3, "product")["derived"]["groups"]}
    assert {"web-store", "mobile-app", "marketing-site", "shared"} <= products


def test_unknown_grouping_is_refused(tools):
    with pytest.raises(ForecastRejected):
        tools.forecast_spend(3, "region")


def test_forecast_by_team_over_mcp(tools):
    async def run():
        async with Client(build_server(tools)) as client:
            return await client.call_tool("forecast_spend", {"months": 3, "by": "team"})
    r = asyncio.run(run())
    assert not r.is_error and "checkout" in r.content[0].text
