#!/usr/bin/env bash
# Lab 6: create the k3d cluster, install Argo CD, and hand the rest to Git.
#
#   bash platform/scripts/lab6-up.sh
#
# Safe to run again: each step skips what already exists. Argo CD is installed from its
# published manifest for one pinned version, checked against its SHA-256 before it is applied.
# After this, nothing is applied by hand: Argo CD deploys whatever gitops/apps says on main.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

ARGOCD_VERSION=v3.6.7
ARGOCD_SHA256=d66136c93d0bb5af563e5dc784dfdf1276e13a2e2dbcd559454c84ebebcfbb04

echo "== 1/4 cluster"
if k3d cluster list -o json | grep -q '"name": *"northwind"'; then
  echo "cluster northwind exists"
else
  k3d cluster create --config platform/k3d/cluster.yaml --wait
fi
kubectl config use-context k3d-northwind >/dev/null
kubectl get nodes

echo "== 2/4 Argo CD ${ARGOCD_VERSION} (checksum verified)"
TMP=$(mktemp -d)
curl -fsSL -o "$TMP/install.yaml" "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml"
echo "${ARGOCD_SHA256}  $TMP/install.yaml" | sha256sum -c -
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n argocd --server-side --force-conflicts -f "$TMP/install.yaml" >/dev/null
rm -rf "$TMP"

echo "== 3/4 waiting for Argo CD"
kubectl -n argocd rollout status statefulset/argocd-application-controller --timeout=300s
kubectl -n argocd rollout status deployment/argocd-repo-server --timeout=300s
kubectl -n argocd rollout status deployment/argocd-server --timeout=300s

echo "== 4/4 root application (gitops/apps on main)"
kubectl apply -f gitops/argocd/root-app.yaml

cat <<'NEXT'

Done. Argo CD now syncs gitops/apps from main; the Orders API appears in a minute or two.
  Watch:       kubectl -n argocd get applications -w
  Pods:        kubectl -n team-checkout get pods
  Try it:      curl -s -H "Host: orders.localhost" http://localhost:8080/orders
  Argo CD UI:  kubectl -n argocd port-forward svc/argocd-server 8081:443   (then open port 8081)
               user admin; password: kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
Stop the cluster when you're done (it keeps running and uses the codespace's CPU):
  bash platform/scripts/lab6-down.sh
NEXT
