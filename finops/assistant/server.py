"""Northwind FinOps assistant: an MCP server that answers cost questions from checked data.

An AI client (Claude Desktop, an IDE, or any MCP client) connects to this server and calls its
tools. Every tool is read-only, runs SQL kept in finops/sql, and refuses to answer if the data
quality gate fails.

Run it against the generated data on your machine:
  python -m finops.assistant.server --local data/northwind

Run it against Athena (needs an AWS session, for example after `aws sso login`):
  python -m finops.assistant.server --athena --control data/northwind/control_totals.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp.server import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from finops.assistant.tools import DataNotTrusted, FinOpsTools  # noqa: E402

INSTRUCTIONS = """You answer cloud cost questions for Northwind, using these tools only.
- Never guess or work out a figure yourself: quote the numbers the tools return.
- Each result includes the SQL and its source file, so say where a number came from when asked.
- If a tool says the data failed its quality checks, say so and give no figures.
- Savings are estimates to validate with the owning team, not results.
- Northwind is an illustrative company, so the figures are modelled."""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def build_server(tools: FinOpsTools) -> MCPServer:
    mcp = MCPServer("northwind-finops", instructions=INSTRUCTIONS, version="0.2.0")

    def guarded(fn):
        try:
            return fn()
        except DataNotTrusted as exc:
            raise ToolError(str(exc)) from exc

    @mcp.tool(annotations=READ_ONLY)
    def data_quality() -> dict:
        """Can the cost data be trusted? Runs the 11 quality checks (row counts and billed totals
        reconciled to the invoice, required fields, no negative usage) and lists each result."""
        return tools.data_quality()

    @mcp.tool(annotations=READ_ONLY)
    def monthly_spend() -> dict:
        """Billed and effective spend by month and cloud (AWS and Azure), with month-on-month growth."""
        return guarded(tools.monthly_spend)

    @mcp.tool(annotations=READ_ONLY)
    def cost_by_team() -> dict:
        """Showback: what each team (owner tag) spent in the latest month, including untagged cost."""
        return guarded(tools.cost_by_team)

    @mcp.tool(annotations=READ_ONLY)
    def spend_by_cloud() -> dict:
        """AWS and Azure side by side for the latest month, by service category."""
        return guarded(tools.spend_by_cloud)

    @mcp.tool(annotations=READ_ONLY)
    def unit_cost() -> dict:
        """Unit economics: cloud cost per 1,000 orders by month, and spend growth against order growth."""
        return guarded(tools.unit_cost)

    @mcp.tool(annotations=READ_ONLY)
    def tag_coverage() -> dict:
        """Ownership: share of usage cost with an owner tag, and the accounts with the most untagged cost."""
        return guarded(tools.tag_coverage)

    @mcp.tool(annotations=READ_ONLY)
    def savings_opportunities() -> dict:
        """Where to save: Savings Plan coverage and sizing, non-production running at weekends,
        and NAT gateway traffic to S3. Returns estimated monthly savings."""
        return guarded(tools.savings_opportunities)

    @mcp.tool(annotations=READ_ONLY)
    def cost_anomalies() -> dict:
        """Daily cost spikes: days more than 30% and $300 above the account and service's 28-day average."""
        return guarded(tools.cost_anomalies)

    return mcp


def main() -> None:
    ap = argparse.ArgumentParser(description="Northwind FinOps assistant (MCP server, stdio)")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--local", help="folder with generated Northwind CSVs")
    src.add_argument("--athena", action="store_true", help="query finops.northwind_curated in Athena")
    ap.add_argument("--control", help="control_totals.json (default: <local>/control_totals.json)")
    ap.add_argument("--live", action="store_true", help="real data: also check freshness")
    args = ap.parse_args()

    if args.local:
        from finops.common.athena import LocalRunner
        runner = LocalRunner(args.local)
    else:
        from finops.common.athena import AthenaRunner
        runner = AthenaRunner()
    control_path = args.control or (str(Path(args.local) / "control_totals.json") if args.local else None)
    if not control_path:
        ap.error("--athena needs --control, the control totals to reconcile against")
    control = json.loads(Path(control_path).read_text())

    build_server(FinOpsTools(runner, control, synthetic=not args.live)).run()  # stdio


if __name__ == "__main__":
    main()
