#!/usr/bin/env bash
# Lab 16: build the FinOps agent image, load it into k3d, and create the callers' token.
#
#   bash platform/scripts/lab16-agent.sh
#
# Run it after lab6-up.sh, and again whenever the image tag in gitops/finops-agent/deployment.yaml
# changes (a new release). Argo CD deploys the agent itself once gitops/apps/finops-agent.yaml is
# on main; this script only supplies the two things that must not live in Git: the image (there
# is no registry in this lab) and the token.
#
# The token is created once, kept in ~/.northwind/finops-agent-token (readable only by you) and
# never printed. platform/scripts/agent-call.sh reads it from there.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

IMAGE=$(grep -oE 'northwind/finops-agent:[0-9A-Za-z._-]+' gitops/finops-agent/deployment.yaml)
CALLER=${CALLER:-engineer}
TOKEN_FILE="$HOME/.northwind/finops-agent-token"

echo "== 1/3 build $IMAGE"
docker build -f finops/agent/Dockerfile -t "$IMAGE" .

echo "== 2/3 load it into the k3d cluster"
k3d image import "$IMAGE" -c northwind

echo "== 3/3 token for caller '$CALLER' (Secret finops-agent-tokens in team-platform)"
mkdir -p "$(dirname "$TOKEN_FILE")"
if [ ! -s "$TOKEN_FILE" ]; then
  (umask 077; openssl rand -hex 32 > "$TOKEN_FILE")
  echo "new token written to $TOKEN_FILE"
else
  echo "reusing the token in $TOKEN_FILE"
fi
kubectl create namespace team-platform --dry-run=client -o yaml | kubectl apply -f - >/dev/null
kubectl -n team-platform create secret generic finops-agent-tokens \
  --from-file="$CALLER=$TOKEN_FILE" --dry-run=client -o yaml | kubectl apply -f - >/dev/null
# The agent reads its tokens at start-up, so restart it if it is already running.
if kubectl -n team-platform get deploy finops-agent >/dev/null 2>&1; then
  kubectl -n team-platform rollout restart deploy/finops-agent >/dev/null
fi

cat <<NEXT

Done. Once gitops/apps/finops-agent.yaml is on main, Argo CD deploys the agent.
  Watch:     kubectl -n argocd get applications -w
  Pod:       kubectl -n team-platform get pods
  Call it:   bash platform/scripts/agent-call.sh cost_by_team
  Audit log: kubectl -n team-platform logs deploy/finops-agent --tail=5
  Metrics:   kubectl -n team-platform port-forward svc/finops-agent 8082:80   (then curl localhost:8082/metrics)
NEXT
