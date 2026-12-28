"""Shared logic for the evaluation questions, used by test_eval.py and run_eval.py."""
from __future__ import annotations

from pathlib import Path

import yaml

QUESTIONS = Path(__file__).with_name("eval_questions.yaml")


def load_questions() -> list[dict]:
    return yaml.safe_load(QUESTIONS.read_text())


def walk(answer, path):
    """Follow a dotted path such as results.0.rows.1.accounts into an answer."""
    for part in str(path).split("."):
        answer = answer[int(part)] if isinstance(answer, list) else answer[part]
    return answer


def check_one(answer, check: dict) -> tuple[bool, str]:
    """Return (passed, what was found) for one check."""
    value = walk(answer, check["path"])
    if "count" in check:
        return len(value) == check["count"], f"{check['path']}: {len(value)} items"
    if "equals" in check:
        ok = value == check["equals"]
    elif "contains" in check:
        ok = check["contains"] in value
    elif "min" in check:
        ok = check["min"] <= value <= check["max"]
    else:
        raise ValueError(f"Check has no test: {check}")
    shown = value if not isinstance(value, str) or len(value) < 60 else value[:57] + "..."
    return ok, f"{check['path']}: {shown}"


def ask(tools, item: dict) -> dict:
    fn = getattr(tools, item["tool"])
    return fn(item["sql"]) if item["tool"] == "run_query" else fn()
