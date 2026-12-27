"""Phase 5.0 end-to-end regression baseline covering acceptance matrix A01-A18 on v0.2.0."""

from __future__ import annotations

import copy
import csv
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
PEER = ROOT / "tests" / "fixtures" / "phase5_regression_server.py"
LEGACY_V1 = ROOT / "tests" / "fixtures" / "legacy" / "old-raw.json"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")

EXACT_4_RECORDS = (
    "exact_records = [\n"
    '  { id = "item-1", value = 1 },\n'
    '  { id = "item-2", value = 2 },\n'
    '  { id = "item-3", value = 3 },\n'
    '  { id = "item-4", value = 4 },\n'
    "]"
)


def _run_raw(*args: str | Path, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": os.pathsep.join((str(CLI.parent), os.environ.get("PATH", "")))}
    return subprocess.run(
        [str(CLI), *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
        timeout=45,
        env=env,
    )


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise AssertionError(f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _reject_json_constant(token: str) -> Any:
    raise AssertionError(f"Unsupported JSON constant: {token!r}")


def _run_json(*args: str | Path, code: int, cwd: Path = ROOT) -> dict[str, Any]:
    proc = _run_raw(*args, "--json", cwd=cwd)
    assert proc.returncode == code, (proc.stdout, proc.stderr)
    assert proc.stderr == "", proc.stderr
    assert "\x1b[" not in proc.stdout
    lines = proc.stdout.splitlines()
    assert len(lines) == 1, proc.stdout
    parsed: dict[str, Any] = json.loads(
        lines[0],
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=_reject_json_constant,
    )
    return parsed


def _write_gate_config(
    directory: Path,
    *,
    name: str,
    variant: str = "normal",
    contract: str = "structural",
    budgets: str = "max_growth_tokens = 0",
    limits: str = "",
    repetitions: int = 2,
    trace: Path | None = None,
    extra_marker: str = "",
    command: str | None = None,
) -> Path:
    server_args = [str(PEER), "--variant", variant]
    if trace is not None:
        server_args.extend(["--trace", str(trace)])
    if extra_marker:
        server_args.extend(["--extra-marker", extra_marker])

    if contract == "structural":
        assert_block = (
            'count_equals_size = true\nunique_ids = true\nrequired_fields = ["id", "value"]'
        )
    elif contract == "listed_fields":
        assert_block = (
            'count_equals_size = true\nunique_ids = true\nrequired_fields = ["id", "value"]\n'
            f'{EXACT_4_RECORDS}\nexact_records_mode = "listed_fields"'
        )
    elif contract == "full":
        assert_block = (
            'count_equals_size = true\nunique_ids = true\nrequired_fields = ["id", "value"]\n'
            f'{EXACT_4_RECORDS}\nexact_records_mode = "full"'
        )
    elif contract == "empty":
        assert_block = "expected_count = 0\nunique_ids = true"
    elif contract == "weak_no_count":
        assert_block = 'unique_ids = true\nrequired_fields = ["id", "value"]'
    else:
        raise ValueError(f"Unknown contract: {contract}")

    cfg = directory / name
    cfg.write_text(
        f"""version = 1
server_id = "phase5-gate"
revision = {json.dumps(f"rev-{variant}")}
synthetic = true

[server]
transport = "stdio"
command = {json.dumps(command if command is not None else sys.executable, ensure_ascii=False)}
args = {json.dumps(server_args, ensure_ascii=False)}
timeout_seconds = 20.0

[tokenizer]
encoding = "o200k_base"

[workload]
fixture_id = "phase5-list-items-v1"
allowed_tools = ["list_items"]
repetitions = {repetitions}
warmup_runs = 0
request_timeout_seconds = 20.0
{limits}

[budgets]
{budgets}

[[scenarios]]
name = "items"
tool = "list_items"
sizes = [4]
size_arg = "limit"
require_text_structured_equivalence = true

[scenarios.extract]
adapter = "structured_json"
path = ["items"]

[scenarios.assert]
{assert_block}
""",
        encoding="utf-8",
    )
    return cfg


def _assert_locked_tokens(report: dict[str, Any], row: dict[str, Any], base: int, cur: int) -> None:
    if report["current_method"]["sdk_version"] == "2.3.0":
        assert row["baseline_tokens"] == base
        assert row["current_tokens"] == cur


@pytest.fixture(scope="module")
def core_artifacts(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Produce reusable authentic v0.2.0 artifacts for both contracts once per module."""
    folder = tmp_path_factory.mktemp("phase5_core")
    artifacts: dict[str, Path] = {"dir": folder}

    for contract, variants in (
        ("structural", ("normal", "inflated", "missing")),
        ("listed_fields", ("normal", "inflated", "missing", "value_sub", "type_sub")),
        ("full", ("normal",)),
        ("empty", ("empty",)),
    ):
        for variant in variants:
            cfg = _write_gate_config(
                folder, name=f"{contract}_{variant}.toml", variant=variant, contract=contract
            )
            out = folder / f"{contract}_{variant}.json"
            expected_code = 0 if variant in ("normal", "inflated", "empty") else 1
            if contract == "structural" and variant in ("value_sub", "type_sub"):
                expected_code = 0
            _run_json(
                "workload",
                "run",
                "-c",
                cfg,
                "--strict",
                "--allow-calls",
                "-o",
                out,
                "--omit-timing",
                code=expected_code,
            )
            artifacts[f"{contract}:{variant}"] = out
            artifacts[f"{contract}:{variant}:cfg"] = cfg
    return artifacts


@pytest.mark.parametrize("contract", ["structural", "listed_fields"])
def test_a01_a02_a03_normal_inflated_and_missing_under_both_contracts(
    tmp_path: Path, core_artifacts: dict[str, Path], contract: str
) -> None:
    base_art = core_artifacts[f"{contract}:normal"]

    # A01: normal -> normal (exit 0, 118 -> 118, live == offline)
    normal_cfg = core_artifacts[f"{contract}:normal:cfg"]
    live_a01 = _run_json(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--allow-calls",
        code=0,
    )
    off_a01 = _run_json(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--current",
        base_art,
        code=0,
    )
    assert live_a01 == off_a01
    row_a01 = live_a01["scenarios"][0]["results"][0]
    assert live_a01["passed"] is True
    assert row_a01["returned_record_count"] == 4 and row_a01["valid_record_count"] == 4
    assert row_a01["delta_tokens"] == 0 and row_a01["failure_reasons"] == []
    _assert_locked_tokens(live_a01, row_a01, 118, 118)
    text_a01 = _run_raw(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--current",
        base_art,
    )
    assert text_a01.returncode == 0 and text_a01.stderr == ""
    assert "PASS  All workload correctness and budget policies satisfied." in text_a01.stdout

    # A02: normal -> inflated (exit 1, budget, 118 -> 318, live == offline)
    inf_cfg = core_artifacts[f"{contract}:inflated:cfg"]
    inf_art = core_artifacts[f"{contract}:inflated"]
    live_a02 = _run_json(
        "workload",
        "check",
        "-c",
        inf_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--allow-calls",
        code=1,
    )
    off_a02 = _run_json(
        "workload",
        "check",
        "-c",
        inf_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--current",
        inf_art,
        code=1,
    )
    assert live_a02 == off_a02
    row_a02 = live_a02["scenarios"][0]["results"][0]
    assert live_a02["passed"] is False
    assert row_a02["current_correct"] is True and row_a02["budget_passed"] is False
    assert row_a02["failure_reasons"] == ["budget"]
    assert row_a02["budget_violations"] == ["max_growth_tokens"]
    assert row_a02["delta_tokens"] > 0
    _assert_locked_tokens(live_a02, row_a02, 118, 318)

    # A03: normal -> missing (exit 1, correctness, 118 -> 97, no PASS, live == offline)
    miss_cfg = core_artifacts[f"{contract}:missing:cfg"]
    miss_art = core_artifacts[f"{contract}:missing"]
    live_a03 = _run_json(
        "workload",
        "check",
        "-c",
        miss_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--allow-calls",
        code=1,
    )
    off_a03 = _run_json(
        "workload",
        "check",
        "-c",
        miss_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--current",
        miss_art,
        code=1,
    )
    assert live_a03 == off_a03
    row_a03 = live_a03["scenarios"][0]["results"][0]
    assert live_a03["passed"] is False
    assert row_a03["returned_record_count"] == 3 and row_a03["valid_record_count"] == 3
    assert row_a03["current_tokens_per_useful_result"] is None
    assert row_a03["current_correct"] is False and row_a03["budget_passed"] is True
    assert row_a03["failure_reasons"] == ["correctness"]
    assert "count" in row_a03["errors"]
    assert row_a03["delta_tokens"] < 0
    _assert_locked_tokens(live_a03, row_a03, 118, 97)
    text_a03 = _run_raw(
        "workload",
        "check",
        "-c",
        miss_cfg,
        "--strict",
        "--baseline",
        base_art,
        "--current",
        miss_art,
    )
    assert text_a03.returncode == 1 and "FAIL  Workload regression detected." in text_a03.stdout
    assert "PASS  All workload" not in text_a03.stdout


@pytest.mark.parametrize("variant", ["value_sub", "type_sub"])
def test_a04_a05_equal_size_value_and_type_substitutions(
    tmp_path: Path, core_artifacts: dict[str, Path], variant: str
) -> None:
    # A04: Without exact_records (structural contract), 1->9 and 1->true pass with exit 0.
    struct_base = core_artifacts["structural:normal"]
    struct_cfg = _write_gate_config(
        tmp_path, name=f"struct_{variant}.toml", variant=variant, contract="structural"
    )
    struct_out = tmp_path / f"struct_{variant}.json"
    live_a04 = _run_json(
        "workload",
        "check",
        "-c",
        struct_cfg,
        "--strict",
        "--baseline",
        struct_base,
        "--allow-calls",
        "-o",
        struct_out,
        "--omit-timing",
        code=0,
    )
    off_a04 = _run_json(
        "workload",
        "check",
        "-c",
        struct_cfg,
        "--strict",
        "--baseline",
        struct_base,
        "--current",
        struct_out,
        code=0,
    )
    assert live_a04 == off_a04
    row_a04 = live_a04["scenarios"][0]["results"][0]
    assert live_a04["passed"] is True
    assert row_a04["returned_record_count"] == 4 and row_a04["valid_record_count"] == 4
    assert row_a04["baseline_tokens"] == row_a04["current_tokens"]
    assert row_a04["delta_tokens"] == 0
    if variant == "value_sub":
        assert row_a04["baseline_bytes"] == row_a04["current_bytes"]
        assert row_a04["delta_bytes"] == 0
    _assert_locked_tokens(live_a04, row_a04, 118, 118)

    # A05: With exact_records (both listed_fields and full), 1->9 and 1->true fail with exit 1.
    for strong in ("listed_fields", "full"):
        base_art = core_artifacts[f"{strong}:normal"]
        cfg = _write_gate_config(
            tmp_path, name=f"{strong}_{variant}.toml", variant=variant, contract=strong
        )
        out = tmp_path / f"{strong}_{variant}.json"
        live_a05 = _run_json(
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            base_art,
            "--allow-calls",
            "-o",
            out,
            "--omit-timing",
            code=1,
        )
        off_a05 = _run_json(
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            base_art,
            "--current",
            out,
            code=1,
        )
        assert live_a05 == off_a05
        row_a05 = live_a05["scenarios"][0]["results"][0]
        assert live_a05["passed"] is False
        assert row_a05["returned_record_count"] == 4 and row_a05["valid_record_count"] == 3
        assert row_a05["current_correct"] is False and row_a05["budget_passed"] is True
        assert row_a05["errors"] == ["exact_records"]
        assert row_a05["failure_reasons"] == ["correctness"]
        assert row_a05["baseline_tokens"] == row_a05["current_tokens"]
        assert row_a05["delta_tokens"] == 0
        if variant == "value_sub":
            assert row_a05["baseline_bytes"] == row_a05["current_bytes"]
            assert row_a05["delta_bytes"] == 0
        _assert_locked_tokens(live_a05, row_a05, 118, 118)


def test_a04_channel_divergence_fails_even_under_structural_contract(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    struct_base = core_artifacts["structural:normal"]
    div_cfg = _write_gate_config(
        tmp_path, name="channel_div.toml", variant="channel_diverge", contract="structural"
    )
    div_out = tmp_path / "channel_div.json"
    live = _run_json(
        "workload",
        "check",
        "-c",
        div_cfg,
        "--strict",
        "--baseline",
        struct_base,
        "--allow-calls",
        "-o",
        div_out,
        "--omit-timing",
        code=1,
    )
    offline = _run_json(
        "workload",
        "check",
        "-c",
        div_cfg,
        "--strict",
        "--baseline",
        struct_base,
        "--current",
        div_out,
        code=1,
    )
    assert live == offline
    row = live["scenarios"][0]["results"][0]
    assert row["current_correct"] is False
    assert row["errors"] == ["channel:text_structured_divergence"]
    assert row["failure_reasons"] == ["correctness"]


@pytest.mark.parametrize("bad_variant", ["missing", "value_sub", "type_sub"])
def test_a06_incorrect_baseline_cannot_pass_against_normal(
    tmp_path: Path, core_artifacts: dict[str, Path], bad_variant: str
) -> None:
    bad_base = core_artifacts[f"listed_fields:{bad_variant}"]
    good_cur = core_artifacts["listed_fields:normal"]
    # Allow growth when baseline is the shorter 'missing' artifact so failure isolates
    # baseline_correctness without masking by budget.
    normal_cfg = (
        _write_gate_config(
            tmp_path,
            name="a06_missing_base.toml",
            variant="normal",
            contract="listed_fields",
            budgets="max_growth_tokens = 100",
        )
        if bad_variant == "missing"
        else core_artifacts["listed_fields:normal:cfg"]
    )

    live = _run_json(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        bad_base,
        "--allow-calls",
        code=1,
    )
    offline = _run_json(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        bad_base,
        "--current",
        good_cur,
        code=1,
    )
    assert live == offline
    row = live["scenarios"][0]["results"][0]
    assert live["passed"] is False
    assert row["baseline_correct"] is False
    assert row["current_correct"] is True
    assert row["failure_reasons"] == ["baseline_correctness"]

    # Informational diff exits 0 with passed=None even when baseline is incorrect.
    diff_json = _run_json("workload", "diff", bad_base, good_cur, code=0)
    assert diff_json["passed"] is None
    assert diff_json["scenarios"][0]["results"][0]["baseline_correct"] is False
    diff_text = _run_raw("workload", "diff", bad_base, good_cur)
    assert diff_text.returncode == 0 and "incorrect" in diff_text.stdout


def test_a07_a08_positive_optimization_and_budget_only_policy_boundary(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    normal_art = core_artifacts["listed_fields:normal"]
    inflated_art = core_artifacts["listed_fields:inflated"]
    normal_cfg = core_artifacts["listed_fields:normal:cfg"]

    # A07: Positive optimization inflated (318) -> normal (118) under listed_fields (-62.89%).
    live_a07 = _run_json(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        inflated_art,
        "--allow-calls",
        code=0,
    )
    off_a07 = _run_json(
        "workload",
        "check",
        "-c",
        normal_cfg,
        "--strict",
        "--baseline",
        inflated_art,
        "--current",
        normal_art,
        code=0,
    )
    assert live_a07 == off_a07
    row_a07 = live_a07["scenarios"][0]["results"][0]
    assert live_a07["passed"] is True
    assert row_a07["baseline_correct"] is True and row_a07["current_correct"] is True
    assert row_a07["delta_tokens"] < 0
    if live_a07["current_method"]["sdk_version"] == "2.3.0":
        assert row_a07["baseline_tokens"] == 318
        assert row_a07["current_tokens"] == 118
        assert row_a07["delta_tokens"] == -200
        assert row_a07["delta_percent"] == -62.89

    # A08: Same saved pair (normal -> inflated) replayed offline at exact boundary 200 vs 199.
    delta = (
        json.loads(inflated_art.read_text(encoding="utf-8"))["scenarios"][0]["results"][0][
            "response_tokens"
        ]
        - json.loads(normal_art.read_text(encoding="utf-8"))["scenarios"][0]["results"][0][
            "response_tokens"
        ]
    )
    trace = tmp_path / "never-started.jsonl"

    pass_cfg = _write_gate_config(
        tmp_path,
        name="policy-pass.toml",
        contract="listed_fields",
        budgets=f"max_growth_tokens = {delta}",
        limits="max_total_calls = 999\nmax_total_duration_seconds = 60.0",
        trace=trace,
    )
    fail_cfg = _write_gate_config(
        tmp_path,
        name="policy-fail.toml",
        contract="listed_fields",
        budgets=f"max_growth_tokens = {delta - 1}",
        trace=trace,
    )
    res_pass = _run_json(
        "workload",
        "check",
        "-c",
        pass_cfg,
        "--strict",
        "--baseline",
        normal_art,
        "--current",
        inflated_art,
        code=0,
    )
    res_fail = _run_json(
        "workload",
        "check",
        "-c",
        fail_cfg,
        "--strict",
        "--baseline",
        normal_art,
        "--current",
        inflated_art,
        code=1,
    )
    assert res_pass["passed"] is True
    assert res_fail["passed"] is False
    assert res_fail["scenarios"][0]["results"][0]["budget_violations"] == ["max_growth_tokens"]
    assert res_fail["scenarios"][0]["results"][0]["failure_reasons"] == ["budget"]
    assert not trace.exists()


def test_a09_format1_fingerprint_drift_and_missing_trial_protect_outputs(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    strong_cfg = core_artifacts["listed_fields:normal:cfg"]
    strong_art = core_artifacts["listed_fields:normal"]
    struct_art = core_artifacts["structural:normal"]

    out_json = tmp_path / "existing.json"
    out_csv = tmp_path / "existing.csv"
    out_json.write_bytes(b"KEEP_JSON")
    out_csv.write_bytes(b"KEEP_CSV")

    # 1. Authentic format 1 rejected on either side.
    for args in (
        ("--baseline", LEGACY_V1, "--current", strong_art),
        ("--baseline", strong_art, "--current", LEGACY_V1),
    ):
        err = _run_json(
            "workload", "check", "-c", strong_cfg, *args, "-o", out_json, "--csv", out_csv, code=2
        )
        assert err["error"]["code"] == "incompatible"
        assert out_json.read_bytes() == b"KEEP_JSON"
        assert out_csv.read_bytes() == b"KEEP_CSV"

    # 2. Fingerprint drift (structural artifact checked under listed_fields contract).
    err_fp = _run_json(
        "workload",
        "check",
        "-c",
        strong_cfg,
        "--baseline",
        struct_art,
        "--current",
        strong_art,
        "-o",
        out_json,
        "--csv",
        out_csv,
        code=2,
    )
    assert err_fp["error"]["code"] == "incompatible"
    assert out_json.read_bytes() == b"KEEP_JSON" and out_csv.read_bytes() == b"KEEP_CSV"

    # 3. Missing mandatory trial (1 of 2 trials removed — incoherent and sample_count=1).
    raw_doc = json.loads(strong_art.read_text(encoding="utf-8"))
    corrupt_trials = copy.deepcopy(raw_doc)
    corrupt_trials["scenarios"][0]["results"][0]["trials"].pop()
    corrupt_path = tmp_path / "missing-trial-incoherent.json"
    corrupt_path.write_text(json.dumps(corrupt_trials), encoding="utf-8")
    err_t1 = _run_json(
        "workload",
        "check",
        "-c",
        strong_cfg,
        "--baseline",
        strong_art,
        "--current",
        corrupt_path,
        "-o",
        out_json,
        "--csv",
        out_csv,
        code=2,
    )
    assert err_t1["error"]["code"] == "baseline"

    one_trial = copy.deepcopy(corrupt_trials)
    one_trial["scenarios"][0]["results"][0]["sample_count"] = 1
    one_trial_path = tmp_path / "missing-trial-sample1.json"
    one_trial_path.write_text(json.dumps(one_trial), encoding="utf-8")
    err_t2 = _run_json(
        "workload",
        "check",
        "-c",
        strong_cfg,
        "--baseline",
        strong_art,
        "--current",
        one_trial_path,
        "-o",
        out_json,
        "--csv",
        out_csv,
        code=2,
    )
    assert err_t2["error"]["code"] == "incompatible"
    assert out_json.read_bytes() == b"KEEP_JSON" and out_csv.read_bytes() == b"KEEP_CSV"


def test_a10_empty_allowed_set_and_undefined_per_useful_result_cap(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    empty_art = core_artifacts["empty:empty"]
    empty_cfg = core_artifacts["empty:empty:cfg"]
    csv_out = tmp_path / "empty.csv"

    # Allowed empty set passes without per-useful-result cap; cost is None / "" / "-".
    ok = _run_json(
        "workload",
        "check",
        "-c",
        empty_cfg,
        "--strict",
        "--baseline",
        empty_art,
        "--current",
        empty_art,
        "--csv",
        csv_out,
        code=0,
    )
    row = ok["scenarios"][0]["results"][0]
    assert ok["passed"] is True
    assert row["returned_record_count"] == 0 and row["valid_record_count"] == 0
    assert row["current_tokens_per_useful_result"] is None
    assert row["baseline_tokens_per_useful_result"] is None
    csv_rows = list(csv.DictReader(csv_out.open(encoding="utf-8")))
    assert len(csv_rows) == 1 and csv_rows[0]["tokens_per_useful_result"] == ""
    text = _run_raw(
        "workload",
        "check",
        "-c",
        empty_cfg,
        "--strict",
        "--baseline",
        empty_art,
        "--current",
        empty_art,
    )
    assert text.returncode == 0 and "  -  pass" in text.stdout

    # Enabling max_tokens_per_useful_result fails closed when cost is undefined.
    capped_cfg = _write_gate_config(
        tmp_path,
        name="empty-capped.toml",
        variant="empty",
        contract="empty",
        budgets="max_tokens_per_useful_result = 50.0",
    )
    failed = _run_json(
        "workload",
        "check",
        "-c",
        capped_cfg,
        "--strict",
        "--baseline",
        empty_art,
        "--current",
        empty_art,
        code=1,
    )
    frow = failed["scenarios"][0]["results"][0]
    assert failed["passed"] is False
    assert frow["current_correct"] is True and frow["budget_passed"] is False
    assert frow["budget_violations"] == ["max_tokens_per_useful_result"]
    assert frow["failure_reasons"] == ["budget"]


def test_a11_strict_warning_path_collision_and_format_conflict_before_calls(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    trace = tmp_path / "never.jsonl"
    weak_cfg = _write_gate_config(tmp_path, name="weak.toml", contract="weak_no_count", trace=trace)

    # 1. Strict warning blocks plan, run, and check before any server call.
    plan_warn = _run_json("workload", "plan", "-c", weak_cfg, code=0)
    assert plan_warn["valid"] is True
    assert [i["code"] for i in plan_warn["issues"]] == ["assertions.completeness_not_verified"]
    plan_strict = _run_json("workload", "plan", "-c", weak_cfg, "--strict", code=2)
    assert plan_strict["valid"] is False
    run_strict = _run_json("workload", "run", "-c", weak_cfg, "--strict", "--allow-calls", code=2)
    assert run_strict["error"]["code"] == "strict_plan"
    chk_strict = _run_json(
        "workload",
        "check",
        "-c",
        weak_cfg,
        "--strict",
        "--baseline",
        core_artifacts["structural:normal"],
        "--allow-calls",
        code=2,
    )
    assert chk_strict["error"]["code"] == "strict_plan"

    # 2. Path collision blocks before launch.
    coll_err = _run_json("workload", "run", "-c", weak_cfg, "--allow-calls", "-o", weak_cfg, code=2)
    assert coll_err["error"]["code"] == "config"

    # 3. Format conflict (--show-arguments without --json) exits 2 before I/O.
    fmt_proc = _run_raw("workload", "plan", "-c", weak_cfg, "--show-arguments")
    assert fmt_proc.returncode == 2
    assert not trace.exists()


def test_a12_paginated_manifest_and_secondary_check_localization(tmp_path: Path) -> None:
    manifest = {
        "scenarios": {
            "paged": {
                "4": {
                    "expected_count": 4,
                    "expected_total_ids": ["rec-01", "rec-02", "rec-03", "rec-04"],
                },
                "6": {
                    "expected_count": 6,
                    "expected_total_ids": [
                        "rec-01",
                        "rec-02",
                        "rec-03",
                        "rec-04",
                        "rec-05",
                        "rec-06",
                    ],
                },
            },
            "paged_strict": {
                "4": {
                    "expected_count": 4,
                    "expected_page_counts": [2, 2],
                    "expected_total_ids": ["rec-01", "rec-02", "rec-03", "rec-04"],
                },
                "6": {
                    "expected_count": 6,
                    "expected_page_counts": [3, 3],
                    "expected_total_ids": [
                        "rec-01",
                        "rec-02",
                        "rec-03",
                        "rec-04",
                        "rec-05",
                        "rec-06",
                    ],
                },
            },
            "summary": {
                "4": {
                    "expected_count": 2,
                    "exact_records": [
                        {"id": "page-0", "page": 0, "count": 2},
                        {"id": "page-1", "page": 1, "count": 2},
                    ],
                },
                "6": {
                    "expected_count": 2,
                    "exact_records": [
                        {"id": "page-0", "page": 0, "count": 3},
                        {"id": "page-1", "page": 1, "count": 3},
                    ],
                },
            },
        }
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def write_paged_cfg(name: str, variant: str, *, page_counts: bool, secondary: bool) -> Path:
        key = "paged_strict" if page_counts else "paged"
        sec_block = (
            """
[[scenarios.checks]]
name = "summary"
extract = { adapter = "structured_json", path = ["summary"] }
[scenarios.checks.assert]
manifest_key = "summary"
"""
            if secondary
            else ""
        )
        cfg = tmp_path / name
        cfg.write_text(
            f"""version = 1
server_id = "phase5-paged"
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = [{json.dumps(str(PEER), ensure_ascii=False)}, "--variant", {json.dumps(variant)}]
[workload]
fixture_id = "phase5-paged-v1"
fixture_manifest = "manifest.json"
allowed_tools = ["paged_catalog"]
repetitions = 2
warmup_runs = 0
[budgets]
max_growth_tokens = 20
[[scenarios]]
name = "catalog"
tool = "paged_catalog"
sizes = [4, 6]
size_arg = "size"
pages = [{{ page = 0 }}, {{ page = 1 }}]
[scenarios.extract]
adapter = "structured_json"
path = ["items"]
[scenarios.assert]
manifest_key = {json.dumps(key)}
cross_page_unique = true
{sec_block}
""",
            encoding="utf-8",
        )
        return cfg

    # 1. Without expected_page_counts, resplit ([3, 1] / [4, 2]) preserves union and passes.
    loose_base_cfg = write_paged_cfg(
        "loose_base.toml", "normal", page_counts=False, secondary=False
    )
    loose_base = tmp_path / "loose_base.json"
    _run_json(
        "workload",
        "run",
        "-c",
        loose_base_cfg,
        "--strict",
        "--allow-calls",
        "-o",
        loose_base,
        code=0,
    )
    loose_resplit_cfg = write_paged_cfg(
        "loose_resplit.toml", "resplit", page_counts=False, secondary=False
    )
    res_loose = _run_json(
        "workload",
        "check",
        "-c",
        loose_resplit_cfg,
        "--strict",
        "--baseline",
        loose_base,
        "--allow-calls",
        code=0,
    )
    assert res_loose["passed"] is True

    # 2. With expected_page_counts + secondary check: normal passes; bad variants fail.
    strict_base_cfg = write_paged_cfg(
        "strict_base.toml", "normal", page_counts=True, secondary=True
    )
    strict_base = tmp_path / "strict_base.json"
    _run_json(
        "workload",
        "run",
        "-c",
        strict_base_cfg,
        "--strict",
        "--allow-calls",
        "-o",
        strict_base,
        code=0,
    )

    resplit_cfg = write_paged_cfg(
        "strict_resplit.toml", "resplit", page_counts=True, secondary=True
    )
    res_split = _run_json(
        "workload",
        "check",
        "-c",
        resplit_cfg,
        "--strict",
        "--baseline",
        strict_base,
        "--allow-calls",
        code=1,
    )
    assert all("page_counts" in r["errors"] for r in res_split["scenarios"][0]["results"])

    dup_cfg = write_paged_cfg("strict_dup.toml", "cross_dup", page_counts=True, secondary=True)
    res_dup = _run_json(
        "workload",
        "check",
        "-c",
        dup_cfg,
        "--strict",
        "--baseline",
        strict_base,
        "--allow-calls",
        code=1,
    )
    assert all("cross_page_duplicates" in r["errors"] for r in res_dup["scenarios"][0]["results"])

    sec_cfg = write_paged_cfg("strict_sec.toml", "secondary_bad", page_counts=True, secondary=True)
    res_sec = _run_json(
        "workload",
        "check",
        "-c",
        sec_cfg,
        "--strict",
        "--baseline",
        strict_base,
        "--allow-calls",
        code=1,
    )
    assert all(
        r["errors"] == ["check:summary:exact_records"] for r in res_sec["scenarios"][0]["results"]
    )

    # 3. Single-size regression localized to size 6 only (size 4 remains passing).
    size_cfg = tmp_path / "size_localized.toml"
    size_cfg.write_text(
        f"""version = 1
server_id = "phase5-paged"
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = [{json.dumps(str(PEER), ensure_ascii=False)}, "--variant", "normal"]
[workload]
fixture_id = "phase5-paged-v1"
fixture_manifest = "manifest.json"
allowed_tools = ["paged_catalog"]
repetitions = 1
warmup_runs = 0
[budgets]
max_growth_tokens = 20
[[scenarios]]
name = "catalog"
tool = "paged_catalog"
sizes = [4, 6]
size_arg = "size"
pages = [{{ page = 0 }}, {{ page = 1 }}]
[scenarios.extract]
adapter = "structured_json"
path = ["items"]
[scenarios.assert]
manifest_key = "paged_strict"
cross_page_unique = true
""",
        encoding="utf-8",
    )
    # Add exact_records check for size 6 via secondary check on value field.
    manifest_s = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    manifest_s["scenarios"]["vals"] = {
        "4": {"exact_records": [{"id": f"rec-{i:02d}", "value": i} for i in range(1, 5)]},
        "6": {"exact_records": [{"id": f"rec-{i:02d}", "value": i} for i in range(1, 7)]},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest_s), encoding="utf-8")
    size_cfg.write_text(
        size_cfg.read_text(encoding="utf-8")
        + '\n[[scenarios.checks]]\nname = "vals"\n'
        + 'extract = { adapter = "structured_json", path = ["items"] }\n'
        + '[scenarios.checks.assert]\nmanifest_key = "vals"\n',
        encoding="utf-8",
    )
    sz_base = tmp_path / "sz_base.json"
    _run_json("workload", "run", "-c", size_cfg, "--strict", "--allow-calls", "-o", sz_base, code=0)
    sz_bad_cfg = tmp_path / "sz_bad.toml"
    sz_bad_cfg.write_text(
        size_cfg.read_text(encoding="utf-8").replace('"normal"', '"size_second_bad"'),
        encoding="utf-8",
    )
    res_sz = _run_json(
        "workload",
        "check",
        "-c",
        sz_bad_cfg,
        "--strict",
        "--baseline",
        sz_base,
        "--allow-calls",
        code=1,
    )
    rows = res_sz["scenarios"][0]["results"]
    assert [r["size"] for r in rows] == [4, 6]
    assert rows[0]["passed"] is True and rows[0]["errors"] == []
    assert rows[1]["passed"] is False and rows[1]["errors"] == ["check:vals:exact_records"]


def test_a13_a14_full_mode_extra_field_and_combined_correctness_budget_failure(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    full_base = core_artifacts["full:normal"]

    # A13: Extra field under full mode fails correctness even when budget permits +500 tokens.
    a13_cfg = _write_gate_config(
        tmp_path,
        name="a13.toml",
        variant="inflated",
        contract="full",
        budgets="max_growth_tokens = 500",
    )
    a13_out = tmp_path / "a13.json"
    live_a13 = _run_json(
        "workload",
        "check",
        "-c",
        a13_cfg,
        "--strict",
        "--baseline",
        full_base,
        "--allow-calls",
        "-o",
        a13_out,
        "--omit-timing",
        code=1,
    )
    off_a13 = _run_json(
        "workload",
        "check",
        "-c",
        a13_cfg,
        "--strict",
        "--baseline",
        full_base,
        "--current",
        a13_out,
        code=1,
    )
    assert live_a13 == off_a13
    row_a13 = live_a13["scenarios"][0]["results"][0]
    assert row_a13["current_correct"] is False
    assert row_a13["errors"] == ["exact_records"]
    assert row_a13["budget_passed"] is True
    assert row_a13["failure_reasons"] == ["correctness"]

    # A14a: Simultaneous budget + correctness under full mode (inflated + max_growth_tokens=0).
    a14_full_cfg = _write_gate_config(
        tmp_path,
        name="a14_full.toml",
        variant="inflated",
        contract="full",
        budgets="max_growth_tokens = 0",
    )
    off_a14_full = _run_json(
        "workload",
        "check",
        "-c",
        a14_full_cfg,
        "--strict",
        "--baseline",
        full_base,
        "--current",
        a13_out,
        code=1,
    )
    row_a14_full = off_a14_full["scenarios"][0]["results"][0]
    assert row_a14_full["current_correct"] is False and row_a14_full["budget_passed"] is False
    assert row_a14_full["failure_reasons"] == ["correctness", "budget"]
    assert row_a14_full["errors"] == ["exact_records"]
    assert row_a14_full["budget_violations"] == ["max_growth_tokens"]
    text_a14 = _run_raw(
        "workload",
        "check",
        "-c",
        a14_full_cfg,
        "--strict",
        "--baseline",
        full_base,
        "--current",
        a13_out,
    )
    assert text_a14.returncode == 1
    assert "correctness:exact_records" in text_a14.stdout
    assert "budget:max_growth_tokens" in text_a14.stdout

    # A14b: Simultaneous budget + correctness under listed_fields (inflated_value_sub).
    lf_base = core_artifacts["listed_fields:normal"]
    a14_lf_cfg = _write_gate_config(
        tmp_path,
        name="a14_lf.toml",
        variant="inflated_value_sub",
        contract="listed_fields",
        budgets="max_growth_tokens = 0",
    )
    a14_lf_out = tmp_path / "a14_lf.json"
    live_a14_lf = _run_json(
        "workload",
        "check",
        "-c",
        a14_lf_cfg,
        "--strict",
        "--baseline",
        lf_base,
        "--allow-calls",
        "-o",
        a14_lf_out,
        "--omit-timing",
        code=1,
    )
    off_a14_lf = _run_json(
        "workload",
        "check",
        "-c",
        a14_lf_cfg,
        "--strict",
        "--baseline",
        lf_base,
        "--current",
        a14_lf_out,
        code=1,
    )
    assert live_a14_lf == off_a14_lf
    row_lf = live_a14_lf["scenarios"][0]["results"][0]
    assert row_lf["failure_reasons"] == ["correctness", "budget"]
    assert row_lf["errors"] == ["exact_records"]
    assert row_lf["budget_violations"] == ["max_growth_tokens"]


def test_a15_secret_markers_do_not_leak_and_path_aliases_are_blocked(tmp_path: Path) -> None:
    manifest = {
        "scenarios": {
            "secret_items": {
                "4": {
                    "expected_count": 4,
                    "exact_records": [
                        {"id": "item-1", "value": 1, "note": "SECRET_BODY_CANARY"},
                        {"id": "item-2", "value": 2},
                        {"id": "item-3", "value": 3},
                        {"id": "item-4", "value": 4},
                    ],
                }
            }
        }
    }
    (tmp_path / "secret-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    server_args = json.dumps(
        [str(PEER), "--variant", "secret_body", "--extra-marker", "SECRET_CMD_CANARY"],
        ensure_ascii=False,
    )
    cfg = tmp_path / "secret.toml"
    cfg.write_text(
        f"""version = 1
server_id = "phase5-secret"
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = {server_args}
[workload]
fixture_id = "phase5-secret-v1"
fixture_manifest = "secret-manifest.json"
allowed_tools = ["list_items"]
repetitions = 1
warmup_runs = 0
[budgets]
max_growth_tokens = 0
[[scenarios]]
name = "items"
tool = "list_items"
sizes = [4]
size_arg = "limit"
require_text_structured_equivalence = true
[scenarios.extract]
adapter = "structured_json"
path = ["items"]
[scenarios.assert]
manifest_key = "secret_items"
unique_ids = true
""",
        encoding="utf-8",
    )
    art = tmp_path / "secret_run.json"
    csv_out = tmp_path / "secret_run.csv"

    plan_text = _run_raw("workload", "plan", "-c", cfg, "--strict")
    plan_json = _run_raw("workload", "plan", "-c", cfg, "--strict", "--json")
    run_text = _run_raw(
        "workload", "run", "-c", cfg, "--strict", "--allow-calls", "-o", art, "--csv", csv_out
    )
    chk_text = _run_raw(
        "workload", "check", "-c", cfg, "--strict", "--baseline", art, "--current", art
    )
    chk_json = _run_raw(
        "workload", "check", "-c", cfg, "--strict", "--baseline", art, "--current", art, "--json"
    )
    diff_text = _run_raw("workload", "diff", art, art)

    for proc in (plan_text, plan_json, run_text, chk_text, chk_json, diff_text):
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        combined = proc.stdout + proc.stderr
        assert "SECRET_CMD_CANARY" not in combined
        assert "SECRET_BODY_CANARY" not in combined

    for path in (art, csv_out):
        content = path.read_text(encoding="utf-8")
        assert "SECRET_CMD_CANARY" not in content
        assert "SECRET_BODY_CANARY" not in content

    # Symlink alias pointing to baseline must be rejected before writing.
    link = tmp_path / "base-link.json"
    link.symlink_to(art)
    before = art.read_bytes()
    err = _run_json(
        "workload",
        "check",
        "-c",
        cfg,
        "--baseline",
        art,
        "--current",
        art,
        "-o",
        link,
        code=2,
    )
    assert err["error"]["code"] == "config"
    assert art.read_bytes() == before


def test_a16_a18_offline_replay_without_server_write_error_and_timeout_safety(
    tmp_path: Path, core_artifacts: dict[str, Path]
) -> None:
    normal_art = core_artifacts["listed_fields:normal"]

    # A18a: Offline check never spawns the configured server command.
    offline_cfg = _write_gate_config(
        tmp_path,
        name="offline-bogus-cmd.toml",
        contract="listed_fields",
        command="nonexistent-phase5-server-binary",
    )
    replay = _run_json(
        "workload",
        "check",
        "-c",
        offline_cfg,
        "--strict",
        "--baseline",
        normal_art,
        "--current",
        normal_art,
        code=0,
    )
    assert replay["passed"] is True

    # A18b: Write error (missing parent directory) exits 2 without modifying sibling output.
    keep = tmp_path / "keep.json"
    keep.write_bytes(b"KEEP_SIBLING")
    missing_dir_csv = tmp_path / "no-such-dir" / "out.csv"
    err_write = _run_json(
        "workload",
        "check",
        "-c",
        offline_cfg,
        "--strict",
        "--baseline",
        normal_art,
        "--current",
        normal_art,
        "--csv",
        missing_dir_csv,
        code=2,
    )
    assert err_write["error"]["code"] == "workload"
    assert keep.read_bytes() == b"KEEP_SIBLING"

    # A18c: Duration timeout exits 2 and preserves pre-existing -o and --csv files.
    slow_cfg = _write_gate_config(
        tmp_path,
        name="slow.toml",
        variant="slow",
        contract="listed_fields",
        limits="max_total_duration_seconds = 2.0",
        repetitions=2,
    )
    out_json = tmp_path / "timeout-keep.json"
    out_csv = tmp_path / "timeout-keep.csv"
    out_json.write_bytes(b"PRE_TIMEOUT_JSON")
    out_csv.write_bytes(b"PRE_TIMEOUT_CSV")
    out_md = tmp_path / "timeout-keep.md"
    out_md.write_bytes(b"PRE_TIMEOUT_MD")
    err_timeout = _run_json(
        "workload",
        "check",
        "-c",
        slow_cfg,
        "--strict",
        "--baseline",
        normal_art,
        "--allow-calls",
        "-o",
        out_json,
        "--csv",
        out_csv,
        "--markdown",
        out_md,
        code=2,
    )
    assert out_md.read_bytes() == b"PRE_TIMEOUT_MD"
    assert err_timeout["error"]["code"] == "duration_budget"
    assert out_json.read_bytes() == b"PRE_TIMEOUT_JSON"
    assert out_csv.read_bytes() == b"PRE_TIMEOUT_CSV"
