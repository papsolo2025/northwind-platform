"""Run a SQL file in Athena, one statement at a time.

The placeholders YOUR_RAW_BUCKET and YOUR_CURATED_BUCKET are filled in from Terraform
outputs at run time, so the SQL in this repository never contains the account ID.

  python finops/scripts/run_athena_sql.py finops/sql/04_northwind_tables.sql \
      --workgroup finops-etl --rebuild northwind_curated

--rebuild drops a CREATE TABLE AS SELECT table and empties its folder in the curated
bucket first, because Athena won't write a new table into a folder that already has files.
The curated data is derived from raw, so it can always be rebuilt.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import boto3  # noqa: E402

from finops.common.athena import AthenaRunner  # noqa: E402
from finops.common.sqlfile import split_statements  # noqa: E402
from finops.common.tf_outputs import tf_output  # noqa: E402

PLACEHOLDERS = {"YOUR_RAW_BUCKET": "raw_bucket", "YOUR_CURATED_BUCKET": "curated_bucket"}


def fill_placeholders(sql: str) -> str:
    for placeholder, output in PLACEHOLDERS.items():
        if placeholder in sql:
            sql = sql.replace(placeholder, tf_output(output))
    return sql


def rebuild(runner: AthenaRunner, table: str) -> None:
    runner.query(f"DROP TABLE IF EXISTS {runner.database}.{table}")
    bucket = boto3.resource("s3").Bucket(tf_output("curated_bucket"))
    deleted = bucket.objects.filter(Prefix=f"{table}/").delete()
    count = sum(len(batch.get("Deleted", [])) for batch in deleted)
    print(f"Rebuild: dropped {table} and removed {count} files from its curated folder")


def main() -> int:
    ap = argparse.ArgumentParser(description="Run a SQL file in Athena")
    ap.add_argument("sql_file")
    ap.add_argument("--workgroup", default="finops")
    ap.add_argument("--rebuild", metavar="TABLE", help="drop this table and empty its curated folder first")
    args = ap.parse_args()

    runner = AthenaRunner(workgroup=args.workgroup)
    if args.rebuild:
        rebuild(runner, args.rebuild)

    sql = fill_placeholders(Path(args.sql_file).read_text())
    statements = split_statements(sql)
    for i, statement in enumerate(statements, 1):
        first_line = statement.splitlines()[0]
        runner.query(statement, timeout_s=300)
        print(f"OK  {i}/{len(statements)}  {first_line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
