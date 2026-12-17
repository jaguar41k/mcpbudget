"""The Federal case-study verifier must check isolated failure reasons even under -O."""

import copy
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "benchmarks/federal-regulations/summarize.py"
LABEL = "neg-upstream-missing"

VERIFY = """\
import json, runpy, sys
module = runpy.run_path(sys.argv[1])
label, bad, reference = json.load(sys.stdin)
try:
    result = module["verify_negative"](label, bad, reference)
except (ValueError, KeyError, TypeError) as exc:
    print(str(exc), file=sys.stderr)
    sys.exit(1)
print(json.dumps(result))
"""


def cases() -> tuple[dict[str, Any], dict[str, Any]]:
    reference: dict[str, Any] = {
        "benchmark_version": 2,
        "mcpbudget_version": "0.1.1",
        "server_id": "federal-probe",
        "revision": "paginated",
        "synthetic": True,
        "fixture_id": "federal-fixture",
        "fixture_fingerprint": "a" * 64,
        "transport": "stdio",
        "tokenizer": "fixture",
        "encoding": "o200k_base",
        "measurement": "estimated",
        "serialization": "json",
        "passed": True,
        "scenarios": [],
    }
    for dataset, length, calls in (("public_inspection", 131, 2), ("open_comments", 1051, 11)):
        reference["scenarios"].append(
            {
                "name": f"{dataset}_paginated",
                "tool": f"regulations_list_{dataset}",
                "sizes": [length],
                "extract_fingerprint": "b" * 64,
                "assert_fingerprint": "c" * 64,
                "results": [
                    {
                        "size": length,
                        "call_count": calls,
                        "canonical_arguments": '{"limit":100}',
                        "correct": True,
                        "valid_record_count": length,
                        "returned_record_count": length,
                    }
                ],
            }
        )
    candidate = copy.deepcopy(reference)
    candidate["passed"] = False
    for scenario in candidate["scenarios"]:
        row = scenario["results"][0]
        row.update(
            correct=False,
            passed=False,
            budget_passed=True,
            failure_reasons=["correctness"],
            errors=["count", "ids_or_order", "exact_records", "cross_page_completeness"],
            budget_violations=[],
            returned_record_count=row["size"] - 1,
            valid_record_count=row["size"] - 1,
            sample_count=1,
            warmup_runs=0,
        )
    return reference, candidate


@pytest.mark.parametrize("optimized", [False, True])
@pytest.mark.parametrize(
    ("case", "diagnostic"),
    [
        ("ok", ""),
        ("wrong-reason", "correctness-only"),
        ("passed", "failed format 2 workload"),
        ("incomplete", "expected exactly one result row"),
        ("scenario", "unexpected, duplicate, or missing scenario"),
        ("size", "size, call shape or positive measurement"),
        ("extra-error", "unexpected error codes"),
        ("wrong-fingerprint", "different scenario contract"),
        ("fixture", "identities differ"),
    ],
)
def test_negative_reason_contract(optimized: bool, case: str, diagnostic: str) -> None:
    reference, bad = cases()
    scenario = bad["scenarios"][0]
    row = scenario["results"][0]
    if case == "wrong-reason":
        row["failure_reasons"] = ["budget"]
    elif case == "passed":
        bad["passed"] = True
    elif case == "incomplete":
        scenario["results"].clear()
    elif case == "scenario":
        scenario["name"] = "unrelated"
    elif case == "size":
        row["size"] = 132
    elif case == "extra-error":
        row["errors"].append("tool_response")
    elif case == "wrong-fingerprint":
        scenario["assert_fingerprint"] = "e" * 64
    elif case == "fixture":
        bad["fixture_fingerprint"] = "f" * 64

    args = [sys.executable, "-O"] if optimized else [sys.executable]
    result = subprocess.run(
        [*args, "-c", VERIFY, str(SCRIPT)],
        input=json.dumps([LABEL, bad, reference]),
        capture_output=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    if case == "ok":
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["passed"] is False
    else:
        assert result.returncode == 1, result.stdout
        assert diagnostic in result.stderr
        assert not result.stdout
