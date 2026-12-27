"""Self-check the fixed, installed demo using the existing workload decision engine.

The subprocess acquires real Format 2 evidence; this process validates it and
compares it using the ordinary workload plan and comparison. Expectations are
independent of measurements. No user-supplied server, config or data enters it.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import textwrap
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from importlib.metadata import version
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import _transparency, package_version, suite
from .models import InspectionError

DEMO_SIZE = 4
DEMO_KIND = "demo"
DEMO_VERSION = 1
FIXTURE_ID = "builtin-demo-v1"
SERVER_NAME = "mcpbudget-demo-fixture"
WORKER_TIMEOUT = 60.0  # includes tokenizer vocabulary preparation
CLEANUP_GRACE = 8.0  # SDK has bounded, cancel-shielded stdio shutdown
MAX_WORKER_BYTES = 1024 * 1024
# The acquisition plan and the independent expectations below are deliberately
# separate. Removing or altering a planned case must not redefine success.
_PLAN_CASES = ("normal", "inflated", "missing", "reduced")
Phase = Literal["baseline", "current"]

_BOUNDARIES = (
    "Only the bundled synthetic records are used; no client configuration or external MCP server.",
    "The contract checks the expected record count, unique ordered IDs, listed id and value "
    "fields, and equality of the text and structured JSON channels. Additional fields are "
    "allowed and unchecked.",
    "Estimated tokens of serialized MCP responses, not provider billing, model input, "
    "prompt caching or equivalence of unchecked fields.",
    "First use may require the tokenizer vocabulary. A prepared cache permits offline use.",
)
_NEXT_STEP = (
    "Create a reviewed workload.toml and run mcpbudget workload plan -c workload.toml --strict "
    "to preview your own contract without calling a server."
)
_REASONS = frozenset({"baseline_correctness", "correctness", "budget"})
_BUDGETS = frozenset(suite.WorkloadBudget.model_fields)
_VERIFIED_REQUIRED = frozenset(
    {
        "extraction",
        "record_count",
        "unique_ids",
        "expected_ids",
        "required_fields",
        "exact_records",
        "record_order",
        "text_structured_equivalence",
    }
)


def _plan(phase: Phase, size: int) -> suite.WorkloadExecutionPlan:
    # The required data is defined here, not imported from the server that
    # supplies the responses. One contract, one method, two real revisions.
    if type(size) is not int or not 2 <= size <= 16:
        raise InspectionError("demo_evidence", "Invalid built-in demonstration size.")
    expected = [{"id": f"item-{i}", "value": i} for i in range(1, size + 1)]
    config = suite.WorkloadSuiteConfig.model_validate(
        {
            "version": 1,
            "server_id": SERVER_NAME,
            "revision": phase,
            "synthetic": True,
            "server": {
                "transport": "stdio",
                "command": os.path.abspath(sys.executable),
                "args": [
                    "-P",
                    "-B",
                    "-X",
                    "utf8",
                    "-m",
                    "mcpbudget._demo_server",
                    phase,
                    "--owner-pid",
                    str(os.getpid()),
                ],
                "timeout_seconds": 10.0,
            },
            "tokenizer": {"encoding": "o200k_base"},
            "workload": {
                "fixture_id": FIXTURE_ID,
                "allowed_tools": ["list_items"],
                "repetitions": 1,
                "warmup_runs": 0,
                "request_timeout_seconds": 5.0,
                "max_response_bytes": 64 * 1024,
                "max_total_calls": 4,
                "max_total_duration_seconds": 15.0,
            },
            "budgets": {"max_growth_tokens": 0},
            "scenarios": [
                {
                    "name": name,
                    "tool": "list_items",
                    "sizes": [size],
                    "size_arg": "limit",
                    "arguments": {"case": name},
                    "extract": {"adapter": "structured_json", "path": ["items"]},
                    "assert": {
                        "id_field": "id",
                        "count_equals_size": True,
                        "unique_ids": True,
                        "ordered": True,
                        "expected_ids": [row["id"] for row in expected],
                        "required_fields": ["id", "value"],
                        "exact_records_mode": "listed_fields",
                        "exact_records": expected,
                    },
                    "require_text_structured_equivalence": True,
                }
                for name in _PLAN_CASES
            ],
        }
    )
    manifest, fingerprint = suite._load_manifest(None, config.workload)
    plan = suite.build_workload_plan(config, manifest, fingerprint)
    suite.require_valid_plan(plan, strict=True)
    return plan


def _worker_env() -> dict[str, str]:
    # Allow OS basics and the tokenizer cache/download transport settings.
    # Preserve ordinary HTTPS proxy/TLS configuration for the public vocabulary
    # only; the fixed SDK stdio server receives its own SDK-filtered environment.
    # Never inherit arbitrary API keys, PYTHONPATH or client settings.
    keys = (
        "PATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "PATHEXT",
        "SYSTEMDRIVE",
        "HOMEDRIVE",
        "HOMEPATH",
        "TZ",
        "TMPDIR",
        "TMP",
        "TEMP",
        "TIKTOKEN_CACHE_DIR",
        "DATA_GYM_CACHE_DIR",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    )
    env = {key: os.environ[key] for key in keys if key in os.environ}
    # requests (used by tiktoken) otherwise consults the user's ~/.netrc.
    # A public, integrity-checked tokenizer vocabulary needs no such credentials.
    env["NETRC"] = os.devnull
    # The worker uses a private cwd; preserve the caller's relative cache/temp
    # locations rather than accidentally creating a new cold cache there.
    for key in (
        "TIKTOKEN_CACHE_DIR",
        "DATA_GYM_CACHE_DIR",
        "TMPDIR",
        "TEMP",
        "TMP",
        "REQUESTS_CA_BUNDLE",
        "CURL_CA_BUNDLE",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ):
        if env.get(key):
            env[key] = os.path.abspath(env[key])
    return env


def _interrupt(signum: int, frame: Any) -> None:
    raise KeyboardInterrupt


@contextmanager
def _cancel_on_term() -> Iterator[None]:
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    previous = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGTERM, _interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)


def _stop_worker(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    # Give asyncio and the official SDK the chance to close the local server.
    # The worker and server also watch their own parent's lifetime, including
    # when the process tree contains distinct POSIX sessions.
    with suppress(OSError):
        if os.name == "nt":  # pragma: no cover - Windows only
            process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
        else:
            process.send_signal(signal.SIGINT)
    try:
        process.wait(timeout=CLEANUP_GRACE)
        return
    except subprocess.TimeoutExpired:
        pass
    with suppress(OSError):
        process.terminate()
    try:
        process.wait(timeout=2.0)
        return
    except subprocess.TimeoutExpired:
        pass
    with suppress(OSError):
        process.kill()
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=2.0)


def _worker_error(code: object) -> InspectionError:
    if code == "tokenizer":
        return InspectionError(
            "tokenizer",
            "Cannot prepare the o200k_base tokenizer cache. With network access, run "
            "python -c \"import tiktoken; tiktoken.get_encoding('o200k_base')\" "
            "in the installed environment, then retry. Check TIKTOKEN_CACHE_DIR.",
        )
    if code in ("timeout", "duration_budget"):
        return InspectionError(
            "timeout", "The local demo exceeded its time limit. No complete verification result."
        )
    if code == "interrupted":
        return InspectionError("interrupted", "Demo interrupted. No complete verification result.")
    return InspectionError(
        "demo_execution", "Could not complete the bundled local demo. No verified result."
    )


def _worker_payload(size: int, *, timeout: float = WORKER_TIMEOUT) -> dict[str, Any]:
    command = [
        os.path.abspath(sys.executable),
        "-P",
        "-B",
        "-X",
        "utf8",
        "-m",
        "mcpbudget._demo_worker",
        "--owner-pid",
        str(os.getpid()),
        "--size",
        str(size),
    ]
    try:
        with _cancel_on_term(), tempfile.TemporaryDirectory(prefix="mcpbudget-demo-") as scratch:
            # A private, anonymous/spooled file keeps the internal protocol
            # separate from both CLI output streams. Read at most a fixed cap.
            with tempfile.TemporaryFile(dir=scratch) as output:
                process = subprocess.Popen(
                    command,
                    cwd=scratch,
                    env=_worker_env(),
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    start_new_session=os.name != "nt",
                    creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    if os.name == "nt"
                    else 0,
                )
                try:
                    rc = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    _stop_worker(process)
                    raise _worker_error("timeout") from None
                except KeyboardInterrupt:
                    _stop_worker(process)
                    raise _worker_error("interrupted") from None
                finally:
                    if process.poll() is None:
                        _stop_worker(process)
                output.seek(0)
                data = output.read(MAX_WORKER_BYTES + 1)
    except KeyboardInterrupt:
        raise _worker_error("interrupted") from None
    except OSError:
        raise _worker_error("demo_execution") from None
    if rc not in (0, 2):
        raise _worker_error("demo_execution")
    if not data or len(data) > MAX_WORKER_BYTES:
        raise InspectionError("demo_evidence", "Missing or oversized local demo evidence.")
    try:
        payload = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=suite._unique_json_pairs,
            parse_constant=suite._reject_json_constant,
        )
    except (ValueError, RecursionError):
        raise InspectionError("demo_evidence", "Invalid local demo evidence.") from None
    if not isinstance(payload, dict):
        raise InspectionError("demo_evidence", "Invalid local demo evidence.")
    if rc == 2:
        raise _worker_error(payload.get("error") if set(payload) == {"error"} else None)
    if (
        set(payload) != {"kind", "baseline", "current"}
        or payload.get("kind") != "demo_measurements"
    ):
        raise InspectionError("demo_evidence", "Incomplete local demo evidence.")
    return payload


@dataclass(frozen=True, slots=True)
class _Expectation:
    name: str
    title: str
    change: str
    exit_code: int
    reasons: tuple[str, ...]
    errors: tuple[str, ...]
    violations: tuple[str, ...]
    missing: int
    direction: int  # sign only, never a hard-coded token/byte count


_EXPECTATIONS = (
    _Expectation(
        "normal", "Normal response", "Return the same required records.", 0, (), (), (), 0, 0
    ),
    _Expectation(
        "inflated",
        "Inflated response",
        "Add permitted but unnecessary metadata.",
        1,
        ("budget",),
        (),
        ("max_growth_tokens",),
        0,
        1,
    ),
    _Expectation(
        "missing",
        "Missing record",
        "Remove the last required record.",
        1,
        ("correctness",),
        ("count", "ids_or_order", "exact_records"),
        (),
        1,
        -1,
    ),
    _Expectation(
        "reduced",
        "Safe reduction within the contract",
        "Remove unrequired metadata from the expanded reference.",
        0,
        (),
        (),
        (),
        0,
        -1,
    ),
)


class _Observed(BaseModel):
    """Strict structured view of a comparison row, not a second decision engine."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    name: str
    size: int = Field(ge=1)
    call_count: int = Field(ge=1)
    baseline_tokens: int = Field(gt=0)
    current_tokens: int = Field(gt=0)
    baseline_bytes: int = Field(gt=0)
    current_bytes: int = Field(gt=0)
    delta_tokens: int
    delta_bytes: int
    delta_percent: float
    baseline_records: int = Field(ge=0)
    current_records: int = Field(ge=0)
    baseline_valid: int = Field(ge=0)
    current_valid: int = Field(ge=0)
    baseline_correct: bool
    current_correct: bool
    budget_passed: bool
    passed: bool
    failure_reasons: tuple[str, ...]
    baseline_errors: tuple[str, ...]
    current_errors: tuple[str, ...]
    budget_violations: tuple[str, ...]
    listed_fields: bool
    verified_properties: frozenset[str]
    note: str

    @property
    def exit_code(self) -> int:
        # Exactly the existing comparison row's verdict, as an individual check.
        return 0 if self.passed else 1

    def public(self) -> dict[str, Any]:
        data = self.model_dump(exclude={"name", "note", "verified_properties", "passed"})
        data["exit_code"] = self.exit_code
        data["failure_reasons"] = [x if x in _REASONS else "unknown" for x in self.failure_reasons]
        data["budget_violations"] = [
            x if x in _BUDGETS else "unknown" for x in self.budget_violations
        ]
        data["baseline_errors"] = [_transparency._public_error(x) for x in self.baseline_errors]
        data["current_errors"] = [_transparency._public_error(x) for x in self.current_errors]
        data["verified_properties"] = sorted(self.verified_properties & _VERIFIED_REQUIRED)
        data["explanation"] = self.note
        return data


