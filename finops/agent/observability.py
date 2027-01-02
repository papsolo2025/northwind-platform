"""Lab 16: what makes the FinOps agent safe to run as a shared service.

Three extra worries on top of any web service, and the piece of this file that answers each:
- Access (who called?): the caller comes from the bearer token; see http_server.Tokens.
- Behaviour (what did it do?): one JSON audit line per tool call, written by AuditLog.
- Cost and failure (can it run away?): RateLimiter per caller, a timeout per call and a cap
  on argument size, all applied by AgentGuard before a tool runs.

AgentGuard is MCP middleware: the SDK calls it for every request, so every tool is covered,
including any tool added later, without touching the tools themselves.
"""
from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, TextIO

from prometheus_client import CollectorRegistry, Counter, Histogram

# Status values, used in the metrics and the audit log.
OK, ERROR, RATE_LIMITED, TIMEOUT, TOO_LARGE = "ok", "error", "rate_limited", "timeout", "too_large"


class Metrics:
    """Prometheus metrics on their own registry, served at /metrics."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.tool_calls = Counter(
            "finops_agent_tool_calls", "Tool calls by tool and outcome",
            ["tool", "status"], registry=self.registry)
        self.duration = Histogram(
            "finops_agent_tool_duration_seconds", "Time to answer a tool call", ["tool"],
            buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30), registry=self.registry)
        self.rows = Counter(
            "finops_agent_rows_returned", "Data rows returned to the caller", ["tool"],
            registry=self.registry)
        self.auth_failures = Counter(
            "finops_agent_auth_failures", "Requests refused for a missing or wrong token",
            registry=self.registry)


class AuditLog:
    """One JSON line per tool call, on stdout, for the cluster's log collector (Loki in Lab 12)."""

    MAX_ARGS = 500  # characters of arguments kept; enough to see a SQL query, never a data dump

    def __init__(self, stream: TextIO | None = None) -> None:
        self.stream = stream or sys.stdout
        self._lock = threading.Lock()

    def write(self, *, caller: str, tool: str, args: Any, status: str, rows: int,
              duration_s: float, request_id: Any = None, error: str | None = None) -> dict:
        text = json.dumps(args, default=str, sort_keys=True)
        line = {
            "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "event": "tool_call",
            "request_id": request_id,
            "caller": caller,
            "tool": tool,
            "args": text if len(text) <= self.MAX_ARGS else text[: self.MAX_ARGS] + "...",
            "status": status,
            "rows": rows,
            "duration_ms": round(duration_s * 1000, 1),
        }
        if error:
            line["error"] = error[:300]
        with self._lock:
            self.stream.write(json.dumps(line) + "\n")
            self.stream.flush()
        return line


class RateLimiter:
    """A token bucket per caller: `burst` calls at once, refilled at `per_minute` calls a minute.

    Example: burst 20, 60 a minute. An agent stuck in a loop gets 20 answers straight away,
    then one a second; everything above that is refused with a clear message, not queued.
    The limit is per pod: with more replicas, put the shared limit at the gateway.
    """

    def __init__(self, per_minute: float, burst: int, clock: Callable[[], float] = time.monotonic):
        self.rate = per_minute / 60.0
        self.burst = float(burst)
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, caller: str) -> bool:
        now = self.clock()
        with self._lock:
            tokens, last = self._buckets.get(caller, (self.burst, now))
            tokens = min(self.burst, tokens + (now - last) * self.rate)
            allowed = tokens >= 1
            self._buckets[caller] = (tokens - 1 if allowed else tokens, now)
            return allowed


def count_rows(result: Any) -> int:
    """Rows of data in a tool's answer: the length of every `rows` list in its structured content."""
    if hasattr(result, "model_dump"):
        result = result.model_dump(by_alias=True)
    if not isinstance(result, dict):
        return 0
    content = result.get("structuredContent")
    if content is None:  # the tools return a dict, which the SDK sends as JSON text
        content = []
        for item in result.get("content") or []:
            try:
                content.append(json.loads(item.get("text", "")))
            except (TypeError, ValueError, AttributeError):
                pass
    total = 0

    def walk(node: Any) -> None:
        nonlocal total
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "rows" and isinstance(value, list):
                    total += len(value)
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(content)
    return total


def is_error(result: Any) -> bool:
    if hasattr(result, "model_dump"):
        result = result.model_dump(by_alias=True)
    return isinstance(result, dict) and bool(result.get("isError"))


def refusal(message: str) -> dict:
    """A tool result the AI client can read and pass on, instead of a crash or a hang."""
    return {"content": [{"type": "text", "text": message}], "isError": True}


class AgentGuard:
    """MCP middleware: limits, then the tool, then a metric and an audit line. Other MCP requests
    (initialize, tools/list) pass straight through: they are cheap and return no data."""

    def __init__(self, *, caller_of: Callable[[Any], str], limiter: RateLimiter, metrics: Metrics,
                 audit: AuditLog, timeout_s: float, max_arg_bytes: int,
                 on_timeout: Callable[[], None] | None = None):
        self.caller_of = caller_of
        self.limiter = limiter
        self.metrics = metrics
        self.audit = audit
        self.timeout_s = timeout_s
        self.max_arg_bytes = max_arg_bytes
        self.on_timeout = on_timeout  # stops the work itself, e.g. interrupts the DuckDB query

    async def __call__(self, ctx, call_next):
        if ctx.method != "tools/call":
            return await call_next(ctx)

        params = ctx.params or {}
        tool = str(params.get("name", "?"))[:64]
        args = params.get("arguments") or {}
        caller = self.caller_of(ctx)
        started = time.monotonic()
        rows, error = 0, None

        if len(json.dumps(args, default=str)) > self.max_arg_bytes:
            status = TOO_LARGE
            result = refusal(f"The arguments are larger than {self.max_arg_bytes} bytes, so the call was refused.")
        elif not self.limiter.allow(caller):
            status = RATE_LIMITED
            result = refusal("Too many calls: the rate limit for this caller was reached. "
                             "Wait a few seconds and try again; don't retry in a loop.")
        else:
            # The SDK runs each tool in a worker thread, which can't be cancelled from here. So the
            # call races the clock: at the limit the caller gets a clear answer straight away, and
            # on_timeout stops the query underneath, so the thread comes free too.
            task = asyncio.ensure_future(call_next(ctx))
            done, _ = await asyncio.wait({task}, timeout=self.timeout_s)
            if not done:
                status = TIMEOUT
                result = refusal(f"The tool took longer than {self.timeout_s:g} s, so the call was stopped. "
                                 "Try a narrower question.")
                task.add_done_callback(lambda t: t.cancelled() or t.exception())  # nobody waits for it now
                if self.on_timeout:
                    self.on_timeout()
            else:
                try:
                    result = task.result()
                except Exception as exc:  # recorded, then raised again for the SDK to report
                    self._record(caller, tool, args, ERROR, 0, time.monotonic() - started, ctx,
                                 type(exc).__name__)
                    raise
                status = ERROR if is_error(result) else OK
                rows = count_rows(result) if status == OK else 0

        self._record(caller, tool, args, status, rows, time.monotonic() - started, ctx, error)
        return result

    def _record(self, caller, tool, args, status, rows, duration, ctx, error) -> None:
        self.metrics.tool_calls.labels(tool=tool, status=status).inc()
        self.metrics.duration.labels(tool=tool).observe(duration)
        if rows:
            self.metrics.rows.labels(tool=tool).inc(rows)
        self.audit.write(caller=caller, tool=tool, args=args, status=status, rows=rows,
                         duration_s=duration, request_id=getattr(ctx, "request_id", None), error=error)
