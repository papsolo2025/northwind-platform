"""The FinOps assistant's tools: fixed questions with tested answers.

Each tool runs named queries from finops/sql, the same SQL that run_report.py checks in
Athena and DuckDB, and returns the rows together with the SQL and where it came from, so
anyone can check an answer.

Before any figure is returned, the data quality gate must pass. If the gate fails, the tool
refuses and says which check failed: the assistant never answers from data it can't trust.
"""
from __future__ import annotations

import threading
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from finops.assistant import schema
from finops.assistant import budget, business_case
from finops.assistant.forecast import RELIABLE_MONTHS, project
from finops.assistant.query_guard import MAX_ROWS, check_query
from finops.common.athena import named_sql
from finops.quality.check_quality import run_checks

ROOT = Path(__file__).resolve().parents[2]
GAPS = "finops/sql/gap_queries.sql"
ANOMALY = "finops/sql/05_anomaly.sql"
CLOUD = "finops/sql/06_cloud_compare.sql"
ASSISTANT = "finops/sql/07_assistant.sql"

GATE_TTL_S = 900  # rerun the quality gate at most every 15 minutes
NOTE = "Northwind is an illustrative company, so these figures are modelled."


class DataNotTrusted(Exception):
    """Raised when the data quality gate fails: no figures are given."""