def _expected_payload(case: _Expectation, size: int) -> dict[str, Any]:
    return {
        "exit_code": case.exit_code,
        "failure_reasons": list(case.reasons),
        "baseline_records": size,
        "current_records": size - case.missing,
        "baseline_correct": True,
        "current_correct": not bool(case.missing),
        "budget_passed": not bool(case.violations),
        "current_errors": list(case.errors),
        "budget_violations": list(case.violations),
        "token_direction": {-1: "decrease", 0: "unchanged", 1: "increase"}[case.direction],
    }


def _check_expectation(case: _Expectation, actual: _Observed, size: int) -> list[str]:
    expected: dict[str, Any] = {
        "size": size,
        "call_count": 1,
        "exit_code": case.exit_code,
        "failure_reasons": case.reasons,
        "baseline_records": size,
        "current_records": size - case.missing,
        "baseline_valid": size,
        "current_valid": size - case.missing,
        "baseline_correct": True,
        "current_correct": not bool(case.missing),
        "budget_passed": not bool(case.violations),
        "baseline_errors": (),
        "current_errors": case.errors,
        "budget_violations": case.violations,
        "listed_fields": True,
    }
    errors = [name for name, value in expected.items() if getattr(actual, name) != value]
    for field in ("tokens", "bytes"):
        measured = getattr(actual, f"current_{field}") - getattr(actual, f"baseline_{field}")
        if (
            measured != getattr(actual, f"delta_{field}")
            or (measured > 0) - (measured < 0) != case.direction
        ):
            errors.append(f"{field}_direction")
    if actual.delta_percent != round(actual.delta_tokens * 100.0 / actual.baseline_tokens, 2):
        errors.append("token_delta_percent")
    if not case.missing and not _VERIFIED_REQUIRED <= actual.verified_properties:
        errors.append("verified_properties")
    return errors


