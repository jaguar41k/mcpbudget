"""Phase 5.0.1 real-CLI snapshot regression suite (F1 / A17).

Exercises the actual installed ``mcpbudget`` entry point without new flags across:
- ``workload plan``, ``workload run``, ``workload check`` (live and offline), and ``workload diff``
  in both text and ``--json`` modes (exact match against pinned ``v0.2.0`` snapshots);
- ``workload check`` exit-1 budget (``inflated``) and correctness (``missing``) failures
  in both live and offline, text and ``--json`` modes;
- ``workload check`` and ``workload plan --strict`` exit-2 error contracts verifying no false PASS;
- second-trial channel divergence (live and offline parity).

Updating ``tests/fixtures/cli_v020_baseline.json`` must be a deliberate, reviewed change.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from mcpbudget import package_version

ROOT = Path(__file__).resolve().parents[2]
BASELINE_SNAPSHOT = ROOT / "tests" / "fixtures" / "cli_v020_baseline.json"
GATE_CONFIG = ROOT / "examples" / "workload-gate.toml"
GATE_BASELINE = ROOT / "examples" / "workload-gate-baseline.json"
GATE_SERVER = ROOT / "examples" / "workload_gate_server.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")

_GATE_ARGS = ("-c", "examples/workload-gate.toml", "--strict")
_BASE = "examples/workload-gate-baseline.json"
_ACTIVE = ("--allow-calls", "--omit-timing")

PASSING_CASES: dict[str, tuple[str, ...]] = {
    "plan": ("plan", *_GATE_ARGS),
    "run": ("run", *_GATE_ARGS, *_ACTIVE),
    "live": ("check", *_GATE_ARGS, "--baseline", _BASE, *_ACTIVE),
    "offline": ("check", *_GATE_ARGS, "--baseline", _BASE, "--current", _BASE),
    "diff": ("diff", _BASE, _BASE),
}


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise AssertionError(f"Duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _reject_json_constant(token: str) -> Any:
    raise AssertionError(f"Unsupported JSON constant: {token!r}")


def _strict_json_loads(raw: str) -> Any:
    return json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_json_keys,
        parse_constant=_reject_json_constant,
    )


def _load_baseline() -> dict[str, Any]:
    data: dict[str, Any] = _strict_json_loads(BASELINE_SNAPSHOT.read_text(encoding="utf-8"))
    # The historical v0.2.0 receipt remains unchanged. Version 0.3.0
    # changes only the fresh producer metadata in these snapshots.
    # Old saved baselines, all decisions, metrics, errors and formatting are
    # still compared byte for byte to the original snapshot.
    assert package_version() == "0.3.0"
    for group, keys in {
        "passing": ("run JSON", "live text", "live JSON"),
        "exit1": tuple(
            f"{variant} {mode} {encoding}"
            for variant in ("inflated", "missing")
            for mode in ("live", "offline")
            for encoding in ("text", "JSON")
        ),
    }.items():
        for key in keys:
            expected = data[group][key]
            if key.endswith(" JSON"):
                doc = _strict_json_loads(expected)
                fresh = doc if key == "run JSON" else doc["current_method"]
                assert fresh["mcpbudget_version"] == "0.2.0"
                fresh["mcpbudget_version"] = "0.3.0"
                data[group][key] = json.dumps(doc, sort_keys=True, allow_nan=False)
            else:
                marker = "'mcpbudget_version': '0.2.0'"
                assert expected.count(marker) == 1
                data[group][key] = expected.replace(marker, "'mcpbudget_version': '0.3.0'")
    return data


def _invoke_cli(*args: str | Path) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": os.pathsep.join((str(CLI.parent), os.environ.get("PATH", ""))),
        "PYTHONDONTWRITEBYTECODE": "1",
        "NO_COLOR": "1",
        "COLUMNS": "120",
    }
    return subprocess.run(
        [str(CLI), "workload", *[str(arg) for arg in args]],
        cwd=ROOT,
        env=env,
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def _canonical_json_output(raw: str) -> str:
    assert "\x1b[" not in raw
    lines = raw.splitlines()
    assert len(lines) == 1, f"Expected single-line JSON output, got {len(lines)} lines: {raw!r}"
    parsed = _strict_json_loads(lines[0])
    return json.dumps(parsed, sort_keys=True, allow_nan=False)


@pytest.mark.parametrize("case_name", ["plan", "run", "live", "offline", "diff"])
@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
def test_v020_cli_exact_snapshots_without_new_flags(case_name: str, as_json: bool) -> None:
    expected_map: dict[str, str] = _load_baseline()["passing"]
    key = f"{case_name} {'JSON' if as_json else 'text'}"
    extra = ("--json",) if as_json else ()

    proc = _invoke_cli(*PASSING_CASES[case_name], *extra)
    assert proc.returncode == 0, (key, proc.returncode, proc.stdout, proc.stderr)
    assert proc.stderr == "", (key, proc.stderr)
    assert proc.stdout.strip(), (key, proc.stdout)

    actual = _canonical_json_output(proc.stdout) if as_json else proc.stdout
    assert actual == expected_map[key], (
        f"Real CLI output drifted from pinned v0.2.0 snapshot for '{key}'.\n"
        f"Expected:\n{expected_map[key]!r}\nActual:\n{actual!r}"
    )


@pytest.mark.parametrize("variant", ["inflated", "missing"])
def test_v020_cli_check_exit1_error_text_and_json_snapshots(tmp_path: Path, variant: str) -> None:
    expected_map: dict[str, str] = _load_baseline()["exit1"]
    source = GATE_CONFIG.read_text(encoding="utf-8")
    marker = 'args = ["examples/workload_gate_server.py"]'
    assert source.count(marker) == 1
    cfg = tmp_path / f"{variant}.toml"
    cfg.write_text(
        source.replace(
            marker, f'args = ["examples/workload_gate_server.py", "--variant", "{variant}"]'
        ),
        encoding="utf-8",
    )
    current = tmp_path / f"{variant}.json"

    live_base = ("check", "-c", cfg, "--strict", "--baseline", _BASE, *_ACTIVE, "-o", current)
    off_base = ("check", "-c", cfg, "--strict", "--baseline", _BASE, "--current", current)

    # Live text + JSON
    live_text = _invoke_cli(*live_base)
    assert live_text.returncode == 1, (live_text.stdout, live_text.stderr)
    assert live_text.stderr == "" and live_text.stdout.strip()
    assert live_text.stdout == expected_map[f"{variant} live text"]
    assert "FAIL  Workload regression detected." in live_text.stdout
    assert "PASS  All workload" not in live_text.stdout

    live_json = _invoke_cli(*live_base, "--json")
    assert live_json.returncode == 1, (live_json.stdout, live_json.stderr)
    assert live_json.stderr == "" and live_json.stdout.strip()
    assert _canonical_json_output(live_json.stdout) == expected_map[f"{variant} live JSON"]

    # Offline text + JSON must match both pinned snapshot and live output exactly
    off_text = _invoke_cli(*off_base)
    assert off_text.returncode == 1, (off_text.stdout, off_text.stderr)
    assert off_text.stderr == "" and off_text.stdout.strip()
    assert off_text.stdout == expected_map[f"{variant} offline text"] == live_text.stdout

    off_json = _invoke_cli(*off_base, "--json")
    assert off_json.returncode == 1, (off_json.stdout, off_json.stderr)
    assert off_json.stderr == "" and off_json.stdout.strip()
    assert (
        _canonical_json_output(off_json.stdout)
        == expected_map[f"{variant} offline JSON"]
        == _canonical_json_output(live_json.stdout)
    )


def test_v020_cli_exit2_errors_match_contract_without_false_pass(tmp_path: Path) -> None:
    expected_map: dict[str, dict[str, Any]] = _load_baseline()["exit2"]
    incompat = tmp_path / "incompatible.toml"
    incompat.write_text(
        GATE_CONFIG.read_text(encoding="utf-8").replace("sizes = [2, 4]", "sizes = [2, 5]"),
        encoding="utf-8",
    )
    sentinel = tmp_path / "keep.json"
    sentinel.write_bytes(b"UNCHANGED")

    # Incompatible workload check (text and JSON)
    for as_json, key in ((False, "incompatible text"), (True, "incompatible JSON")):
        extra = ("--json",) if as_json else ()
        proc = _invoke_cli(
            "check",
            "-c",
            incompat,
            "--strict",
            "--baseline",
            _BASE,
            "--current",
            _BASE,
            "-o",
            sentinel,
            *extra,
        )
        assert proc.returncode == 2, (key, proc.stdout, proc.stderr)
        combined = proc.stdout + proc.stderr
        assert "PASS" not in combined
        assert sentinel.read_bytes() == b"UNCHANGED"
        expected = expected_map[key]
        if as_json:
            assert proc.stderr == ""
            assert _canonical_json_output(proc.stdout) == expected["stdout"]
        else:
            assert proc.stdout == ""
            assert proc.stderr == expected["stderr"]

    # Strict rejected workload plan (text and JSON)
    for as_json, key in ((False, "strict_plan text"), (True, "strict_plan JSON")):
        extra = ("--json",) if as_json else ()
        proc = _invoke_cli("plan", "-c", "examples/workload-plan.toml", "--strict", *extra)
        assert proc.returncode == 2, (key, proc.stdout, proc.stderr)
        assert proc.stderr == ""
        assert "PASS" not in proc.stdout
        assert "accepted" not in proc.stdout
        expected = expected_map[key]
        actual = _canonical_json_output(proc.stdout) if as_json else proc.stdout
        assert actual == expected["stdout"]


def test_v020_cli_second_trial_channel_divergence_fails_live_and_offline(tmp_path: Path) -> None:
    """Catch structured_content type drift occurring only on trial 2 of size 4."""
    peer = tmp_path / "trial2_peer.py"
    source = GATE_SERVER.read_text(encoding="utf-8")
    injected = source.replace(
        "        return CallToolResult(",
        "        list_items.n = getattr(list_items, 'n', 0) + (limit == 4)\n"
        "        if limit == 4 and list_items.n == 2:\n"
        "            payload['items'][0]['value'] = True\n"
        "        return CallToolResult(",
    )
    assert injected != source
    peer.write_text(injected, encoding="utf-8")

    cfg = tmp_path / "trial2.toml"
    cfg_text = GATE_CONFIG.read_text(encoding="utf-8").replace(
        '"examples/workload_gate_server.py"', json.dumps(str(peer), ensure_ascii=False)
    )
    cfg.write_text(cfg_text, encoding="utf-8")
    saved = tmp_path / "trial2.json"

    live = _invoke_cli(
        "check", "-c", cfg, "--strict", "--baseline", _BASE, *_ACTIVE, "-o", saved, "--json"
    )
    offline = _invoke_cli(
        "check", "-c", cfg, "--strict", "--baseline", _BASE, "--current", saved, "--json"
    )
    assert live.returncode == offline.returncode == 1
    assert live.stderr == offline.stderr == ""
    live_canon = _canonical_json_output(live.stdout)
    off_canon = _canonical_json_output(offline.stdout)
    assert live_canon == off_canon
    parsed = json.loads(live_canon)
    rows = parsed["scenarios"][0]["results"]
    assert rows[0]["passed"] is True
    assert rows[1]["passed"] is False
    assert rows[1]["errors"] == ["channel:text_structured_divergence"]
    assert rows[1]["failure_reasons"] == ["correctness"]

    # Relaxing budget must not turn a second-trial channel divergence into PASS.
    relaxed = tmp_path / "trial2-relaxed.toml"
    relaxed.write_text(
        cfg_text.replace("max_growth_tokens = 0", "max_growth_tokens = 9999"), encoding="utf-8"
    )
    replay = _invoke_cli(
        "check", "-c", relaxed, "--strict", "--baseline", _BASE, "--current", saved, "--json"
    )
    assert replay.returncode == 1 and replay.stderr == ""
    assert _strict_json_loads(replay.stdout)["passed"] is False


@pytest.mark.parametrize(
    "raw",
    [
        '{"passed":false,"passed":true}',
        '{"outer":{"k":1,"k":2}}',
        '{"items":[{"a":1,"a":1}]}',
        '{"value":NaN}',
        '{"value":Infinity}',
    ],
)
def test_strict_json_parser_rejects_duplicate_keys_and_nonfinite_at_any_depth(raw: str) -> None:
    with pytest.raises(AssertionError):
        _canonical_json_output(raw)