def _plain(value):
    """Turn engine values (Athena text, DuckDB Decimal or date) into JSON-friendly values."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    text = str(value)
    try:
        number = float(text)
    except ValueError:
        return text
    return int(number) if number.is_integer() and "." not in text else number


class FinOpsTools:
    def __init__(self, runner, control: dict, synthetic: bool = True, gate_ttl_s: int = GATE_TTL_S):
        self.runner = runner
        self.control = control
        self.synthetic = synthetic
        self.gate_ttl_s = gate_ttl_s
        self._gate: dict | None = None
        self._gate_time = 0.0
        self._lock = threading.Lock()  # one query at a time: a DuckDB connection isn't thread-safe

    # ---------- plumbing ----------

    def _query(self, path: str, name: str) -> dict:
        sql = named_sql(str(ROOT / path), name)
        with self._lock:
            columns, rows = self.runner.query_table(sql)
        return {
            "source": f"{path}#{name}",
            "sql": sql,
            "rows": [dict(zip(columns, (_plain(v) for v in row))) for row in rows],
        }

    def _answer(self, question: str, summary: str, results: list[dict]) -> dict:
        gate = self.data_quality()
        return {
            "question": question,
            "summary": summary,
            "results": results,
            "data_quality": f"passed {gate['passed_checks']} of {gate['total_checks']} checks",
            "note": NOTE,
        }

    def _require_trusted_data(self) -> None:
        gate = self.data_quality()
        if not gate["passed"]:
            failed = [c["check"] for c in gate["checks"] if not c["passed"]]
            raise DataNotTrusted(
                "The cost data failed its quality checks, so I won't give figures from it. "
                f"Failed: {'; '.join(failed)}."
            )

    # ---------- tools ----------

    def data_quality(self, force: bool = False) -> dict:
        """Run (or reuse) the 11-check quality gate."""
        if force or self._gate is None or time.monotonic() - self._gate_time > self.gate_ttl_s:
            with self._lock:
                checks = run_checks(self.runner, self.control, synthetic=self.synthetic)
            passed = sum(1 for _, ok, _ in checks if ok)
            self._gate = {
                "passed": passed == len(checks),
                "passed_checks": passed,
                "total_checks": len(checks),
                "checks": [{"check": n, "passed": ok, "detail": d} for n, ok, d in checks],
            }
            self._gate_time = time.monotonic()
        return self._gate

    def monthly_spend(self) -> dict:
        self._require_trusted_data()
        r = self._query(ASSISTANT, "monthly_spend")
        totals: dict[str, float] = {}
        for row in r["rows"]:
            totals[row["charge_month"]] = totals.get(row["charge_month"], 0) + row["billed_cost"]
        months = sorted(totals)
        summary = "Billed spend by month: " + ", ".join(f"{m} ${totals[m]:,.0f}" for m in months) + "."
        if len(months) > 1:
            growth = totals[months[-1]] / totals[months[-2]] - 1
            summary += f" Latest month is {growth:+.1%} on the month before."
        return self._answer("How much are we spending each month, and on which cloud?", summary, [r])

    def cost_by_team(self) -> dict:
        self._require_trusted_data()
        r = self._query(CLOUD, "showback")
        top = [row for row in r["rows"] if row["owner"] != "untagged"][:3]
        untagged = next((row["effective_cost"] for row in r["rows"] if row["owner"] == "untagged"), 0)
        summary = (
            "Latest month by team. Largest: "
            + ", ".join(f"{row['owner']} ${row['effective_cost']:,.0f}" for row in top)
            + f". Untagged (no owner): ${untagged:,.0f}."
        )
        return self._answer("What does each team spend?", summary, [r])

    def spend_by_cloud(self) -> dict:
        self._require_trusted_data()
        r = self._query(CLOUD, "cloud_compare")
        by_cloud: dict[str, float] = {}
        for row in r["rows"]:
            by_cloud[row["provider_name"]] = by_cloud.get(row["provider_name"], 0) + row["effective_cost"]
        summary = "Latest month by cloud: " + ", ".join(f"{k} ${v:,.0f}" for k, v in sorted(by_cloud.items())) + "."
        return self._answer("How does spend compare across AWS and Azure?", summary, [r])

    def unit_cost(self) -> dict:
        self._require_trusted_data()
        r = self._query(CLOUD, "unit_cost")
        rows = r["rows"]
        summary = "Cost per 1,000 orders: " + ", ".join(
            f"{row['charge_month']} ${row['cost_per_1000_orders']:,.2f}" for row in rows) + "."
        if len(rows) > 1:
            spend_growth = rows[-1]["spend"] / rows[0]["spend"] - 1
            order_growth = rows[-1]["orders"] / rows[0]["orders"] - 1
            summary += (f" Since {rows[0]['charge_month']}, spend grew {spend_growth:.1%} "
                        f"and orders grew {order_growth:.1%}.")
        return self._answer("What does the cloud cost per 1,000 orders, and is it improving?", summary, [r])

    def tag_coverage(self) -> dict:
        self._require_trusted_data()
        share = self._query(GAPS, "g01_allocation")
        accounts = self._query(GAPS, "g01_unallocated_by_account")
        pct = share["rows"][0]["pct_allocated"]
        worst = accounts["rows"][0] if accounts["rows"] else None
        summary = f"{pct}% of usage cost has an owner tag, so {100 - pct:.1f}% has no owner."
        if worst:
            summary += f" The account with most untagged cost is {worst['sub_account_name']} (${worst['untagged_cost']:,.0f})."
        return self._answer("How much of our spend has a clear owner?", summary, [share, accounts])

    def savings_opportunities(self) -> dict:
        self._require_trusted_data()
        coverage = self._query(GAPS, "g04_commitment_coverage")
        commit = self._query(GAPS, "g04_commitment_opportunity")
        weekend = self._query(GAPS, "g10_nonprod_weekend")
        schedule = self._query(GAPS, "g10_schedule_saving")
        nat = self._query(GAPS, "g19_nat_to_s3")
        items = [
            ("Compute Savings Plan", commit["rows"][0]["est_monthly_saving_usd"]),
            ("Schedule non-production to office hours", schedule["rows"][0]["est_monthly_saving_usd"]),
            ("S3 gateway endpoint instead of NAT", nat["rows"][0]["avoidable_usd"]),
        ]
        total = sum(v for _, v in items)
        summary = (
            f"Three opportunities worth about ${total:,.0f} a month: "
            + "; ".join(f"{k} about ${v:,.0f}" for k, v in items)
            + f". Savings Plan coverage today is {coverage['rows'][0]['pct_covered']}%. "
            "These are estimates to validate with the owning teams, not results."
        )
        return self._answer("Where can we save money?", summary, [coverage, commit, weekend, schedule, nat])

    def cost_anomalies(self) -> dict:
        self._require_trusted_data()
        r = self._query(ANOMALY, "anomalies")
        rows = r["rows"]
        if not rows:
            summary = "No cost spikes: no day was more than 30% and $300 above its 28-day average."
        else:
            summary = f"{len(rows)} flagged day(s): " + "; ".join(
                f"{row['charge_date']} {row['sub_account_name']} {row['service_name']} "
                f"${row['cost']:,.0f} vs ${row['baseline']:,.0f} usual (+{row['pct_above']:.0f}%)"
                for row in rows) + "."
        return self._answer("Were there any unusual cost spikes?", summary, [r])

    def forecast_spend(self, months: int = 3) -> dict:
        """Driver-based projection: orders x cost per 1,000 orders, as a low-high range."""
        self._require_trusted_data()
        r = self._query(CLOUD, "unit_cost")
        f = project(r["rows"], months)
        first, last = f["months"][0]["month"], f["months"][-1]["month"]
        summary = (
            f"Projected spend for {first} to {last}: ${f['total_low']:,.0f} to ${f['total_high']:,.0f}. "
            f"Low end: cost per 1,000 orders held at ${f['latest_cost_per_1000_orders']:,.2f}. "
            f"High end: current trends continue (orders {f['order_growth_per_month']:+.1%} a month, "
            f"cost per 1,000 orders {f['unit_cost_growth_per_month']:+.1%} a month). "
            f"The ${f['efficiency_gap']:,.0f} gap is what the rising unit cost adds if nothing changes. "
            f"This is a projection from {f['history_months']} months of history, not a result."
        )
        if f["indicative_only"]:
            summary += (f" Beyond {RELIABLE_MONTHS} months it is indicative only: "
                        "there isn't enough history to capture seasonality.")
        # A projection is derived, not queried, so it goes in its own section: `results`
        # holds only SQL from finops/sql that anyone can re-run.
        derived = {
            "source": "finops/assistant/forecast.py, from the unit_cost query in results",
            "method": "spend = orders x cost per 1,000 orders; compound monthly growth rates "
                      "from the first to the last month of history",
            "rows": f["months"],
            "totals": {k: f[k] for k in ("total_low", "total_high", "efficiency_gap")},
            "assumptions": {k: f[k] for k in ("history_months", "from_month", "order_growth_per_month",
                                               "unit_cost_growth_per_month", "latest_cost_per_1000_orders",
                                               "indicative_only")},
        }
        answer = self._answer(f"What will we spend over the next {months} month(s)?", summary, [r])
        answer["derived"] = derived
        return answer

    def budget_vs_actual(self, month: str | None = None) -> dict:
        """Each team's spend against its monthly budget (finops/budgets.yaml); untagged is unbudgeted."""
        self._require_trusted_data()
        r = self._query(ASSISTANT, "spend_by_team")
        months = sorted({row["charge_month"] for row in r["rows"]})
        month = month or months[-1]
        if month not in months:
            raise budget.ForecastRejected(f"No data for {month}. Months available: {', '.join(months)}.")
        actuals = {row["owner"]: row["effective_cost"] for row in r["rows"] if row["charge_month"] == month}
        c = budget.compare(actuals, budget.load_budgets())
        worst = max(c["teams"], key=lambda t: t["pct_of_budget"])
        summary = (
            f"{month}: {len(c['over'])} of {len(c['teams'])} teams over budget"
            + (f" ({', '.join(c['over'])})" if c["over"] else "")
            + (f"; at risk: {', '.join(c['at_risk'])}" if c["at_risk"] else "")
            + (f". Furthest over: {worst['team']} at {worst['pct_of_budget']}% of ${worst['budget']:,.0f}. "
               if c["over"] else f". Closest to its budget: {worst['team']} at {worst['pct_of_budget']}%. ")
            + f"${c['untagged_spend']:,.0f} ({c['untagged_share_pct']}% of spend) has no owner tag, so no "
            "budget covers it: tagging it is what makes it budgetable."
        )
        answer = self._answer(f"Which teams are over budget in {month}?", summary, [r])
        answer["derived"] = {
            "source": "finops/budgets.yaml (modelled budgets) compared with the spend_by_team query in results",
            "month": month,
            **c,
        }
        return answer

    def plan_budget(self, months: int = 12, order_growth_pct: float | None = None,
                    target_cost_per_1000: float | None = None) -> dict:
        """Driver-based budget: expected orders x cost per 1,000 orders."""
        self._require_trusted_data()
        r = self._query(CLOUD, "unit_cost")
        growth = order_growth_pct / 100 if order_growth_pct is not None else None
        p = budget.plan(r["rows"], months, growth, target_cost_per_1000)
        first, last = p["months"][0]["month"], p["months"][-1]["month"]
        summary = (
            f"Budget for {first} to {last}: ${p['total']:,.0f}, from orders growing "
            f"{p['order_growth_per_month']:+.1%} a month ({p['order_growth_from']}) at "
            f"${p['cost_per_1000_orders']:,.2f} per 1,000 orders ({p['cost_per_1000_from']}). "
            f"If cost per order keeps rising at its current rate, the same orders cost "
            f"${p['trends_continue_total']:,.0f}: this plan is ${p['saving_vs_trends']:,.0f} below that. "
            "It's a plan built on stated assumptions, not a forecast of what will happen."
        )
        if p["indicative_only"]:
            summary += f" Beyond {RELIABLE_MONTHS} months, treat it as indicative: there isn't enough history for seasonality."
        answer = self._answer(f"What should the budget be for the next {months} month(s)?", summary, [r])
        answer["derived"] = {
            "source": "finops/assistant/budget.py, from the unit_cost query in results",
            "method": "budget = expected orders x cost per 1,000 orders; the comparison line uses the "
                      "same orders with cost per order rising at its historical rate",
            "rows": p.pop("months"),
            **p,
        }
        return answer

    # Findings whose monthly saving comes straight from the data: name -> (query, column, label)
    FINDINGS = {
        "savings_plan": ("g04_commitment_opportunity", "est_monthly_saving_usd", "a Compute Savings Plan"),
        "schedule": ("g10_schedule_saving", "est_monthly_saving_usd", "scheduling non-production to office hours"),
        "nat_endpoint": ("g19_nat_to_s3", "avoidable_usd", "an S3 gateway endpoint instead of NAT"),
    }

    def evaluate_investment(self, finding: str | None = None, monthly_saving: float | None = None,
                            upfront_cost: float = 0.0, months: int = 36, monthly_running_cost: float = 0.0,
                            discount_rate_pct: float = business_case.DEFAULT_DISCOUNT_RATE * 100) -> dict:
        """NPV, IRR, payback and ROI for a saving: from a named finding in the data, or a given amount."""
        if (finding is None) == (monthly_saving is None):
            raise business_case.ForecastRejected(
                "Give either a finding (" + ", ".join(self.FINDINGS) + ") or a monthly_saving, not both.")
        results = []
        if finding is not None:
            if finding not in self.FINDINGS:
                raise business_case.ForecastRejected(
                    f"Unknown finding '{finding}'. Choose one of: {', '.join(self.FINDINGS)}.")
            self._require_trusted_data()
            query, column, label = self.FINDINGS[finding]
            r = self._query(GAPS, query)
            monthly_saving = float(r["rows"][0][column])
            results = [r]
            saving_from = f"the data: {GAPS}#{query}"
        else:
            label, saving_from = "this investment", "your input"

        b = business_case.evaluate(upfront_cost, monthly_saving, months, monthly_running_cost,
                                   discount_rate_pct / 100)
        verdict = "worth more than it costs" if b["npv"] > 0 else "costs more than it's worth"
        money = lambda v: f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}"  # noqa: E731
        months_word = lambda n: f"{n} month" + ("" if n == 1 else "s")  # noqa: E731
        irr = ("IRR over 1,000% a year: it pays back so fast that payback is the better measure"
               if b["irr_per_year"] is not None and b["irr_per_year"] > 10 else
               f"IRR {b['irr_per_year']:.0%} a year against a {discount_rate_pct:g}% cost of capital"
               if b["irr_per_year"] is not None else
               "IRR isn't meaningful here (no upfront cost to earn a return on)" if upfront_cost == 0 else
               "IRR isn't defined: the savings never cover the cost")
        payback = ("pays back immediately" if b["payback_months"] == 0 else
                   f"pays back in {months_word(b['payback_months'])} ({b['discounted_payback_months']} discounted)"
                   if b["payback_months"] is not None else "never pays back in this period")
        summary = (
            f"Business case for {label}: ${upfront_cost:,.0f} upfront, saving ${monthly_saving:,.0f} a month "
            f"(from {saving_from})"
            + (f" less ${monthly_running_cost:,.0f} running cost" if monthly_running_cost else "")
            + f", over {months} months at {discount_rate_pct:g}% a year. "
            f"NPV {money(b['npv'])}: {verdict}. {irr}. It {payback}."
            + (f" ROI {b['roi']:.0%}." if b["roi"] is not None else "")
            + " The saving is an estimate to validate with the owning team; the costs and rate are inputs."
        )
        if finding == "savings_plan":
            summary += (" A Savings Plan is a commitment, not a free saving: it pays off only while usage "
                        "stays above the hourly commitment, and this assumes it does. Size it on the "
                        "steady base, not the peak.")
        answer = self._answer(f"Is {label} worth it?", summary, results)
        answer["derived"] = {
            "source": "finops/assistant/business_case.py"
                      + (", from the query in results" if results else ", from your inputs"),
            "inputs": {"monthly_saving_from": saving_from, "upfront_cost": "your input",
                       "monthly_running_cost": "your input", "months": "your input",
                       "discount_rate_per_year": "your input (default 8%)"},
            **b,
        }
        return answer

    def describe_data(self) -> dict:
        """Tables, columns and tips for writing a query. No figures, so no gate needed."""
        return {"tables": schema.TABLES, "tips": schema.TIPS, "max_rows": MAX_ROWS}

    def run_query(self, sql: str) -> dict:
        """Run one guarded, read-only SELECT for questions the fixed tools don't cover."""
        self._require_trusted_data()
        safe_sql = check_query(sql)  # raises QueryRejected and says which rule was broken
        with self._lock:
            columns, rows = self.runner.query_table(safe_sql)
        result = {
            "source": "run_query (written by the assistant, checked by query_guard.py)",
            "sql": safe_sql,
            "rows": [dict(zip(columns, (_plain(v) for v in row))) for row in rows[:MAX_ROWS]],
        }
        summary = f"{len(rows)} row(s) returned."
        if len(rows) > MAX_ROWS:
            summary = f"{len(rows)} rows returned; only the first {MAX_ROWS} are shown. Narrow the query."
        answer = self._answer("Open question answered with a guarded SQL query.", summary, [result])
        answer["truncated"] = len(rows) > MAX_ROWS
        return answer
