#!/usr/bin/env bash
# Runs once when the codespace is created: installs the tools that have no devcontainer feature.
set -euo pipefail

# k3d: Kubernetes inside Docker (Labs 6-10)
curl -fsSL https://raw.githubusercontent.com/k3d-io/k3d/main/install.sh | bash

# Policy and manifest checkers, and the k6 load tester (Labs 4, 8, 9)
TMP=$(mktemp -d)
curl -fsSL -o "$TMP/kyverno.tgz" https://github.com/kyverno/kyverno/releases/download/v1.13.2/kyverno-cli_v1.13.2_linux_x86_64.tar.gz
tar -xzf "$TMP/kyverno.tgz" -C "$TMP" kyverno && sudo install "$TMP/kyverno" /usr/local/bin/
curl -fsSL -o "$TMP/kc.tgz" https://github.com/yannh/kubeconform/releases/download/v0.6.7/kubeconform-linux-amd64.tar.gz
tar -xzf "$TMP/kc.tgz" -C "$TMP" kubeconform && sudo install "$TMP/kubeconform" /usr/local/bin/
curl -fsSL -o "$TMP/opa" https://github.com/open-policy-agent/opa/releases/download/v1.23.3/opa_linux_amd64_static
sudo install "$TMP/opa" /usr/local/bin/opa
# Conftest runs the Rego policies on Terraform (Lab 4); same version and checksum as CI
curl -fsSL -o "$TMP/conftest.tgz" https://github.com/open-policy-agent/conftest/releases/download/v0.71.0/conftest_0.71.0_Linux_x86_64.tar.gz
echo "765dfefdf0730693d7541ea0147e10d530a54ed257bbfec055ff34c837ffdf72  $TMP/conftest.tgz" | sha256sum -c -
tar -xzf "$TMP/conftest.tgz" -C "$TMP" conftest && sudo install "$TMP/conftest" /usr/local/bin/
curl -fsSL -o "$TMP/k6.tgz" https://github.com/grafana/k6/releases/download/v0.55.0/k6-v0.55.0-linux-amd64.tar.gz
tar -xzf "$TMP/k6.tgz" -C "$TMP" && sudo install "$TMP"/k6-*/k6 /usr/local/bin/
# Argo Rollouts kubectl plugin (Lab 12), pinned like the other tools
curl -fsSL -o "$TMP/kubectl-argo-rollouts" https://github.com/argoproj/argo-rollouts/releases/download/v1.11.0/kubectl-argo-rollouts-linux-amd64
sudo install "$TMP/kubectl-argo-rollouts" /usr/local/bin/kubectl-argo-rollouts
rm -rf "$TMP"

# Python packages for every lab (the file arrives in Lab 0 part 2; skipped until then)
python -m pip install --upgrade pip
if [ -f requirements-dev.txt ]; then
  pip install -r requirements-dev.txt
fi

# pre-commit hooks (gitleaks etc.), once .pre-commit-config.yaml exists
if [ -f .pre-commit-config.yaml ] && command -v pre-commit >/dev/null; then
  pre-commit install
fi

echo "Toolkit ready. Next: aws configure sso, then terraform login (HCP Terraform)."
