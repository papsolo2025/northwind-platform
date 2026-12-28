"""Guard for the assistant's open query tool: only one read-only SELECT on the approved tables.

The fixed tools answer the common questions. This lets the assistant answer the rest, but only
inside these limits, checked before anything is sent to the engine:

  1. One statement, starting with SELECT or WITH.
  2. No keyword that writes, changes or reads outside the data (DROP, INSERT, COPY and so on).
  3. Only the approved tables, plus the query's own WITH names. No other schemas, files or functions
     used as tables.

Two more limits sit outside this file: at most MAX_ROWS rows are returned, and in AWS the
finops Athena workgroup stops any query that would scan more than 1 GB.
"""
from __future__ import annotations

import re

ALLOWED_TABLES = {"northwind_curated", "orders", "vpc_flow_summary"}
MAX_ROWS = 200

FORBIDDEN = {
    "insert", "update", "delete", "merge", "drop", "create", "alter", "truncate", "grant", "revoke",
    "call", "execute", "prepare", "deallocate", "unload", "copy", "attach", "detach", "install",
    "load", "pragma", "set", "reset", "use", "vacuum", "export", "import", "msck", "replace",
}


class QueryRejected(Exception):
    """Raised when a query breaks one of the guard's rules."""


def _strip(sql: str) -> str:
    """Remove comments and the contents of string literals, so they can't hide or fake keywords."""
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def check_query(sql: str) -> str:
    """Return the query ready to run, or raise QueryRejected saying which rule it broke."""
    if not sql or not sql.strip():
        raise QueryRejected("The query is empty.")
    code = _strip(sql).strip().rstrip(";").strip()

    if ";" in code:
        raise QueryRejected("Only one statement is allowed.")
    if not re.match(r"(?i)^(select|with)\b", code):
        raise QueryRejected("Only SELECT queries are allowed (a query may start with WITH).")

    words = {w.lower() for w in re.findall(r"[A-Za-z_]+", code)}
    bad = sorted(words & FORBIDDEN)
    if bad:
        raise QueryRejected(f"Keyword not allowed in a read-only query: {', '.join(bad).upper()}.")

    # FROM inside EXTRACT(... FROM ...) isn't a table reference.
    scan = re.sub(r"(?i)\bextract\s*\(\s*\w+\s+from\b", "extract(", code)
    own_names = {n.lower() for n in re.findall(r"(?i)(?:\bwith|,)\s*([A-Za-z_]\w*)\s+as\s*\(", scan)}
    tables = [t.lower() for t in re.findall(r"(?i)\b(?:from|join)\s+([A-Za-z_][\w.\"]*)", scan)]
    for t in tables:
        name = t.replace('"', "")
        if name.startswith("finops."):
            name = name[len("finops."):]
        if name not in ALLOWED_TABLES and name not in own_names:
            raise QueryRejected(
                f"Table not allowed: {t}. Use only {', '.join(sorted(ALLOWED_TABLES))}.")
    if not tables:
        raise QueryRejected("The query must read from one of the approved tables.")

    # The finops. prefix works in Athena but not locally, and the default database is finops anyway.
    return re.sub(r'(?i)\bfinops\.("?)(' + "|".join(ALLOWED_TABLES) + r')\b', r"\1\2",
                  sql.strip().rstrip(";"))
