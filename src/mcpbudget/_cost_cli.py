"""CLI orchestration for optional cost evidence; ordinary A/B stays separate."""

from __future__ import annotations

from pathlib import Path

from . import suite
from ._ab_decision import build_report
from ._ab_evidence import canonical_bytes, form_evidence, read_evidence, validate_live_side
from ._ab_plan import PairPlan, prepare_pair
from ._ab_render import render
from ._cost_collect import (
    CollectionLimits,
    SideCollector,
    encoding_option,
    load_comparison,
    original_receipt,
    prepare_shapes,
    verify_pair_link,
)
from ._cost_io import check_cost_targets, encode, publish, read_cost
from ._cost_model import MAX_FILE_BYTES, Facts
from ._cost_report import render_report
from .models import InspectionError


def _bounded(raw: bytes) -> bytes:
    if len(raw) > MAX_FILE_BYTES:
        raise InspectionError("ab_explain_limit", "Cost report exceeds 16 MiB.")
    return raw


def run_explained(
    pair: PairPlan,
    *,
    explain_out: Path,
    compare_encoding: str | None,
    save_evidence: Path | None,
    markdown: Path | None,
    require_reduction: bool,
    as_json: bool,
) -> int:
    outputs = [p for p in (save_evidence, markdown, explain_out) if p is not None]
    protected = list(pair.protected)
    check_cost_targets(outputs, protected)
    compare = encoding_option(pair.reference.encoding, compare_encoding)
    rows = prepare_shapes(pair)
    comparison = load_comparison(compare)
    limits = CollectionLimits()
    a = SideCollector("A", pair.reference, rows, comparison, limits)
    b = SideCollector("B", pair.candidate, rows, comparison, limits)
    reference = suite.execute_workload(
        pair.reference, allow_calls=True, omit_timing=True, observer=a
    )
    a_facts = a.finish(validate_live_side(reference, pair.reference))
    candidate = suite.execute_workload(
        pair.candidate, allow_calls=True, omit_timing=True, observer=b
    )
    b_facts = b.finish(validate_live_side(candidate, pair.candidate))
    limits.check_totals(a_facts, b_facts)
    pair_bytes, evidence = form_evidence(reference, candidate, pair)
    original, rc = build_report(pair, evidence, require_reduction=require_reduction)
    try:
        facts = Facts(
            profile=evidence.profile,
            compare_encoding=compare,
            repetitions=pair.reference.repetitions,
            warmups=pair.reference.warmup_runs,
            rows=rows,
            a=a_facts,
            b=b_facts,
            require_reduction=require_reduction,
            original=original_receipt(original, rc),
        )
        verify_pair_link(facts, pair, evidence, original, rc)
        raw, _ = encode(facts)
    except InspectionError:
        raise
    except Exception:
        raise InspectionError("ab_explain", "Cost evidence could not be verified.") from None
    # Main stdout and the optional original pair / Markdown are byte-identical.
    public = (
        canonical_bytes(original.to_payload()) + b"\n"
        if as_json
        else render(original).encode("utf-8")
    )
    batch: list[tuple[Path, bytes]] = []
    if save_evidence is not None:
        batch.append((save_evidence, pair_bytes))
    if markdown is not None:
        batch.append((markdown, render(original, markdown=True).encode("utf-8")))
    batch.append((explain_out, raw))
    return publish(batch, public, rc, protected)


def replay(
    input_path: Path,
    *,
    pair_path: Path | None,
    reference_config: Path | None,
    candidate_config: Path | None,
    markdown: Path | None,
    as_json: bool,
) -> int:
    supplied = [pair_path, reference_config, candidate_config]
    if any(p is not None for p in supplied) and not all(p is not None for p in supplied):
        raise InspectionError(
            "ab_explain",
            "Pair matching requires --pair, --reference-config and --candidate-config.",
        )
    protected = [input_path]
    if pair_path is not None:
        protected.append(pair_path)
    if reference_config is not None:
        protected.append(reference_config)
    if candidate_config is not None:
        protected.append(candidate_config)
    if markdown is not None:
        check_cost_targets([markdown], protected)
    envelope = read_cost(input_path)
    if pair_path is not None and reference_config is not None and candidate_config is not None:
        pair = prepare_pair(reference_config, candidate_config)
        protected.extend(pair.protected)
        if markdown is not None:
            check_cost_targets([markdown], protected)
        evidence = read_evidence(pair_path, pair)
        original, rc = build_report(
            pair, evidence, require_reduction=envelope.facts.require_reduction
        )
        verify_pair_link(envelope.facts, pair, evidence, original, rc)
    human = _bounded(render_report(envelope.report).encode("utf-8"))
    public = (
        _bounded(canonical_bytes(envelope.report.model_dump(mode="json")) + b"\n")
        if as_json
        else human
    )
    batch = [(markdown, human)] if markdown is not None else []
    return publish(batch, public, envelope.report.original.exit_code, protected)
