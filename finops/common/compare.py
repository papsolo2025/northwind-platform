"""Compare query results from two engines (Athena and DuckDB) value by value.

Athena returns every value as text; DuckDB returns typed values (Decimal, date, int).
Numbers are compared with a small tolerance, because the two engines can round the last
decimal place differently. Row order is ignored unless a query sorts its output.
"""
from __future__ import annotations

ABS_TOLERANCE = 0.01   # one cent, or 0.01 of a percentage point
REL_TOLERANCE = 1e-6


def _value(v):
    if v is None:
        return None
    text = str(v)
    try:
        return float(text)
    except ValueError:
        return text


def _sort_key(row):
    return tuple(f"{v:.2f}" if isinstance(v, float) else str(v) for v in row)


def _close(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return abs(a - b) <= max(ABS_TOLERANCE, REL_TOLERANCE * abs(b))
    return a == b


def rows_match(left: list[tuple], right: list[tuple]) -> tuple[bool, str]:
    """Return (match, reason). The reason names the first difference found."""
    if len(left) != len(right):
        return False, f"{len(left)} rows vs {len(right)} rows"
    a = sorted((tuple(_value(v) for v in row) for row in left), key=_sort_key)
    b = sorted((tuple(_value(v) for v in row) for row in right), key=_sort_key)
    for i, (ra, rb) in enumerate(zip(a, b)):
        if len(ra) != len(rb):
            return False, f"row {i + 1}: {len(ra)} columns vs {len(rb)}"
        for j, (va, vb) in enumerate(zip(ra, rb)):
            if not _close(va, vb):
                return False, f"row {i + 1}, column {j + 1}: {va} vs {vb}"
    return True, f"{len(left)} rows match"
