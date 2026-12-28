"""Lab 3: every evaluation question gets the whole expected answer from the expected tool."""
import json

import pytest

from finops.assistant.evaluation import ask, check_one, load_questions
from finops.assistant.tools import FinOpsTools
from finops.common.athena import LocalRunner

QUESTIONS = load_questions()


@pytest.fixture(scope="module")
def tools(northwind_dir):
    control = json.loads((northwind_dir / "control_totals.json").read_text())
    return FinOpsTools(LocalRunner(northwind_dir), control)


@pytest.mark.parametrize("item", QUESTIONS, ids=[q["question"] for q in QUESTIONS])
def test_question(tools, item):
    answer = ask(tools, item)
    failures = [found for ok, found in (check_one(answer, c) for c in item["checks"]) if not ok]
    assert not failures, failures


def test_every_question_checks_its_whole_answer():
    assert len(QUESTIONS) >= 12
    assert all(q["checks"] for q in QUESTIONS)
    assert sum(len(q["checks"]) for q in QUESTIONS) >= 40


def test_a_wrong_figure_is_caught():
    """The checker itself must fail on a wrong answer, or every PASS above means nothing."""
    answer = {"results": [{"rows": [{"provider_name": "AWS", "accounts": 29}]}], "summary": "AWS $1"}
    assert not check_one(answer, {"path": "results.0.rows.0.accounts", "equals": 30})[0]
    assert not check_one(answer, {"path": "results.0.rows", "count": 2})[0]
    assert not check_one(answer, {"path": "summary", "contains": "Microsoft"})[0]
    assert not check_one(answer, {"path": "results.0.rows.0.accounts", "min": 30, "max": 31})[0]
