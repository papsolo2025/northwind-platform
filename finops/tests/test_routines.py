"""Lab 11: the scheduled routines report the right things, stay quiet on quiet days, and never give
figures from data that failed the gate."""
import io
import json
import urllib.error

import pytest

from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner
from finops.routines import run as routines


@pytest.fixture()
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_daily_reports_the_incident_and_routes_it(tools):
    r = routines.run("daily", tools)
    assert r.post and r.gate_passed
    assert "checkout-prod" in r.body and "team:checkout" in r.labels and "finops-daily" in r.labels
    assert "passed 11 of 11" in r.body and "finops/sql/05_anomaly.sql#control_chart" in r.body


def test_a_quiet_day_opens_no_issue(tools, monkeypatch):
    real = tools.anomaly_alerts
    def quiet(*a, **k):
        out = real(*a, **k)
        out["derived"]["alerts"] = []
        return out
    monkeypatch.setattr(tools, "anomaly_alerts", quiet)
    r = routines.run("daily", tools)
    assert not r.post and "no incidents" in r.title


def test_weekly_lists_budgets_and_forecast(tools):
    r = routines.run("weekly", tools)
    assert r.post and "Over budget: checkout, payments" in r.body
    assert "Forecast by team" in r.body and "Untagged spend" in r.body


def test_monthly_has_review_commitments_and_outlook(tools):
    r = routines.run("monthly", tools)
    for words in ("Cost review", "### Actions", "### Commitments", "azr-vm-dsv5-analytics", "### Year-end outlook"):
        assert words in r.body


def test_failed_gate_gives_no_figures(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    month = sorted(control)[-1]
    control[month]["rows"] += 1                   # the bill has a row the invoice does not
    r = routines.run("monthly", FinOpsTools(LocalRunner(northwind_dir), control))
    assert not r.gate_passed and r.post and "no figures" in r.title
    assert "$271,544" not in r.body and "finops-data-quality" in r.labels


def test_exit_code_fails_the_pipeline_on_a_failed_gate(northwind_dir, tmp_path):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    control[sorted(control)[-1]]["rows"] += 1
    bad = tmp_path / "control.json"
    bad.write_text(json.dumps(control))
    code = routines.main(["--routine", "daily", "--local", str(northwind_dir), "--control", str(bad),
                          "--out", str(tmp_path / "out")])
    assert code == routines.GATE_FAILED
    assert "no figures" in (tmp_path / "out" / "report.md").read_text()


def test_unknown_routine_is_refused(tools):
    with pytest.raises(ValueError):
        routines.run("hourly", tools)


class FakeGitHub:
    """Stands in for the GitHub API: records calls, answers like the real one."""
    def __init__(self, open_titles=()):
        self.calls, self.open_titles = [], list(open_titles)

    def __call__(self, req):
        body = json.loads(req.data) if req.data else None
        self.calls.append((req.get_method(), req.full_url, body))
        if req.get_method() == "GET":
            data = [{"title": t, "html_url": "https://github.com/x/y/issues/1"} for t in self.open_titles]
        elif req.full_url.endswith("/labels"):
            raise urllib.error.HTTPError(req.full_url, 422, "exists", {}, io.BytesIO(b"{}"))
        else:
            data = {"html_url": "https://github.com/x/y/issues/2"}
        return io.BytesIO(json.dumps(data).encode())


def test_post_issue_opens_one_with_labels():
    gh = FakeGitHub()
    report = routines.Report("daily", "FinOps daily: 1 incident", "body", True, ["team:checkout"])
    assert routines.post_issue(report, "x/y", "token", opener=gh) == "opened: https://github.com/x/y/issues/2"
    method, url, body = gh.calls[-1]
    assert method == "POST" and url.endswith("/issues")
    assert body["labels"] == ["finops-routine", "team:checkout"] and body["title"] == report.title


def test_a_rerun_does_not_open_a_duplicate():
    gh = FakeGitHub(open_titles=["FinOps daily: 1 incident"])
    report = routines.Report("daily", "FinOps daily: 1 incident", "body", True)
    assert routines.post_issue(report, "x/y", "token", opener=gh).startswith("already open")
    assert [c[0] for c in gh.calls] == ["GET"]
