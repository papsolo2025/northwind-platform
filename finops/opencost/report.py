"""Lab 10: what the cluster costs, by namespace or team, from OpenCost's allocation API.

  bash platform/scripts/opencost-report.sh                  # by namespace, last 24 hours
  bash platform/scripts/opencost-report.sh 24h label:team   # by team label

For each line: what it requested and what it used (CPU and memory), what that cost, and how
much of it was idle: paid for because it was requested, but never used. OpenCost charges a pod
for the larger of its request and its use, so padded requests show up here as idle cost, the
number that right-sizing goes after.

Costs come from the modelled prices in platform/opencost/values.yaml (an m7g.large split into
CPU and memory), so they compare teams fairly but are not an invoice.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

HOURS_PER_MONTH = 730
MIB = 1024 * 1024


def rows_from(payload: dict) -> list[dict]:
    """One row per namespace (or team), largest cost first. Accepts OpenCost's accumulated answer:
    {"code": 200, "data": [{"<name>": {allocation}, ...}]}."""
    if payload.get("code") not in (None, 200):
        raise ValueError(f"OpenCost answered {payload.get('code')}: {payload.get('message', '')}")
    data = payload.get("data") or []
    merged: dict[str, dict] = {}
    for step in data:
        for name, a in (step or {}).items():
            merged[name] = a  # accumulate=true gives one step; with more, the last wins
    rows = []
    for name, a in merged.items():
        total = float(a.get("totalCost") or 0)
        efficiency = float(a.get("totalEfficiency") or 0)
        minutes = float(a.get("minutes") or 0)
        rows.append({
            "name": name,
            "cpu_request_m": 1000 * float(a.get("cpuCoreRequestAverage") or 0),
            "cpu_used_m": 1000 * float(a.get("cpuCoreUsageAverage") or 0),
            "ram_request_mib": float(a.get("ramByteRequestAverage") or 0) / MIB,
            "ram_used_mib": float(a.get("ramByteUsageAverage") or 0) / MIB,
            "cost": total,
            "efficiency": efficiency,
            # The part of the cost that bought nothing: requested, paid for, not used.
            "idle_cost": total * max(0.0, 1 - efficiency) if name != "__idle__" else total,
            "per_month": total / (minutes / 60) * HOURS_PER_MONTH if minutes else 0.0,
        })
    return sorted(rows, key=lambda r: r["cost"], reverse=True)


def render(rows: list[dict], window: str, aggregate: str) -> str:
    head = (f"{'':<22}{'CPU req':>9}{'CPU used':>10}{'RAM req':>9}{'RAM used':>10}"
            f"{'cost':>10}{'a month':>10}{'used':>7}{'idle':>9}")
    lines = [f"Cluster cost by {aggregate}, window {window} (modelled prices)", head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{r['name'][:21]:<22}{r['cpu_request_m']:>8.0f}m{r['cpu_used_m']:>9.0f}m"
            f"{r['ram_request_mib']:>7.0f}Mi{r['ram_used_mib']:>8.0f}Mi"
            f"{r['cost']:>10.4f}{r['per_month']:>10.2f}{r['efficiency']:>6.0%}{r['idle_cost']:>9.4f}")
    billed = [r for r in rows if r["name"] != "__idle__"]
    total = sum(r["cost"] for r in billed)
    idle = sum(r["idle_cost"] for r in billed)
    lines.append("-" * len(head))
    lines.append(f"{'total':<22}{'':>37}{total:>10.4f}{sum(r['per_month'] for r in billed):>10.2f}"
                 f"{'':>7}{idle:>9.4f}")
    if total:
        lines.append(f"Requested but unused: ${idle:.4f} of ${total:.4f} ({idle / total:.0%}). "
                     "Right-sizing requests is how that comes back.")
    if any(r["name"] == "__idle__" for r in rows):
        lines.append("__idle__ is node capacity nobody requested: paid for by the cluster, owned by no team.")
    return "\n".join(lines)


def fetch(url: str, window: str, aggregate: str) -> dict:
    """Ask OpenCost's allocation API. includeIdle adds the __idle__ line: node capacity that no pod
    requested. (The parameter name is from OpenCost's source, pkg/costmodel/aggregation.go; an
    unknown parameter such as idle=true is silently ignored, so the name matters.)"""
    params = f"window={window}&aggregate={aggregate}&accumulate=true&includeIdle=true"
    for path in ("/allocation/compute", "/allocation"):
        try:
            with urllib.request.urlopen(f"{url.rstrip('/')}{path}?{params}", timeout=60) as r:  # noqa: S310
                return json.load(r)
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
    raise SystemExit("OpenCost has no allocation endpoint at this address.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://localhost:9003")
    ap.add_argument("--window", default="24h")
    ap.add_argument("--aggregate", default="namespace")
    ap.add_argument("--file", help="read a saved OpenCost answer instead of calling the API")
    args = ap.parse_args()
    payload = json.load(open(args.file)) if args.file else fetch(args.url, args.window, args.aggregate)
    rows = rows_from(payload)
    if not rows:
        print("OpenCost has no data for this window yet: Prometheus needs a few minutes of metrics.")
        return 1
    print(render(rows, args.window, args.aggregate))
    return 0


if __name__ == "__main__":
    sys.exit(main())
