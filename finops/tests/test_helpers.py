"""Tests for the helpers the Athena scripts rely on. No AWS needed."""
from datetime import date
from decimal import Decimal

from finops.common.compare import rows_match
from finops.common.sqlfile import query_names, split_statements


def test_split_statements_on_the_northwind_tables_file():
    with open("finops/sql/04_northwind_tables.sql") as f:
        statements = split_statements(f.read())
    assert len(statements) == 4
    assert statements[0].startswith("CREATE EXTERNAL TABLE IF NOT EXISTS finops.northwind_raw")
    assert statements[1].startswith("CREATE TABLE finops.northwind_curated")
    assert all(not s.endswith(";") for s in statements)


def test_query_names_lists_every_finding():
    assert query_names("finops/sql/06_cloud_compare.sql") == ["cloud_compare", "showback", "unit_cost"]


def test_rows_match_athena_text_against_duckdb_types():
    athena = [("checkout-prod", "2026-11-14", "1234.57"), ("search-prod", "2026-11-15", "10.00")]
    duckdb = [("search-prod", date(2026, 11, 15), Decimal("10")), ("checkout-prod", date(2026, 11, 14), Decimal("1234.567"))]
    ok, reason = rows_match(athena, duckdb)
    assert ok, reason


def test_rows_match_reports_a_real_difference():
    ok, reason = rows_match([("a", "100.00")], [("a", Decimal("101.00"))])
    assert not ok
    assert "100.0 vs 101.0" in reason


def test_rows_match_reports_missing_rows():
    ok, reason = rows_match([("a", "1")], [])
    assert not ok
    assert reason == "1 rows vs 0 rows"
