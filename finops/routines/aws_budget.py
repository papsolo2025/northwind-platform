"""The account's own AWS budgets, checked by the daily routine (Lab 11, part 3).

The Northwind bill is modelled, but the platform that analyses it runs in a real AWS account with
a real monthly budget (finops/terraform: finops-data-platform-monthly). AWS Budgets already emails
at 50% and 100%; an email reaches one inbox and has no owner or due date. This turns the same
signal into the routine's usual outputs: a line in the report, a Slack message and a Jira ticket.

- actual spend at or over the limit:   high, due in 2 working days
- forecast at or over the limit:       medium, due in 5 working days
- otherwise:                           one line in the report, nothing raised

Only runs when the routine reads AWS (--athena). Needs budgets:ViewBudget, which the routines
role has. If the budgets can't be read, the report says so and the routine carries on: the
budget check is an extra, and the cost figures above it are still checked and valid.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass
class BudgetStatus:
    name: str
    limit: float
    actual: float
    forecast: float | None

    @property
    def actual_pct(self) -> float:
        return 100 * self.actual / self.limit if self.limit else 0.0

    @property
    def forecast_pct(self) -> float | None:
        return None if self.forecast is None or not self.limit else 100 * self.forecast / self.limit

    @property
    def severity(self) -> str | None:
        if self.actual_pct >= 100:
            return "high"
        if (self.forecast_pct or 0) >= 100:
            return "medium"
        return None

    def line(self) -> str:
        fc = "" if self.forecast is None else f", forecast ${self.forecast:,.2f} ({self.forecast_pct:.0f}%)"
        return f"{self.name}: ${self.actual:,.2f} of ${self.limit:,.2f} ({self.actual_pct:.0f}%){fc}"


def read(sess) -> list[BudgetStatus]:
    account = sess.client("sts").get_caller_identity()["Account"]
    out = []
    for b in sess.client("budgets").describe_budgets(AccountId=account).get("Budgets", []):
        if b.get("BudgetType") != "COST":
            continue
        spend = b.get("CalculatedSpend", {})
        forecast = spend.get("ForecastedSpend")
        out.append(BudgetStatus(b["BudgetName"], float(b["BudgetLimit"]["Amount"]),
                                float(spend.get("ActualSpend", {}).get("Amount", 0)),
                                None if forecast is None else float(forecast["Amount"])))
    return out


def apply(report, budgets: list[BudgetStatus] | None, error: str | None = None, today: date | None = None):
    """Add the budget section to a daily report, and raise what needs raising."""
    month = (today or date.today()).strftime("%Y-%m")
    if error is not None:
        report.body += f"\n\n### This account's AWS budgets\nNot checked this run: {error[:300]}"
        return report
    if not budgets:
        return report
    section = [f"\n\n### This account's AWS budgets ({month}, the platform's own real spend)"]
    section += [f"- {b.line()}" + (f" — **{b.severity}**" if b.severity else "") for b in budgets]
    report.body += "\n".join(section)
    at_risk = [b for b in budgets if b.severity]
    if not at_risk:
        return report
    if not report.post:  # a quiet day with a budget at risk still posts
        report.title = f"FinOps daily: AWS budget at risk ({', '.join(b.name for b in at_risk)})"
        report.post = True
    for b in at_risk:
        word = "over budget" if b.severity == "high" else "forecast over budget"
        report.slack.append(f"{b.severity.upper()}: AWS budget {b.name} {word}: {b.line()}")
        report.tickets.append({
            "summary": f"AWS budget at risk: {b.name} ({month})",  # one ticket per budget per month
            "lines": [f"{b.line()}.", f"Severity: {b.severity} ({word}).",
                      "Find what grew (Cost Explorer, or the assistant's monthly tools), then cut it or raise the "
                      "budget with a reason."],
            "labels": ["finops", "finops-budget", f"severity-{b.severity}"],
            "response": b.severity,
        })
    report.labels = sorted(set(report.labels) | {"finops-budget"})
    return report
