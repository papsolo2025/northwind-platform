"""Lab 11 part 1b: routine results reach Slack and Jira, once, and a missing setting never breaks a run.
The Slack webhook and the Jira API are simulated: nothing is sent."""
import io
import json
import urllib.error
from datetime import date

import pytest

from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner
from finops.routines import notify
from finops.routines import run as routines

ENV = {"GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "x/y", "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/T/B/K",
       "JIRA_BASE_URL": "https://northwind.atlassian.net", "JIRA_EMAIL": "me@example.com", "JIRA_API_TOKEN": "j",
       "JIRA_PROJECT_KEY": "FINOPS"}


class FakeApis:
    """Answers like GitHub, Slack and Jira; records every call."""
    def __init__(self, open_jira=(), reject_duedate=False):
        self.calls, self.open_jira, self.reject_duedate, self.created = [], list(open_jira), reject_duedate, 0

    def __call__(self, req):
        body = json.loads(req.data) if req.data else None
        url, method = req.full_url, req.get_method()
        self.calls.append((method, url, body, dict(req.header_items())))
        if "api.github.com" in url:
            data = [] if method == "GET" else {"html_url": "https://github.com/x/y/issues/7"}
            if url.endswith("/labels"):
                raise urllib.error.HTTPError(url, 422, "exists", {}, io.BytesIO(b"{}"))
        elif "hooks.slack.com" in url:
            return io.BytesIO(b"ok")
        elif url.endswith("/search/jql"):
            data = {"issues": [{"key": "FINOPS-1", "fields": {"summary": s}} for s in self.open_jira]}
        else:  # create issue
            if self.reject_duedate and "duedate" in body["fields"]:
                raise urllib.error.HTTPError(url, 400, "no duedate field", {}, io.BytesIO(b"{}"))
            self.created += 1
            data = {"key": f"FINOPS-{10 + self.created}"}
        return io.BytesIO(json.dumps(data).encode())

    def sent(self, fragment):
        return [c for c in self.calls if fragment in c[1]]


@pytest.fixture()
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_daily_incident_reaches_all_three(tools):
    report, api = routines.run("daily", tools), FakeApis()
    assert routines.deliver(report, {"github", "slack", "jira"}, ENV, opener=api, today=date(2027, 1, 1))
    slack = api.sent("hooks.slack.com")[0][2]["blocks"][0]["text"]["text"]
    assert "checkout-prod" in slack and "issues/7" in slack              # Slack links to the GitHub issue
    created = [c for c in api.sent("/rest/api/3/issue") if c[0] == "POST"]
    fields = created[0][2]["fields"]
    assert fields["project"]["key"] == "FINOPS" and "team-checkout" in fields["labels"]
    assert fields["duedate"] == "2027-01-05"                              # high: 2 working days after Fri Jan 1
    assert created[0][3]["Authorization"].startswith("Basic ")


def test_jira_does_not_duplicate_an_open_ticket(tools):
    report = routines.run("daily", tools)
    api = FakeApis(open_jira=[report.tickets[0]["summary"]])
    routines.deliver(report, {"jira"}, ENV, opener=api)
    assert api.created == 0


def test_jira_retries_without_a_due_date_when_the_screen_has_none(tools):
    api = FakeApis(reject_duedate=True)
    assert routines.deliver(routines.run("monthly", tools), {"jira"}, ENV, opener=api)
    assert api.created == 1


def test_missing_settings_skip_that_target_only(tools, capsys):
    api = FakeApis()
    env = {k: v for k, v in ENV.items() if not k.startswith("JIRA")}
    assert routines.deliver(routines.run("monthly", tools), {"github", "slack", "jira"}, env, opener=api)
    assert api.sent("hooks.slack.com") and not api.sent("atlassian")
    assert "jira skipped, not set: JIRA_BASE_URL" in capsys.readouterr().out


def test_quiet_day_sends_nothing(tools, monkeypatch):
    real = tools.anomaly_alerts
    def quiet(*a, **k):
        out = real(*a, **k)
        out["derived"]["alerts"] = []
        return out
    monkeypatch.setattr(tools, "anomaly_alerts", quiet)
    api = FakeApis()
    assert routines.deliver(routines.run("daily", tools), {"github", "slack", "jira"}, ENV, opener=api)
    assert api.calls == []


def test_a_failed_target_fails_the_run_after_the_others(tools):
    def broken_slack(req):
        if "hooks.slack.com" in req.full_url:
            raise urllib.error.URLError("down")
        return FakeApis()(req)
    assert not routines.deliver(routines.run("monthly", tools), {"github", "slack", "jira"}, ENV, opener=broken_slack)


def test_only_a_slack_webhook_url_is_accepted():
    with pytest.raises(ValueError):
        notify.post_slack("https://example.com/collect", {"text": "x"})


def test_working_days_skip_the_weekend():
    assert notify.add_working_days(date(2027, 1, 1), 2) == date(2027, 1, 5)   # Fri + 2 = Tue
    assert notify.add_working_days(date(2027, 1, 4), 5) == date(2027, 1, 11)  # Mon + 5 = next Mon
