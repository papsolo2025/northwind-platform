"""Local version of the curated table, matching finops/sql/04_northwind_tables.sql column for column.

Athena builds northwind_curated in AWS; this builds the same table locally (DuckDB) so the
quality check, gap queries, agent and reports can run and be tested without AWS.
"""
from __future__ import annotations

from pathlib import Path

import duckdb

CURATED_SQL = """
CREATE OR REPLACE TABLE northwind_curated AS
SELECT
    CAST(ChargePeriodStart AS TIMESTAMP)                          AS charge_period_start,
    CAST(CAST(ChargePeriodStart AS TIMESTAMP) AS DATE)            AS charge_date,
    strftime(CAST(ChargePeriodStart AS TIMESTAMP), '%Y-%m')       AS charge_month,
    isodow(CAST(ChargePeriodStart AS TIMESTAMP))                  AS day_of_week,   -- 1 = Monday, 7 = Sunday
    ProviderName                                                  AS provider_name,
    SubAccountName                                                AS sub_account_name,
    ServiceName                                                   AS service_name,
    ServiceCategory                                               AS service_category,
    ChargeCategory                                                AS charge_category,
    PricingCategory                                               AS pricing_category,
    NULLIF(CommitmentDiscountId, '')                              AS commitment_discount_id,
    COALESCE(x_UsageType, '')                                     AS usage_type,
    CAST(BilledCost AS DECIMAL(18, 6))                            AS billed_cost,
    CAST(EffectiveCost AS DECIMAL(18, 6))                         AS effective_cost,
    CAST(ListCost AS DECIMAL(18, 6))                              AS list_cost,
    COALESCE(json_extract_string(Tags, '$.owner'), 'untagged')    AS owner,
    COALESCE(json_extract_string(Tags, '$.environment'), 'untagged') AS environment,
    COALESCE(json_extract_string(Tags, '$.product'), 'untagged')  AS product
FROM read_csv(?, header = true, all_varchar = true)
"""


def connect_local(data_dir: str | Path) -> duckdb.DuckDBPyConnection:
    """Return a DuckDB connection with northwind_curated, vpc_flow_summary and orders loaded."""
    data_dir = Path(data_dir)
    files = sorted(str(p) for p in data_dir.glob("northwind_focus_*.csv"))
    if not files:
        raise FileNotFoundError(f"No northwind_focus_*.csv in {data_dir}. Run `make data` first.")
    con = duckdb.connect()
    con.execute(CURATED_SQL, [files])
    con.execute("CREATE OR REPLACE TABLE vpc_flow_summary AS SELECT * FROM read_csv(?, header = true)", [str(data_dir / "vpc_flow_summary.csv")])
    con.execute("CREATE OR REPLACE TABLE orders AS SELECT * FROM read_csv(?, header = true)", [str(data_dir / "orders.csv")])
    return con


def run_sql_file(con: duckdb.DuckDBPyConnection, path: str | Path, name: str) -> list[tuple]:
    """Run one named query from a SQL file. Queries are separated by lines '-- name: <name>'."""
    text = Path(path).read_text()
    blocks = {}
    current = None
    for line in text.splitlines():
        if line.startswith("-- name:"):
            current = line.split(":", 1)[1].strip()
            blocks[current] = []
        elif current:
            blocks[current].append(line)
    sql = "\n".join(blocks[name]).strip().rstrip(";")
    return con.execute(sql).fetchall()
