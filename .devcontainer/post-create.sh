#!/usr/bin/env bash
# Runs once when the codespace is created: installs the tools that have no devcontainer feature.
#
# Every download is pinned to a version AND checked against the SHA-256 its project
# publishes, so a changed or tampered file stops the build instead of being installed.
# To upgrade a tool: change its version and checksum together, in one reviewed pull request.
set -euo pipefail

TMP=$(mktemp -d)

# get <url> <sha256> <file>: download into $TMP and verify, or stop
get() {
  curl -fsSL -o "$TMP/$3" "$1"
  echo "$2  $TMP/$3" | sha256sum -c -
}

# k3d: Kubernetes inside Docker (Labs 6-10)
get https://github.com/k3d-io/k3d/releases/download/v5.9.0/k3d-linux-amd64 \
  06d8f25bc3a971c4eb29e0ff08429b180402db0f4dec838c9eac427e296800a0 k3d
sudo install "$TMP/k3d" /usr/local/bin/k3d

# Kyverno CLI: Kubernetes policies (Labs 8-9)
get https://github.com/kyverno/kyverno/releases/download/v1.13.2/kyverno-cli_v1.13.2_linux_x86_64.tar.gz \
  c0a85e8d8e855a879ddabbf19568fd80c3095a46f3f686cd4d2653cf0ab6601f kyverno.tgz
tar -xzf "$TMP/kyverno.tgz" -C "$TMP" kyverno && sudo install "$TMP/kyverno" /usr/local/bin/

# kubeconform: Kubernetes manifest checks (Lab 8)
get https://github.com/yannh/kubeconform/releases/download/v0.6.7/kubeconform-linux-amd64.tar.gz \
  95f14e87aa28c09d5941f11bd024c1d02fdc0303ccaa23f61cef67bc92619d73 kc.tgz
tar -xzf "$TMP/kc.tgz" -C "$TMP" kubeconform && sudo install "$TMP/kubeconform" /usr/local/bin/

# OPA: runs and formats Rego (Lab 4)
get https://github.com/open-policy-agent/opa/releases/download/v1.23.3/opa_linux_amd64_static \
  eb9f15fa31dcef64b0becae753dbd3e27ec6fe7641748614d4ea7903af50bd1c opa
sudo install "$TMP/opa" /usr/local/bin/opa

# Conftest: runs the Rego policies on Terraform (Lab 4); same version and checksum as CI
get https://github.com/open-policy-agent/conftest/releases/download/v0.71.0/conftest_0.71.0_Linux_x86_64.tar.gz \
  765dfefdf0730693d7541ea0147e10d530a54ed257bbfec055ff34c837ffdf72 conftest.tgz
tar -xzf "$TMP/conftest.tgz" -C "$TMP" conftest && sudo install "$TMP/conftest" /usr/local/bin/

# k6: load tests (Lab 9)
get https://github.com/grafana/k6/releases/download/v0.55.0/k6-v0.55.0-linux-amd64.tar.gz \
  47a43a8dbb4c1f5d5bd7b8ed6a1b8c83b35546acf989b78400b4e6ce3adaf628 k6.tgz
tar -xzf "$TMP/k6.tgz" -C "$TMP" && sudo install "$TMP"/k6-*/k6 /usr/local/bin/

# Argo Rollouts kubectl plugin: canary releases (Lab 12)
get https://github.com/argoproj/argo-rollouts/releases/download/v1.11.0/kubectl-argo-rollouts-linux-amd64 \
  92df089d553c103842471212928b4f041619f0e6efbe86ebdf3f53298b6f41c6 kubectl-argo-rollouts
sudo install "$TMP/kubectl-argo-rollouts" /usr/local/bin/kubectl-argo-rollouts

rm -rf "$TMP"

# Python packages for every lab. pip itself is pinned, so a new pip release can't
# change how packages install without a reviewed change here.
python -m pip install pip==26.3.1
if [ -f requirements-dev.txt ]; then
  pip install -r requirements-dev.txt
fi

# pre-commit hooks (gitleaks etc.), once .pre-commit-config.yaml exists
if [ -f .pre-commit-config.yaml ] && command -v pre-commit >/dev/null; then
  pre-commit install
fi

echo "Toolkit ready. Next: aws configure sso, then terraform login (HCP Terraform)."
