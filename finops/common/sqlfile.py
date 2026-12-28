"""Helpers for reading the repository's SQL files."""
from __future__ import annotations

import re


def split_statements(sql: str) -> list[str]:
    """Split a SQL file into statements, dropping full-line comments.

    Statements end with a semicolon at the end of a line. Comments after code on the
    same line are kept, because Athena and DuckDB both accept them.
    """
    code = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
    return [s.strip() for s in re.split(r";[ \t]*(?:\n|$)", code) if s.strip()]


def query_names(path: str) -> list[str]:
    """Return the names of the '-- name:' blocks in a SQL file, in order."""
    with open(path) as f:
        return [line.split(":", 1)[1].strip() for line in f if line.startswith("-- name:")]
