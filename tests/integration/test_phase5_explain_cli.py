"""Phase 5.1 end-to-end CLI tests for `workload plan --explain` and `workload check --explain`."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from tests.cli_help import visible_help

ROOT = Path(__file__).resolve().parents[2]
PEER = ROOT / "tests" / "fixtures" / "phase5_regression_server.py"
GATE_CONFIG = ROOT / "examples" / "workload-gate.toml"
GATE_BASELINE = ROOT / "examples" / "workload-gate-baseline.json"
GATE_SERVER = ROOT / "examples" / "workload_gate_server.py"
PLAN_EXAMPLE = ROOT / "examples" / "workload-plan.toml"
LEGACY_V1 = ROOT / "tests" / "fixtures" / "legacy" / "old-raw.json"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")

EXACT_4 = (
    "exact_records = [\n"
    '  { id = "item-1", value = 1 },\n'
    '  { id = "item-2", value = 2 },\n'
    '  { id = "item-3", value = 3 },\n'
    '  { id = "item-4", value = 4 },\n'
    "]"
)


def _reject_dup_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise AssertionError(f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _run_cli(*args: str | Path, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": os.pathsep.join((str(CLI.parent), os.environ.get("PATH", ""))),
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_COLOR": "1",
        "COLUMNS": "120",
    }
    return subprocess.run(
        [str(CLI), *[str(a) for a in args]],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def _write_cfg(
    directory: Path,
    *,
    name: str,
    variant: str = "normal",
    contract: str = "structural",
    budgets: str = "max_growth_tokens = 0",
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

    contracts = {
        "structural": (
            'count_equals_size = true\nunique_ids = true\nrequired_fields = ["id", "value"]'
        ),
        "listed_fields": (
            'count_equals_size = true\nunique_ids = true\nrequired_fields = ["id", "value"]\n'
            f'{EXACT_4}\nexact_records_mode = "listed_fields"'
        ),
        "full": (
            'count_equals_size = true\nunique_ids = true\nrequired_fields = ["id", "value"]\n'
            f'{EXACT_4}\nexact_records_mode = "full"'
        ),
        "empty": "expected_count = 0\nunique_ids = true",
    }
    cfg = directory / name
    cfg.write_text(
        f"""version = 1
