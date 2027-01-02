"""Lab 11 part 3: the Custodian dry run only ever reports, its policies are limited to dev and to the
fixes the role may make, and the daily routine turns this account's AWS budgets into tickets.
AWS and GitHub are simulated."""
import io
import json
import re
from datetime import date
from pathlib import Path

import yaml

from finops.custodian import summarise
from finops.routines import aws_budget
from finops.routines.run import Report

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "123456789012"

# Each Custodian action, and the AWS permission it needs: all in the role's CustodianDevFixes list.
ACTION_PERMISSION = {"mark-for-op": "ec2:CreateTags", "tag": "ec2:CreateTags", "release": "ec2:ReleaseAddress",
                     "retention": "logs:PutRetentionPolicy", "set-lifecycle": "ecr:PutLifecyclePolicy"}


def policies():
    return yaml.safe_load((ROOT / "finops/custodian/policies.yml").read_text())["policies"]


def test_every_policy_is_dev_only_and_never_deletes():
    allowed = (ROOT / "bootstrap/github_oidc.tf").read_text()
    for p in policies():
        assert {"tag:environment": "dev"} in p["filters"], p["name"]
        for action in p["actions"]:
            kind = action["type"]
            assert kind in ACTION_PERMISSION, f"{p['name']}: {kind} isn't an approved fix"
            assert f'"{ACTION_PERMISSION[kind]}"' in allowed                 # the role may do it, dev only
            assert kind not in {"delete", "terminate", "remove"}
    assert {p["name"] for p in policies()} == set(summarise.POLICIES)        # the report knows every policy


def test_workflow_always_dry_runs_with_a_locked_install():
    wf = yaml.safe_load((ROOT / ".github/workflows/custodian.yml").read_text())
    assert wf["permissions"] == {"contents": "read", "issues": "write", "id-token": "write"}
    steps = wf["jobs"]["dry-run"]["steps"]
    runs = "\n".join(s.get("run", "") for s in steps)
    assert "custodian run --dryrun" in runs and runs.count("custodian run") == 1
    assert "--require-hashes -r finops/custodian/requirements.txt" in runs
    dry = next(s for s in steps if s.get("name", "").startswith("dry run"))
    assert dry["env"]["AWS_ROLE_ARN"] == "${{ secrets.AWS_FINOPS_ROLE_ARN }}"
    assert not any("aws-actions" in s.get("uses", "") for s in steps)


def test_custodian_requirements_are_pinned_and_hashed():
    text = (ROOT / "finops/custodian/requirements.txt").read_text()
    packages = re.findall(r"^([a-z0-9-]+)==([\w.]+) \\$", text, re.M)
    assert ("c7n", "0.9.53") in packages and len(packages) >= 10
    blocks = re.split(r"^(?=[a-z0-9-]+==)", text, flags=re.M)[1:]
    assert all("--hash=sha256:" in b for b in blocks)                          # every package hash-checked


def fake_output(tmp_path, found):
    for policy, resources in found.items():
        (tmp_path / policy).mkdir(parents=True)
        (tmp_path / policy / "resources.json").write_text(json.dumps(resources))
    return tmp_path


def test_report_lists_findings_with_cost_and_no_account_id(tmp_path):
    out = fake_output(tmp_path, {
        "ebs-unattached": [{"VolumeId": "vol-1", "Size": 100, "VolumeType": "gp3"}],
        "eip-unassociated": [{"PublicIp": "203.0.113.9", "AllocationId": "eipalloc-1"}],
        "log-groups-without-retention": [{"logGroupName": f"/aws/lambda/x-{ACCOUNT}"}],
    })
    title, body, total = summarise.report(summarise.load(out), date(2027, 1, 4))
    assert total == 3 and title == "Custodian dry run: 3 resource(s) would be fixed (2027-W01)"
    assert "| ebs-unattached | 1 | Tag for deletion in 14 days | $8.00 |" in body
    assert "about $11.65 a month" in body and "changed nothing" in body
    assert ACCOUNT not in body and "<account>" in body


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_a_quiet_week_opens_nothing_and_a_rerun_doesnt_duplicate(tmp_path, monkeypatch, capsys):
    out = fake_output(tmp_path, {})
    summarise.main([str(out), "--post-issue"])
    assert "nothing to fix, no issue" in capsys.readouterr().out

    calls = []
    def opener(req):
        calls.append((req.get_method(), req.full_url))
        return Resp(json.dumps([{"title": "same", "html_url": "https://github.com/o/r/issues/9"}]).encode())
    assert summarise.post_issue("same", "body", "o/r", "t", opener) == "already open: https://github.com/o/r/issues/9"
    assert [m for m, _ in calls] == ["GET"]


class FakeBudgets:
    def __init__(self, budgets):
        self.budgets = budgets

    def client(self, name):
        if name == "sts":
            return type("STS", (), {"get_caller_identity": lambda s: {"Account": ACCOUNT}})()
        outer = self
        return type("Budgets", (), {"describe_budgets": lambda s, AccountId: {"Budgets": outer.budgets}})()


def budget(actual, forecast, limit=50):
    return {"BudgetName": "finops-data-platform-monthly", "BudgetType": "COST", "BudgetLimit": {"Amount": str(limit)},
            "CalculatedSpend": {"ActualSpend": {"Amount": str(actual)}, "ForecastedSpend": {"Amount": str(forecast)}}}


def quiet_daily():
    return Report("daily", "FinOps daily: no incidents (2026-11)", "No incidents.", post=False, labels=["finops-daily"])


def test_over_budget_raises_a_high_ticket_even_on_a_quiet_day():
    r = aws_budget.apply(quiet_daily(), aws_budget.read(FakeBudgets([budget(55, 70)])), today=date(2027, 1, 20))
    assert r.post and "AWS budget at risk" in r.title and "finops-budget" in r.labels
    t = r.tickets[0]
    assert t["summary"] == "AWS budget at risk: finops-data-platform-monthly (2027-01)" and t["response"] == "high"
    assert "$55.00 of $50.00 (110%)" in r.body and r.slack[0].startswith("HIGH")


def test_forecast_over_budget_is_medium_and_within_budget_is_one_line():
    r = aws_budget.apply(quiet_daily(), aws_budget.read(FakeBudgets([budget(30, 60)])), today=date(2027, 1, 20))
    assert r.tickets[0]["response"] == "medium" and "forecast $60.00 (120%)" in r.body
    ok = aws_budget.apply(quiet_daily(), aws_budget.read(FakeBudgets([budget(10, 20)])))
    assert not ok.post and not ok.tickets and "$10.00 of $50.00 (20%)" in ok.body


def test_unreadable_budgets_are_noted_not_fatal():
    r = aws_budget.apply(quiet_daily(), None, error="AccessDenied: not authorized to perform budgets:ViewBudget")
    assert not r.post and "Not checked this run: AccessDenied" in r.body and r.gate_passed


def test_routines_role_may_view_budgets_only():
    tf = (ROOT / "bootstrap/github_routines.tf").read_text()
    assert '"budgets:ViewBudget"' in tf and "budget/*" in tf
    assert not re.search(r'"budgets:(Modify|Create|Delete|Update)', tf)
