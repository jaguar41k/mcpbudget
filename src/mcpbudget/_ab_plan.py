"""Eager, effect-free compilation and strict eligibility for a pair of existing plans."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import suite
from ._io import check_distinct_paths
from .assertions import AssertionSpec
from .inspection import canonical_json
from .models import InspectionError

MAX_PAIR_CALLS = 10_000


@dataclass(frozen=True, slots=True)
class PairPlan:
    reference: suite.WorkloadExecutionPlan
    candidate: suite.WorkloadExecutionPlan
    fingerprint: str
    protected: tuple[Path, ...] = field(repr=False)

    @property
    def total_calls(self) -> int:
        return self.reference.total_calls + self.candidate.total_calls


def _contract_payload(plan: suite.WorkloadExecutionPlan) -> dict[str, Any]:
    # Include the resolved contract AND the ordinary fingerprints. Never include
    # connection/operation paths, arguments to server startup, policies or limits.
    scenarios = [
        {
            "name": sc.name,
            "tool": sc.tool,
            "sizes": list(sc.sizes),
            "extract_fingerprint": sc.extract_fingerprint,
            "assert_fingerprint": sc.assert_fingerprint,
            "extract": suite._projection_key(sc.extract),
            "parity": sc.require_text_structured_equivalence,
            "rows": [
                {
                    "size": row.size,
                    "calls": row.call_count,
                    "canonical_arguments": row.canonical_arguments,
                    "assertions": suite._assert_contract(row.assertions),
                    "checks": [
                        {
                            "name": check.name,
                            "extract": suite._projection_key(check.extract),
                            "assertions": suite._assert_contract(check.assertions),
                        }
                        for check in row.secondary_checks
                    ],
                }
                for row in sc.size_plans
            ],
        }
        for sc in plan.scenarios
    ]
    return {
        **{
            name: getattr(plan, name)
            for name in (
                "benchmark_version",
                "server_id",
                "fixture_id",
                "fixture_fingerprint",
                "synthetic",
                "transport",
                "encoding",
                "serialization",
                "measurement",
                "repetitions",
                "warmup_runs",
            )
        },
        "allowed_tools": sorted(plan.allowed_tools),
        "scenarios": scenarios,
    }


def _require_full(spec: AssertionSpec, calls: int, *, primary: bool) -> None:
    if (
        spec.exact_records_mode != "full"
        or spec.exact_records is None
        or (primary and not spec.exact_records)
    ):
        raise InspectionError("ab_scope", "Every measured projection requires full exact records.")
    if calls > 1 and spec.expected_page_counts is None:
        raise InspectionError(
            "ab_scope", "Every multi-call projection requires a page count vector."
        )


def _prepare_side(path: Path) -> tuple[suite.WorkloadExecutionPlan, tuple[Path, ...]]:
    plan, paths, config, manifest = suite._prepare_workload_details(path, require_regular=True)
    suite.require_valid_plan(plan, strict=True)
    if plan.transport != "stdio":
        raise InspectionError("ab_scope", "Verified A/B v1 supports only stdio.")
    if not plan.synthetic:
        raise InspectionError("ab_scope", "Verified A/B v1 requires synthetic fixtures.")
    if not plan.revision:
        raise InspectionError("ab_scope", "Both roles require explicit nonempty revisions.")
    if manifest is None or config.workload.fixture_manifest is None:
        raise InspectionError("ab_scope", "A real fixture manifest is required for each role.")
    # Use the exact already-loaded manifest and the ordinary selected entry, not a second merger.
    for cfg_sc, sc in zip(config.scenarios, plan.scenarios, strict=True):
        for row in sc.size_plans:
            entry = suite._resolve_manifest_entry(manifest, cfg_sc, row.size)
            if entry is None or not entry.get("exact_records"):
                raise InspectionError(
                    "ab_scope",
                    "Every primary size must select nonempty exact records from the manifest.",
                )
            _require_full(row.assertions, row.call_count, primary=True)
            for check in row.secondary_checks:
                _require_full(check.assertions, row.call_count, primary=False)
    # Protect the lexical manifest symlink as well as the resolved actual data file.
    manifest_link = path.resolve().parent / config.workload.fixture_manifest
    return plan, (*paths, manifest_link)


def prepare_pair(reference: Path, candidate: Path) -> PairPlan:
    a, paths_a = _prepare_side(reference)
    b, paths_b = _prepare_side(candidate)
    if a.revision == b.revision:
        raise InspectionError("ab_scope", "Reference and candidate revisions must be different.")
    if a.total_calls + b.total_calls > MAX_PAIR_CALLS:
        raise InspectionError("ab_scope", "The pair exceeds 10,000 planned tools/call operations.")
    # Canonical JSON preserves typed numbers, signed floating zero and all list order.
    payload = canonical_json(_contract_payload(a))
    if payload != canonical_json(_contract_payload(b)):
        raise InspectionError("ab_incompatible", "The two effective workload contracts differ.")
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return PairPlan(a, b, digest, (*paths_a, *paths_b))


def check_outputs(
    pair: PairPlan,
    *,
    evidence_input: Path | None = None,
    evidence_output: Path | None = None,
    markdown: Path | None = None,
) -> None:
    protected = [*pair.protected]
    if evidence_input is not None:
        protected.append(evidence_input)
    for path, label in ((evidence_output, "evidence"), (markdown, "Markdown")):
        if path is None:
            continue
        check_distinct_paths(path, protected, label)
        # No probe write or file creation before both plans/outputs are accepted.
        if not path.parent.is_dir() or (path.exists() and not path.is_file()):
            raise InspectionError(
                "ab_output", "Output requires an existing parent directory and file path."
            )
        protected.append(path)


def side_conditions(plan: suite.WorkloadExecutionPlan) -> dict[str, Any]:
    connection = plan.connection.thaw()
    return {
        "planned_calls": plan.total_calls,
        "pages_per_trial_set": plan.pages,
        "repetitions": plan.repetitions,
        "warmup_runs": plan.warmup_runs,
        "max_total_calls": plan.max_total_calls,
        "max_total_duration_seconds": plan.max_total_duration_seconds,
        "request_timeout_seconds": plan.request_timeout_seconds,
        "max_response_bytes": plan.max_response_bytes,
        "discovery_timeout_seconds": connection.timeout_seconds,
        "discovery_max_pages": connection.max_pages,
    }