server_id = "phase51-explain"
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
fixture_id = "phase51-list-items-v1"
allowed_tools = ["list_items"]
repetitions = {repetitions}
warmup_runs = 0
request_timeout_seconds = 20.0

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
{contracts[contract]}
""",
        encoding="utf-8",
    )
    return cfg


@pytest.fixture(scope="module")
def explain_artifacts(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("phase51_explain")
    out_map: dict[str, Path] = {"dir": folder}
    for contract, variants in (
        ("structural", ("normal", "inflated", "missing", "value_sub", "type_sub")),
        (
            "listed_fields",
            ("normal", "inflated", "missing", "value_sub", "type_sub", "inflated_value_sub"),
        ),
        ("full", ("normal", "inflated")),
        ("empty", ("empty",)),
    ):
        for variant in variants:
            cfg = _write_cfg(
                folder, name=f"{contract}_{variant}.toml", variant=variant, contract=contract
            )
            art = folder / f"{contract}_{variant}.json"
            proc = _run_cli(
                "workload",
                "run",
                "-c",
                cfg,
                "--strict",
                "--allow-calls",
                "-o",
                art,
                "--omit-timing",
                "--json",
            )
            expected_rc = 0
            if variant == "missing":
                expected_rc = 1
            elif contract == "listed_fields" and variant in (
                "value_sub",
                "type_sub",
                "inflated_value_sub",
            ):
                expected_rc = 1
            elif contract == "full" and variant == "inflated":
                expected_rc = 1
            assert proc.returncode == expected_rc, (contract, variant, proc.stdout, proc.stderr)
            out_map[f"{contract}:{variant}"] = art
            out_map[f"{contract}:{variant}:cfg"] = cfg
    return out_map


def test_help_surface_exposes_explain_only_on_plan_and_check() -> None:
    for sub, should_have in (("plan", True), ("check", True), ("run", False), ("diff", False)):
        proc = _run_cli("workload", sub, "--help")
        assert proc.returncode == 0, (sub, proc.stdout, proc.stderr)
        assert ("--explain" in visible_help(proc.stdout)) is should_have


@pytest.mark.parametrize("json_pos", ["top", "group", "leaf"])
def test_explain_and_json_rejected_before_io_server_calls_and_file_writes(
    tmp_path: Path, json_pos: str
) -> None:
    trace = tmp_path / "never-called.jsonl"
    cfg = _write_cfg(tmp_path, name="live.toml", trace=trace)
    keep_json = tmp_path / "keep.json"
    keep_csv = tmp_path / "keep.csv"
    keep_json.write_bytes(b"KEEP_JSON")
    keep_csv.write_bytes(b"KEEP_CSV")

    def build_cmd(sub: str, tail: list[str | Path]) -> list[str | Path]:
        if json_pos == "top":
            return ["--json", "workload", sub, *tail]
        if json_pos == "group":
            return ["workload", "--json", sub, *tail]
        return ["workload", sub, *tail, "--json"]

    # 1. workload plan --explain + --json (even with missing config path!)
    plan_cmd = build_cmd("plan", ["-c", tmp_path / "nonexistent.toml", "--explain"])
    p_plan = _run_cli(*plan_cmd)
    assert p_plan.returncode == 2, (plan_cmd, p_plan.stdout, p_plan.stderr)
    assert p_plan.stderr == ""
    err_plan = json.loads(p_plan.stdout, object_pairs_hook=_reject_dup_keys)
    assert err_plan == {
        "error": {"code": "config", "message": "--explain cannot be combined with --json."}
    }

    # 2. workload check --explain + --json (live with --allow-calls + -o + --csv)
    check_cmd = build_cmd(
        "check",
        [
            "-c",
            cfg,
            "--baseline",
            tmp_path / "missing-base.json",
            "--allow-calls",
            "--explain",
            "-o",
            keep_json,
            "--csv",
            keep_csv,
        ],
    )
    p_chk = _run_cli(*check_cmd)
    assert p_chk.returncode == 2, (check_cmd, p_chk.stdout, p_chk.stderr)
    assert p_chk.stderr == ""
    err_chk = json.loads(p_chk.stdout, object_pairs_hook=_reject_dup_keys)
    assert err_chk == {
        "error": {"code": "config", "message": "--explain cannot be combined with --json."}
    }
    assert not trace.exists()
    assert keep_json.read_bytes() == b"KEEP_JSON"
    assert keep_csv.read_bytes() == b"KEEP_CSV"

    # 3. workload plan --explain --show-arguments (without --json) also rejected before I/O
    p_combo = _run_cli("workload", "plan", "-c", cfg, "--explain", "--show-arguments")
    assert p_combo.returncode == 2
    assert p_combo.stdout == ""
    assert "--show-arguments requires --json" in p_combo.stderr
    assert not trace.exists()


def test_plan_explain_accepted_rejected_and_offline_guarantee(tmp_path: Path) -> None:
    trace = tmp_path / "plan-never-starts.jsonl"
    cfg = _write_cfg(tmp_path, name="strong.toml", contract="listed_fields", trace=trace)

    # Accepted strict plan
    ok = _run_cli("workload", "plan", "-c", cfg, "--strict", "--explain")
    assert ok.returncode == 0 and ok.stderr == ""
    assert "WORKLOAD PLAN EXPLANATION: ACCEPTED (strict)" in ok.stdout
    assert "MCP server not contacted or verified" in ok.stdout
    assert "exact_records: [configured]" in ok.stdout
    assert "mode=listed_fields" in ok.stdout
    assert "[verified]" not in ok.stdout and "VERDICT: PASS" not in ok.stdout
    assert not trace.exists()

    # Non-strict warning plan exits 0, shows completeness not configured + warning
    warn_ok = _run_cli("workload", "plan", "-c", PLAN_EXAMPLE, "--explain")
    assert warn_ok.returncode == 0 and warn_ok.stderr == ""
    assert "WORKLOAD PLAN EXPLANATION: ACCEPTED" in warn_ok.stdout
    assert "record_count: [not_configured]" in warn_ok.stdout
    assert "assertions.completeness_not_verified" in warn_ok.stdout

    # Strict warning plan exits 2, never prints ACCEPTED or PASS
    warn_strict = _run_cli("workload", "plan", "-c", PLAN_EXAMPLE, "--strict", "--explain")
    assert warn_strict.returncode == 2 and warn_strict.stderr == ""
    assert "WORKLOAD PLAN EXPLANATION: REJECTED (strict)" in warn_strict.stdout
    assert "ACCEPTED" not in warn_strict.stdout and "VERDICT: PASS" not in warn_strict.stdout


def test_check_explain_live_equals_offline_across_core_matrix(
    tmp_path: Path, explain_artifacts: dict[str, Path]
) -> None:
    def check_live_and_offline(
        cfg: Path, baseline: Path, current: Path, *, expected_rc: int
    ) -> str:
        left, right = tmp_path / "live.md", tmp_path / "offline.md"
        live = _run_cli(
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            baseline,
            "--allow-calls",
            "--markdown",
            left,
            "--explain",
        )
        offline = _run_cli(
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            baseline,
            "--current",
            current,
            "--markdown",
            right,
            "--explain",
        )
        assert live.returncode == offline.returncode == expected_rc, (
            live.returncode,
            offline.returncode,
            live.stdout,
            live.stderr,
        )
        assert live.stderr == offline.stderr == ""
        assert live.stdout == offline.stdout
        assert "Client boundary:" in live.stdout
        assert left.read_bytes() == right.read_bytes()
        md = left.read_text(encoding="utf-8")
        assert f"(exit {expected_rc})" in md
        assert "tiktoken/" in md and "o200k_base" in md and "Client boundary" in md
        for line in live.stdout.splitlines():
            if "NOT a valid optimization" in line:
                assert "NOT a valid optimization" in md
        return live.stdout

    # A01: normal -> normal (listed_fields)
    a01 = check_live_and_offline(
        explain_artifacts["listed_fields:normal:cfg"],
        explain_artifacts["listed_fields:normal"],
        explain_artifacts["listed_fields:normal"],
        expected_rc=0,
    )
    assert "VERDICT: PASS" in a01
    assert "exact_records: [verified]" in a01
    assert "mode=listed_fields" in a01

    # A02: normal -> inflated (budget failure)
    a02 = check_live_and_offline(
        explain_artifacts["listed_fields:inflated:cfg"],
        explain_artifacts["listed_fields:normal"],
        explain_artifacts["listed_fields:inflated"],
        expected_rc=1,
    )
    assert "VERDICT: FAIL (workload regression detected: budget)" in a02
    assert "max_growth_tokens: [failed]" in a02
    assert "No verified optimization: check failed (budget)." in a02
    assert "VERDICT: PASS" not in a02

    # A03: normal -> missing (smaller response, correctness failure — NO savings claimed!)
    a03 = check_live_and_offline(
        explain_artifacts["listed_fields:missing:cfg"],
        explain_artifacts["listed_fields:normal"],
        explain_artifacts["listed_fields:missing"],
        expected_rc=1,
    )
    assert "VERDICT: FAIL (workload regression detected: correctness)" in a03
    assert "record_count: [failed]" in a03
    assert "exact_records: [failed]" in a03
    assert "NOT a valid optimization" in a03
    assert "Per useful result:" in a03 and "-> n/a" in a03
    assert "VERDICT: PASS" not in a03

    # A04: normal -> value_sub & type_sub under structural contract (PASS with explicit boundary!)
    for variant in ("value_sub", "type_sub"):
        a04 = check_live_and_offline(
            explain_artifacts[f"structural:{variant}:cfg"],
            explain_artifacts["structural:normal"],
            explain_artifacts[f"structural:{variant}"],
            expected_rc=0,
        )
        assert "VERDICT: PASS" in a04
        assert "exact_records: [not_configured]" in a04
        assert "expected_values: [not_configured]" in a04
        assert "Unchecked: expected_ids, expected_values, exact_records, record_order" in a04
        assert "1 -> 9 or 1 -> true" in a04
        assert "primary record values were NOT verified" in a04

    # A05: normal -> value_sub & type_sub under listed_fields and full (FAIL exact_records)
    for strong in ("listed_fields", "full"):
        for variant in ("value_sub", "type_sub"):
            cfg_v = (
                explain_artifacts[f"{strong}:{variant}:cfg"]
                if strong == "listed_fields"
                else _write_cfg(
                    tmp_path, name=f"full_{variant}.toml", variant=variant, contract="full"
                )
            )
            cur_v = (
                explain_artifacts[f"{strong}:{variant}"]
                if strong == "listed_fields"
                else tmp_path / f"full_{variant}.json"
            )
            if strong == "full":
                assert (
                    _run_cli(
                        "workload",
                        "run",
                        "-c",
                        cfg_v,
                        "--strict",
                        "--allow-calls",
                        "-o",
                        cur_v,
                        "--omit-timing",
                    ).returncode
                    == 1
                )
            a05 = check_live_and_offline(
                cfg_v,
                explain_artifacts[f"{strong}:normal"],
                cur_v,
                expected_rc=1,
            )
            assert "VERDICT: FAIL (workload regression detected: correctness)" in a05
            assert "exact_records: [failed]" in a05
            assert f"mode={strong}" in a05
            assert "record_order: [insufficient_evidence]" in a05

    # A06: bad inflated baseline (318 tok, value_sub) -> normal (118 tok):
    # negative token delta MUST NOT be reported as verified savings!
    a06 = check_live_and_offline(
        explain_artifacts["listed_fields:normal:cfg"],
        explain_artifacts["listed_fields:inflated_value_sub"],
        explain_artifacts["listed_fields:normal"],
        expected_rc=1,
    )
    assert "VERDICT: FAIL (workload regression detected: baseline_correctness)" in a06
    assert "baseline=failed" in a06 and "current=verified" in a06
    assert "NOT a valid optimization" in a06
    assert "VERDICT: PASS" not in a06

    # A07: positive optimization inflated -> normal under listed_fields AND structural
    a07_strong = check_live_and_offline(
        explain_artifacts["listed_fields:normal:cfg"],
        explain_artifacts["listed_fields:inflated"],
        explain_artifacts["listed_fields:normal"],
        expected_rc=0,
    )
    assert "VERDICT: PASS" in a07_strong
    assert "listed fields/values verified" in a07_strong

    a07_struct = check_live_and_offline(
        explain_artifacts["structural:normal:cfg"],
        explain_artifacts["structural:inflated"],
        explain_artifacts["structural:normal"],
        expected_rc=0,
    )
    assert "VERDICT: PASS" in a07_struct
    assert "primary record values were NOT verified" in a07_struct

    # A08: offline policy-only replay at 200 vs 199 with nonexistent server command
    base_tok = json.loads(explain_artifacts["listed_fields:normal"].read_text())["scenarios"][0][
        "results"
    ][0]["response_tokens"]
    inf_tok = json.loads(explain_artifacts["listed_fields:inflated"].read_text())["scenarios"][0][
        "results"
    ][0]["response_tokens"]
    delta = inf_tok - base_tok
    pass_cfg = _write_cfg(
        tmp_path,
        name="a08-pass.toml",
        contract="listed_fields",
        budgets=f"max_growth_tokens = {delta}",
        command="nonexistent-phase51-binary",
    )
    fail_cfg = _write_cfg(
        tmp_path,
        name="a08-fail.toml",
        contract="listed_fields",
        budgets=f"max_growth_tokens = {delta - 1}",
        command="nonexistent-phase51-binary",
    )
    p_ok = _run_cli(
        "workload",
        "check",
        "-c",
        pass_cfg,
        "--strict",
        "--baseline",
        explain_artifacts["listed_fields:normal"],
        "--current",
        explain_artifacts["listed_fields:inflated"],
        "--markdown",
        tmp_path / "p_ok.md",
        "--explain",
    )
    p_fail = _run_cli(
        "workload",
        "check",
        "-c",
        fail_cfg,
        "--strict",
        "--baseline",
        explain_artifacts["listed_fields:normal"],
        "--current",
        explain_artifacts["listed_fields:inflated"],
        "--markdown",
        tmp_path / "p_fail.md",
        "--explain",
    )
    assert "PASS (exit 0)" in (tmp_path / "p_ok.md").read_text(encoding="utf-8")
    assert "FAIL (exit 1)" in (tmp_path / "p_fail.md").read_text(encoding="utf-8")
    assert p_ok.returncode == 0 and f"observed +{delta} <= limit +{delta}" in p_ok.stdout
    assert p_fail.returncode == 1 and f"observed +{delta} > limit +{delta - 1}" in p_fail.stdout


def test_check_explain_a09_a10_a12_a13_a14_a15_and_trial2_localization(
    tmp_path: Path, explain_artifacts: dict[str, Path]
) -> None:
    # A09: format 1 & missing trial with --explain -> exit 2, empty stdout (no PASS/savings)
    keep = tmp_path / "keep.json"
    keep.write_bytes(b"KEEP_A09")
    err_v1 = _run_cli(
        "workload",
        "check",
        "-c",
        explain_artifacts["listed_fields:normal:cfg"],
        "--strict",
        "--baseline",
        LEGACY_V1,
        "--current",
        explain_artifacts["listed_fields:normal"],
        "-o",
        keep,
        "--markdown",
        tmp_path / "err_v1.md",
        "--explain",
    )
    assert err_v1.returncode == 2 and err_v1.stdout == "" and "incompatible" in err_v1.stderr
    assert keep.read_bytes() == b"KEEP_A09"

    bad_trial_doc = copy.deepcopy(
        json.loads(explain_artifacts["listed_fields:normal"].read_text(encoding="utf-8"))
    )
    bad_trial_doc["scenarios"][0]["results"][0]["trials"].pop()
    bad_trial_path = tmp_path / "missing-trial.json"
    bad_trial_path.write_text(json.dumps(bad_trial_doc), encoding="utf-8")
    err_trial = _run_cli(
        "workload",
        "check",
        "-c",
        explain_artifacts["listed_fields:normal:cfg"],
        "--strict",
        "--baseline",
        explain_artifacts["listed_fields:normal"],
        "--current",
        bad_trial_path,
        "--markdown",
        tmp_path / "err_trial.md",
        "--explain",
    )
    assert err_trial.returncode == 2 and err_trial.stdout == "" and "PASS" not in err_trial.stderr

    for err in ("err_v1", "err_trial"):
        assert not (tmp_path / f"{err}.md").exists()
    # A10: allowed empty set (with and without max_tokens_per_useful_result)
    e_ok = _run_cli(
        "workload",
        "check",
        "-c",
        explain_artifacts["empty:empty:cfg"],
        "--strict",
        "--baseline",
        explain_artifacts["empty:empty"],
        "--current",
        explain_artifacts["empty:empty"],
        "--markdown",
        tmp_path / "e_ok.md",
        "--explain",
    )
    assert e_ok.returncode == 0
    assert "record_count: [verified]" in e_ok.stdout
    assert "unique_ids: [insufficient_evidence]" in e_ok.stdout
    assert "Per useful result: n/a -> n/a" in e_ok.stdout

    e_cap_cfg = _write_cfg(
        tmp_path,
        name="empty-cap.toml",
        variant="empty",
        contract="empty",
        budgets="max_tokens_per_useful_result = 50.0",
    )
    e_cap = _run_cli(
        "workload",
        "check",
        "-c",
        e_cap_cfg,
        "--strict",
        "--baseline",
        explain_artifacts["empty:empty"],
        "--current",
        explain_artifacts["empty:empty"],
        "--markdown",
        tmp_path / "e_cap.md",
        "--explain",
    )
    assert e_cap.returncode == 1
    assert "max_tokens_per_useful_result: [failed]" in e_cap.stdout
    assert "fails closed at 50" in e_cap.stdout

    assert "n/a → n/a" in (tmp_path / "e_ok.md").read_text(encoding="utf-8")
    assert "max_tokens_per_useful_result" in (tmp_path / "e_cap.md").read_text(encoding="utf-8")
    # A13 & A14: full mode extra field (with budget=500 -> correctness only; budget=0 -> both!)
    a13_cfg = _write_cfg(
        tmp_path,
        name="a13.toml",
        variant="inflated",
        contract="full",
        budgets="max_growth_tokens = 500",
    )
    a13 = _run_cli(
        "workload",
        "check",
        "-c",
        a13_cfg,
        "--strict",
        "--baseline",
        explain_artifacts["full:normal"],
        "--current",
        explain_artifacts["full:inflated"],
        "--markdown",
        tmp_path / "a13.md",
        "--explain",
    )
    assert a13.returncode == 1
    assert "VERDICT: FAIL (workload regression detected: correctness)" in a13.stdout
    assert "mode=full" in a13.stdout and "exact_records: [failed]" in a13.stdout
    assert "max_growth_tokens: [verified]" in a13.stdout

    a14 = _run_cli(
        "workload",
        "check",
        "-c",
        explain_artifacts["full:inflated:cfg"],
        "--strict",
        "--baseline",
        explain_artifacts["full:normal"],
        "--current",
        explain_artifacts["full:inflated"],
        "--markdown",
        tmp_path / "a14.md",
        "--explain",
    )
    assert a14.returncode == 1
    assert "VERDICT: FAIL (workload regression detected: correctness, budget)" in a14.stdout
    assert "exact_records: [failed]" in a14.stdout
    assert "max_growth_tokens: [failed]" in a14.stdout

    assert "`correctness`, `budget`" in (tmp_path / "a14.md").read_text(encoding="utf-8")
    assert "`correctness`, `budget`" not in (tmp_path / "a13.md").read_text(encoding="utf-8")
    # A12: paginated multi-size [4, 6] + manifest + secondary check failing on size 6 only
    manifest = {
        "scenarios": {
            "paged": {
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
            "vals": {
                "4": {"exact_records": [{"id": f"rec-{i:02d}", "value": i} for i in range(1, 5)]},
                "6": {"exact_records": [{"id": f"rec-{i:02d}", "value": i} for i in range(1, 7)]},
            },
        }
    }
    (tmp_path / "paged-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    def paged_cfg(fname: str, variant: str) -> Path:
        p = tmp_path / fname
        p.write_text(
            f"""version = 1
