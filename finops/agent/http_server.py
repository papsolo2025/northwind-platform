"""Lab 16: the FinOps assistant as a shared service, over HTTP.

The tools are the same as in Lab 3 (finops/assistant/server.py). What changes is the transport
and the front door:

  client --HTTPS--> ingress --> /mcp  bearer token check (401 without one)
                                      AgentGuard: size cap, rate limit, timeout
                                      the tool, then a metric and a JSON audit line
          in-cluster only -->   /healthz  the process is up and the data is there (liveness)
                                /readyz   and the data passed its quality gate (readiness)
                                /metrics  Prometheus metrics

Run it on your machine against the generated data:
  python finops/generator/generate_northwind.py --out data/northwind
  mkdir -p .agent-tokens && openssl rand -hex 32 > .agent-tokens/solomon
  python -m finops.agent.http_server --data data/northwind --tokens .agent-tokens

In the cluster the same command runs with the settings below taken from the environment.
Settings (environment variable, default):
  AGENT_DATA            /data/northwind   generated CSVs and control_totals.json
  AGENT_TOKEN_DIR       /var/run/secrets/finops-agent   one file per caller; name = caller
  AGENT_RATE_PER_MIN    60                calls a minute per caller, after the burst
  AGENT_BURST           20                calls allowed at once
  AGENT_TOOL_TIMEOUT_S  20                seconds before a tool call is stopped
  AGENT_MAX_ARG_BYTES   8192              largest arguments accepted
  AGENT_ALLOWED_HOSTS   see DEFAULT_HOSTS Host headers accepted (DNS rebinding protection)
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import sys
from pathlib import Path

import anyio
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

from finops.agent.observability import AgentGuard, AuditLog, Metrics, RateLimiter  # noqa: E402
from finops.assistant.server import build_server  # noqa: E402
from finops.assistant.tools import FinOpsTools  # noqa: E402

DEFAULT_HOSTS = (
    "agent.localhost", "agent.localhost:*",                  # through the ingress
    "localhost:*", "127.0.0.1:*",                            # port-forward and local runs
    "finops-agent.team-platform.svc.cluster.local:*",          # other pods in the cluster
)
MIN_TOKEN_LENGTH = 32
DATA_FILES = ("control_totals.json", "orders.csv")


class Tokens:
    """Callers and their tokens, read once at start-up from a directory with one file per caller.

    In the cluster the directory is a mounted Kubernetes Secret, so a token is never in Git, an
    environment variable or a log line. No tokens, or a short one, and the server refuses to start:
    it fails closed rather than running open.
    """

    def __init__(self, directory: str):
        path = Path(directory)
        self._tokens: dict[str, str] = {}
        if path.is_dir():
            for f in sorted(path.iterdir()):
                if f.name.startswith(".") or not f.is_file():
                    continue  # a mounted Secret also holds ..data links; only real keys count
                self._tokens[f.name] = f.read_text().strip()
        if not self._tokens:
            raise SystemExit(f"No caller tokens in {directory}: refusing to start without authentication.")
        short = [name for name, t in self._tokens.items() if len(t) < MIN_TOKEN_LENGTH]
        if short:
            raise SystemExit(f"Tokens shorter than {MIN_TOKEN_LENGTH} characters for: {', '.join(short)}.")

    @property
    def callers(self) -> list[str]:
        return sorted(self._tokens)

    def caller_for(self, authorization: str | None) -> str | None:
        """The caller whose token this is, or None. Compared in constant time."""
        if not authorization or not authorization.startswith("Bearer "):
            return None
        presented = authorization[len("Bearer "):].strip().encode()
        found = None
        for caller, token in self._tokens.items():
            if hmac.compare_digest(presented, token.encode()):
                found = caller
        return found


class BearerAuth:
    """ASGI middleware: everything under /mcp needs a valid bearer token; health and metrics don't,
    because the ingress only routes /mcp and the NetworkPolicy keeps the rest inside the cluster."""

    def __init__(self, app, tokens: Tokens, metrics: Metrics, prefix: str = "/mcp"):
        self.app = app
        self.tokens = tokens
        self.metrics = metrics
        self.prefix = prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith(self.prefix):
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            if self.tokens.caller_for(headers.get("authorization")) is None:
                self.metrics.auth_failures.inc()
                response = JSONResponse({"error": "a valid bearer token is required"}, status_code=401,
                                        headers={"WWW-Authenticate": 'Bearer realm="finops-agent"'})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def data_present(data_dir: str) -> bool:
    d = Path(data_dir)
    return all((d / f).is_file() for f in DATA_FILES) and any(d.glob("northwind_focus_*.csv"))


def build_app(data_dir: str, token_dir: str, *, rate_per_min: float = 60, burst: int = 20,
              timeout_s: float = 20, max_arg_bytes: int = 8192, allowed_hosts=DEFAULT_HOSTS,
              audit_stream=None):
    """The whole service as one ASGI app. Returns (app, parts) so tests can look inside."""
    from finops.common.athena import LocalRunner

    tokens = Tokens(token_dir)
    if not data_present(data_dir):
        raise SystemExit(f"No Northwind data in {data_dir}: refusing to start.")
    control = json.loads((Path(data_dir) / "control_totals.json").read_text())
    runner = LocalRunner(data_dir)
    tools = FinOpsTools(runner, control, synthetic=True)

    metrics = Metrics()
    audit = AuditLog(audit_stream)

    def caller_of(ctx) -> str:
        # The HTTP request behind this MCP call; BearerAuth has already checked its token.
        request = getattr(ctx, "request", None)
        headers = getattr(request, "headers", None) or {}
        return tokens.caller_for(headers.get("authorization")) or "unknown"

    guard = AgentGuard(caller_of=caller_of, limiter=RateLimiter(rate_per_min, burst), metrics=metrics,
                       audit=audit, timeout_s=timeout_s, max_arg_bytes=max_arg_bytes,
                       on_timeout=runner.con.interrupt)  # DuckDB stops the running query
    mcp = build_server(tools, middleware=[guard])
    app = mcp.streamable_http_app(
        stateless_http=True,   # no session stored in the pod, so any replica can answer any request
        json_response=True,    # one JSON answer per request: simple to call with curl
        max_request_body_size=64 * 1024,
        transport_security=TransportSecuritySettings(allowed_hosts=list(allowed_hosts), allowed_origins=[]),
    )

    async def healthz(_: Request) -> Response:
        ok = data_present(data_dir)
        return PlainTextResponse("ok\n" if ok else "data missing\n", status_code=200 if ok else 503)

    async def readyz(_: Request) -> Response:
        if not data_present(data_dir):
            return PlainTextResponse("data missing\n", status_code=503)
        gate = await anyio.to_thread.run_sync(tools.data_quality)
        body = f"quality gate passed {gate['passed_checks']} of {gate['total_checks']}\n"
        return PlainTextResponse(body, status_code=200 if gate["passed"] else 503)

    async def metrics_page(_: Request) -> Response:
        return Response(generate_latest(metrics.registry), media_type=CONTENT_TYPE_LATEST)

    app.router.routes.extend([
        Route("/healthz", healthz, methods=["GET"]),
        Route("/readyz", readyz, methods=["GET"]),
        Route("/metrics", metrics_page, methods=["GET"]),
    ])
    parts = {"tokens": tokens, "metrics": metrics, "audit": audit, "guard": guard, "tools": tools}
    return BearerAuth(app, tokens, metrics), parts


def main() -> None:
    env = os.environ.get
    ap = argparse.ArgumentParser(description="Northwind FinOps agent over HTTP (Lab 16)")
    ap.add_argument("--data", default=env("AGENT_DATA", "/data/northwind"))
    ap.add_argument("--tokens", default=env("AGENT_TOKEN_DIR", "/var/run/secrets/finops-agent"))
    ap.add_argument("--port", type=int, default=int(env("PORT", "8080")))
    args = ap.parse_args()

    hosts = env("AGENT_ALLOWED_HOSTS")
    app, parts = build_app(
        args.data, args.tokens,
        rate_per_min=float(env("AGENT_RATE_PER_MIN", "60")),
        burst=int(env("AGENT_BURST", "20")),
        timeout_s=float(env("AGENT_TOOL_TIMEOUT_S", "20")),
        max_arg_bytes=int(env("AGENT_MAX_ARG_BYTES", "8192")),
        allowed_hosts=hosts.split(",") if hosts else DEFAULT_HOSTS,
    )
    print(json.dumps({"event": "start", "port": args.port, "callers": parts["tokens"].callers}), flush=True)

    import signal

    import uvicorn

    def stopped(_signum, _frame) -> None:
        print(json.dumps({"event": "stop", "reason": "SIGTERM"}), flush=True)
        sys.exit(0)

    # uvicorn handles SIGTERM itself: it stops taking new requests, finishes the ones in flight
    # and shuts down, so a rollout never waits out the grace period (the lesson of NW-82). After
    # that it passes the signal on to the handler that was there before: this one, so a clean
    # stop exits 0 and Kubernetes doesn't report it as an Error.
    signal.signal(signal.SIGTERM, stopped)
    uvicorn.run(app, host="0.0.0.0", port=args.port, access_log=False, timeout_graceful_shutdown=5,
                log_level="warning")


if __name__ == "__main__":
    main()
