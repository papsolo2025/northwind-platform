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
from finops.assistant import ai_spend as ai, anomaly, budget, business_case, commitments, decision
from finops.assistant.forecast import RELIABLE_MONTHS, project, project_by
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

    def forecast_spend(self, months: int = 3, by: str | None = None) -> dict:
        """Driver-based projection: orders x cost per 1,000 orders, as a low-high range; for the
        whole company, or for each team or product."""
        if by is not None:
            return self._forecast_by(months, by)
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

    def _forecast_by(self, months: int, by: str) -> dict:
        if by not in ("team", "product"):
            raise budget.ForecastRejected("Forecast by 'team' or 'product', or leave it out for the whole company.")
        self._require_trusted_data()
        unit = self._query(CLOUD, "unit_cost")
        key, query = ("owner", "spend_by_team") if by == "team" else ("product", "spend_by_product")
        spend = self._query(ASSISTANT, query)
        tags = self._query(GAPS, "g01_allocation")
        f = project_by(spend["rows"], key, unit["rows"], months)
        company = project(unit["rows"], months)
        coverage = tags["rows"][0]["pct_allocated"]
        named = [g for g in f["groups"] if g[key] != "untagged"]
        untagged = next((g for g in f["groups"] if g[key] == "untagged"), None)
        summary = (
            f"Projected spend by {by} for the next {months} month(s), as low to high: "
            + "; ".join(f"{g[key]} ${g['low']:,.0f} to ${g['high']:,.0f}" for g in named)
            + (f"; untagged ${untagged['low']:,.0f} to ${untagged['high']:,.0f}" if untagged else "")
            + f". Together ${f['total_low']:,.0f} to ${f['total_high']:,.0f}, against "
              f"${min(company['total_low'], company['total_high']):,.0f} to "
              f"${max(company['total_low'], company['total_high']):,.0f} for the company as a whole: "
              f"each {by} has its own trend, so the sum differs a little. "
            f"Only {coverage}% of cost carries an owner tag, so {by} figures cover tagged spend; the rest "
            f"is projected as untagged, and with this little tagged, a {by}'s month-to-month change partly "
            "measures tagging. Tagging is what makes these forecasts sharper. Method: orders x each "
            f"{by}'s cost per 1,000 orders."
        )
        if months > RELIABLE_MONTHS:
            summary += f" Beyond {RELIABLE_MONTHS} months it is indicative only."
        answer = self._answer(f"What will each {by} spend over the next {months} month(s)?", summary,
                              [unit, spend, tags])
        answer["derived"] = {
            "source": "finops/assistant/forecast.py (project_by), from the queries in results",
            "method": f"for each {by}: the company's orders x that {by}'s cost per 1,000 orders, low end held "
                      "at the latest month, high end with its trend continuing (or the other way round when "
                      "its cost per order is falling)",
            "tag_coverage_pct": coverage,
            **f,
        }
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
                    target_cost_per_1000: float | None = None, reserve_pct: float = 5.0) -> dict:
        """Driver-based budget: expected orders x cost per 1,000 orders, plus a reserve line."""
        self._require_trusted_data()
        r = self._query(CLOUD, "unit_cost")
        growth = order_growth_pct / 100 if order_growth_pct is not None else None
        p = budget.plan(r["rows"], months, growth, target_cost_per_1000, reserve_pct / 100)
        first, last = p["months"][0]["month"], p["months"][-1]["month"]
        summary = (
            f"Budget for {first} to {last}: ${p['total']:,.0f}, from orders growing "
            f"{p['order_growth_per_month']:+.1%} a month ({p['order_growth_from']}) at "
            f"${p['cost_per_1000_orders']:,.2f} per 1,000 orders ({p['cost_per_1000_from']}). "
            f"If cost per order keeps rising at its current rate, the same orders cost "
            f"${p['trends_continue_total']:,.0f}: this plan is ${p['saving_vs_trends']:,.0f} below that. "
            + (f"With a {reserve_pct:g}% reserve (${p['reserve']:,.0f}) for the unexpected, kept as its own "
               f"line, the budget is ${p['budget_with_reserve']:,.0f}. " if p["reserve"] else "")
            + "It's a plan built on stated assumptions, not a forecast of what will happen."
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
            + (f" Benefit-cost ratio {b['benefit_cost_ratio']:.1f}: ${b['benefit_cost_ratio']:.2f} of "
               "benefit, in today's money, for every $1 of cost." if b["benefit_cost_ratio"] is not None else "")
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

    def year_end_outlook(self, period_months: int = 12) -> dict:
        """Will each team finish the budget period on budget? EAC, VAC and TCPI from the budgets."""
        self._require_trusted_data()
        r = self._query(ASSISTANT, "spend_by_team")
        by_month: dict[str, dict[str, float]] = {}
        for row in r["rows"]:
            by_month.setdefault(row["charge_month"], {})[row["owner"]] = row["effective_cost"]
        o = budget.outlook(by_month, budget.load_budgets(), period_months)
        per, tot = o["period"], o["total_budgeted_teams"]
        over = [t for t in o["teams"] if t["vac"] < 0]
        worst = min(o["teams"], key=lambda t: t["vac"])
        summary = (
            f"Budget period {per['from']} to {per['to']} ({per['elapsed']} of {per['months']} months gone). "
            f"At the pace so far, budgeted teams finish at ${tot['eac']:,.0f} against ${tot['bac']:,.0f} "
            f"(VAC {'+' if tot['vac'] >= 0 else '-'}${abs(tot['vac']):,.0f}). "
            + (f"{len(over)} team(s) on course to finish over: " + ", ".join(
                f"{t['team']} by ${-t['vac']:,.0f}" for t in over) + ". "
               if over else "No team is on course to finish over. ")
            + (f"To finish on budget, {worst['team']} must average ${worst['required_monthly_spend']:,.0f} a month "
               f"for the rest of the period, against ${worst['current_monthly_pace']:,.0f} now (TCPI "
               f"{worst['tcpi']:.2f}). " if over and worst["tcpi"] is not None else "")
            + f"Untagged spend, which no budget covers, is on course for ${o['untagged_eac']:,.0f}. "
            "This assumes the average month so far repeats; it's an outlook, not a forecast of what will happen."
        )
        if o["indicative_only"]:
            summary += f" With under {RELIABLE_MONTHS} months of history, treat it as indicative."
        answer = self._answer(f"Will teams finish the {period_months}-month budget period on budget?",
                              summary, [r])
        answer["derived"] = {
            "source": "finops/assistant/budget.py (outlook), from finops/budgets.yaml (modelled budgets) "
                      "and the spend_by_team query in results",
            "method": "BAC = monthly budget x months in the period; EAC = actual to date + months left x "
                      "the average month so far; VAC = BAC - EAC; TCPI = spend at the current pace for the "
                      "months left / budget left (above 1 means the team must slow down)",
            **o,
        }
        return answer

    def cost_pareto(self, by: str = "service") -> dict:
        """Pareto (80/20): the few services or accounts behind most of the cost."""
        if by not in ("service", "account"):
            raise budget.ForecastRejected("Group the Pareto by 'service' or 'account'.")
        self._require_trusted_data()
        r = self._query(ASSISTANT, f"pareto_by_{by}")
        rows = r["rows"]
        top = next(i for i, row in enumerate(rows, start=1) if row["cumulative_pct"] >= 80)
        share_of_items = top / len(rows) * 100
        summary = (
            f"In the latest month, {top} of {len(rows)} {by}s ({share_of_items:.0f}%) make up "
            f"{rows[top - 1]['cumulative_pct']}% of the cost: "
            + ", ".join(f"{row['item']} {row['pct_of_total']}%" for row in rows[:min(top, 8)])
            + (f", and {top - 8} more" if top > 8 else "") + ". "
            + ("That's close to the 80/20 rule: start with these. " if share_of_items <= 30 else
               f"Cost is more evenly spread than the 80/20 rule suggests, so look at the top {top} first, "
               "and at what they have in common. ")
            + "Savings are found in the details; this says where to look, not what to cut."
        )
        answer = self._answer(f"Which {by}s drive most of the cost?", summary, [r])
        answer["derived"] = {"source": "the query in results", "items_to_80_pct": top,
                             "items": len(rows), "share_of_items_pct": round(share_of_items, 1)}
        return answer

    def commitment_decision(self, scenarios: list[dict] | None = None, one_year_discount_pct: float = 26.0,
                            three_year_discount_pct: float = 40.0, max_monthly_loss: float = 0.0) -> dict:
        """Decision tree: which Savings Plan, if any, against usage growing, staying or falling."""
        self._require_trusted_data()
        r = self._query(GAPS, "g04_commitment_opportunity")
        floor = float(r["rows"][0]["floor_usd_per_hour"])
        d = decision.commitment_tree(floor, scenarios, one_year_discount_pct / 100,
                                     three_year_discount_pct / 100, max_monthly_loss)
        branches = {b["name"]: b for b in d["tree"]["children"]}
        rec = branches[d["recommended"]]
        money = lambda v: f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}"  # noqa: E731
        lines = "; ".join(
            f"{b['name']}: EMV {money(b['emv'])} a month, worst case {money(b['worst_case'])}"
            for b in d["tree"]["children"] if b["term_months"])
        summary = (
            f"Compute floor: ${floor:,.2f} an hour on demand (from the data). {lines}. "
            f"Recommended: {d['recommended']}, the best expected value whose worst case stays within "
            f"a {money(max_monthly_loss)} monthly loss"
            + (f" (it saves {money(rec['emv'])} a month on average, and keeps saving unless usage falls "
               f"more than {rec['break_even_usage_drop']:.0%} below the floor)" if rec["term_months"] else "")
            + "."
            + (f" The best EMV overall is {d['best_emv']}, but its worst case is outside the risk threshold."
               if d["best_emv"] != d["recommended"] else "")
            + (" A 3-year plan locks the commitment in for 36 months." if rec["term_months"] == 36 else "")
            + f" Assumptions to check: the discounts ({one_year_discount_pct:g}% for 1 year, "
            f"{three_year_discount_pct:g}% for 3 years; real rates vary), the scenarios and their "
            "probabilities. These are inputs, not facts: change them and the answer can change."
        )
        answer = self._answer("Which Savings Plan should we buy, if any?", summary, [r])
        answer["derived"] = {
            "source": "finops/assistant/decision.py, from the compute floor in the query in results",
            "method": "decision tree: each option x usage scenario; saving per hour = min(usage, commitment) "
                      "- commitment x (1 - discount); EMV = sum of probability x saving; the recommendation "
                      "is the best EMV whose worst case is within the risk threshold",
            **d,
        }
        return answer

    def commitment_utilization(self) -> dict:
        """Reservations and Savings Plans already bought: utilization, waste, renewals, and coverage by family."""
        self._require_trusted_data()
        u = self._query(ASSISTANT, "commitment_utilization")
        cov = self._query(ASSISTANT, "coverage_by_family")
        as_of = max((date.fromisoformat(r["last_charge_date"]) for r in u["rows"]), default=None)
        if as_of is None:
            raise commitments.ForecastRejected("No reservations or Savings Plans in the latest month's bill.")
        a = commitments.analyse(u["rows"], commitments.load_register(), as_of)
        money = lambda v: f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}"  # noqa: E731
        lines = "; ".join(
            f"{c['id']} ({c['type']}, {c['family']}, {c['account']}): {c['utilization_pct']}% used, "
            f"{money(c['unused_cost'])} unused, net saving {money(c['net_saving'])}"
            for c in a["commitments"])
        actions = " ".join(f"{c['id']}: {'; '.join(c['actions'])}." for c in a["commitments"]
                           if c["actions"] != ["healthy: no action"])
        rows = cov["rows"]
        uncovered = [r for r in rows if r["coverage_pct"] == 0]
        summary = (
            f"Commitments in the latest month: {lines}. Unused commitment cost {money(a['total_unused_cost'])} "
            "(paid for, nothing ran on it). "
            + (actions + " " if actions else "")
            + "Coverage by family: " + ", ".join(
                f"{r['service_name'].replace('Amazon ', '')} {r['family']} {r['coverage_pct']}%" for r in rows) + ". "
            + (f"{len(uncovered)} of {len(rows)} families have no commitment at all; for steady EC2, "
               "commitment_decision sizes a Savings Plan. " if uncovered else "")
            + "Utilization and coverage are measured from the bill; terms and end dates come from the "
              "commitment register (finops/commitments.yaml, modelled)."
        )
        answer = self._answer("How well are our reservations and Savings Plans used?", summary, [u, cov])
        answer["derived"] = {
            "source": "finops/assistant/commitments.py, from the two queries in results and finops/commitments.yaml",
            "method": "utilization = used / (used + unused); net saving = on-demand equivalent of the covered "
                      "usage - everything paid for the commitment; coverage = covered on-demand-equivalent cost "
                      "/ all on-demand-equivalent cost, by family",
            "as_of": as_of.isoformat(),
            **a,
        }
        return answer

    def anomaly_alerts(self, datadog: bool = False) -> dict:
        """Control-chart anomalies grouped into incidents, routed by team, checked against orders."""
        self._require_trusted_data()
        cc = self._query(ANOMALY, "control_chart")
        owners = self._query(ANOMALY, "account_owner")
        unit = self._query(CLOUD, "unit_cost")
        tags = self._query(GAPS, "g01_allocation")
        rules = anomaly.load_rules()
        a = anomaly.build_alerts(cc["rows"], {r["sub_account_name"]: r["owner"] for r in owners["rows"]},
                                 unit["rows"], tags["rows"][0]["pct_allocated"], rules)
        dc = a["driver_check"]
        if a["alerts"]:
            body = " ".join(f"{i + 1}. {x['severity'].upper()}, to {x['route_to']}: {x['explanation']}"
                            for i, x in enumerate(a["alerts"]))
            head = f"{len(a['alerts'])} incident(s). {body}"
        else:
            head = "No incidents: no account and service went outside its control limits."
        summary = (
            head
            + (f" {len(a['suppressed'])} suppressed as known events." if a["suppressed"] else "")
            + f" Driver check: cost per 1,000 orders {dc['unit_cost_growth_pct']:+.1f}% this month against "
              f"orders {dc['orders_growth_pct']:+.1f}%"
            + (f", above the {dc['limit_pct']:g}% limit: spend is outgrowing demand (to {dc['route_to']})."
               if dc["alert"] else ", within the limit.")
            + f" Team-level driver checks are {dc['team_checks']}."
            + " Limits: 3 standard deviations and $300 above normal, weekdays compared with weekdays."
        )
        answer = self._answer("Are there any cost anomalies to act on?", summary, [cc, owners, unit, tags])
        answer["derived"] = {
            "source": "finops/assistant/anomaly.py with finops/anomaly_rules.yaml, from the queries in results",
            "method": "control chart per account and service; consecutive days grouped; known events suppressed; "
                      "routed to the account's main owner tag; checked against order growth",
            **a,
        }
        if datadog:
            answer["derived"]["datadog_events"] = {
                "dry_run": True,
                "note": "Payloads for the Datadog Events API. Nothing was sent: posting them is a pipeline's job.",
                "events": [anomaly.to_datadog_event(x) for x in a["alerts"]],
            }
        return answer

    def ai_spend(self, routine_share_pct: float | None = None) -> dict:
        """FinOps for AI: Bedrock spend by model and team, unit cost per order, and the routing saving."""
        self._require_trusted_data()
        r = self._query(ASSISTANT, "ai_spend")
        unit = self._query(CLOUD, "unit_cost")
        catalog = ai.load_models()
        share = None if routine_share_pct is None else routine_share_pct / 100
        a = ai.analyse(r["rows"], {u["charge_month"]: u["orders"] for u in unit["rows"]},
                       {u["charge_month"]: u["spend"] for u in unit["rows"]}, catalog, share)
        rt = a["routing"]
        summary = (
            f"Amazon Bedrock in {a['month']}: ${a['spend']:,.0f}"
            + (f" ({a['growth_pct']:+.1f}% on the month before)" if a["growth_pct"] is not None else "")
            + f", {a['share_of_cloud_bill_pct']}% of the cloud bill, ${a['per_1000_orders']:,.2f} per 1,000 orders. "
            "By model: " + ", ".join(f"{m['model']} ${m['spend']:,.0f} (about {m['est_million_tokens']:,.0f}M tokens)"
                                     for m in a["by_model"])
            + ". By team: " + ", ".join(f"{t['team']} ${t['spend']:,.0f}" for t in a["by_team"]) + ". "
            f"The large model is {a['large_model_share_pct']}% of AI spend. If {rt['routine_share_of_large']:.0%} of its "
            f"traffic is routine and moves to {rt['small_model']}, that saves about ${rt['est_monthly_saving']:,.0f} a "
            "month. The routine share is an assumption to agree with each team, and the token counts and prices "
            "are modelled (finops/ai_models.yaml): check current Bedrock pricing before deciding."
        )
        answer = self._answer("What does AI (Amazon Bedrock) cost us, and how could it cost less?", summary, [r, unit])
        answer["derived"] = {
            "source": "finops/assistant/ai_spend.py with finops/ai_models.yaml, from the queries in results",
            "method": "tokens = cost / price per 1,000 tokens; routing saving = large-model spend x routine share "
                      "x (1 - small price / large price)",
            **a,
        }
        return answer

    def cost_review(self) -> dict:
        """The monthly cost review for leadership: one page drawn from the other tools, latest month."""
        self._require_trusted_data()
        spend, unit = self.monthly_spend(), self.unit_cost()
        budgets, outlook = self.budget_vs_actual(), self.year_end_outlook()
        pareto, alerts = self.cost_pareto(), self.anomaly_alerts()
        commits, savings, ai_cost = self.commitment_utilization(), self.savings_opportunities(), self.ai_spend()
        tags = self.tag_coverage()

        u = unit["results"][0]["rows"]
        last, prev = u[-1], u[-2]
        b, o = budgets["derived"], outlook["derived"]
        c, a, dc = commits["derived"], alerts["derived"]["alerts"], alerts["derived"]["driver_check"]
        pct_tagged = tags["results"][0]["rows"][0]["pct_allocated"]

        # Actions, largest monthly value first. Savings are estimates; costs to deliver them are not known yet.
        actions = []
        for label, finding in (("Buy a Compute Savings Plan (75% of the steady floor; see commitment_decision)", "savings_plan"),
                               ("Schedule non-production to office hours", "schedule"),
                               ("Add an S3 gateway endpoint instead of NAT", "nat_endpoint")):
            q, col, _ = self.FINDINGS[finding]
            row = next(r for res in savings["results"] for r in res["rows"] if col in r and res["source"].endswith(q))
            actions.append({"action": label, "monthly_value": float(row[col]), "owner": "platform",
                            "kind": "saving (estimate)"})
        for x in c["commitments"]:
            if x["id"] in c["under_used"]:
                actions.append({"action": f"Fix the under-used {x['type']} {x['id']} ({x['utilization_pct']}% used)",
                                "monthly_value": x["unused_cost"], "owner": x["account"], "kind": "waste"})
        for x in a:
            actions.append({"action": f"Explain the {x['service']} spike in {x['account']} ({x['start']} to {x['end']})",
                            "monthly_value": x["excess_cost"], "owner": x["route_to"], "kind": "incident"})
        actions.sort(key=lambda x: -x["monthly_value"])
        renewals = [x for x in c["commitments"] if x["id"] in c["renewals_due"]]

        money = lambda v: f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}"  # noqa: E731
        top = pareto["results"][0]["rows"][0]
        summary = (
            f"Cost review, {last['charge_month']}. "
            f"1. Spend ${last['spend']:,.0f}, {(last['spend'] / prev['spend'] - 1) * 100:+.1f}% on the month, against "
            f"orders {(last['orders'] / prev['orders'] - 1) * 100:+.1f}%: cost per 1,000 orders ${last['cost_per_1000_orders']:,.2f} "
            f"({dc['unit_cost_growth_pct']:+.1f}%). "
            + ("Spend is growing faster than the business. " if dc["alert"] else "Spend is keeping pace with the business. ")
            + 
            f"2. Budgets: {len(b['over'])} of {len(b['teams'])} teams over ({', '.join(b['over']) or 'none'}); on the pace so far, "
            f"{len(o['over_at_year_end'])} would finish the year over ({', '.join(o['over_at_year_end']) or 'none'}). "
            f"3. Ownership: {pct_tagged}% of cost is tagged, so {100 - pct_tagged:.1f}% has no owner and no budget. "
            f"4. Biggest driver: {top['item']}, {top['pct_of_total']}% of cost. "
            f"5. Incidents: {len(a)}"
            + (" (" + "; ".join(f"{x['account']} {x['service']}, {money(x['excess_cost'])}, to {x['route_to']}" for x in a) + ")"
               if a else "") + ". "
            f"6. Commitments: {money(c['total_unused_cost'])} a month paid for and unused"
            + (f"; renewal due: {', '.join(x['id'] + ' (ends ' + x['ends'] + ')' for x in renewals)}" if renewals else "")
            + ". "
            f"7. AI (Bedrock): {money(ai_cost['derived']['spend'])}, {ai_cost['derived']['share_of_cloud_bill_pct']}% of the bill. "
            "Top actions by monthly value: "
            + "; ".join(f"{i + 1}. {x['action']}, about {money(x['monthly_value'])} a month, owner {x['owner']}"
                        for i, x in enumerate(actions[:3]))
            + ". Savings are estimates to validate with the owning teams; their delivery costs aren't known yet, so run "
              "evaluate_investment with them before committing. Northwind is an illustrative company, so the figures are modelled."
        )
        sources = [spend, unit, budgets, outlook, pareto, alerts, commits, savings, ai_cost, tags]
        results, seen = [], set()
        for s in sources:
            for r in s["results"]:
                if r["source"] not in seen:
                    seen.add(r["source"])
                    results.append(r)
        answer = self._answer("What should leadership know about cloud cost this month?", summary, results)
        answer["derived"] = {
            "source": "cost_review in finops/assistant/tools.py, from the other tools' results",
            "month": last["charge_month"],
            "actions": actions,
            "sections": {"budgets": b, "year_end": {k: o[k] for k in ("period", "over_at_year_end", "total_budgeted_teams")},
                         "incidents": a, "driver_check": dc,
                         "commitments": {k: c[k] for k in ("total_unused_cost", "under_used", "renewals_due")},
                         "ai": {k: ai_cost["derived"][k] for k in ("spend", "share_of_cloud_bill_pct", "per_1000_orders")},
                         "tag_coverage_pct": pct_tagged},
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