def _assess(
    observed: Sequence[_Observed],
    size: int,
    *,
    comparison_passed: object,
    mismatches: Sequence[str] = (),
) -> dict[str, Any]:
    """Check independent expectations, never derive expected results from actual."""
    errors = list(mismatches)
    expected_names = tuple(case.name for case in _EXPECTATIONS)
    if tuple(row.name for row in observed) != expected_names:
        errors.append("experiment_inventory_or_order")
    if comparison_passed is not False:
        errors.append("comparison_verdict")
    result = []
    unique = {}
    for case in _EXPECTATIONS:
        matches = [row for row in observed if row.name == case.name]
        actual = matches[0] if len(matches) == 1 else None
        failures = (
            ["missing_or_duplicate_experiment"]
            if actual is None
            else _check_expectation(case, actual, size)
        )
        if actual is not None:
            unique[case.name] = actual
        errors.extend(f"{case.name}:{name}" for name in failures)
        result.append(
            {
                "case": case.name,
                "title": case.title,
                "intended_change": case.change,
                "expected": _expected_payload(case, size),
                "observed": actual.public() if actual is not None else None,
                "matched": not failures,
                "mismatches": failures,
            }
        )
    # Independently designed compact/expanded equivalences prevent a swapped
    # baseline, a skipped experiment, or metrics from a different case from
    # passing solely because individual exit codes happen to agree.
    if len(unique) == len(_EXPECTATIONS):
        n, g, m, r = (unique[name] for name in expected_names)
        compact = {
            (n.baseline_tokens, n.baseline_bytes),
            (n.current_tokens, n.current_bytes),
            (g.baseline_tokens, g.baseline_bytes),
            (m.baseline_tokens, m.baseline_bytes),
            (r.current_tokens, r.current_bytes),
        }
        expanded = {(g.current_tokens, g.current_bytes), (r.baseline_tokens, r.baseline_bytes)}
        if len(compact) != 1 or len(expanded) != 1:
            errors.append("cross_experiment_measurements")
    return {"passed": not errors, "experiments": result, "mismatches": errors}


