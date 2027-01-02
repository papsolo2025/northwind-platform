"""Lab 6: GitOps with Argo CD. The Orders API works, every workload follows the platform's rules
(pinned image, requests and limits, locked-down pod, team and cost labels), and Argo CD can only
deploy this repository's main branch into team namespaces."""
import importlib.util
import json
import os
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
GITOPS = ROOT / "gitops"
REPO = "https://github.com/papsolo2025/northwind-platform.git"
TEAMS = set(yaml.safe_load((ROOT / "finops/generator/northwind_config.yaml").read_text())["teams"])


def docs(folder: Path):
    for f in sorted(folder.rglob("*.yaml")):
        for d in yaml.safe_load_all(f.read_text()):
            if d:
                yield f, d


def of_kind(kind):
    return [(f, d) for f, d in docs(GITOPS) if d.get("kind") == kind]


def test_orders_api_serves_health_orders_and_metrics():
    spec = importlib.util.spec_from_file_location("orders_app", GITOPS / "orders-api/app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert json.loads(urllib.request.urlopen(f"{base}/healthz").read())["status"] == "ok"
        assert len(json.loads(urllib.request.urlopen(f"{base}/orders").read())["orders"]) == 3
        assert 'orders_api_requests_total{path="/orders"} 1' in urllib.request.urlopen(f"{base}/metrics").read().decode()
    finally:
        srv.shutdown()


# Exception (Lab 16): our own images, built in the codespace and loaded straight into k3d, have
# no registry digest yet. They are allowed only with imagePullPolicy Never, so the cluster never
# pulls that name from anywhere. Trivy reports the same gap (KSV-0125). The fix is a registry:
# CI pushes the image and writes its digest into Git, and then this exception goes.
LOCAL_IMAGE_PREFIX = "northwind/"


def test_every_workload_is_pinned_limited_and_locked_down():
    deployments = of_kind("Deployment")
    assert deployments
    for f, d in deployments:
        pod = d["spec"]["template"]["spec"]
        assert pod["securityContext"]["runAsNonRoot"] is True, f
        assert pod.get("automountServiceAccountToken") is False, f
        for c in pod["containers"]:
            if c.get("imagePullPolicy") == "Never" and c["image"].startswith(LOCAL_IMAGE_PREFIX):
                pass  # the one exception: see LOCAL_IMAGE_PREFIX
            else:
                assert re.search(r"@sha256:[0-9a-f]{64}$", c["image"]), f"{f}: image not pinned by digest"
            r = c["resources"]
            assert {"cpu", "memory"} <= set(r["requests"]) and {"cpu", "memory"} <= set(r["limits"]), f
            sc = c["securityContext"]
            assert sc["allowPrivilegeEscalation"] is False and sc["readOnlyRootFilesystem"] is True, f
            assert sc["capabilities"]["drop"] == ["ALL"], f
            assert c.get("readinessProbe") and c.get("livenessProbe"), f


def test_team_namespaces_carry_the_cost_labels():
    namespaces = of_kind("Namespace")
    assert namespaces
    for f, d in namespaces:
        meta = d["metadata"]
        assert meta["name"].startswith("team-"), f
        labels = meta["labels"]
        assert labels["team"] in TEAMS and meta["name"] == f"team-{labels['team']}", f
        assert re.fullmatch(r"CC-\d{4}", labels["cost_center"]) and labels["environment"] in {"dev", "staging", "prod"}, f
    for f, d in of_kind("Deployment"):                                        # pods carry them too (Lab 10)
        assert {"team", "cost_center"} <= set(d["spec"]["template"]["metadata"]["labels"]), f


def test_argo_cd_deploys_only_this_repo_on_main_into_team_namespaces():
    apps = of_kind("Application")
    assert {d["metadata"]["name"] for _, d in apps} >= {"root", "orders-api"}
    for f, d in apps:
        auto = d["spec"]["syncPolicy"]["automated"]
        assert auto["prune"] is True and auto["selfHeal"] is True, f
        if d["spec"]["project"] == "platform-tools":
            continue  # shared tools from pinned upstream charts: see test_opencost.py
        src = d["spec"]["source"]
        assert src["repoURL"] == REPO and src["targetRevision"] == "main", f
        if d["metadata"]["name"] != "root":
            assert d["spec"]["project"] == "northwind", f
            assert d["spec"]["destination"]["namespace"].startswith("team-"), f
            assert (ROOT / src["path"] / "kustomization.yaml").exists(), f
    projects = {d["metadata"]["name"]: d for _, d in of_kind("AppProject")}
    assert set(projects) == {"northwind", "platform-tools"}
    project = projects["northwind"]
    assert project["spec"]["sourceRepos"] == [REPO]
    assert [x["namespace"] for x in project["spec"]["destinations"]] == ["team-*"]
    assert project["spec"]["clusterResourceWhitelist"] == [{"group": "", "kind": "Namespace"}]


def test_lab6_script_checks_argo_cd_before_applying_it():
    script = (ROOT / "platform/scripts/lab6-up.sh").read_text()
    version = re.search(r"^ARGOCD_VERSION=(v[\d.]+)$", script, re.M).group(1)
    assert re.search(r"^ARGOCD_SHA256=[0-9a-f]{64}$", script, re.M)
    assert script.index("sha256sum -c") < script.index('kubectl apply -n argocd')
    assert f"argo-cd/${{ARGOCD_VERSION}}/manifests/install.yaml" in script and version.startswith("v3.")


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM is a Linux signal; CI runs this on Linux")
def test_orders_api_stops_cleanly_on_sigterm():
    """Kubernetes stops a pod with SIGTERM. The app must exit 0 within seconds, not wait to be killed."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(GITOPS / "orders-api/app.py")],
                            env={**os.environ, "PORT": str(port)}, stdout=subprocess.PIPE, text=True)
    try:
        for _ in range(50):                                                   # wait until it answers
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        started = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        assert proc.wait(timeout=5) == 0                                      # without the handler: -15
        assert time.monotonic() - started < 3
        assert "SIGTERM received" in proc.stdout.read()
    finally:
        if proc.poll() is None:
            proc.kill()


def test_orders_api_grace_period_is_capped():
    """NW-82 follow-up: a pod stopped before its SIGTERM handler loads waits 10 s, not 30."""
    [(_, dep)] = [(f, d) for f, d in of_kind("Deployment") if d["metadata"]["name"] == "orders-api"]
    assert dep["spec"]["template"]["spec"]["terminationGracePeriodSeconds"] == 10
