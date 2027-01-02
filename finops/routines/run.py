"""Scheduled FinOps routines (Lab 11): the daily, weekly and monthly checks, run without anyone asking.

    python finops/routines/run.py --routine daily --local data/northwind
    python finops/routines/run.py --routine monthly --athena --control data/northwind/control_totals.json
    python finops/routines/run.py --routine daily --athena --control aws     # in GitHub Actions (part 2)

Each routine calls the assistant's tested tools directly, without the AI, so the same data gives
the same report every time, at no AI cost. It writes the report as Markdown (to --out and to the
GitHub job summary) and sends it where people work: --notify github,slack,jira opens a GitHub
issue, posts to Slack and creates Jira tickets (finops/routines/notify.py). --post-issue is short
for --notify github.

- daily:   anomaly incidents. An issue only when there is one: a quiet day posts nothing.
- weekly:  budgets against actuals, and the forecast by team.
- monthly: the leadership cost review, commitments and renewals, and the year-end outlook.

The quality gate runs first. If the data fails it, the report says so and gives no figures,
and the script exits 2, which fails the pipeline: nobody gets numbers that don't match the bill.
If Athena can't be reached at all (no access, no table, a failed query), the report says that
instead, with no figures, and the script also exits 2.

With --athena in GitHub Actions, AWS_ROUTINES_ROLE_ARN names the read-only routines role; the job
signs in to it through OIDC (finops/common/aws_session.py), so no AWS keys are stored anywhere.
--control aws reads the control totals from the raw bucket, where the load script put them.
In Athena mode the daily routine also checks this account's own AWS budgets (aws_budget.py) and
raises a ticket when spend or the forecast reaches the limit.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:  # run as a script from anywhere in the repo
    sys.path.insert(0, str(ROOT))

from finops.assistant.tools import DataNotTrusted, FinOpsTools  # noqa: E402
from finops.common.athena import AthenaUnavailable  # noqa: E402
from finops.routines import notify  # noqa: E402

ROUTINES = ("daily", "weekly", "monthly")
LABEL = "finops-routine"
GATE_FAILED = 2
NOTIFY_FAILED = 1


@dataclass
class Report:
    routine: str
    title: str
    body: str
    post: bool                      # open an issue for it?
    labels: list[str] = field(default_factory=list)
    gate_passed: bool = True
    slack: list[str] = field(default_factory=list)    # the lines of the Slack message
    tickets: list[dict] = field(default_factory=list)  # Jira work items: summary, lines, labels, response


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
    tickets = [{"summary": f"FinOps incident: {x['service']} in {x['account']}, {x['start']} to {x['end']}",
                "lines": [x["explanation"], f"Owner: {x['route_to']}. Severity: {x['severity']}.",
                          "Confirm the cause, or add the planned event to finops/anomaly_rules.yaml."],
                "labels": ["finops", "finops-incident", f"team-{x['route_to']}", f"severity-{x['severity']}"],
                "response": x["severity"]} for x in alerts]
    slack = [f"{x['severity'].upper()}: {x['service']} in {x['account']}, {money(x['excess_cost'])} over normal, "
             f"owner {x['route_to']}" for x in alerts]
    return Report("daily", f"FinOps daily: {len(alerts)} incident(s), largest {money(worst['excess_cost'])} in "
                           f"{worst['account']} ({month})",
                  body, post=True, labels=[f"team:{o}" for o in owners] + ["finops-daily"],
                  slack=slack, tickets=tickets)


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
    slack = [f"Over budget: {', '.join(d['over']) or 'none'}", f"At risk: {', '.join(d['at_risk']) or 'none'}",
             f"Untagged, no budget: {money(d['untagged_spend'])} ({d['untagged_share_pct']}%)"]
    return Report("weekly", f"FinOps weekly: {len(d['over'])} team(s) over budget ({d['month']})", body,
                  post=True, labels=["finops-weekly"], slack=slack)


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
    top = r["derived"]["actions"][:3]
    ticket = {"summary": f"FinOps monthly cost review ({r['derived']['month']})",
              "lines": ["Actions, largest first:"]
              + [f"{i + 1}. {x['action']}: about {money(x['monthly_value'])} a month, owner {x['owner']}"
                 for i, x in enumerate(r["derived"]["actions"][:5])]
              + ["Savings are estimates until the owning team confirms them."],
              "labels": ["finops", "finops-review"], "response": "review"}
    slack = [f"{x['action']}: about {money(x['monthly_value'])} a month ({x['owner']})" for x in top]
    return Report("monthly", f"FinOps monthly cost review ({r['derived']['month']})", body,
                  post=True, labels=["finops-monthly"], slack=slack, tickets=[ticket])


def data_failed(routine: str, body: str) -> Report:
    title = f"FinOps {routine}: data failed its quality checks, no figures this run"
    return Report(routine, title, body, post=True, labels=["finops-data-quality"], gate_passed=False,
                  slack=["No figures this run: the bill did not match the invoice.", "Reload the month and rerun the gate."],
                  tickets=[{"summary": f"FinOps data failed its quality checks ({date.today().isoformat()})",
                            "lines": [body[:2000]], "labels": ["finops", "finops-data-quality"], "response": "data"}])


def redact(text: str) -> str:
    """Remove AWS account IDs: this text goes to a public GitHub issue, and masking only covers the log."""
    return re.sub(r"(?<!\d)\d{12}(?!\d)", "<account>", text)


def data_unreachable(routine: str, reason: str) -> Report:
    reason = redact(reason)
    title = f"FinOps {routine}: could not reach the cost data, no figures this run"
    body = (f"The routine could not read the bill in Athena, so this run gives no figures.\n\n"
            f"What AWS said: {reason[:500]}\n\nCheck the routines role (secret AWS_ROUTINES_ROLE_ARN), that the "
            "data platform is deployed and that finops.northwind_curated exists; then run the routine again.")
    return Report(routine, title, body, post=True, labels=["finops-data-quality"], gate_passed=False,
                  slack=["No figures this run: the routine could not reach the cost data.",
                         "Check the routines role and the data platform, then rerun."],
                  tickets=[{"summary": f"FinOps routine could not reach the cost data ({date.today().isoformat()})",
                            "lines": [body[:2000]], "labels": ["finops", "finops-data-quality"], "response": "data"}])


def run(routine: str, tools: FinOpsTools) -> Report:
    if routine not in ROUTINES:
        raise ValueError(f"routine must be one of {', '.join(ROUTINES)}")
    try:
        return _run(routine, tools)
    except AthenaUnavailable as exc:  # no data at all is also a reason to give no figures
        return data_unreachable(routine, str(exc))


def _run(routine: str, tools: FinOpsTools) -> Report:
    gate = tools.data_quality(force=True)
    if not gate["passed"]:
        failed = "\n".join(f"- {c['check']}: {c['detail']}" for c in gate["checks"] if not c["passed"])
        return data_failed(routine, f"The bill did not match the invoice, so this run gives no figures.\n\n"
                                    f"Failed checks:\n{failed}\n\nReload the month and rerun the gate; the next run "
                                    "will report as normal.")
    try:
        return {"daily": daily, "weekly": weekly, "monthly": monthly}[routine](tools)
    except DataNotTrusted as exc:  # the gate can fail between checks; never report figures then
        return data_failed(routine, str(exc))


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
    ap.add_argument("--control", help="control_totals.json (default: <local>/control_totals.json), or 'aws' to "
                                      "read it from the raw bucket")
    ap.add_argument("--region", default=os.environ.get("AWS_REGION", "us-west-2"))
    ap.add_argument("--out", help="folder to write report.md and report.json into")
    ap.add_argument("--post-issue", action="store_true", help="short for --notify github")
    ap.add_argument("--notify", default="",
                    help="comma-separated: github (GITHUB_TOKEN, GITHUB_REPOSITORY), slack (SLACK_WEBHOOK_URL), "
                         "jira (JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN, JIRA_PROJECT_KEY)")
    args = ap.parse_args(argv)

    control_path = args.control or (str(Path(args.local) / "control_totals.json") if args.local else None)
    if not control_path:
        ap.error("--athena needs --control, the control totals to reconcile against")
    if control_path == "aws" and args.local:
        ap.error("--control aws goes with --athena")

    if args.local:
        from finops.common.athena import LocalRunner
        tools = FinOpsTools(LocalRunner(args.local), json.loads(Path(control_path).read_text()))
        report = run(args.routine, tools)
    else:
        report = athena_report(args.routine, args.region, control_path)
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
    targets = {t.strip() for t in args.notify.split(",") if t.strip()} | ({"github"} if args.post_issue else set())
    unknown = targets - {"github", "slack", "jira"}
    if unknown:
        ap.error(f"unknown --notify target(s): {', '.join(sorted(unknown))}")
    notified_ok = deliver(report, targets, os.environ)
    if not report.gate_passed:
        return GATE_FAILED
    return 0 if notified_ok else NOTIFY_FAILED


def athena_report(routine: str, region: str, control_path: str, env=os.environ) -> Report:
    """Sign in (OIDC in GitHub Actions), read the control totals, and run the routine against Athena.
    Any AWS failure before the first query becomes the same 'could not reach the data' report."""
    from botocore.exceptions import BotoCoreError, ClientError

    from finops.common import aws_session
    from finops.common.athena import AthenaRunner
    try:
        sess = aws_session.session(region, env.get("AWS_ROUTINES_ROLE_ARN"), env)
        control = (aws_session.control_totals(sess, env) if control_path == "aws"
                   else json.loads(Path(control_path).read_text()))
        runner = AthenaRunner(region=region, session=sess)
    except (BotoCoreError, ClientError, RuntimeError, OSError, ValueError) as exc:
        return data_unreachable(routine, str(exc))
    report = run(routine, FinOpsTools(runner, control))
    if routine == "daily" and report.gate_passed:  # part 3: the account's own budgets
        from finops.routines import aws_budget
        try:
            report = aws_budget.apply(report, aws_budget.read(sess))
        except (BotoCoreError, ClientError) as exc:
            report = aws_budget.apply(report, None, error=redact(str(exc)))
    return report


def deliver(report: Report, targets: set[str], env, opener=urllib.request.urlopen, today: date | None = None) -> bool:
    """Send the report to each target. A missing setting skips that target; an error is printed and
    makes the run fail, after the other targets have had their turn."""
    if not report.post:
        if targets:
            print("nothing to act on: no issue, message or ticket")
        return True
    ok, link = True, None
    today = today or date.today()

    def missing(*names):
        gone = [n for n in names if not env.get(n)]
        return f"not set: {', '.join(gone)}" if gone else None

    if "github" in targets:
        if why := missing("GITHUB_TOKEN", "GITHUB_REPOSITORY"):
            print(f"github skipped, {why}")
        else:
            try:
                result = post_issue(report, env["GITHUB_REPOSITORY"], env["GITHUB_TOKEN"], opener=opener)
                link = result.split(": ", 1)[1]
                print(f"github: {result}")
            except Exception as exc:  # noqa: BLE001 - report and carry on to the next target
                ok = False
                print(f"github failed: {exc}")
    if "slack" in targets:
        if why := missing("SLACK_WEBHOOK_URL"):
            print(f"slack skipped, {why}")
        else:
            try:
                print("slack: " + notify.post_slack(env["SLACK_WEBHOOK_URL"],
                                                    notify.slack_payload(report.title, report.slack, link), opener))
            except Exception as exc:  # noqa: BLE001
                ok = False
                print(f"slack failed: {exc}")
    if "jira" in targets and report.tickets:
        if why := missing("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN", "JIRA_PROJECT_KEY"):
            print(f"jira skipped, {why}")
        else:
            try:
                jira = notify.Jira(env["JIRA_BASE_URL"], env["JIRA_EMAIL"], env["JIRA_API_TOKEN"],
                                   env["JIRA_PROJECT_KEY"], opener)
                for t in report.tickets:
                    item = {**t, "lines": t["lines"] + ([f"GitHub issue: {link}"] if link else [])}
                    print(f"jira: {jira.create(item, today)}")
            except Exception as exc:  # noqa: BLE001
                ok = False
                print(f"jira failed: {exc}")
    return ok


if __name__ == "__main__":
    sys.exit(main())
