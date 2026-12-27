"""Data quality gate for the curated Northwind table.

Run it after every load. Any FAIL exits with code 1, which stops the pipeline, so nobody acts on
a wrong number.

  python finops/quality/check_quality.py --local data/northwind        # DuckDB, offline
  python finops/quality/check_quality.py --athena --control control.json  # in AWS
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from finops.common.athena import AthenaRunner, LocalRunner  # noqa: E402

ROW_DRIFT_LIMIT = 0.20     # a month's row count may differ from the previous month by at most 20%
TOTAL_TOLERANCE = 0.01     # billed total must match the control total within 1%
MAX_AGE_DAYS = 2           # newest data at most 2 days old (live data only)


def run_checks(runner, control: dict, synthetic: bool, today: date | None = None) -> list[tuple[str, bool, str]]:
    results = []

    months = runner.query("""
        SELECT charge_month, COUNT(*) AS n, SUM(billed_cost) AS billed
        FROM northwind_curated GROUP BY charge_month ORDER BY charge_month""")
    months = [(m, int(n), float(b)) for m, n, b in months]

    # 1. Row counts don't jump between months
    for (pm, pn, _), (m, n, _) in zip(months, months[1:]):
        drift = abs(n - pn) / pn
        results.append((f"row count {m} within 20% of {pm}", drift <= ROW_DRIFT_LIMIT, f"{pn} -> {n} ({drift:.0%})"))

    # 2. Every month in the control file is in the data (a whole missing month would otherwise pass,
    #    because the other checks only look at months that are present)
    present = {m for m, _, _ in months}
    missing = sorted(set(control) - present)
    results.append(("every control month is in the data", not missing,
                    f"missing: {', '.join(missing)}" if missing else f"{len(control)} of {len(control)} months present"))

    # 3. Row counts match the control exactly (catches duplicated or dropped rows)
    for m, n, _ in months:
        if m in control and "rows" in control[m]:
            expected_rows = int(control[m]["rows"])
            results.append((f"row count {m} matches control", n == expected_rows, f"{n} vs {expected_rows}"))

    # 4. Billed totals reconcile with the control totals (in production: the invoice)
    for m, _, billed in months:
        if m in control:
            expected = control[m]["billed_cost"]
            diff = abs(billed - expected) / expected
            results.append((f"billed total {m} matches control", diff <= TOTAL_TOLERANCE, f"{billed:,.2f} vs {expected:,.2f} ({diff:.2%})"))
        else:
            results.append((f"billed total {m} matches control", False, "no control total for this month"))

    # 5. Required fields are filled
    empty = int(runner.query("""
        SELECT COUNT(*) FROM northwind_curated
        WHERE service_name IS NULL OR service_name = '' OR provider_name IS NULL OR provider_name = ''""")[0][0])
    results.append(("no empty service or provider", empty == 0, f"{empty} empty rows"))

    # 6. No negative usage cost (credits are a different charge category)
    negative = int(runner.query("""
        SELECT COUNT(*) FROM northwind_curated WHERE charge_category = 'Usage' AND effective_cost < 0""")[0][0])
    results.append(("no negative usage cost", negative == 0, f"{negative} rows"))

    # 7. Freshness (skipped for synthetic data, which is historical by design)
    if not synthetic:
        newest = runner.query("SELECT MAX(charge_date) FROM northwind_curated")[0][0]
        newest = date.fromisoformat(str(newest)[:10])
        age = ((today or date.today()) - newest).days
        results.append(("data is fresh", age <= MAX_AGE_DAYS, f"newest {newest}, {age} days old"))

    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="Data quality gate")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--local", help="folder with generated Northwind CSVs")
    src.add_argument("--athena", action="store_true", help="query finops.northwind_curated in Athena")
    ap.add_argument("--control", help="control_totals.json (default: <local>/control_totals.json)")
    ap.add_argument("--live", action="store_true", help="real data: also check freshness")
    args = ap.parse_args()

    runner = LocalRunner(args.local) if args.local else AthenaRunner()
    control_path = args.control or (Path(args.local) / "control_totals.json" if args.local else None)
    control = json.loads(Path(control_path).read_text()) if control_path else {}

    results = run_checks(runner, control, synthetic=not args.live)
    for name, ok, detail in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({detail})")
    failed = sum(1 for _, ok, _ in results if not ok)
    print(f"\n{len(results) - failed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
