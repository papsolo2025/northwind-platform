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
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp.server import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from finops.assistant.forecast import ForecastRejected  # noqa: E402
from finops.assistant.query_guard import QueryRejected  # noqa: E402
from finops.assistant.tools import DataNotTrusted, FinOpsTools  # noqa: E402

INSTRUCTIONS = """You answer cloud cost questions for Northwind, using these tools only.
- Use a fixed tool when one fits. For other questions, call describe_data, then run_query.
- Every figure comes from the tools. Never guess one. If you derive a figure from tool
  results (a difference, a share, a projection), say it is derived and show how.
- With run_query, show the SQL you ran alongside the answer.
- Each result includes the SQL and its source file, so say where a number came from when asked.
- If a tool says the data failed its quality checks, say so and give no figures.
- Savings are estimates to validate with the owning team, not results.
- Budgets in budget_vs_actual are modelled. Budget plans rest on stated assumptions: say them.
- Business cases: never invent the upfront cost or running cost; ask, or say the figure assumes none.
- Commitments: utilization and coverage come from the bill. Never call a commitment a saving
  without its utilization, and flag renewals before the end date.
- Year-end outlooks and commitment decisions rest on stated assumptions (the pace so far, the
  scenarios, the discounts): say them, and say the answer changes if they do.
- Forecasts are projections: give the range, the method and the growth rates, never
  a single number as if it were certain.
- Northwind is an illustrative company, so the figures are modelled."""

CREDENTIAL_ERRORS = {
    "NoCredentialsError", "TokenRetrievalError", "SSOTokenLoadError", "UnauthorizedSSOTokenError",
    "ExpiredTokenException", "ExpiredToken", "UnrecognizedClientException", "NoRegionError",
}


def explain_error(exc: Exception) -> str:
    """A short, safe message for an unexpected error, so the AI can tell the user what to fix.

    Without this, the SDK hides unexpected errors and the client sees no detail at all.
    Account numbers are masked, because AWS error messages can include ARNs.
    """
    name = type(exc).__name__
    code = getattr(exc, "response", {}).get("Error", {}).get("Code", "") if hasattr(exc, "response") else ""
    if name in CREDENTIAL_ERRORS or code in CREDENTIAL_ERRORS:
        return ("AWS sign-in is missing or has expired, so no data could be read. "
                "Run `aws sso login` for the server's profile, then restart the server.")
    detail = re.sub(r"\b\d{12}\b", "************", str(exc))[:300]
    return f"The query could not run ({name}): {detail}"


READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)


