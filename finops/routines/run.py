"""Scheduled FinOps routines (Lab 11): the daily, weekly and monthly checks, run without anyone asking.

    python finops/routines/run.py --routine daily --local data/northwind
    python finops/routines/run.py --routine monthly --athena --control data/northwind/control_totals.json

Each routine calls the assistant's tested tools directly, without the AI, so the same data gives
the same report every time, at no AI cost. It writes the report as Markdown (to --out and to the
GitHub job summary) and, with --post-issue, opens a GitHub issue for people to act on.

- daily:   anomaly incidents. An issue only when there is one: a quiet day posts nothing.
- weekly:  budgets against actuals, and the forecast by team.
- monthly: the leadership cost review, commitments and renewals, and the year-end outlook.

The quality gate runs first. If the data fails it, the report says so and gives no figures,
and the script exits 2, which fails the pipeline: nobody gets numbers that don't match the bill.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # run as a script from anywhere in the repo
    sys.path.insert(0, str(ROOT))

from finops.assistant.tools import DataNotTrusted, FinOpsTools  # noqa: E402

ROUTINES = ("daily", "weekly", "monthly")
LABEL = "finops-routine"
GATE_FAILED = 2


@dataclass
class Report:
    routine: str
    title: str
    body: str
    post: bool                      # open an issue for it?
    labels: list[str] = field(default_factory=list)
    gate_passed: bool = True


def money(v: float) -> str:
    return f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}"


def sources(answers: list[dict]) -> str:
    seen = []
    for a in answers:
        for r in a["results"]:
            if r["source"] not in seen:
                seen.append(r["source"])
    return "\n".join(f"- `{s}`" for s in seen)


def footer(tools: FinOpsTools, answers: list[dict]) -> str:
    g = tools.data_quality()
    return (f"\n\n---\nData quality: passed {g['passed_checks']} of {g['total_checks']} checks against the "
            f"invoice before any figure was given.\n\nQueries behind these figures:\n{sources(answers)}\n\n"
            "Savings are estimates until the owning team confirms them. Northwind is an illustrative company, "
            "so its figures are modelled.")


def daily(tools: FinOpsTools) -> Report:
    a = tools.anomaly_alerts()
    alerts = a["derived"]["alerts"]
    month = tools.unit_cost()["results"][0]["rows"][-1]["charge_month"]
    if not alerts:
        return Report("daily", f"FinOps daily: no incidents ({month})",
                      "No account and service went outside its control limits." + footer(tools, [a]), post=False)
    rows = "\n".join(f"| {x['severity']} | {x['account']} | {x['service']} | {x['start']} to {x['end']} | "
                     f"{money(x['excess_cost'])} | {x['route_to']} | {'yes' if x['demand_explains_it'] else 'no'} |"
                     for x in alerts)
    owners = sorted({x["route_to"] for x in alerts})
    body = (f"**{len(alerts)} incident(s) to act on.** Each owner: confirm the cause, or say if it was planned "
            "(planned events go in `finops/anomaly_rules.yaml` so they don't alert again).\n\n"
            "| Severity | Account | Service | Days | Over normal | Owner | Demand explains it? |\n"
            "| --- | --- | --- | --- | --- | --- | --- |\n" + rows
            + "\n\n" + "\n".join(f"- {x['explanation']}" for x in alerts)
            + f"\n\nDriver check: {a['derived']['driver_check']['unit_cost_growth_pct']:+.1f}% cost per 1,000 orders "
              f"against {a['derived']['driver_check']['orders_growth_pct']:+.1f}% orders."
            + footer(tools, [a]))
    worst = max(alerts, key=lambda x: x["excess_cost"])
    return Report("daily", f"FinOps daily: {len(alerts)} incident(s), largest {money(worst['excess_cost'])} in "
                           f"{worst['account']} ({month})",
                  body, post=True, labels=[f"team:{o}" for o in owners] + ["finops-daily"])


def weekly(tools: FinOpsTools) -> Report:
    b = tools.budget_vs_actual()
    f = tools.forecast_spend(3, "team")
    d = b["derived"]
    rows = "\n".join(f"| {t['team']} | {money(t['actual'])} | {money(t['budget'])} | {t['pct_of_budget']}% | {t['status']} |"
                     for t in sorted(d["teams"], key=lambda t: -t["pct_of_budget"]))
    fc = "\n".join(f"| {g['owner']} | {money(g['low'])} to {money(g['high'])} |" for g in f["derived"]["groups"])
    body = (f"**Over budget: {', '.join(d['over']) or 'none'}. At risk: {', '.join(d['at_risk']) or 'none'}.**\n\n"
            f"Budgets, {d['month']}:\n\n| Team | Actual | Budget | Used | Status |\n| --- | --- | --- | --- | --- |\n{rows}\n\n"
            f"Untagged spend, which no budget covers: {money(d['untagged_spend'])} ({d['untagged_share_pct']}% of spend).\n\n"
            f"Forecast by team, next 3 months (low to high):\n\n| Team | Range |\n| --- | --- |\n{fc}"
            + footer(tools, [b, f]))
    return Report("weekly", f"FinOps weekly: {len(d['over'])} team(s) over budget ({d['month']})", body,
                  post=True, labels=["finops-weekly"])


def monthly(tools: FinOpsTools) -> Report:
    r = tools.cost_review()
    c = tools.commitment_utilization()
    o = tools.year_end_outlook()
    actions = "\n".join(f"{i + 1}. {x['action']}: about {money(x['monthly_value'])} a month, owner {x['owner']} ({x['kind']})"
                        for i, x in enumerate(r["derived"]["actions"][:5]))
    commits = "\n".join(f"| {x['id']} | {x['type']} | {x['utilization_pct']}% | {money(x['unused_cost'])} | "
                        f"{x['ends']} | {'; '.join(x['actions'])} |" for x in c["derived"]["commitments"])
    yo = "\n".join(f"| {t['team']} | {money(t['bac'])} | {money(t['eac'])} | {money(t['vac'])} | "
                   f"{'' if t['tcpi'] is None else t['tcpi']} |" for t in o["derived"]["teams"])
    body = (f"{r['summary']}\n\n### Actions, largest first\n\n{actions}\n\n"
            "### Commitments\n\n| Id | Type | Used | Unused a month | Ends | Action |\n| --- | --- | --- | --- | --- | --- |\n"
            f"{commits}\n\n### Year-end outlook ({o['derived']['period']['from']} to {o['derived']['period']['to']})\n\n"
            "| Team | Budget (BAC) | Estimate (EAC) | Variance (VAC) | TCPI |\n| --- | --- | --- | --- | --- |\n"
            f"{yo}" + footer(tools, [r, c, o]))
    return Report("monthly", f"FinOps monthly cost review ({r['derived']['month']})", body,
                  post=True, labels=["finops-monthly"])


def run(routine: str, tools: FinOpsTools) -> Report:
    if routine not in ROUTINES:
        raise ValueError(f"routine must be one of {', '.join(ROUTINES)}")
    gate = tools.data_quality(force=True)
    if not gate["passed"]:
        failed = "\n".join(f"- {c['check']}: {c['detail']}" for c in gate["checks"] if not c["passed"])
        return Report(routine, f"FinOps {routine}: data failed its quality checks, no figures this run",
                      f"The bill did not match the invoice, so this run gives no figures.\n\nFailed checks:\n{failed}\n\n"
                      "Reload the month and rerun the gate; the next run will report as normal.",
                      post=True, labels=["finops-data-quality"], gate_passed=False)
    try:
        return {"daily": daily, "weekly": weekly, "monthly": monthly}[routine](tools)
    except DataNotTrusted as exc:  # the gate can fail between checks; never report figures then
        return Report(routine, f"FinOps {routine}: data failed its quality checks, no figures this run",
                      str(exc), post=True, labels=["finops-data-quality"], gate_passed=False)


# ---------- GitHub issues ----------

def github(method: str, url: str, token: str, payload: dict | None = None, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, method=method, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "northwind-finops"})
    with opener(req) as resp:
        return json.loads(resp.read() or b"null")


def post_issue(report: Report, repo: str, token: str, opener=urllib.request.urlopen) -> str:
    """Open an issue for the report, unless an open one already has the same title (a re-run)."""
    api = f"https://api.github.com/repos/{repo}"
    open_issues = github("GET", f"{api}/issues?state=open&labels={LABEL}&per_page=100", token, opener=opener)
    for i in open_issues:
        if i["title"] == report.title:
            return f"already open: {i['html_url']}"
    labels = [LABEL, *report.labels]
    for name in labels:  # create missing labels; 422 means it already exists
        try:
            github("POST", f"{api}/labels", token, {"name": name, "color": "0e8a16"}, opener=opener)
        except urllib.error.HTTPError as exc:
            if exc.code != 422:
                raise
    issue = github("POST", f"{api}/issues", token, {"title": report.title, "body": report.body, "labels": labels},
                   opener=opener)
    return f"opened: {issue['html_url']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run a scheduled FinOps routine")
    ap.add_argument("--routine", required=True, choices=ROUTINES)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--local", help="folder with generated Northwind CSVs")
    src.add_argument("--athena", action="store_true", help="query finops.northwind_curated in Athena")
    ap.add_argument("--control", help="control_totals.json (default: <local>/control_totals.json)")
    ap.add_argument("--out", help="folder to write report.md and report.json into")
    ap.add_argument("--post-issue", action="store_true",
                    help="open a GitHub issue (needs GITHUB_TOKEN and GITHUB_REPOSITORY)")
    args = ap.parse_args(argv)

    if args.local:
        from finops.common.athena import LocalRunner
        runner = LocalRunner(args.local)
    else:
        from finops.common.athena import AthenaRunner
        runner = AthenaRunner()
    control_path = args.control or (str(Path(args.local) / "control_totals.json") if args.local else None)
    if not control_path:
        ap.error("--athena needs --control, the control totals to reconcile against")
    tools = FinOpsTools(runner, json.loads(Path(control_path).read_text()))

    report = run(args.routine, tools)
    text = f"# {report.title}\n\n{report.body}\n"
    print(text)
    if args.out:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "report.md").write_text(text)
        (out / "report.json").write_text(json.dumps(report.__dict__, indent=2))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as fh:
            fh.write(text)
    if args.post_issue:
        if report.post:
            print(post_issue(report, os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]))
        else:
            print("nothing to act on: no issue opened")
    return 0 if report.gate_passed else GATE_FAILED


if __name__ == "__main__":
    sys.exit(main())
