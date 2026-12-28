"""Ask the assistant every evaluation question and check every figure in each answer.

  python finops/scripts/run_eval.py --local data/northwind
  python finops/scripts/run_eval.py --athena --control data/northwind/control_totals.json

Prints each question with PASS or FAIL, then each check and the value found, and exits 1 if any fail.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from finops.assistant.evaluation import ask, check_one, load_questions  # noqa: E402
from finops.assistant.tools import FinOpsTools  # noqa: E402
from finops.common.athena import AthenaRunner, LocalRunner  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Run the assistant's evaluation questions")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--local", help="folder with generated Northwind CSVs")
    src.add_argument("--athena", action="store_true", help="query Athena")
    ap.add_argument("--control", help="control_totals.json (default: <local>/control_totals.json)")
    args = ap.parse_args()

    control_path = args.control or (str(Path(args.local) / "control_totals.json") if args.local else None)
    if not control_path:
        ap.error("--athena needs --control, the control totals to reconcile against")
    runner = LocalRunner(args.local) if args.local else AthenaRunner()
    tools = FinOpsTools(runner, json.loads(Path(control_path).read_text()))

    questions = load_questions()
    failed_questions = total_checks = failed_checks = 0
    for item in questions:
        try:
            answer = ask(tools, item)
            results = [check_one(answer, c) for c in item["checks"]]
        except Exception as exc:  # report and carry on, so one failure doesn't hide the rest
            results = [(False, f"error: {exc}")]
        bad = sum(1 for ok, _ in results if not ok)
        total_checks += len(item["checks"])
        failed_checks += bad
        failed_questions += bool(bad)
        print(f"{'PASS' if not bad else 'FAIL'}  [{item['tool']}] {item['question']}")
        for ok, found in results:
            print(f"        {'ok ' if ok else 'BAD'}  {found}")
    print(f"\n{len(questions) - failed_questions} of {len(questions)} questions answered as expected "
          f"({total_checks - failed_checks} of {total_checks} checks)")
    return 1 if failed_questions else 0


if __name__ == "__main__":
    raise SystemExit(main())
