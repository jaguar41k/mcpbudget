"""Real SDK live/offline controls for composite coverage and replay boundaries."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "tests" / "fixtures" / "phase523_server.py"
WRAPPER = ROOT / "scripts" / "job_summary.py"
CLI = Path(sys.executable).with_name("mcpbudget.exe" if os.name == "nt" else "mcpbudget")
PRIVATE_PATH = "PRIVATE_EXTRACT_PATH_523"
PRIVATE_AUX = "PRIVATE_AUX_PATH_523"
MARKERS = (PRIVATE_PATH, PRIVATE_AUX, "PRIVATE_COMMAND_523", "PRIVATE_ARG_523")
Row = dict[str, Any]


def toml(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(toml(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{k} = {toml(v)}" for k, v in value.items()) + "}"
    raise TypeError(type(value))


class Harness:
    def __init__(self, path: Path, label: str) -> None:
        self.path = path
        self.label = label
        self.cfg = path / "cfg.toml"
        self.fixture = path / "fixture.json"
        self.trace = path / "trace.jsonl"
        self.receipts: list[dict[str, Any]] = []
        self.inputs: list[dict[str, Any]] = []

    def config(
        self,
        rule: dict[str, Any],
        count: int,
        *,
        role: str = "primary",
        trials: int = 1,
        pages: int = 1,
        budget: int = 0,
    ) -> None:
        common = {"expected_count": count, "unique_ids": False}
        p = rule if role == "primary" else common
        s = rule if role == "secondary" else common
        page_text = f"pages = {toml([{'page': i} for i in range(pages)])}\n" if pages > 1 else ""
        server_args = [
            str(SERVER),
            "--fixture",
            str(self.fixture),
            "--trace",
            str(self.trace),
            "--private-marker",
            "PRIVATE_COMMAND_523",
        ]
        self.cfg.write_text(
            f'''version = 1
server_id = "phase523-local"
revision = "synthetic"
synthetic = true
[server]
transport = "stdio"
command = {toml(sys.executable)}
args = {toml(server_args)}
[workload]
fixture_id = "phase523-fixture"
allowed_tools = ["list_items"]
repetitions = {trials}
warmup_runs = 0
[budgets]
max_growth_tokens = {budget}
[[scenarios]]
name = "case"
tool = "list_items"
sizes = [{count}]
size_arg = "limit"
arguments = {{ hidden_arg = "PRIVATE_ARG_523" }}
{page_text}[scenarios.extract]
adapter = "structured_json"
path = ["{PRIVATE_PATH}"]
[scenarios.assert]
{chr(10).join(f"{k} = {toml(v)}" for k, v in p.items())}
[[scenarios.checks]]
name = "primary"
extract = {{ adapter = "structured_json", path = ["{PRIVATE_AUX}"] }}
[scenarios.checks.assert]
{chr(10).join(f"{k} = {toml(v)}" for k, v in s.items())}
''',
            encoding="utf-8",
        )

    def set_fixture(
        self,
        name: str,
        observations: list[list[Row]],
        *,
        role: str = "primary",
        padding: bool = False,
        pages: list[int] | None = None,
        omit_projection: bool = False,
    ) -> None:
        self.trace.unlink(missing_ok=True)
        items = pages if pages is not None else [len(observations[0])]
        # For a malformed extraction control only remove the selected path; the
        # other projection stays an independent structural control.
        fixture: dict[str, list[dict[str, Any]]] = {}
        for rows in observations:
            offset = 0
            for i, size in enumerate(items):
                current = rows[offset : offset + size]
                offset += size
                filler = [{"control": k} for k in range(size)]
                payload: dict[str, Any] = {
                    PRIVATE_PATH: current if role == "primary" else filler,
                    PRIVATE_AUX: current if role == "secondary" else filler,
                }
                if omit_projection:
                    payload.pop(PRIVATE_PATH if role == "primary" else PRIVATE_AUX)
                if padding:
                    payload["padding"] = "synthetic extra metadata " * 100
                fixture.setdefault(str(i), []).append(payload)
        self.fixture.write_text(json.dumps(fixture, sort_keys=True), encoding="utf-8")
        # Authored minimal fixture, not a server capture: no raw wire payloads.
        self.inputs.append(
            {
                "stage": name,
                "catalogs": observations,
                "role": role,
                "padding": padding,
                "pages": items,
                "omit_projection": omit_projection,
            }
        )

    def call(
        self,
        label: str,
        *args: str | Path,
        rc: int = 0,
        wrapper: bool = False,
        env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        argv = [str(CLI), *map(str, args)]
        if wrapper:
            argv = [sys.executable, str(WRAPPER), *argv]
        result = subprocess.run(
            argv,
            cwd=self.path,
            capture_output=True,
            encoding="utf-8",
            timeout=90,
            env={**os.environ, **(env or {}), "PYTHONDONTWRITEBYTECODE": "1"},
            check=False,
        )

        # Keep exact observable report text; redact private synthetic markers from
        # JSON which intentionally exposes canonical_arguments, and absolute paths.
        def clean(text: str) -> str:
            text = text.replace(str(self.path), "$CASE").replace(str(ROOT), "$SOURCE")
            text = text.replace(sys.executable, "$PYTHON").replace(str(CLI), "$CLI")
            for marker in MARKERS:
                text = text.replace(marker, "<synthetic marker omitted>")
            return text

        self.receipts.append(
            {
                "label": label,
                "config": self.cfg.read_text(encoding="utf-8")
                .replace(str(self.path), "$CASE")
                .replace(str(ROOT), "$SOURCE")
                .replace(sys.executable, "python"),
                "command": [clean(a) for a in argv],
                "expected_rc": rc,
                "actual_rc": result.returncode,
                "stdout": clean(result.stdout),
                "stderr": clean(result.stderr),
                "stdout_sha256": hashlib.sha256(result.stdout.encode()).hexdigest(),
                "stderr_sha256": hashlib.sha256(result.stderr.encode()).hexdigest(),
            }
        )
        assert result.returncode == rc, (label, result.stdout, result.stderr)
        return result

    def plan(self, *, rc: int = 0) -> str:
        check = self.call(
            "plan", "workload", "plan", "-c", self.cfg, "--strict", "--explain", rc=rc
        )
        assert not self.trace.exists() and "[verified]" not in check.stdout
        for marker in MARKERS:
            assert marker not in check.stdout
        return check.stdout

    def run(self, out: str = "base.json", rc: int = 0) -> None:
        self.call(
            "run-" + out,
            "workload",
            "run",
            "-c",
            self.cfg,
            "--strict",
            "--allow-calls",
            "--omit-timing",
            "-o",
            out,
            rc=rc,
        )
        assert self.trace.exists()

    def pair(self, name: str, *, rc: int, base: str = "base.json") -> tuple[str, str]:
        prefix = ("workload", "check", "-c", self.cfg, "--strict", "--baseline", base)
        live = self.call(
            name + "-live",
            *prefix,
            "--allow-calls",
            "--omit-timing",
            "-o",
            name + ".json",
            "--explain",
            "--markdown",
            name + ".live.md",
            rc=rc,
        )
        assert self.trace.exists()
        self.trace.unlink()
        offline = self.call(
            name + "-offline",
            *prefix,
            "--current",
            name + ".json",
            "--explain",
            "--markdown",
            name + ".offline.md",
            rc=rc,
        )
        assert not self.trace.exists()
        assert (live.returncode, live.stdout, live.stderr) == (
            offline.returncode,
            offline.stdout,
            offline.stderr,
        )
        md = (self.path / (name + ".offline.md")).read_text(encoding="utf-8")
        assert (self.path / (name + ".live.md")).read_text(encoding="utf-8") == md
        note = next(
            line.strip().split("Cost note: ", 1)[1]
            for line in offline.stdout.splitlines()
            if "Cost note: " in line
        )
        assert note in md.partition("<details>")[0]
        for marker in MARKERS:
            assert marker not in offline.stdout and marker not in md
        return offline.stdout, md

    def seal(self) -> None:
        evidence = os.getenv("MCPBUDGET_523_LIVE_EVIDENCE")
        if not evidence:
            return
        folder = Path(evidence) / self.label
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "receipts.json").write_text(
            json.dumps(self.receipts, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        (folder / "synthetic_inputs.json").write_text(
            json.dumps(self.inputs, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        # Store only validated Format-2 artifacts (not the scripted fixture file,
        # trace, or actual server bodies) and human-readable Markdown.
        for p in self.path.iterdir():
            if p.name not in ("fixture.json", "trace.jsonl") and p.suffix in (".json", ".md"):
                if p.suffix == ".json" and "benchmark_version" not in p.read_text(encoding="utf-8"):
                    continue
                (folder / p.name).write_bytes(p.read_bytes())
        (folder / "config.redacted.toml").write_text(
            self.cfg.read_text(encoding="utf-8")
            .replace(str(self.path), "$CASE")
            .replace(str(ROOT), "$SOURCE")
            .replace(sys.executable, "python"),
            encoding="utf-8",
        )


def catalog(ids: list[Any]) -> list[Row]:
    return [{"code": item, "qty": i + 1, "status": "ok"} for i, item in enumerate(ids)]


@pytest.mark.parametrize(
    "label,rule,ids,allowed,forbidden,phrase,code,role",
    [
        (
            "cx01",
            {"expected_values": {"code": "A"}, "exact_records": [{"code": "A"}, {}]},
            ["A", "A"],
            [1, 0],
            [0, 1],
            "none",
            "expected_values",
            "primary",
        ),
        (
            "cx02a",
            {"expected_ids": ["A", "A"], "exact_records": [{"code": "A"}, {}]},
            ["A", "A"],
            [1, 0],
            [0, 1],
            "none",
            "ids_or_order",
            "secondary",
        ),
        (
            "cx02b",
            {"expected_ids": ["A", "A", "A"], "exact_records": [{"qty": 1}, {}, {}]},
            ["A", "A", "A"],
            [0, 2, 1],
            [1, 0, 2],
            "partial",
            "exact_records",
            "primary",
        ),
        (
            "cx03",
            {"exact_records": [{"code": "A", "qty": 1}, {"code": "A"}, {"code": "A"}]},
            ["A", "A", "A"],
            [0, 2, 1],
            [2, 1, 0],
            "partial",
            "exact_records",
            "secondary",
        ),
        (
            "cx04-primary",
            {"expected_values": {"status": "ok"}, "exact_records": [{"code": "A"}, {"code": "B"}]},
            ["A", "B"],
            [0, 1],
            [0, 1],
            "full",
            "expected_values",
            "primary",
        ),
        (
            "cx04-secondary",
            {"expected_values": {"status": "ok"}, "exact_records": [{"code": "A"}, {"code": "B"}]},
            ["A", "B"],
            [0, 1],
            [0, 1],
            "full",
            "expected_values",
            "secondary",
        ),
        (
            "aba",
            {"expected_ids": ["A", "B", "A"]},
            ["A", "B", "A"],
            [2, 1, 0],
            [1, 0, 2],
            "sequence",
            "ids_or_order",
            "primary",
        ),
        (
            "typed-alias",
            {"expected_ids": ["1", "1"], "exact_records": [{"code": 1}, {"code": "1"}]},
            [1, "1"],
            [0, 1],
            [1, 0],
            "full",
            "exact_records",
            "primary",
        ),
    ],
)
def test_live_composition(
    tmp_path: Path,
    label: str,
    rule: dict[str, Any],
    ids: list[Any],
    allowed: list[int],
    forbidden: list[int],
    phrase: str,
    code: str,
    role: str,
) -> None:
    h = Harness(tmp_path, label)
    base = catalog(ids)
    rule = dict(id_field="code", unique_ids=False, ordered=True, expected_count=len(base), **rule)
    h.config(rule, len(base), role=role)
    planned = h.plan()
    assert ("positional constraints from" in planned) == (phrase != "none")
    h.set_fixture("base", [base], role=role, padding=True)
    h.run()
    changed = [dict(base[i]) for i in allowed]
    if label.startswith("cx04") or label == "typed-alias":
        changed[0].update(qty=True, additional="extra")
    h.set_fixture("pass", [changed], role=role)
    explain, md = h.pair("pass", rc=0)
    scope = next(line for line in explain.splitlines() if "Cost note: " in line)
    own = (
        scope.split("Secondary scope: ", 1)[1]
        if role == "secondary"
        else scope.split("Primary scope: ", 1)[1].split(" Secondary", 1)[0]
    )
    assert ("record order verified" in own) == (phrase == "full")
    assert ("expected ID sequence verified" in own) == (phrase == "sequence")
    assert ("constrained record positions verified" in own) == (phrase == "partial")
    if label.startswith("cx04"):
        assert "other fields unchecked" in own or "extra fields allowed" in own
    bad = [dict(base[i]) for i in forbidden]
    if label in ("cx01", "cx02a"):
        bad[1]["code"] = "wrong"
    elif label.startswith("cx04"):
        bad[1]["status"] = "wrong"
    h.set_fixture("fail", [bad], role=role)
    _, rejected = h.pair("fail", rc=1)
    assert code in rejected and "record order verified" not in rejected
    if label == "cx04-primary":
        summary = tmp_path / "summary.md"
        summary.write_text("previous\n", encoding="utf-8")
        prefix = (
            "workload",
            "check",
            "-c",
            h.cfg,
            "--baseline",
            "base.json",
            "--current",
            "pass.json",
            "--strict",
        )
        raw = h.call(
            "job-summary-pass", *prefix, wrapper=True, env={"GITHUB_STEP_SUMMARY": str(summary)}
        )
        assert json.loads(raw.stdout)["passed"] is True
        assert summary.read_text(encoding="utf-8") == "previous\n" + md
        assert not h.trace.exists()
        fail = h.call(
            "job-summary-fail",
            "workload",
            "check",
            "-c",
            h.cfg,
            "--strict",
            "--baseline",
            "base.json",
            "--current",
            "fail.json",
            rc=1,
            wrapper=True,
            env={"GITHUB_STEP_SUMMARY": str(summary)},
        )
        assert json.loads(fail.stdout)["passed"] is False
        assert "FAIL (exit 1)" in summary.read_text(encoding="utf-8")
    h.seal()


def test_paged_scope_and_negative_controls(tmp_path: Path) -> None:
    h = Harness(tmp_path, "paged-controls")
    base = catalog(["A", "B", "A"])
    rule = dict(
        id_field="code",
        unique_ids=False,
        ordered=True,
        expected_ids=["A", "B", "A"],
        expected_page_counts=[2, 1],
        required_fields=["status"],
    )
    h.config(rule, 3, trials=2, pages=2)
    assert "across concatenated pages in call order" in h.plan()
    h.set_fixture("base", [base, base], padding=True, pages=[2, 1])
    h.run()
    swapped = [base[2], base[1], base[0]]
    h.set_fixture("pass", [swapped, swapped], pages=[2, 1])
    _, report = h.pair("pass", rc=0)
    assert "expected ID sequence verified" in report and "page counts verified" in report
    broken = [dict(base[0]), dict(base[1]), dict(base[2])]
    broken[2].pop("status")
    h.set_fixture("trial2-missing", [base, broken], pages=[2, 1])
    exp, md = h.pair("mixed", rc=1)
    assert (
        "missing_fields" in md
        and "trial 2" in exp
        and "record_order: [insufficient_evidence]" in exp
    )
    h.set_fixture("wrong-page-split", [base, base], pages=[1, 2])
    _, md = h.pair("resplit", rc=1)
    assert "page_counts" in md
    h.set_fixture("missing-extract", [base, base], pages=[2, 1], omit_projection=True)
    exp, md = h.pair("extract", rc=1)
    assert "extract:missing_path" in md and "record_order: [insufficient_evidence]" in exp
    h.set_fixture("wrong-reference", [broken, broken], pages=[2, 1])
    h.run(out="bad-base.json", rc=1)
    h.set_fixture("good-after-bad", [base, base], pages=[2, 1])
    _, md = h.pair("incorrect-reference", rc=1, base="bad-base.json")
    assert "baseline_correctness" in md
    h.set_fixture("large-current", [base, base], padding=True, pages=[2, 1])
    h.run(out="large.json")
    h.trace.unlink()
    prefix = (
        "workload",
        "check",
        "-c",
        h.cfg,
        "--strict",
        "--baseline",
        "pass.json",
        "--current",
        "large.json",
    )
    budget_fail = h.call("budget-fail", *prefix, "--explain", rc=1)
    assert "budget" in budget_fail.stdout and "expected ID sequence verified" in budget_fail.stdout
    h.config(rule, 3, trials=2, pages=2, budget=1000000)
    budget_pass = h.call("budget-replayed", *prefix, "--explain", rc=0)
    assert "VERDICT: PASS" in budget_pass.stdout and not h.trace.exists()
    keep = (tmp_path / "pass.offline.md").read_bytes()
    original = h.cfg.read_text(encoding="utf-8")
    h.cfg.write_text(
        original.replace('fixture_id = "phase523-fixture"', 'fixture_id = "incompatible-fixture"'),
        encoding="utf-8",
    )
    h.call("incompatible", *prefix, "--markdown", "pass.offline.md", rc=2)
    assert (tmp_path / "pass.offline.md").read_bytes() == keep and not h.trace.exists()
    h.cfg.write_text(
        original.replace('expected_ids = ["A", "B", "A"]', 'expected_ids = ["A", "B"]'),
        encoding="utf-8",
    )
    assert "REJECTED" in h.plan(rc=2)
    h.seal()


def test_job_summary_overlong_output(tmp_path: Path) -> None:
    # A complete, synthetically oversized report must be rejected rather than
    # truncated; pre-existing summary is retained.
    fake = tmp_path / "fake.py"
    fake.write_text(
        "import sys,pathlib,json\n"
        'p=pathlib.Path(sys.argv[sys.argv.index("--markdown")+1])\n'
        'p.write_text("## MCPBudget · PASS (exit 0)\\n\\n"+"x"*(1024*1024)'
        '+"\\n### Measurement\\n\\n<!-- mcpbudget:complete -->\\n",encoding="utf-8")\n'
        'print(json.dumps({"passed":True,"scenarios":[{"results":[{"passed":True}]}]}))\n',
        encoding="utf-8",
    )
    summary = tmp_path / "summary.md"
    summary.write_bytes(b"previous\n")
    result = subprocess.run(
        [sys.executable, str(WRAPPER), sys.executable, str(fake)],
        cwd=tmp_path,
        capture_output=True,
        env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
        check=False,
    )
    assert result.returncode == 2 and summary.read_bytes() == b"previous\n"