def _comparison_view(
    plan: suite.WorkloadExecutionPlan,
    before: suite.WorkloadBaseline,
    after: suite.WorkloadBaseline,
    comparison: dict[str, Any],
) -> tuple[list[_Observed], list[str]]:
    artifact_names = tuple(s.name for s in before.scenarios)
    raw_scenarios = comparison.get("scenarios")
    if (
        not isinstance(raw_scenarios, list)
        or any(not isinstance(s, dict) for s in raw_scenarios)
        or type(comparison.get("passed")) is not bool
    ):
        raise InspectionError("demo_evidence", "Malformed local demo comparison evidence.")
    if tuple(s.get("name") for s in raw_scenarios) != artifact_names:
        # A usable comparison with the wrong inventory is a self-check failure.
        return [], ["comparison_inventory"]
    if any(s.get("tool") != "list_items" for s in raw_scenarios):
        return [], ["comparison_tool_identity"]
    # The transparency view takes size from the plan, not the raw comparison.
    # Check the result association before that information can be overwritten.
    for raw, planned, baseline, current in zip(
        raw_scenarios, plan.scenarios, before.scenarios, after.scenarios, strict=True
    ):
        rows = raw.get("results")
        if not isinstance(rows, list):
            raise InspectionError("demo_evidence", "Malformed local demo comparison evidence.")
        if len(rows) != 1:
            return [], ["comparison_inventory"]
        row = rows[0]
        if not isinstance(row, dict) or type(row.get("size")) is not int:
            raise InspectionError("demo_evidence", "Malformed local demo comparison evidence.")
        if not (len(planned.size_plans) == len(baseline.results) == len(current.results) == 1):
            raise InspectionError("demo_evidence", "Incomplete local demo size evidence.")
        if not (
            raw.get("name") == planned.name == baseline.name == current.name
            and raw.get("tool") == planned.tool == baseline.tool == current.tool
            and row["size"]
            == planned.size_plans[0].size
            == baseline.results[0].size
            == current.results[0].size
        ):
            # Do not publish a plan-derived observation for a mismatched raw row.
            return [], ["comparison_size_association"]
    view = _transparency.build_check_explanation(plan, before, after, comparison)
    mismatches = []
    observations = []
    for scenario, baseline, current in zip(
        view.scenarios, before.scenarios, after.scenarios, strict=True
    ):
        row = scenario.sizes[0]
        b, c = baseline.results[0], current.results[0]
        # Check association of the comparison's measured facts to the very
        # artifacts it was computed from, not to an expected token constant.
        if (
            row.size != c.size
            or row.call_count != c.call_count
            or (
                row.baseline_tokens,
                row.baseline_bytes,
                row.baseline_returned_count,
                row.baseline_valid_count,
                row.baseline_correct,
                row.baseline_errors,
            )
            != (
                b.response_tokens,
                b.response_bytes,
                b.returned_record_count,
                b.valid_record_count,
                b.correct,
                tuple(b.errors),
            )
            or (
                row.current_tokens,
                row.current_bytes,
                row.current_returned_count,
                row.current_valid_count,
                row.current_correct,
                row.current_errors,
            )
            != (
                c.response_tokens,
                c.response_bytes,
                c.returned_record_count,
                c.valid_record_count,
                c.correct,
                tuple(c.errors),
            )
        ):
            mismatches.append("comparison_measurement_association")
        # The demo labels each check row as one independent experiment. Use the
        # existing interpretation in that row scope rather than describing the
        # whole intentionally negative multi-scenario comparison as a demo fail.
        # Only known reason codes are permitted in the human note.
        safe_row = replace(
            row,
            overall_passed=True,
            failure_reasons=tuple(x if x in _REASONS else "unknown" for x in row.failure_reasons),
        )
        projection = row.projections[0]
        observations.append(
            _Observed.model_validate(
                {
                    "name": scenario.name,
                    "size": row.size,
                    "call_count": row.call_count,
                    "baseline_tokens": row.baseline_tokens,
                    "current_tokens": row.current_tokens,
                    "baseline_bytes": row.baseline_bytes,
                    "current_bytes": row.current_bytes,
                    "delta_tokens": row.delta_tokens,
                    "delta_bytes": row.delta_bytes,
                    "delta_percent": row.delta_percent,
                    "baseline_records": row.baseline_returned_count,
                    "current_records": row.current_returned_count,
                    "baseline_valid": row.baseline_valid_count,
                    "current_valid": row.current_valid_count,
                    "baseline_correct": row.baseline_correct,
                    "current_correct": row.current_correct,
                    "budget_passed": row.budget_passed,
                    "passed": row.passed,
                    "failure_reasons": row.failure_reasons,
                    "baseline_errors": row.baseline_errors,
                    "current_errors": row.current_errors,
                    "budget_violations": row.budget_violations,
                    "listed_fields": projection.exact_records_mode == "listed_fields",
                    "verified_properties": projection.verified_properties,
                    "note": safe_row.cost_note,
                }
            )
        )
    return observations, list(dict.fromkeys(mismatches))