def build_server(tools: FinOpsTools, middleware=None) -> MCPServer:
    """The MCP server with every tool. middleware (Lab 16) wraps each request: the HTTP service
    uses it for rate limits, timeouts, metrics and the audit log. stdio runs without it."""
    mcp = MCPServer("northwind-finops", instructions=INSTRUCTIONS, version="0.2.0",
                    middleware=list(middleware or []))

    def guarded(fn, *args):
        try:
            return fn(*args)
        except (DataNotTrusted, QueryRejected, ForecastRejected) as exc:
            raise ToolError(str(exc)) from exc
        except Exception as exc:  # an engine or sign-in error: say what went wrong, safely
            raise ToolError(explain_error(exc)) from exc

    @mcp.tool(annotations=READ_ONLY)
    def data_quality() -> dict:
        """Can the cost data be trusted? Runs the 11 quality checks (row counts and billed totals
        reconciled to the invoice, required fields, no negative usage) and lists each result."""
        return guarded(tools.data_quality)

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

    @mcp.tool(annotations=READ_ONLY)
    def forecast_spend(months: int = 3, by: str | None = None) -> dict:
        """Projected spend for the next 1 to 12 months, as a range. Driver-based: orders x cost per
        1,000 orders. Low end: cost per order held at today's level. High end: current trends
        continue. The gap is what the rising unit cost adds. Beyond 3 months it is indicative only.
        by="team" or by="product" gives the same projection for each team or product, with
        untagged spend as its own line."""
        return guarded(tools.forecast_spend, months, by)

    @mcp.tool(annotations=READ_ONLY)
    def budget_vs_actual(month: str | None = None) -> dict:
        """Each team's spend against its monthly budget, with variance and status (over, at risk
        at 90% or more, on track). Untagged spend is reported as unbudgeted. month is YYYY-MM;
        the latest month if left out."""
        return guarded(tools.budget_vs_actual, month)

    @mcp.tool(annotations=READ_ONLY)
    def plan_budget(months: int = 12, order_growth_pct: float | None = None,
                    target_cost_per_1000: float | None = None, reserve_pct: float = 5.0) -> dict:
        """A driver-based budget for the next 1 to 12 months: expected orders x cost per 1,000 orders.
        Order growth (% a month) defaults to the historical rate; cost per 1,000 orders defaults to
        the latest month, or give a target to see what an efficiency goal is worth. Shows the
        saving against cost per order rising at its current rate. reserve_pct (0-20, default 5)
        adds a reserve for the unexpected as its own line."""
        return guarded(tools.plan_budget, months, order_growth_pct, target_cost_per_1000, reserve_pct)

    @mcp.tool(annotations=READ_ONLY)
    def evaluate_investment(finding: str | None = None, monthly_saving: float | None = None,
                            upfront_cost: float = 0.0, months: int = 36, monthly_running_cost: float = 0.0,
                            discount_rate_pct: float = 8.0) -> dict:
        """Business case for a saving: NPV, IRR, payback, ROI and the benefit-cost ratio. Give either a finding whose
        monthly saving comes from the data (savings_plan, schedule, nat_endpoint) or your own
        monthly_saving. upfront_cost, monthly_running_cost, months (1-60) and the yearly
        discount_rate_pct (default 8) are inputs: ask the user for them rather than guessing."""
        return guarded(tools.evaluate_investment, finding, monthly_saving, upfront_cost, months,
                       monthly_running_cost, discount_rate_pct)

    @mcp.tool(annotations=READ_ONLY)
    def year_end_outlook(period_months: int = 12) -> dict:
        """Will each team finish the budget period on budget? The period starts at the first month
        of data and runs period_months months. Gives EAC (estimate at completion: actual so far plus
        the average month for the months left), VAC (budget minus EAC; negative is over) and TCPI
        (above 1: the team must spend below its current pace to finish on budget)."""
        return guarded(tools.year_end_outlook, period_months)

    @mcp.tool(annotations=READ_ONLY)
    def cost_pareto(by: str = "service") -> dict:
        """Pareto (80/20): the services (by="service") or accounts (by="account") behind 80% of
        the latest month's cost, largest first, with each one's share and the running total."""
        return guarded(tools.cost_pareto, by)

    @mcp.tool(annotations=READ_ONLY)
    def commitment_decision(scenarios: list[dict] | None = None, one_year_discount_pct: float = 26.0,
                            three_year_discount_pct: float = 40.0, max_monthly_loss: float = 0.0) -> dict:
        """Decision tree for a Compute Savings Plan: no commitment, 1 year at 75% or 100% of the
        compute floor, or 3 years at 75%, each against usage scenarios. Gives each option's expected
        monetary value (EMV) and worst case, and recommends the best EMV whose worst case is within
        max_monthly_loss. scenarios: a list of {name, probability (0-1, per year), usage_change_pct};
        default: grows 20% (0.3), stays the same (0.5), falls 30% (0.2). Discounts are assumptions."""
        return guarded(tools.commitment_decision, scenarios, one_year_discount_pct,
                       three_year_discount_pct, max_monthly_loss)

    @mcp.tool(annotations=READ_ONLY)
    def commitment_utilization() -> dict:
        """Reservations and Savings Plans already bought (AWS and Azure): utilization, unused cost,
        net saving, renewals due within 90 days and commitments under 80% used, plus coverage by
        compute and database family. Measured from the bill; end dates from the commitment register."""
        return guarded(tools.commitment_utilization)

    @mcp.tool(annotations=READ_ONLY)
    def anomaly_alerts(datadog: bool = False) -> dict:
        """Cost anomalies as incidents to act on: a control chart per account and service (3 standard
        deviations and $300 above normal, weekdays against weekdays), consecutive days merged, known
        events suppressed, each routed to the owning team and checked against order growth; plus a
        monthly check of cost per 1,000 orders. datadog=true adds Datadog event payloads (not sent)."""
        return guarded(tools.anomaly_alerts, datadog)

    @mcp.tool(annotations=READ_ONLY)
    def ai_spend(routine_share_pct: float | None = None) -> dict:
        """FinOps for AI: Amazon Bedrock spend in the latest month by model and team, growth, share of
        the cloud bill, cost per 1,000 orders, estimated tokens, and the saving from routing routine
        large-model traffic to the small model. routine_share_pct defaults to 30 (an assumption)."""
        return guarded(tools.ai_spend, routine_share_pct)

    @mcp.tool(annotations=READ_ONLY)
    def cost_review() -> dict:
        """The monthly cost review for leadership, on one page: spend against orders, budgets and the
        year-end outlook, ownership, the biggest driver, incidents, commitments, AI spend, and the top
        three actions by monthly value with their owners. Drawn from the other tools, latest month."""
        return guarded(tools.cost_review)

    @mcp.tool(annotations=READ_ONLY)
    def describe_data() -> dict:
        """Tables and columns available to run_query, what each column means, and tips. Call this
        before writing a query."""
        return tools.describe_data()

    @mcp.tool(annotations=READ_ONLY)
    def run_query(sql: str) -> dict:
        """Answer a question the other tools don't cover with one read-only SQL query.
        Rules: a single SELECT (or WITH ... SELECT); only northwind_curated, orders and
        vpc_flow_summary; at most 200 rows returned; in AWS the query may scan at most 1 GB.
        Portable SQL that runs in both Athena (Trino) and DuckDB."""
        return guarded(tools.run_query, sql)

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
