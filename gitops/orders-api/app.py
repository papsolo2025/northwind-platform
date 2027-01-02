"""Northwind Orders API (Lab 6): a small stand-in service for GitOps, quotas and cost by team.

Standard library only, so the pod needs no image build or registry: the code reaches the pod
as a ConfigMap and runs on a pinned Python image. Endpoints:
  GET /healthz   liveness and readiness
  GET /orders    a few sample orders (modelled data)
  GET /metrics   request counts in Prometheus text format, for Labs 9 and 10

In a container the app is process 1, and Linux ignores a signal that process 1 has no handler
for. So the app handles SIGTERM itself: it stops taking new requests, lets the ones in flight
finish, and exits 0. Without this, Kubernetes waits out the 30-second grace period and kills it.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ORDERS = [
    {"id": 1001, "customer": "c-17", "items": 3, "total": 84.50, "status": "shipped"},
    {"id": 1002, "customer": "c-42", "items": 1, "total": 19.99, "status": "paid"},
    {"id": 1003, "customer": "c-08", "items": 5, "total": 212.10, "status": "packing"},
]
VERSION = os.environ.get("APP_VERSION", "dev")
_lock = threading.Lock()
_requests: dict[str, int] = {}


def count(path: str) -> None:
    with _lock:
        _requests[path] = _requests.get(path, 0) + 1


def metrics() -> str:
    with _lock:
        lines = ["# HELP orders_api_requests_total Requests by path.", "# TYPE orders_api_requests_total counter"]
        lines += [f'orders_api_requests_total{{path="{p}"}} {n}' for p, n in sorted(_requests.items())]
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "northwind-orders"

    def _send(self, code: int, body: str, ctype: str = "application/json") -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802 (the http.server name)
        path = self.path.split("?")[0]
        if path == "/healthz":
            self._send(200, json.dumps({"status": "ok", "version": VERSION}))
        elif path == "/orders":
            count(path)
            self._send(200, json.dumps({"orders": ORDERS, "version": VERSION}))
        elif path == "/metrics":
            self._send(200, metrics(), "text/plain; version=0.0.4")
        else:
            count("other")
            self._send(404, json.dumps({"error": "not found"}))

    def log_message(self, fmt: str, *args) -> None:  # one line per request, to stdout
        print(f"{self.address_string()} {fmt % args}", flush=True)


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)

    def stop(signum, _frame) -> None:
        print(f"orders-api: {signal.Signals(signum).name} received, finishing requests and stopping", flush=True)
        # shutdown() waits for serve_forever() to return, so it must run on another thread
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"orders-api {VERSION} listening on :{port}", flush=True)
    server.serve_forever()
    server.server_close()  # waits for requests still in flight
    print("orders-api: stopped", flush=True)
    sys.exit(0)


if __name__ == "__main__":
    main()
