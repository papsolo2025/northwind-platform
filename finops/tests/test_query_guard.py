"""Lab 3: the open query tool accepts read-only SELECTs on approved tables and rejects the rest."""
import json

import pytest

from finops.assistant.query_guard import MAX_ROWS, QueryRejected, check_query
from finops.assistant.tools import DataNotTrusted, FinOpsTools
from finops.common.athena import LocalRunner

GOOD = [
    "SELECT COUNT(*) FROM northwind_curated",
    "select owner, sum(effective_cost) from northwind_curated group by owner;",
    "WITH m AS (SELECT charge_month, SUM(effective_cost) c FROM northwind_curated GROUP BY 1) SELECT * FROM m",
    "SELECT c.charge_month, o.orders FROM finops.northwind_curated c JOIN orders o ON o.month = c.charge_month",
    "SELECT EXTRACT(DAY FROM charge_date) FROM northwind_curated",
    "SELECT service_name FROM northwind_curated WHERE service_name = 'drop table; delete'",
]

BAD = [
    ("DROP TABLE northwind_curated", "Only SELECT"),
    ("SELECT 1 FROM northwind_curated; DROP TABLE orders", "one statement"),
    ("SELECT * FROM information_schema.tables", "Table not allowed"),
    ("SELECT * FROM read_csv('/etc/passwd')", "Table not allowed"),
    ("SELECT * FROM other_db.northwind_curated", "Table not allowed"),
    ("WITH x AS (DELETE FROM orders) SELECT * FROM x", "DELETE"),
    ("SELECT 1", "approved tables"),
    ("", "empty"),
    ("SELECT * FROM northwind_curated /* ; */ ; INSERT INTO orders VALUES ('x', 1)", "one statement"),
]


@pytest.mark.parametrize("sql", GOOD)
def test_accepts_read_only_selects(sql):
    assert check_query(sql)


@pytest.mark.parametrize("sql,reason", BAD)
def test_rejects_everything_else(sql, reason):
    with pytest.raises(QueryRejected, match=reason):
        check_query(sql)


def test_finops_prefix_is_removed_for_local_runs():
    assert check_query("SELECT * FROM finops.orders") == "SELECT * FROM orders"


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


def test_run_query_answers_with_its_sql(tools):
    answer = tools.run_query("SELECT COUNT(DISTINCT sub_account_name) AS n FROM northwind_curated")
    assert answer["results"][0]["rows"] == [{"n": 33}]
    assert "COUNT(DISTINCT" in answer["results"][0]["sql"]
    assert answer["truncated"] is False


def test_run_query_caps_rows(tools):
    answer = tools.run_query("SELECT charge_date, service_name FROM northwind_curated")
    assert answer["truncated"] is True
    assert len(answer["results"][0]["rows"]) == MAX_ROWS


def test_run_query_refuses_untrusted_data(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    control[sorted(control)[0]]["rows"] += 1
    with pytest.raises(DataNotTrusted):
        FinOpsTools(LocalRunner(northwind_dir), control).run_query("SELECT 1 FROM orders")
