"""Turn a Cloud Custodian dry run into a report people can act on (Lab 11, part 3).

    python finops/custodian/summarise.py /tmp/custodian                # print the report
    python finops/custodian/summarise.py /tmp/custodian --post-issue   # and open a GitHub issue

Custodian writes <output>/<policy>/resources.json for each policy. This lists what each policy
found and the fix it would make, with a monthly cost estimate where the waste has a list price.
Nothing was changed: the workflow always runs Custodian with --dryrun.

A quiet week opens no issue. A re-run in the same week doesn't open a second one. AWS account IDs
are removed, because the issue is public. Standard library only: it runs in Custodian's own
locked install, apart from the project's dependencies.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

# What each policy would do, and how to name what it found.
POLICIES = {
    "ebs-unattached": ("Tag for deletion in 14 days", lambda r: f"{r.get('VolumeId')} ({r.get('Size')} GiB {r.get('VolumeType', '')})".strip()),
    "eip-unassociated": ("Release", lambda r: f"{r.get('PublicIp')} ({r.get('AllocationId')})"),
    "log-groups-without-retention": ("Keep 30 days", lambda r: str(r.get("logGroupName"))),
    "ecr-without-lifecycle": ("Keep the last 10 images", lambda r: str(r.get("repositoryName"))),
    "ec2-missing-cost-tags": ("Tag for review", lambda r: f"{r.get('InstanceId')} ({r.get('InstanceType')})"),
}

# List prices, us-west-2, for waste that is billed whether or not it's used. Estimates only.
EBS_PER_GIB_MONTH = {"gp3": 0.08, "gp2": 0.10, "io1": 0.125, "io2": 0.125, "st1": 0.045, "sc1": 0.015, "standard": 0.05}
EIP_PER_MONTH = 0.005 * 730  # public IPv4 address, $0.005 an hour
LABEL = "finops-custodian"


def redact(text: str) -> str:
    return re.sub(r"(?<!\d)\d{12}(?!\d)", "<account>", text)


def monthly_cost(policy: str, resource: dict) -> float:
    if policy == "ebs-unattached":
        return float(resource.get("Size") or 0) * EBS_PER_GIB_MONTH.get(resource.get("VolumeType", "gp3"), 0.08)
    if policy == "eip-unassociated":
        return EIP_PER_MONTH
    return 0.0


def load(output: Path) -> dict[str, list[dict]]:
    found = {}
    for policy in POLICIES:
        path = output / policy / "resources.json"
        found[policy] = json.loads(path.read_text()) if path.exists() else []
    return found


def report(found: dict[str, list[dict]], today: date | None = None) -> tuple[str, str, int]:
    """Return (title, Markdown body, number of resources)."""
    today = today or date.today()
    year, week, _ = today.isocalendar()
    total = sum(len(v) for v in found.values())
    cost = sum(monthly_cost(p, r) for p, rs in found.items() for r in rs)
    title = (f"Custodian dry run: {total} resource(s) would be fixed ({year}-W{week:02d})" if total
             else f"Custodian dry run: nothing to fix ({year}-W{week:02d})")
    lines = ["Cloud Custodian checked the dev account and **changed nothing** (dry run). "
             "Each owner: confirm the fix, or tag the resource to say why it should stay.", "",
             "| Policy | Found | Would | Est. monthly cost |", "| --- | --- | --- | --- |"]
    for policy, resources in found.items():
        action = POLICIES[policy][0]
        est = sum(monthly_cost(policy, r) for r in resources)
        lines.append(f"| {policy} | {len(resources)} | {action} | {f'${est:,.2f}' if est else '-'} |")
    for policy, resources in found.items():
        if resources:
            lines += ["", f"**{policy}**"] + [f"- {POLICIES[policy][1](r)}" for r in resources[:50]]
            if len(resources) > 50:
                lines.append(f"- … and {len(resources) - 50} more")
    lines += ["", f"Waste with a list price: about ${cost:,.2f} a month (us-west-2 list prices; an estimate).",
              "", "Policies: `finops/custodian/policies.yml`. Every policy only matches resources tagged "
              "environment=dev, and no policy deletes or terminates anything."]
    return title, redact("\n".join(lines)), total


def github(method: str, url: str, token: str, payload: dict | None = None, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, method=method, data=None if payload is None else json.dumps(payload).encode(),
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "northwind-finops"})
    with opener(req) as resp:
        return json.loads(resp.read() or b"null")


def post_issue(title: str, body: str, repo: str, token: str, opener=urllib.request.urlopen) -> str:
    api = f"https://api.github.com/repos/{repo}"
    for issue in github("GET", f"{api}/issues?state=open&labels={LABEL}&per_page=100", token, opener=opener):
        if issue["title"] == title:
            return f"already open: {issue['html_url']}"
    try:
        github("POST", f"{api}/labels", token, {"name": LABEL, "color": "5319e7"}, opener=opener)
    except urllib.error.HTTPError as exc:
        if exc.code != 422:  # 422: the label already exists
            raise
    issue = github("POST", f"{api}/issues", token, {"title": title, "body": body, "labels": [LABEL]}, opener=opener)
    return f"opened: {issue['html_url']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Summarise a Cloud Custodian dry run")
    ap.add_argument("output", help="the folder Custodian wrote to (custodian run -s)")
    ap.add_argument("--post-issue", action="store_true", help="open a GitHub issue when something was found")
    args = ap.parse_args(argv)

    title, body, total = report(load(Path(args.output)))
    text = f"# {title}\n\n{body}\n"
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as fh:
            fh.write(text)
    if args.post_issue:
        if not total:
            print("github: nothing to fix, no issue")
        elif not (os.environ.get("GITHUB_TOKEN") and os.environ.get("GITHUB_REPOSITORY")):
            print("github: skipped (GITHUB_TOKEN or GITHUB_REPOSITORY not set)")
        else:
            print("github:", post_issue(title, body, os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
