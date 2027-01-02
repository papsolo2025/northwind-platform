"""Lab 10: OpenCost and Prometheus as pinned, narrowly allowed platform tools, and the cost report."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

from finops.opencost.report import render, rows_from

ROOT = Path(__file__).resolve().parents[2]
REPO = "https://github.com/papsolo2025/northwind-platform.git"


def load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text())


# ---------- the report ----------

SAMPLE = {"code": 200, "data": [{
    "team-platform": {"cpuCoreRequestAverage": 0.1, "cpuCoreUsageAverage": 0.003,
                      "ramByteRequestAverage": 256 * 2**20, "ramByteUsageAverage": 144 * 2**20,
                      "totalCost": 0.004, "totalEfficiency": 0.25, "minutes": 60},
    "monitoring": {"cpuCoreRequestAverage": 0.1, "cpuCoreUsageAverage": 0.08,
                   "totalCost": 0.006, "totalEfficiency": 1.2, "minutes": 60},
    "__idle__": {"totalCost": 0.2, "minutes": 60},
}]}


def test_report_rows_idle_cost_and_monthly_rate():
    rows = {r["name"]: r for r in rows_from(SAMPLE)}
    assert [r["name"] for r in rows_from(SAMPLE)] == ["__idle__", "monitoring", "team-platform"]
    agent = rows["team-platform"]
    assert agent["cpu_request_m"] == pytest.approx(100) and agent["cpu_used_m"] == pytest.approx(3)
    assert agent["ram_request_mib"] == pytest.approx(256)
    assert agent["idle_cost"] == pytest.approx(0.003)          # 75% of $0.004 bought nothing
    assert agent["per_month"] == pytest.approx(0.004 * 730)    # one hour of data, times 730
    assert rows["monitoring"]["idle_cost"] == 0                # using more than requested: no idle
    assert rows["__idle__"]["idle_cost"] == pytest.approx(0.2)


def test_report_total_leaves_out_unrequested_capacity():
    text = render(rows_from(SAMPLE), "1h", "namespace")
    total = re.search(r"^total\s+([\d.]+)", text, re.M).group(1)
    assert float(total) == pytest.approx(0.010)  # the two namespaces, not __idle__
    assert "Requested but unused: $0.0030 of $0.0100 (30%)" in text
    assert "__idle__ is node capacity nobody requested" in text


def test_report_refuses_an_error_and_handles_no_data():
    with pytest.raises(ValueError, match="500"):
        rows_from({"code": 500, "message": "boom"})
    assert rows_from({"code": 200, "data": []}) == []


def test_report_reads_a_saved_answer(tmp_path, capsys):
    import sys
    from finops.opencost import report
    f = tmp_path / "answer.json"
    f.write_text(json.dumps(SAMPLE))
    sys.argv = ["report.py", "--file", str(f)]
    assert report.main() == 0
    assert "team-platform" in capsys.readouterr().out


def test_report_asks_opencost_for_the_idle_line(monkeypatch):
    """OpenCost ignores parameters it doesn't know, so a wrong name fails silently: check the query."""
    import io
    from finops.opencost import report
    asked = []

    def fake_urlopen(url, timeout):
        asked.append(url)
        return io.BytesIO(json.dumps(SAMPLE).encode())

    monkeypatch.setattr(report.urllib.request, "urlopen", fake_urlopen)
    report.fetch("http://localhost:9003", "1h", "namespace")
    [url] = asked
    assert url.startswith("http://localhost:9003/allocation/compute?")
    assert "includeIdle=true" in url and "accumulate=true" in url and "aggregate=namespace" in url


# ---------- prices ----------

def test_prices_split_an_m7g_large():
    model = load("platform/opencost/values.yaml")["opencost"]["customPricing"]["costModel"]
    hourly = 2 * float(model["CPU"]) + 8 * float(model["RAM"])  # 2 vCPU, 8 GiB
    assert hourly == pytest.approx(0.0816, rel=0.01)
    assert float(model["storage"]) * 730 == pytest.approx(0.08, rel=0.01)  # gp3 per GiB-month


# ---------- wiring ----------

def test_opencost_reads_our_prometheus_and_prometheus_scrapes_opencost():
    oc = load("platform/opencost/values.yaml")["opencost"]["prometheus"]["internal"]
    prom_app = load("gitops/apps/prometheus.yaml")
    assert oc["serviceName"] == f"{prom_app['metadata']['name']}-server"  # release name + -server
    assert oc["namespaceName"] == prom_app["spec"]["destination"]["namespace"]
    prom = load("platform/monitoring/prometheus-values.yaml")
    [job] = yaml.safe_load(prom["extraScrapeConfigs"])
    oc_app = load("gitops/apps/opencost.yaml")
    assert job["honor_labels"] is True
    assert job["dns_sd_configs"][0]["names"] == [f"opencost.{oc_app['spec']['destination']['namespace']}"]
    assert job["dns_sd_configs"][0]["port"] == 9003


def test_prometheus_is_kept_small():
    prom = load("platform/monitoring/prometheus-values.yaml")
    for extra in ("alertmanager", "prometheus-pushgateway", "prometheus-node-exporter", "kube-state-metrics"):
        assert prom[extra]["enabled"] is False, extra
    server = prom["server"]
    assert server["retention"] == "2d"
    assert set(server["resources"]) == {"requests", "limits"}


# ---------- Argo CD: pinned charts, narrow project ----------

@pytest.mark.parametrize("name", ["prometheus", "opencost"])
def test_tool_apps_pin_the_chart_and_take_settings_from_this_repo(name):
    app = load(f"gitops/apps/{name}.yaml")
    chart, values = app["spec"]["sources"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", chart["targetRevision"])  # one exact version, no ranges
    assert values == {"repoURL": REPO, "targetRevision": "main", "ref": "values"}
    [vf] = chart["helm"]["valueFiles"]
    assert vf.startswith("$values/") and (ROOT / vf.removeprefix("$values/")).exists()
    spec = app["spec"]
    assert spec["project"] == "platform-tools"
    assert spec["syncPolicy"]["automated"] == {"prune": True, "selfHeal": True}
    labels = spec["syncPolicy"]["managedNamespaceMetadata"]["labels"]
    assert labels["team"] == "platform" and labels["cost_center"] == "CC-1010"


def test_platform_project_allows_only_what_the_tools_need():
    project = load("gitops/apps/platform-project.yaml")["spec"]
    charts = {load(f"gitops/apps/{n}.yaml")["spec"]["sources"][0]["repoURL"] for n in ("prometheus", "opencost")}
    assert set(project["sourceRepos"]) == charts | {REPO}
    assert sorted(d["namespace"] for d in project["destinations"]) == ["monitoring", "opencost"]
    assert project["clusterResourceWhitelist"] == [
        {"group": "", "kind": "Namespace"},
        {"group": "rbac.authorization.k8s.io", "kind": "ClusterRole"},
        {"group": "rbac.authorization.k8s.io", "kind": "ClusterRoleBinding"},
    ]