def run(*, size: int = DEMO_SIZE) -> dict[str, Any]:
    """Collect actual local evidence and return a self-checked deterministic report."""
    try:
        # Compile the fixed contract before starting a subprocess. The worker
        # also compiles it, independently of any received measurements.
        base_plan, current_plan = _plan("baseline", size), _plan("current", size)
        payload = _worker_payload(size)
        before = suite.WorkloadBaseline.model_validate(payload["baseline"])
        after = suite.WorkloadBaseline.model_validate(payload["current"])
        suite.ensure_artifact_matches_plan(before, base_plan, label="baseline")
        suite.ensure_artifact_matches_plan(after, current_plan, label="current")
        comparison = suite.compare_workloads(before, after, enforce_budgets=True, plan=current_plan)
        observed, mismatches = _comparison_view(current_plan, before, after, comparison)
        if (
            before.revision != "baseline"
            or after.revision != "current"
            or before.server_name != SERVER_NAME
            or after.server_name != SERVER_NAME
            or before.server_version != "1"
            or after.server_version != "1"
            or not before.synthetic
            or not after.synthetic
            or before.catalog.catalog_sha256 != after.catalog.catalog_sha256
            or before.sdk_version != after.sdk_version
            or before.sdk_version != version("mcp")
            or before.protocol_version != after.protocol_version
            or before.mcpbudget_version != package_version()
            or after.mcpbudget_version != package_version()
            or before.max_response_bytes != base_plan.max_response_bytes
            or after.max_response_bytes != current_plan.max_response_bytes
            or before.request_timeout_seconds != base_plan.request_timeout_seconds
            or after.request_timeout_seconds != current_plan.request_timeout_seconds
            or not before.passed
            or after.passed
        ):
            mismatches.append("reference_or_method_identity")
        result = _assess(
            observed, size, comparison_passed=comparison.get("passed"), mismatches=mismatches
        )
    except InspectionError:
        raise
    except (ValidationError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise InspectionError(
            "demo_evidence", "Cannot validate complete local demo evidence."
        ) from None
    except KeyboardInterrupt:
        raise _worker_error("interrupted") from None
    except Exception:
        raise _worker_error("demo_execution") from None
    return {
        "kind": DEMO_KIND,
        "demo_version": DEMO_VERSION,
        "synthetic": True,
        "contract": {
            "expected_records": size,
            "listed_fields": ["id", "value"],
            "extra_fields_allowed": True,
            "max_growth_tokens": 0,
        },
        "method": {
            "encoding": current_plan.encoding,
            "tokenizer": after.tokenizer,
            "serialization": current_plan.serialization,
            "measurement": current_plan.measurement,
            "fixture_id": current_plan.fixture_id,
            "fixture_fingerprint": current_plan.fixture_fingerprint,
            "repetitions": current_plan.repetitions,
            "warmup_runs": current_plan.warmup_runs,
            "sdk_version": version("mcp"),
            "protocol_version": after.protocol_version
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", after.protocol_version)
            else "unknown",
        },
        **result,
        "boundaries": list(_BOUNDARIES),
        "next_step": _NEXT_STEP,
    }


def render(report: dict[str, Any], *, width: int | None = None) -> str:
    """Pure presentation: no acceptance or budget logic in the renderer."""
    columns = max(20, min(100, width or shutil.get_terminal_size((88, 24)).columns))
    lines: list[str] = []

    def line(text: str, *, indent: str = "") -> None:
        lines.append(
            textwrap.fill(text, width=columns, initial_indent=indent, subsequent_indent=indent)
        )

    line("MCPBudget demo | bundled local synthetic data")
    line("Estimated tokens of serialized MCP responses (not provider billing).")
    line("Check code 1 is intentional in two experiments; the demo self-check is separate.")
    line(f"Required records: {report['contract']['expected_records']}; allowed token growth: 0.")
    for number, experiment in enumerate(report["experiments"], 1):
        lines.append("")
        line(f"{number}. {experiment['title']}")
        line(experiment["intended_change"], indent="  ")
        observed = experiment["observed"]
        if observed is None:
            line("No unique complete observation. Self-check mismatch.", indent="  ")
            continue
        expected = experiment["expected"]
        line(
            f"Check code: expected {expected['exit_code']}; observed {observed['exit_code']}.",
            indent="  ",
        )
        line(
            f"Estimated tokens: {observed['baseline_tokens']} -> "
            f"{observed['current_tokens']} ({observed['delta_tokens']:+d}).",
            indent="  ",
        )
        line(
            f"Serialized bytes: {observed['baseline_bytes']} -> {observed['current_bytes']}.",
            indent="  ",
        )
        line(
            f"Returned records: {observed['baseline_records']} -> {observed['current_records']} "
            f"(required {expected['baseline_records']}); valid: {observed['baseline_valid']} -> "
            f"{observed['current_valid']}.",
            indent="  ",
        )
        b_status = "PASS" if observed["baseline_correct"] else "FAIL"
        c_status = "PASS" if observed["current_correct"] else "FAIL"
        budget_status = "PASS" if observed["budget_passed"] else "FAIL"
        line(
            f"Correctness: baseline {b_status}, current {c_status}; budget {budget_status}.",
            indent="  ",
        )
        line(
            "Check reasons: " + (", ".join(observed["failure_reasons"]) or "none") + ".",
            indent="  ",
        )
        if observed["budget_violations"]:
            line("Budget violation: " + ", ".join(observed["budget_violations"]) + ".", indent="  ")
        if observed["current_errors"] or observed["baseline_errors"]:
            line(
                "Baseline errors: "
                + (", ".join(observed["baseline_errors"]) or "none")
                + "; current errors: "
                + (", ".join(observed["current_errors"]) or "none")
                + ".",
                indent="  ",
            )
        line(observed["explanation"], indent="  ")
        line("Expected outcome: " + ("MATCH" if experiment["matched"] else "MISMATCH"), indent="  ")
    lines.append("")
    line(
        "Demo self-check: "
        + (
            "PASS (all four expected outcomes matched)."
            if report["passed"]
            else "FAIL (expected outcomes or facts did not match)."
        )
    )
    if report["mismatches"]:
        line("Self-check differences: " + ", ".join(report["mismatches"]) + ".")
    lines.append("")
    for boundary in report["boundaries"]:
        line(boundary)
    line("Next: " + report["next_step"])
    return "\n".join(lines)
