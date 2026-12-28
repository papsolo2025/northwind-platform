"""Run every finding query in Athena and locally in DuckDB, and check they agree.

If both engines give the same answer, the cloud platform is doing exactly what the tested
local version does. Writes a Markdown report and exits 1 if any query disagrees.

  python finops/scripts/run_report.py --local data/northwind --out docs/results/v0.1.0.md
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from finops.common.athena import AthenaRunner, LocalRunner, named_sql  # noqa: E402
from finops.common.compare import rows_match  # noqa: E402
from finops.common.sqlfile import query_names  # noqa: E402

QUERY_FILES = [
    "finops/sql/gap_queries.sql",
    "finops/sql/05_anomaly.sql",
    "finops/sql/06_cloud_compare.sql",
]
MAX_ROWS_SHOWN = 10


def markdown_table(columns: list[str], rows: list[tuple]) -> str:
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
    for row in rows[:MAX_ROWS_SHOWN]:
        lines.append("| " + " | ".join("" if v is None else str(v) for v in row) + " |")
    if len(rows) > MAX_ROWS_SHOWN:
        lines.append(f"\n{len(rows) - MAX_ROWS_SHOWN} more rows not shown.")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare finding queries in Athena and DuckDB")
    ap.add_argument("--local", required=True, help="folder with the generated Northwind CSVs")
    ap.add_argument("--out", default="docs/results/v0.1.0.md")
    args = ap.parse_args()

    athena, local = AthenaRunner(), LocalRunner(args.local)
    sections, results = [], []

    for path in QUERY_FILES:
        for name in query_names(path):
            sql = named_sql(path, name)
            cursor = local.con.execute(sql)
            columns = [d[0] for d in cursor.description]
            local_rows = cursor.fetchall()
            athena_rows = athena.query(sql)
            ok, reason = rows_match(athena_rows, local_rows)
            results.append(ok)
            print(f"{'MATCH' if ok else 'DIFF '}  {name}  ({reason})")
            sections.append(
                f"### {name}\n\n"
                f"Source: `{path}`. Athena and DuckDB: {'match' if ok else 'DIFFERENT'} ({reason}).\n\n"
                f"{markdown_table(columns, athena_rows)}\n"
            )

    matched = sum(results)
    header = (
        "# Northwind analysis results\n\n"
        f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by `finops/scripts/run_report.py`.\n\n"
        "Every finding query ran in Amazon Athena against the curated Parquet table, and locally in "
        "DuckDB against the same generated bill. The tables below show the Athena results.\n\n"
        f"{matched} of {len(results)} queries give the same answer in both engines.\n\n"
        "Northwind is an illustrative company, so these figures are modelled.\n"
    )
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(header + "\n" + "\n".join(sections))
    print(f"\n{matched} of {len(results)} queries match. Report written to {args.out}")
    return 0 if matched == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
