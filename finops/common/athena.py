"""Run SQL in Athena and return rows: the AWS twin of the local DuckDB connection."""
from __future__ import annotations

import time

import boto3
from botocore.exceptions import BotoCoreError, ClientError


class AthenaUnavailable(RuntimeError):
    """Athena could not answer: no access, no table, a failed or slow query. Never a reason to guess."""


class AthenaRunner:
    def __init__(self, workgroup: str = "finops", database: str = "finops", region: str | None = None,
                 session=None):
        self.client = (session or boto3).client("athena", region_name=region)
        self.workgroup = workgroup
        self.database = database

    def query(self, sql: str, timeout_s: int = 120) -> list[tuple]:
        return self.query_table(sql, timeout_s)[1]

    def query_table(self, sql: str, timeout_s: int = 120) -> tuple[list[str], list[tuple]]:
        """Return (column names, rows). Any failure is raised as AthenaUnavailable."""
        try:
            return self._query_table(sql, timeout_s)
        except AthenaUnavailable:
            raise
        except (BotoCoreError, ClientError, RuntimeError, TimeoutError) as exc:
            raise AthenaUnavailable(str(exc)) from exc

    def _query_table(self, sql: str, timeout_s: int) -> tuple[list[str], list[tuple]]:
        qid = self.client.start_query_execution(
            QueryString=sql,
            WorkGroup=self.workgroup,
            QueryExecutionContext={"Database": self.database},
        )["QueryExecutionId"]
        waited = 0
        while True:
            state = self.client.get_query_execution(QueryExecutionId=qid)["QueryExecution"]["Status"]
            if state["State"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
                break
            if waited >= timeout_s:
                self.client.stop_query_execution(QueryExecutionId=qid)
                raise TimeoutError(f"Athena query {qid} took longer than {timeout_s}s")
            time.sleep(1)
            waited += 1
        if state["State"] != "SUCCEEDED":
            raise RuntimeError(f"Athena query {qid} {state['State']}: {state.get('StateChangeReason', '')}")
        rows, token = [], None
        while True:
            kwargs = {"QueryExecutionId": qid, "MaxResults": 1000}
            if token:
                kwargs["NextToken"] = token
            page = self.client.get_query_results(**kwargs)
            for r in page["ResultSet"]["Rows"]:
                rows.append(tuple(c.get("VarCharValue") for c in r["Data"]))
            token = page.get("NextToken")
            if not token:
                break
        return list(rows[0]), rows[1:]  # first row is the header


class LocalRunner:
    """Same interface, backed by DuckDB: used in tests and offline."""

    def __init__(self, data_dir: str):
        from finops.common.curate import connect_local
        self.con = connect_local(data_dir)

    def query(self, sql: str, timeout_s: int = 0) -> list[tuple]:
        return self.con.execute(sql).fetchall()

    def query_table(self, sql: str, timeout_s: int = 0) -> tuple[list[str], list[tuple]]:
        """Return (column names, rows)."""
        cursor = self.con.execute(sql)
        return [d[0] for d in cursor.description], cursor.fetchall()


def named_sql(path: str, name: str) -> str:
    """Return one '-- name:' block from a SQL file."""
    text = open(path).read()
    blocks, current = {}, None
    for line in text.splitlines():
        if line.startswith("-- name:"):
            current = line.split(":", 1)[1].strip()
            blocks[current] = []
        elif current:
            blocks[current].append(line)
    if name not in blocks:
        raise KeyError(f"No query named {name} in {path}")
    return "\n".join(blocks[name]).strip().rstrip(";")