server_id = "phase51-paged"
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = [{json.dumps(str(PEER), ensure_ascii=False)}, "--variant", {json.dumps(variant)}]
[workload]
fixture_id = "phase51-paged-v1"
fixture_manifest = "paged-manifest.json"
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
manifest_key = "paged"
cross_page_unique = true
[[scenarios.checks]]
name = "vals"
extract = {{ adapter = "structured_json", path = ["items"] }}
[scenarios.checks.assert]
manifest_key = "vals"
""",
            encoding="utf-8",
        )
        return p

    p_base_cfg = paged_cfg("p_base.toml", "normal")
    p_base = tmp_path / "p_base.json"
    assert (
        _run_cli(
            "workload", "run", "-c", p_base_cfg, "--strict", "--allow-calls", "-o", p_base
        ).returncode
        == 0
    )
    p_bad_cfg = paged_cfg("p_bad.toml", "size_second_bad")
    p_bad = tmp_path / "p_bad.json"
    live_p = _run_cli(
        "workload",
        "check",
        "-c",
        p_bad_cfg,
        "--strict",
        "--baseline",
        p_base,
        "--allow-calls",
        "-o",
        p_bad,
        "--markdown",
        tmp_path / "live_p.md",
        "--explain",
    )
    off_p = _run_cli(
        "workload",
        "check",
        "-c",
        p_bad_cfg,
        "--strict",
        "--baseline",
        p_base,
        "--current",
        p_bad,
        "--markdown",
        tmp_path / "off_p.md",
        "--explain",
    )
    assert live_p.returncode == off_p.returncode == 1
    assert live_p.stdout == off_p.stdout
    assert "Size 4 (pages=2) — PASS" in live_p.stdout
    assert "Size 6 (pages=2) — FAIL (correctness)" in live_p.stdout
    assert "Projection: secondary check 'vals' [verified]" in live_p.stdout
    assert "Projection: secondary check 'vals' [failed]" in live_p.stdout
    assert "page_counts: [verified]" in live_p.stdout
    assert "cross_page_unique: [verified]" in live_p.stdout
    assert "expected_total_ids: [verified]" in live_p.stdout
    assert "rec-01" not in live_p.stdout  # manifest IDs never leaked

    page_md = (tmp_path / "live_p.md").read_text(encoding="utf-8")
    assert page_md == (tmp_path / "off_p.md").read_text(encoding="utf-8")
    assert "| 4 | PASS" in page_md and "| 6 | FAIL" in page_md
    assert "check:vals:" in page_md and "page_counts" in page_md
    assert "rec-01" not in page_md
    manifest_path = tmp_path / "paged-manifest.json"
    original = manifest_path.read_bytes()
    collision = _run_cli(
        "workload",
        "check",
        "-c",
        p_bad_cfg,
        "--baseline",
        p_base,
        "--allow-calls",
        "--markdown",
        manifest_path,
        "--json",
    )
    assert collision.returncode == 2 and manifest_path.read_bytes() == original
    assert "Markdown" in collision.stdout
    # A15: secret markers, manifest contents, server args, and paths never leak in --explain
    secret_manifest = {
        "scenarios": {
            "s": {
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
    (tmp_path / "secret-manifest.json").write_text(json.dumps(secret_manifest), encoding="utf-8")
    secret_args = json.dumps(
        [str(PEER), "--variant", "secret_body", "--extra-marker", "SECRET_CMD_CANARY"],
        ensure_ascii=False,
    )
    sec_cfg = tmp_path / "secret.toml"
    sec_cfg.write_text(
        f"""version = 1
