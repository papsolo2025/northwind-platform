"""Lab 16: the FinOps agent as a service. The front door, the limits, the metrics and the audit
log, tested through real HTTP requests to the app; plus the image and the cluster manifests."""
from __future__ import annotations

import io
import json
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

starlette_testclient = pytest.importorskip("starlette.testclient")
pytest.importorskip("prometheus_client")

from finops.agent import http_server as hs  # noqa: E402
from finops.agent.observability import RateLimiter, count_rows  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
AGENT = ROOT / "gitops/finops-agent"
TOKEN = "a" * 40
ACCEPT = "application/json, text/event-stream"


@pytest.fixture()
def token_dir(tmp_path):
    d = tmp_path / "tokens"
    d.mkdir()
    (d / "engineer").write_text(TOKEN + "\n")
    (d / "..data").mkdir()  # a mounted Secret has these; they must be ignored
    return d


def make_client(northwind_dir, token_dir, **kw):
    audit = io.StringIO()
    app, parts = hs.build_app(str(northwind_dir), str(token_dir), audit_stream=audit, **kw)
    client = starlette_testclient.TestClient(app, base_url="http://localhost:8080")
    return client, parts, audit


def call(client, tool, args=None, token=TOKEN, rid=1):
    headers = {"Accept": ACCEPT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = {"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}}
    return client.post("/mcp", headers=headers, json=body)


def audit_lines(audit):
    return [json.loads(line) for line in audit.getvalue().splitlines()]


def metric(client, name):
    text = client.get("/metrics").text
    return {line.split(" ")[0]: float(line.split(" ")[1]) for line in text.splitlines()
            if line.startswith(name)}


# ---------- the front door ----------

def test_no_token_or_wrong_token_is_refused(northwind_dir, token_dir):
    client, _, audit = make_client(northwind_dir, token_dir)
    with client:
        assert call(client, "cost_by_team", token=None).status_code == 401
        r = call(client, "cost_by_team", token="b" * 40)
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
        assert metric(client, "finops_agent_auth_failures_total") == {"finops_agent_auth_failures_total": 2.0}
    assert audit.getvalue() == ""  # refused before any tool ran


def test_same_tools_over_http_as_over_stdio(northwind_dir, token_dir):
    from finops.assistant.server import build_server
    stdio_tools = {t.name for t in __import__("asyncio").run(build_server(_tools(northwind_dir)).list_tools())}
    client, _, _ = make_client(northwind_dir, token_dir)
    with client:
        r = client.post("/mcp", headers={"Authorization": f"Bearer {TOKEN}", "Accept": ACCEPT},
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    http_tools = {t["name"] for t in r.json()["result"]["tools"]}
    assert r.status_code == 200 and http_tools == stdio_tools and len(http_tools) == 21


def test_unknown_host_is_refused(northwind_dir, token_dir):
    client, _, _ = make_client(northwind_dir, token_dir)
    with client:
        r = client.post("/mcp", headers={"Authorization": f"Bearer {TOKEN}", "Accept": ACCEPT, "Host": "evil.example"},
                        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 421  # DNS rebinding protection


def test_refuses_to_start_without_tokens_or_with_a_short_one(northwind_dir, tmp_path):
    empty = tmp_path / "none"
    empty.mkdir()
    with pytest.raises(SystemExit, match="refusing to start"):
        hs.build_app(str(northwind_dir), str(empty))
    short = tmp_path / "short"
    short.mkdir()
    (short / "engineer").write_text("tooshort")
    with pytest.raises(SystemExit, match="shorter than 32"):
        hs.build_app(str(northwind_dir), str(short))


# ---------- metrics and the audit log ----------

def test_a_call_adds_one_metric_and_one_audit_line(northwind_dir, token_dir):
    client, _, audit = make_client(northwind_dir, token_dir)
    with client:
        r = call(client, "cost_by_team", rid=7)
        assert r.status_code == 200 and r.json()["result"]["isError"] is False
        calls = metric(client, "finops_agent_tool_calls_total")
        rows = metric(client, "finops_agent_rows_returned_total")
    assert calls == {'finops_agent_tool_calls_total{status="ok",tool="cost_by_team"}': 1.0}
    [line] = audit_lines(audit)
    assert line["caller"] == "engineer" and line["tool"] == "cost_by_team" and line["status"] == "ok"
    assert line["request_id"] == 7 and line["rows"] > 0
    assert rows == {'finops_agent_rows_returned_total{tool="cost_by_team"}': float(line["rows"])}
    assert TOKEN not in audit.getvalue()


def test_count_rows_reads_the_json_text_the_sdk_sends():
    result = {"content": [{"type": "text", "text": json.dumps({"results": [{"rows": [1, 2]}, {"rows": [3]}]})}]}
    assert count_rows(result) == 3
    assert count_rows({"content": [{"type": "text", "text": "not json"}]}) == 0


# ---------- limits ----------

def test_a_runaway_loop_is_rate_limited(northwind_dir, token_dir):
    client, _, audit = make_client(northwind_dir, token_dir, burst=3, rate_per_min=1)
    with client:
        results = [call(client, "cost_by_team", rid=i).json()["result"] for i in range(10)]
        calls = metric(client, "finops_agent_tool_calls_total")
    assert [r["isError"] for r in results] == [False] * 3 + [True] * 7
    assert "rate limit" in results[-1]["content"][0]["text"]
    assert calls['finops_agent_tool_calls_total{status="rate_limited",tool="cost_by_team"}'] == 7.0
    assert [line["status"] for line in audit_lines(audit)].count("rate_limited") == 7


def test_rate_limiter_refills_over_time():
    now = [0.0]
    limiter = RateLimiter(per_minute=60, burst=2, clock=lambda: now[0])
    assert [limiter.allow("a") for _ in range(3)] == [True, True, False]
    assert limiter.allow("b")  # each caller has its own bucket
    now[0] += 1.0  # one call a second comes back
    assert limiter.allow("a") and not limiter.allow("a")


def test_a_slow_tool_is_stopped_by_the_timeout(northwind_dir, token_dir):
    client, parts, audit = make_client(northwind_dir, token_dir, timeout_s=0.3)
    parts["tools"].monthly_spend = lambda: time.sleep(2) or {}
    with client:
        result = call(client, "monthly_spend").json()["result"]
    assert result["isError"] and "longer than 0.3 s" in result["content"][0]["text"]
    assert audit_lines(audit)[0]["status"] == "timeout"


def test_oversized_arguments_are_refused(northwind_dir, token_dir):
    client, _, audit = make_client(northwind_dir, token_dir, max_arg_bytes=1000)
    with client:
        result = call(client, "run_query", {"sql": "SELECT 1 " + "-- x" * 400}).json()["result"]
    assert result["isError"] and "larger than 1000 bytes" in result["content"][0]["text"]
    line = audit_lines(audit)[0]
    assert line["status"] == "too_large" and len(line["args"]) <= 503  # the audit line is capped too


# ---------- health ----------

def test_health_and_readiness(northwind_dir, token_dir, tmp_path):
    client, _, _ = make_client(northwind_dir, token_dir)
    with client:
        assert client.get("/healthz").status_code == 200
        r = client.get("/readyz")
        assert r.status_code == 200 and "passed 11 of 11" in r.text
    copy = tmp_path / "data"
    copy.mkdir()
    for f in Path(northwind_dir).iterdir():
        (copy / f.name).write_bytes(f.read_bytes())
    client, _, _ = make_client(copy, token_dir)
    (copy / "orders.csv").unlink()
    with client:
        assert client.get("/healthz").status_code == 503
        assert client.get("/readyz").status_code == 503


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is a POSIX signal")
def test_agent_stops_cleanly_on_sigterm(northwind_dir, token_dir):
    proc = subprocess.Popen([sys.executable, "-m", "finops.agent.http_server", "--data", str(northwind_dir),
                             "--tokens", str(token_dir), "--port", "18765"], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.time() + 20
        while time.time() < deadline and '"event": "start"' not in (proc.stdout.readline() or ""):
            pass
        time.sleep(1)
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 0
    finally:
        proc.kill()


# ---------- the image and the cluster ----------

def _tools(northwind_dir):
    from finops.assistant.tools import FinOpsTools
    from finops.common.athena import LocalRunner
    control = json.loads((Path(northwind_dir) / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(str(northwind_dir)), control)


def test_agent_requirements_are_pinned_and_hashed():
    text = (ROOT / "finops/agent/requirements.txt").read_text()
    packages = re.findall(r"^([a-z0-9][a-z0-9._-]*)==\S+ \\$", text, re.M)
    assert len(packages) >= 30
    for block in re.split(r"\n(?=[a-z0-9])", text.split("\n", 4)[-1]):
        if re.match(r"[a-z0-9]", block):
            assert "--hash=sha256:" in block, block.splitlines()[0]


def test_dockerfile_is_pinned_and_non_root():
    text = (ROOT / "finops/agent/Dockerfile").read_text()
    assert re.search(r"^FROM python:3\.12-bookworm@sha256:[0-9a-f]{64}$", text, re.M)
    assert "--require-hashes" in text
    assert re.search(r"^USER 10001:10001$", text, re.M)
    assert "check_quality.py" in text  # bad data never becomes an image


def _docs(path):
    return [d for d in yaml.safe_load_all(path.read_text()) if d]


def test_agent_pod_is_locked_down():
    [dep] = _docs(AGENT / "deployment.yaml")
    pod = dep["spec"]["template"]["spec"]
    [c] = pod["containers"]
    assert pod["automountServiceAccountToken"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert c["securityContext"] == {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                    "capabilities": {"drop": ["ALL"]}}
    assert set(c["resources"]) == {"requests", "limits"}
    assert re.fullmatch(r"northwind/finops-agent:\d+\.\d+\.\d+", c["image"])
    assert c["readinessProbe"]["httpGet"]["path"] == "/readyz"
    assert c["livenessProbe"]["httpGet"]["path"] == "/healthz"
    assert pod["terminationGracePeriodSeconds"] == 10
    # The token comes from a Secret volume, never from an environment variable or Git.
    assert all("TOKEN" not in e["name"] for e in c["env"])
    assert {"name": "tokens", "secret": {"secretName": "finops-agent-tokens", "defaultMode": 0o440}} in pod["volumes"]
    assert not list(AGENT.glob("*secret*"))


def test_agent_network_is_closed():
    [pol] = _docs(AGENT / "networkpolicy.yaml")
    assert pol["spec"]["policyTypes"] == ["Ingress", "Egress"]
    assert pol["spec"]["egress"] == []  # no way out
    peers = {(r["from"][0]["namespaceSelector"]["matchLabels"]["kubernetes.io/metadata.name"],
              r["from"][0]["podSelector"]["matchLabels"]["app.kubernetes.io/name"]) for r in pol["spec"]["ingress"]}
    assert peers == {("kube-system", "traefik"), ("monitoring", "prometheus")}  # the ingress and the metrics reader
    assert all(len(r["from"]) == 1 and r["ports"] == [{"port": "http"}] for r in pol["spec"]["ingress"])
    [ing] = _docs(AGENT / "ingress.yaml")
    paths = [p["path"] for r in ing["spec"]["rules"] for p in r["http"]["paths"]]
    assert paths == ["/mcp"]  # health and metrics are not published


def test_agent_app_follows_the_project_rules():
    [app] = _docs(ROOT / "gitops/apps/finops-agent.yaml")
    assert app["spec"]["project"] == "northwind"
    assert app["spec"]["source"]["path"] == "gitops/finops-agent"
    assert app["spec"]["destination"]["namespace"] == "team-platform"
    assert app["spec"]["syncPolicy"]["automated"] == {"prune": True, "selfHeal": True}
    [ns] = _docs(AGENT / "namespace.yaml")
    assert ns["metadata"]["labels"]["cost_center"] == "CC-1010"
    # The script builds whatever tag deployment.yaml names, so the two can't drift apart.
    assert "gitops/finops-agent/deployment.yaml" in (ROOT / "platform/scripts/lab16-agent.sh").read_text()
