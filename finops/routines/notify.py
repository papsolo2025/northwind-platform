"""Where routine results go (Lab 11, part 1b): Slack for people to see, Jira for work to track.

- Slack: a short message to the #finops channel through an incoming webhook. The URL is a secret.
- Jira: one ticket per item a routine says needs doing (an incident, the monthly review, a failed
  data check, a budget at risk), in the project named by JIRA_PROJECT_KEY, through Jira Cloud's REST API with an API token. Before
  creating one, it searches for an open ticket with the same summary, so a re-run never duplicates.

Every destination is optional: if its settings aren't there, it is skipped with a note, and the
others still run. Nothing here reads or changes anything but the channel and the project named.
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from datetime import date, timedelta

RESPONSE_DAYS = {"high": 2, "medium": 5, "data": 1, "review": 20}  # working days to act


def add_working_days(start: date, days: int) -> date:
    d = start
    while days > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            days -= 1
    return d


def _send(req: urllib.request.Request, opener) -> bytes:
    with opener(req) as resp:
        return resp.read()


# ---------- Slack ----------

def slack_payload(title: str, lines: list[str], link: str | None = None) -> dict:
    text = f"*{title}*\n" + "\n".join(f"• {line}" for line in lines)
    if link:
        text += f"\n<{link}|Details>"
    return {"text": title, "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}]}


def post_slack(webhook_url: str, payload: dict, opener=urllib.request.urlopen) -> str:
    if not webhook_url.startswith("https://hooks.slack.com/"):
        raise ValueError("SLACK_WEBHOOK_URL must be a Slack incoming webhook (https://hooks.slack.com/...)")
    req = urllib.request.Request(webhook_url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    _send(req, opener)
    return "posted to Slack"


# ---------- Jira ----------

def adf(lines: list[str]) -> dict:
    """Jira Cloud descriptions use Atlassian Document Format: one paragraph per line here."""
    return {"type": "doc", "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in lines if line]}


class Jira:
    def __init__(self, base_url: str, email: str, token: str, project: str, opener=urllib.request.urlopen):
        if not base_url.startswith("https://"):
            raise ValueError("JIRA_BASE_URL must start with https://")
        self.base, self.project, self.opener = base_url.rstrip("/"), project, opener
        self.auth = "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()

    def _call(self, method: str, path: str, payload: dict) -> dict:
        req = urllib.request.Request(f"{self.base}{path}", data=json.dumps(payload).encode(), method=method,
                                     headers={"Authorization": self.auth, "Accept": "application/json",
                                              "Content-Type": "application/json"})
        return json.loads(_send(req, self.opener) or b"{}")

    def find_open(self, summary: str) -> str | None:
        quoted = summary.replace("\\", "\\\\").replace('"', '\\"')
        jql = f'project = "{self.project}" AND statusCategory != Done AND summary ~ "\\"{quoted}\\""'
        found = self._call("POST", "/rest/api/3/search/jql", {"jql": jql, "fields": ["summary"], "maxResults": 50})
        for issue in found.get("issues", []):
            if issue["fields"]["summary"] == summary:
                return issue["key"]
        return None

    def create(self, item: dict, today: date) -> str:
        existing = self.find_open(item["summary"])
        if existing:
            return f"{existing} already open"
        fields = {"project": {"key": self.project}, "issuetype": {"name": "Task"}, "summary": item["summary"],
                  "description": adf(item["lines"]), "labels": item["labels"],
                  "duedate": add_working_days(today, RESPONSE_DAYS[item["response"]]).isoformat()}
        try:
            made = self._call("POST", "/rest/api/3/issue", {"fields": fields})
        except urllib.error.HTTPError as exc:
            if exc.code != 400:
                raise
            fields.pop("duedate")  # some project screens have no due date field: create it without one
            made = self._call("POST", "/rest/api/3/issue", {"fields": fields})
        return f"{made['key']} created"