server_id = "phase51-secret"
synthetic = true
[server]
transport = "stdio"
command = {json.dumps(sys.executable, ensure_ascii=False)}
args = {secret_args}
[workload]
fixture_id = "phase51-secret-v1"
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
arguments = {{ hidden_arg = "SECRET_ARG_CANARY" }}
require_text_structured_equivalence = true
[scenarios.extract]
adapter = "structured_json"
path = ["items"]
[scenarios.assert]
manifest_key = "s"
unique_ids = true
""",
        encoding="utf-8",
    )
    sec_art = tmp_path / "sec.json"
    assert (
        _run_cli(
            "workload", "run", "-c", sec_cfg, "--strict", "--allow-calls", "-o", sec_art
        ).returncode
        == 0
    )
    for cmd in (
        ("workload", "plan", "-c", sec_cfg, "--strict", "--explain"),
        (
            "workload",
            "check",
            "-c",
            sec_cfg,
            "--strict",
            "--baseline",
            sec_art,
            "--allow-calls",
            "--explain",
        ),
        (
            "workload",
            "check",
            "-c",
            sec_cfg,
            "--strict",
            "--baseline",
            sec_art,
            "--current",
            sec_art,
            "--explain",
        ),
    ):
        safe_md = tmp_path / "safe.md"
        extra = ["--markdown", str(safe_md)] if "check" in cmd else []
        proc = _run_cli(*cmd, *extra)
        assert proc.returncode == 0, (cmd, proc.stdout, proc.stderr)
        combined = proc.stdout + proc.stderr
        if extra:
            combined += safe_md.read_text(encoding="utf-8")
        for needle in (
            "SECRET_CMD_CANARY",
            "SECRET_BODY_CANARY",
            "SECRET_ARG_CANARY",
            str(tmp_path),
            str(PEER),
        ):
            assert needle not in combined, (needle, cmd)

    # Second-trial channel divergence localizes trial 2 identically in live & offline --explain
    t2_peer = tmp_path / "t2_peer.py"
    t2_peer.write_text(
        GATE_SERVER.read_text(encoding="utf-8").replace(
            "        return CallToolResult(",
            "        list_items.n = getattr(list_items, 'n', 0) + (limit == 4)\n"
            "        if limit == 4 and list_items.n == 2:\n"
            "            payload['items'][0]['value'] = True\n"
            "        return CallToolResult(",
        ),
        encoding="utf-8",
    )
    t2_cfg = tmp_path / "t2.toml"
    t2_cfg.write_text(
        GATE_CONFIG.read_text(encoding="utf-8").replace(
            '"examples/workload_gate_server.py"', json.dumps(str(t2_peer), ensure_ascii=False)
        ),
        encoding="utf-8",
    )
    t2_saved = tmp_path / "t2.json"
    live_t2 = _run_cli(
        "workload",
        "check",
        "-c",
        t2_cfg,
        "--strict",
        "--baseline",
        GATE_BASELINE,
        "--allow-calls",
        "-o",
        t2_saved,
        "--markdown",
        tmp_path / "live_t2.md",
        "--explain",
    )
    off_t2 = _run_cli(
        "workload",
        "check",
        "-c",
        t2_cfg,
        "--strict",
        "--baseline",
        GATE_BASELINE,
        "--current",
        t2_saved,
        "--markdown",
        tmp_path / "off_t2.md",
        "--explain",
    )
    assert live_t2.returncode == off_t2.returncode == 1
    assert "divergence` (trial 2)" in (tmp_path / "live_t2.md").read_text(encoding="utf-8")
    assert (tmp_path / "live_t2.md").read_bytes() == (tmp_path / "off_t2.md").read_bytes()
    assert live_t2.stdout == off_t2.stdout
    assert "text_structured_equivalence: [failed]" in live_t2.stdout
    assert "1/2 trials (trial 2): channel:text_structured_divergence" in live_t2.stdout

    # Negative controls with --explain: missing --allow-calls, strict warning, symlink alias
    trace = tmp_path / "blocked-explain.jsonl"
    weak_cfg = tmp_path / "weak-explain.toml"
    weak_cfg.write_text(
        GATE_CONFIG.read_text(encoding="utf-8")
        .replace(
            '"examples/workload_gate_server.py"',
            f'{json.dumps(str(PEER), ensure_ascii=False)}, "--trace", '
            f"{json.dumps(str(trace), ensure_ascii=False)}",
        )
        .replace("count_equals_size = true\n", ""),
        encoding="utf-8",
    )
    no_allow = _run_cli(
        "workload", "check", "-c", GATE_CONFIG, "--baseline", GATE_BASELINE, "--explain"
    )
    assert no_allow.returncode == 2 and no_allow.stdout == "" and "PASS" not in no_allow.stderr

    strict_block = _run_cli(
        "workload",
        "check",
        "-c",
        weak_cfg,
        "--strict",
        "--baseline",
        GATE_BASELINE,
        "--allow-calls",
        "--explain",
    )
    assert strict_block.returncode == 2 and strict_block.stdout == ""
    assert "strict_plan" in strict_block.stderr
    assert not trace.exists()

    link = tmp_path / "base-alias.json"
    link.symlink_to(sec_art)
    before_bytes = sec_art.read_bytes()
    alias_err = _run_cli(
        "workload",
        "check",
        "-c",
        sec_cfg,
        "--strict",
        "--baseline",
        sec_art,
        "--current",
        sec_art,
        "-o",
        link,
        "--explain",
    )
    assert alias_err.returncode == 2 and alias_err.stdout == ""
    assert sec_art.read_bytes() == before_bytes

    # Unchecked channel boundary when require_text_structured_equivalence = false
    no_ch_cfg = tmp_path / "no-channel.toml"
    no_ch_cfg.write_text(
        explain_artifacts["structural:normal:cfg"]
        .read_text(encoding="utf-8")
        .replace(
            "require_text_structured_equivalence = true",
            "require_text_structured_equivalence = false",
        ),
        encoding="utf-8",
    )
    no_ch_art = tmp_path / "no-channel.json"
    assert (
        _run_cli(
            "workload", "run", "-c", no_ch_cfg, "--strict", "--allow-calls", "-o", no_ch_art
        ).returncode
        == 0
    )
    no_ch_exp = _run_cli(
        "workload",
        "check",
        "-c",
        no_ch_cfg,
        "--strict",
        "--baseline",
        no_ch_art,
        "--current",
        no_ch_art,
        "--explain",
    )
    assert no_ch_exp.returncode == 0
    assert "text_structured_equivalence: [not_configured]" in no_ch_exp.stdout
    assert "Only structuredContent is inspected by this extractor" in no_ch_exp.stdout


def test_phase511_f1_f2_f3_f4_real_cli_regression_controls(tmp_path: Path) -> None:
    """End-to-end real-CLI regression suite covering Phase 5.1 audit findings F1-F4."""
    gate_src = GATE_CONFIG.read_text(encoding="utf-8")
    srv_src = GATE_SERVER.read_text(encoding="utf-8")
    marker = "        text = json.dumps"
    assert srv_src.count(marker) == 1

    # F2: close float limits 37.999999 vs 38.0 and 29.499999 vs 29.5 must render losslessly.
    for cap, exp_check_rc, size2_expect in (
        ("37.999999", 1, "[failed] observed 38.0 (76/2 exact) > limit 37.999999"),
        ("38.0", 0, "[verified] observed 38.0 (76/2 exact) <= limit 38.0"),
        ("29.499999", 1, "[failed] observed 29.5 (118/4 exact) > limit 29.499999"),
        ("29.5", 1, "[verified] observed 29.5 (118/4 exact) <= limit 29.5"),
    ):
        cap_cfg = tmp_path / f"cap_{cap}.toml"
        cap_cfg.write_text(
            gate_src.replace("max_growth_tokens = 0", f"max_tokens_per_useful_result = {cap}"),
            encoding="utf-8",
        )
        p_plan = _run_cli("workload", "plan", "-c", cap_cfg, "--strict", "--explain")
        assert p_plan.returncode == 0 and f"limit={cap} (" in p_plan.stdout
        p_chk = _run_cli(
            "workload",
            "check",
            "-c",
            cap_cfg,
            "--baseline",
            GATE_BASELINE,
            "--current",
            GATE_BASELINE,
            "--strict",
            "--explain",
        )
        assert p_chk.returncode == exp_check_rc
        assert size2_expect in p_chk.stdout

    # F1: empty expected_values={} and empty exact_records=[{}, {}, {}, {}] under listed_fields
    # must NEVER claim listed fields/values verified when 1 -> true slips through a token reduction!
    peer = tmp_path / "f1_peer.py"
    for label, assert_extra in (
        ("empty_ev", "expected_values = {}"),
        ("empty_er", "exact_records = [{}, {}, {}, {}]"),
    ):
        cfg = tmp_path / f"{label}.toml"
        cfg.write_text(
            gate_src.replace(
                '"examples/workload_gate_server.py"', json.dumps(str(peer), ensure_ascii=False)
            ).replace("sizes = [2, 4]", "sizes = [4]")
            + f"\n{assert_extra}\n",
            encoding="utf-8",
        )
        base_art = tmp_path / f"{label}_base.json"
        cur_art = tmp_path / f"{label}_cur.json"
        peer.write_text(
            srv_src.replace(
                marker,
                '        if limit == 4: payload["items"][0]["padding"] = "pad " * 90\n' + marker,
            ),
            encoding="utf-8",
        )
        assert (
            _run_cli(
                "workload",
                "run",
                "-c",
                cfg,
                "--allow-calls",
                "--strict",
                "--omit-timing",
                "-o",
                base_art,
            ).returncode
            == 0
        )
        peer.write_text(
            srv_src.replace(marker, '        payload["items"][0]["value"] = True\n' + marker),
            encoding="utf-8",
        )
        live = _run_cli(
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            base_art,
            "--allow-calls",
            "--omit-timing",
            "-o",
            cur_art,
            "--explain",
        )
        off = _run_cli(
            "workload",
            "check",
            "-c",
            cfg,
            "--strict",
            "--baseline",
            base_art,
            "--current",
            cur_art,
            "--explain",
        )
        assert live.returncode == off.returncode == 0
        assert live.stdout == off.stdout
        assert "listed fields/values verified" not in live.stdout
        assert "primary record values were NOT verified" in live.stdout
        if label == "empty_ev":
            assert "expected_values: [insufficient_evidence]" in live.stdout
            assert "expected_values: [verified]" not in live.stdout
        else:
            assert "exact_records: [insufficient_evidence]" in live.stdout
            assert "exact_records: [verified]" not in live.stdout

    # F4: trial 1 fails missing_fields, trial 2 fails extract:missing_path (+ side-effect count)
    f4_cfg = tmp_path / "f4.toml"
    f4_cfg.write_text(
        gate_src.replace(
            '"examples/workload_gate_server.py"', json.dumps(str(peer), ensure_ascii=False)
        ).replace("sizes = [2, 4]", "sizes = [4]"),
        encoding="utf-8",
    )
    f4_base = tmp_path / "f4_base.json"
    f4_cur = tmp_path / "f4_cur.json"
    peer.write_text(srv_src, encoding="utf-8")
    assert (
        _run_cli(
            "workload",
            "run",
            "-c",
            f4_cfg,
            "--allow-calls",
            "--strict",
            "--omit-timing",
            "-o",
            f4_base,
        ).returncode
        == 0
    )
    peer.write_text(
        srv_src.replace(
            marker,
            '        list_items.n = getattr(list_items, "n", 0) + 1\n'
            '        if list_items.n == 1: del payload["items"][0]["value"]\n'
            '        else: payload = {"no_items": []}\n' + marker,
        ),
        encoding="utf-8",
    )
    f4_live = _run_cli(
        "workload",
        "check",
        "-c",
        f4_cfg,
        "--strict",
        "--baseline",
        f4_base,
        "--allow-calls",
        "--omit-timing",
        "-o",
        f4_cur,
        "--explain",
    )
    f4_off = _run_cli(
        "workload",
        "check",
        "-c",
        f4_cfg,
        "--strict",
        "--baseline",
        f4_base,
        "--current",
        f4_cur,
        "--explain",
    )
    assert f4_live.returncode == f4_off.returncode == 1
    assert f4_live.stdout == f4_off.stdout
    assert "extraction: [failed]" in f4_live.stdout
    assert "required_fields: [failed]" in f4_live.stdout
    assert "trial 1" in f4_live.stdout
    assert "trial(s) 2 indeterminate due to extraction failure" in f4_live.stdout
    assert "record_count: [insufficient_evidence]" in f4_live.stdout

    # Mixed multi-size: size 2 fails correctness while size 4 reduces tokens -> size 4 explicitly
    # marked Row-only (overall check FAILED).
    mix_cfg = tmp_path / "mixed.toml"
    mix_cfg.write_text(
        gate_src.replace(
            '"examples/workload_gate_server.py"', json.dumps(str(peer), ensure_ascii=False)
        ),
        encoding="utf-8",
    )
    mix_base = tmp_path / "mix_base.json"
    mix_cur = tmp_path / "mix_cur.json"
    peer.write_text(
        srv_src.replace(
            marker, '        if limit == 4: payload["items"][0]["padding"] = "pad " * 90\n' + marker
        ),
        encoding="utf-8",
    )
    assert (
        _run_cli(
            "workload",
            "run",
            "-c",
            mix_cfg,
            "--allow-calls",
            "--strict",
            "--omit-timing",
            "-o",
            mix_base,
        ).returncode
        == 0
    )
    peer.write_text(
        srv_src.replace(marker, '        if limit == 2: payload["items"].pop()\n' + marker),
        encoding="utf-8",
    )
    mix_live = _run_cli(
        "workload",
        "check",
        "-c",
        mix_cfg,
        "--strict",
        "--baseline",
        mix_base,
        "--allow-calls",
        "--omit-timing",
        "-o",
        mix_cur,
        "--explain",
    )
    mix_off = _run_cli(
        "workload",
        "check",
        "-c",
        mix_cfg,
        "--strict",
        "--baseline",
        mix_base,
        "--current",
        mix_cur,
        "--explain",
    )
    assert mix_live.returncode == mix_off.returncode == 1
    assert mix_live.stdout == mix_off.stdout
    assert "VERDICT: FAIL (workload regression detected: correctness)" in mix_live.stdout
    assert "Cost note: Row-only (overall check FAILED): Estimated serialized token reduction" in (
        mix_live.stdout
    )


def test_unbounded_secondary_check_live_and_replay(tmp_path: Path) -> None:
    config = tmp_path / "gate.toml"
    server = tmp_path / "peer.py"
    baseline, current = tmp_path / "base.json", tmp_path / "current.json"
    gate = GATE_CONFIG.read_text(encoding="utf-8").replace("max_growth_tokens = 0", "")
    config.write_text(
        gate.replace("examples/workload_gate_server.py", server.as_posix()).replace(
            "sizes = [2, 4]", "sizes = [4]"
        )
        + """
