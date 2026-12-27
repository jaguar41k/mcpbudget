"""Strict A/B evidence admission on real SDK pairs and independently altered documents."""

from __future__ import annotations

import copy
import json
import socket
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest
import tiktoken

from examples.verified_ab import prepare, write_config
from mcpbudget import _ab_evidence, suite
from mcpbudget._ab_decision import build_report
from mcpbudget._ab_evidence import (
    binding,
    canonical_bytes,
    decode_evidence,
    form_evidence,
    read_evidence,
)
from mcpbudget._ab_plan import PairPlan, prepare_pair
from mcpbudget.models import InspectionError
from mcpbudget.tokenizers import Tiktoken


@pytest.fixture(scope="module")
def measured(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[PairPlan, dict[str, Any], Path, Path]:
    root = tmp_path_factory.mktemp("ab-evidence") / "inputs"
    pa, pb = prepare(root, empty_secondary=True)
    pair = prepare_pair(pa, pb)
    a = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
    b = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
    raw, verified = form_evidence(a, b, pair)
    report, rc = build_report(pair, verified, require_reduction=True)
    assert rc == 0 and report.outcome == "reduced"
    return pair, json.loads(raw), pa, pb


def rebound(pair: PairPlan, raw: dict[str, Any]) -> bytes:
    raw["binding"] = binding(pair, raw["profile"], raw["reference"], raw["candidate"])
    return canonical_bytes(raw) + b"\n"


@pytest.mark.parametrize(
    "field,value",
    [
        ("sdk_version", "0.0.0"),
        ("mcp_types_version", "0.0.0"),
        ("pydantic_version", "0.0.0"),
        ("pydantic_core_version", "0.0.0"),
        ("tiktoken_version", "0.0.0"),
        ("tokenizer", "tiktoken/0.0.0"),
        ("mcpbudget_version", "0.0.0"),
        ("profile_version", 2),
        ("profile_version", True),
        ("profile_version", 1.0),
        ("ab_method_version", 2),
        ("workload_format_version", 1),
        ("protocol_version", "2025-11-25"),
        ("protocol_version", "2026-99-99"),
        ("serialization", "other"),
        ("measurement", "other"),
        ("aggregation", "mean"),
        ("per_trial", "average-pages"),
        ("excluded_metadata", "all-meta"),
        ("encoding", "cl100k_base"),
    ],
)
def test_M06_M09_E11_profile_rebind(
    measured: tuple[PairPlan, dict[str, Any], Path, Path], field: str, value: object
) -> None:
    pair, good, *_ = measured
    raw = copy.deepcopy(good)
    raw["profile"][field] = value
    assert raw["profile"][field] != good["profile"][field] or type(value) is not type(
        good["profile"][field]
    )
    with pytest.raises(InspectionError):
        decode_evidence(rebound(pair, raw), pair)


@pytest.mark.parametrize(
    "field,value",
    [
        ("sdk_version", "0.0.0"),
        ("protocol_version", "2025-11-25"),
        ("mcpbudget_version", "0.0.1"),
        ("tokenizer", "tiktoken/0.0.1"),
        ("server_name", "other"),
        ("server_name", None),
        ("server_name", ""),
        ("revision", "wrong"),
        ("synthetic", False),
        ("benchmark_version", True),
        ("benchmark_version", 2.0),
        ("benchmark_version", 1),
        ("serialization", "other"),
        ("measurement", "other"),
        ("encoding", "cl100k_base"),
    ],
)
def test_M08_E04_E12_nested_method_and_identity(
    measured: tuple[PairPlan, dict[str, Any], Path, Path], field: str, value: object
) -> None:
    pair, good, *_ = measured
    raw = copy.deepcopy(good)
    raw["candidate"][field] = value
    with pytest.raises(InspectionError):
        decode_evidence(rebound(pair, raw), pair)


def test_M06_E11_impossible_historical_protocol(
    measured: tuple[PairPlan, dict[str, Any], Path, Path],
) -> None:
    pair, good, *_ = measured
    raw = copy.deepcopy(good)
    for key in ("reference", "candidate", "profile"):
        raw[key]["protocol_version"] = "2026-99-99"
    with pytest.raises(InspectionError):
        decode_evidence(rebound(pair, raw), pair)


@pytest.mark.parametrize(
    "case",
    [
        "E01-single-v2",
        "E01-old-format",
        "E01-lab",
        "E01-two-docs",
        "E02-duplicate-root",
        "E02-duplicate-deep",
        "E02-nan",
        "E02-inf",
        "E02-overflow",
        "E02-utf8",
        "E02-surrogate",
        "E02-depth",
        "E03-bool",
        "E03-float",
        "E03-string",
        "E03-unknown",
        "E04-swapped",
        "E04-missing",
        "E09-verdict",
        "E09-timing",
    ],
)
def test_malformed_and_wrong_schema(
    measured: tuple[PairPlan, dict[str, Any], Path, Path], case: str
) -> None:
    pair, good, *_ = measured
    raw = copy.deepcopy(good)
    data = canonical_bytes(raw)
    if case == "E01-single-v2":
        data = canonical_bytes(raw["candidate"])
    elif case == "E01-old-format":
        data = b'{"benchmark_version":1}'
    elif case == "E01-lab":
        data = b'{"kind":"delivery_lab","schema_version":3}'
    elif case == "E01-two-docs":
        data = canonical_bytes(raw["reference"]) + canonical_bytes(raw["candidate"])
    elif case == "E02-duplicate-root":
        data = b'{"kind":"workload_ab_evidence",' + data[1:]
    elif case == "E02-duplicate-deep":
        data = data.replace(b'"profile_version":1', b'"profile_version":1,"profile_version":1', 1)
    elif case == "E02-nan":
        data = data.replace(b'"ab_evidence_version":1', b'"ab_evidence_version":NaN', 1)
    elif case == "E02-inf":
        data = data.replace(b'"ab_evidence_version":1', b'"ab_evidence_version":Infinity', 1)
    elif case == "E02-overflow":
        data = data.replace(b'"ab_evidence_version":1', b'"ab_evidence_version":1e999', 1)
    elif case == "E02-utf8":
        data += b"\xff"
    elif case == "E02-surrogate":
        data = data.replace(b'"profile_version":1', b'"profile_version":"\\ud800"', 1)
    elif case == "E02-depth":
        data = b"[" * 1500 + b"0" + b"]" * 1500
    elif case == "E03-bool":
        raw["ab_evidence_version"] = True
        data = canonical_bytes(raw)
    elif case == "E03-float":
        raw["ab_evidence_version"] = 1.0
        data = canonical_bytes(raw)
    elif case == "E03-string":
        raw["ab_evidence_version"] = "1"
        data = canonical_bytes(raw)
    elif case == "E03-unknown":
        raw["extra"] = True
        data = canonical_bytes(raw)
    elif case == "E04-swapped":
        raw["reference"], raw["candidate"] = raw["candidate"], raw["reference"]
        data = rebound(pair, raw)
    elif case == "E04-missing":
        raw.pop("reference")
        data = canonical_bytes(raw)
    elif case == "E09-verdict":
        raw["decision"] = "pass"
        data = canonical_bytes(raw)
    elif case == "E09-timing":
        raw["candidate"]["timing"] = None
        data = rebound(pair, raw)
    else:
        raise AssertionError(case)
    with pytest.raises(InspectionError):
        decode_evidence(data, pair)


@pytest.mark.parametrize(
    "field",
    [
        "response_tokens",
        "response_bytes",
        "structured_tokens",
        "structured_bytes",
        "text_tokens",
        "response_tokens_min",
        "response_tokens_median",
        "response_tokens_max",
        "valid_record_count",
        "returned_record_count",
        "sample_count",
        "warmup_runs",
        "argument_tokens",
        "step_tokens",
    ],
)
def test_E05_derived_fields_rejected_after_rebind(
    measured: tuple[PairPlan, dict[str, Any], Path, Path], field: str
) -> None:
    pair, good, *_ = measured
    raw = copy.deepcopy(good)
    row = raw["candidate"]["scenarios"][0]["results"][0]
    row[field] = 1 if row[field] is None else row[field] + 1
    with pytest.raises(InspectionError):
        decode_evidence(rebound(pair, raw), pair)


@pytest.mark.parametrize(
    "case",
    [
        "E05-content-group",
        "E05-run-budget",
        "E05-aggregate-passed",
        "E06-single-trial",
        "E06-binding",
        "E07-catalog-coverage",
        "E07-catalog-count",
        "E07-page-count",
        "E07-secondary-count",
        "E07-unconfigured-code",
        "E07-primary-count-without-exact",
        "E07-contradictory-primary-valid",
    ],
)
def test_trial_and_catalog_tampering(
    measured: tuple[PairPlan, dict[str, Any], Path, Path], case: str
) -> None:
    pair, good, *_ = measured
    raw = copy.deepcopy(good)
    side = raw["candidate"]
    sc = side["scenarios"][0]
    row = sc["results"][0]
    trial = row["trials"][2]
    if case == "E05-content-group":
        trial["content_group"] = 2
    elif case == "E05-run-budget":
        sc["run_budget"]["max_response_tokens"] = 1
    elif case == "E05-aggregate-passed":
        side["passed"] = False
    elif case == "E06-single-trial":
        trial["response_tokens"] += 1
    elif case == "E06-binding":
        raw["binding"]["pair_sha256"] = "0" * 64
    elif case == "E07-catalog-coverage":
        side["catalog"]["allowed_tool_definitions"] = {}
    elif case == "E07-catalog-count":
        side["catalog"]["tool_count"] = 0
    elif case == "E07-page-count":
        trial["page_record_counts"] = [1, 3]
    elif case == "E07-secondary-count":
        trial["secondary_counts"]["audit"] = 1
    elif case in (
        "E07-unconfigured-code",
        "E07-primary-count-without-exact",
        "E07-contradictory-primary-valid",
    ):
        for t in row["trials"]:
            if case == "E07-unconfigured-code":
                t["errors"] = ["extract:invalid_json"]
            elif case == "E07-primary-count-without-exact":
                t.update(
                    returned_record_count=3,
                    valid_record_count=3,
                    page_record_counts=[1, 2],
                    errors=["count", "page_counts"],
                )
            else:
                t["errors"] = ["exact_records"]
        # Reconstruct a coherent old Format 2 summary and historical budget; the
        # A/B-specific boundary must still reject the logically impossible evidence.
        row.update(suite._summarize_trials([suite._Trial.model_validate(t) for t in row["trials"]]))
        row.update(
            budget_passed=True, budget_violations=[], failure_reasons=["correctness"], passed=False
        )
        side["passed"] = False
        # Confirm older reader accepts structural coherence before stricter validation.
        suite._validate_workload_baseline_payload(side)
    else:
        raise AssertionError(case)
    data = canonical_bytes(raw) if case == "E06-binding" else rebound(pair, raw)
    with pytest.raises(InspectionError):
        decode_evidence(data, pair)


def test_E08_bounds_reader_and_writer(
    measured: tuple[PairPlan, dict[str, Any], Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pair, good, *_ = measured
    raw = canonical_bytes(good) + b"\n"
    whole = len(raw) + 19
    monkeypatch.setattr(_ab_evidence, "MAX_EVIDENCE_BYTES", whole)
    at = raw + b" " * 19
    too_big = at + b" "
    path = tmp_path / "at.json"
    path.write_bytes(at)
    assert read_evidence(path, pair).candidate.passed
    path.write_bytes(too_big)
    with pytest.raises(InspectionError):
        read_evidence(path, pair)
    nested = max(len(canonical_bytes(good[side])) for side in ("reference", "candidate"))
    monkeypatch.setattr(_ab_evidence, "MAX_FILE_BYTES", nested)
    assert decode_evidence(raw, pair).candidate.passed
    assert form_evidence(good["reference"], good["candidate"], pair)[1].candidate.passed
    monkeypatch.setattr(_ab_evidence, "MAX_FILE_BYTES", nested - 1)
    with pytest.raises(InspectionError):
        decode_evidence(raw, pair)
    with pytest.raises(InspectionError):
        form_evidence(good["reference"], good["candidate"], pair)


def test_E10_M10_S06_B13_policy_and_move_no_effect(
    measured: tuple[PairPlan, dict[str, Any], Path, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pair, good, pa, pb = measured
    original = decode_evidence(canonical_bytes(good), pair)
    before, rc = build_report(pair, original, require_reduction=False)
    assert rc == 0
    a, b = tomllib.loads(pa.read_text()), tomllib.loads(pb.read_text())
    (tmp_path / "manifest.json").write_bytes(pa.with_name("manifest.json").read_bytes())
    for cfg in (a, b):
        cfg["server"]["command"] = "MISSING-DO-NOT-OPEN"
        cfg["server"]["args"] = ["MISSING-DO-NOT-OPEN"]
    b["budgets"] = {"max_response_tokens": before.rows[0].candidate.response_tokens - 1}

    def forbidden(*_args: object, **_kwargs: object) -> Any:
        pytest.fail("offline performed a prohibited effect")

    for obj, name in (
        (Tiktoken, "__init__"),
        (tiktoken, "get_encoding"),
        (subprocess, "Popen"),
        (socket, "socket"),
        (suite, "execute_workload"),
    ):
        monkeypatch.setattr(obj, name, forbidden)
    moved = prepare_pair(write_config(tmp_path / "A.toml", a), write_config(tmp_path / "B.toml", b))
    assert moved.fingerprint == pair.fingerprint
    after, rc = build_report(
        moved, decode_evidence(canonical_bytes(good), moved), require_reduction=False
    )
    assert rc == 1 and after.outcome == before.outcome == "reduced"
    assert (
        after.rows[0].reference == before.rows[0].reference
        and after.rows[0].candidate == before.rows[0].candidate
    )
    assert after.rows[0].projections == before.rows[0].projections
