#!/usr/bin/env bash
# Lab 16: call one FinOps agent tool through the ingress, with the token from lab16-agent.sh.
#
#   bash platform/scripts/agent-call.sh cost_by_team
#   bash platform/scripts/agent-call.sh forecast_spend '{"months": 6}'
#   bash platform/scripts/agent-call.sh list             # the tools it offers
#   NO_TOKEN=1 bash platform/scripts/agent-call.sh list  # what a caller without a token gets
#
# Prints the HTTP status and the start of the answer. The token is read from its file and sent
# in a header; it is never printed or put on the command line where `ps` could show it.
set -euo pipefail
TOOL=${1:?usage: agent-call.sh TOOL [JSON-ARGUMENTS] | list}
ARGS=${2:-"{}"}
URL=${AGENT_URL:-http://localhost:8080/mcp}
TOKEN_FILE="$HOME/.northwind/finops-agent-token"

if [ "$TOOL" = "list" ]; then
  BODY='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
else
  BODY="{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"tools/call\",\"params\":{\"name\":\"$TOOL\",\"arguments\":$ARGS}}"
fi

# The header goes to curl as a config file on a pipe, so the token never appears in arguments.
auth_config() {
  if [ -z "${NO_TOKEN:-}" ]; then
    printf 'header = "Authorization: Bearer %s"\n' "$(cat "$TOKEN_FILE")"
  fi
}

curl -sS -w '\nHTTP %{http_code}\n' -K <(auth_config) \
  -H "Host: agent.localhost" -H "Content-Type: application/json" \
  -H "Accept: application/json, text/event-stream" \
  -X POST "$URL" -d "$BODY" | python3 -c '
import json, sys
raw = sys.stdin.read()
body, _, status = raw.rpartition("\nHTTP ")
print("HTTP", status.strip())
try:
    msg = json.loads(body)
except ValueError:
    print(body[:400]); sys.exit()
result = msg.get("result", msg)
if "tools" in result:
    print(len(result["tools"]), "tools:", ", ".join(t["name"] for t in result["tools"]))
elif "content" in result:
    text = result["content"][0].get("text", "")
    print("error:" if result.get("isError") else "ok:", text[:600])
else:
    print(json.dumps(result)[:400])
'