[[scenarios.checks]]
name = "aux"
extract = { adapter = "structured_json", path = ["aux"] }
[scenarios.checks.assert]
expected_values = {value = 1}
""",
        encoding="utf-8",
    )
    marker = "        text = json.dumps"
    source = GATE_SERVER.read_text(encoding="utf-8").replace(
        marker, '        payload["aux"] = []\n' + marker
    )
    server.write_text(
        source.replace(marker, '        payload["pad"] = "extra " * 90\n' + marker),
        encoding="utf-8",
    )
    result = _run_cli("workload", "run", "-c", config, "--allow-calls", "-o", baseline)
    assert result.returncode == 0, result.stderr
    server.write_text(source, encoding="utf-8")
    check = ("workload", "check", "-c", config, "--explain", "--baseline", baseline)
    live = _run_cli(*check, "--allow-calls", "--omit-timing", "-o", current)
    replay = _run_cli(*check, "--current", current)
    assert live.returncode == replay.returncode == 0
    assert live.stdout == replay.stdout
    assert "secondary check 'aux' [insufficient_evidence]" in live.stdout
    note = next(line for line in live.stdout.splitlines() if "Cost note:" in line)
    assert "insufficient evidence" in note and "also verified" not in note
    assert "No token limits configured" in note

    # A complete contract without a token cap is valid even in strict mode.
    config.write_text(gate, encoding="utf-8")
    flat = _run_cli(
        "workload",
        "check",
        "-c",
        config,
        "--strict",
        "--explain",
        "--baseline",
        GATE_BASELINE,
        "--current",
        GATE_BASELINE,
    )
    assert flat.returncode == 0
    assert "within configured budget" not in flat.stdout
    assert flat.stdout.count("No token limits configured") == 2


def test_markdown_preserves_outputs_and_guards_all_paths(
    tmp_path: Path, explain_artifacts: dict[str, Path]
) -> None:
    base = explain_artifacts["listed_fields:normal"]
    current = explain_artifacts["listed_fields:missing"]
    trace = tmp_path / "trace"
    cfg = _write_cfg(tmp_path, name="guards.toml", contract="listed_fields", trace=trace)
    common = ("workload", "check", "-c", cfg, "--baseline", base, "--json")
    replay = (*common, "--current", current, "--omit-timing")
    report = tmp_path / "report.md"
    out = tmp_path / "out.json"
    csv = tmp_path / "out.csv"
    flags = ("--output", out, "--csv", csv)
    legacy = _run_cli(*replay, *flags)
    saved = out.read_bytes(), csv.read_bytes()
    checked = _run_cli(*replay, *flags, "--markdown", report)
    assert legacy.returncode == checked.returncode == 1
    assert checked.stdout == legacy.stdout and checked.stderr == legacy.stderr == ""
    assert saved == (out.read_bytes(), csv.read_bytes())
    text = report.read_text(encoding="utf-8")
    assert "FAIL (exit 1)" in text and "NOT a valid optimization" in text
    assert "4 → 3" in text and "→ n/a" in text
    assert "Current errors · `count`" in text and "Baseline errors · none" in text
    if json.loads(base.read_bytes())["tokenizer"] == "tiktoken/0.14.0":
        assert "118 → 97" in text and "-21 (-17.80%)" in text

    target = tmp_path / "protected"
    target.write_bytes(b"keep")
    hard = tmp_path / "hard"
    os.link(target, hard)
    conflicts = [
        (*common, "--allow-calls", "--markdown", cfg),
        (*common, "--allow-calls", "--markdown", base),
        (*replay, "--markdown", current),
        (*common, "--allow-calls", "--output", target, "--markdown", hard),
        (*common, "--allow-calls", "--csv", target, "--markdown", target),
        (*common, "--allow-calls", "--output", tmp_path / "A", "--markdown", tmp_path / "a"),
        (*common, "--allow-calls", "--markdown", tmp_path),
        (*common, "--allow-calls", "--explain", "--markdown", target),
        (*replay, "--markdown", tmp_path / "absent" / "report.md"),
        (*replay, "--markdown", target, "--csv", tmp_path / "absent" / "data.csv"),
    ]
    if os.name != "nt":
        link = tmp_path / "link"
        link.symlink_to(target)
        conflicts.append((*common, "--allow-calls", "--csv", target, "--markdown", link))
    for args in conflicts:
        error = _run_cli(*args)
        assert error.returncode == 2 and "error" in json.loads(error.stdout)
        assert not trace.exists() and target.read_bytes() == b"keep"
