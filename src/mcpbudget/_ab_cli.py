"""Verified A/B's explicit boundary: compile both, execute only when permitted, emit once."""

from __future__ import annotations

import logging
import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer

from . import suite
from ._ab_decision import build_report
from ._ab_evidence import canonical_bytes, form_evidence, read_evidence, validate_live_side
from ._ab_output import emit_error, emit_stdout
from ._ab_plan import check_outputs, prepare_pair
from ._ab_profile import pending_profile
from ._ab_render import plan_report, render, render_plan
from ._cli_usage import ABCommand, JsonUsageGroup, inherit_json, use_json
from ._io import atomic_write_bytes
from .models import InspectionError

ab_app = typer.Typer(
    cls=JsonUsageGroup,
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    help="Verify two local workload variants against one fixed, full-record fixture.",
)
JsonFlag = Annotated[bool, typer.Option("--json", help="Emit machine-readable JSON.")]
Reference = Annotated[Path, typer.Option("--reference-config", help="Reviewed reference TOML.")]
Candidate = Annotated[Path, typer.Option("--candidate-config", help="Reviewed candidate TOML.")]
Reduction = Annotated[
    bool,
    typer.Option(
        "--require-reduction",
        help="Require stable observed token reduction without increased rows.",
    ),
]
Markdown = Annotated[
    Path | None, typer.Option("--markdown", help="Atomically write a safe Markdown report.")
]


@ab_app.callback()
def ab_options(ctx: typer.Context, as_json: JsonFlag = False) -> None:
    """Shared options for Verified A/B."""
    inherit_json(ctx, as_json)


_SAFE_OLD_ERRORS = {
    "config": "Invalid workload configuration or conflicting paths.",
    "strict_plan": "The strict workload plan was rejected before execution.",
    "baseline": "Workload evidence is malformed or internally inconsistent.",
    "incompatible": "Recorded workload does not match the reviewed contract.",
    "workload": "MCP workload execution did not complete successfully.",
    "timeout": "An MCP workload operation exceeded its configured timeout.",
    "duration_budget": "A workload exceeded its total duration limit.",
    "response_limit": "A tool response exceeded the configured byte limit.",
    "response_format": "A tool response has an unsupported format.",
    "tokenizer": "The configured tokenizer could not be loaded.",
}
_AB_CODES = frozenset(
    {
        "ab_evidence",
        "ab_scope",
        "ab_incompatible",
        "ab_profile",
        "ab_output",
        "ab_permission",
        "ab_explain",
        "ab_explain_limit",
        "ab_explain_output",
    }
)


def _operation(action: Callable[[], int], as_json: bool) -> None:
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            rc = action()
    except KeyboardInterrupt:
        emit_error("cancelled", "Verified A/B interrupted; no successful decision.", as_json)
        rc = 2
    except InspectionError as exc:
        # New A/B diagnostics are fixed strings. Older errors may contain
        # attacker-controlled scenario identifiers; never pass their text through.
        if exc.code in _AB_CODES:
            emit_error(exc.code, exc.message, as_json)
        else:
            emit_error(
                exc.code if exc.code in _SAFE_OLD_ERRORS else "ab_error",
                _SAFE_OLD_ERRORS.get(exc.code, "Verified A/B could not complete."),
                as_json,
            )
        rc = 2
    except Exception:
        # A malformed artifact or failed delivery must not expose raw inputs in a traceback.
        emit_error(
            "ab_error",
            "Verified A/B could not complete. Check local inputs and execution.",
            as_json,
        )
        rc = 2
    finally:
        logging.disable(previous)
    if rc:
        raise typer.Exit(rc)


def _report_bytes(report: object) -> bytes:
    return canonical_bytes(report) + b"\n"


@ab_app.command("plan", cls=ABCommand)
def ab_plan(
    reference_config: Reference, candidate_config: Candidate, as_json: JsonFlag = False
) -> None:
    """Validate the two local plans. No MCP connection or tokenizer vocabulary load."""
    selected = use_json(as_json)

    def action() -> int:
        pair = prepare_pair(reference_config, candidate_config)
        report = plan_report(pair)
        raw = _report_bytes(report) if selected else render_plan(report).encode("utf-8")
        return 0 if emit_stdout(raw) else 2

    _operation(action, selected)


@ab_app.command("run", cls=ABCommand)
def ab_run(
    reference_config: Reference,
    candidate_config: Candidate,
    allow_calls: Annotated[
        bool, typer.Option("--allow-calls", help="Explicitly authorize both reviewed workloads.")
    ] = False,
    save_evidence: Annotated[
        Path | None,
        typer.Option(
            "--save-evidence", help="Write PRIVATE paired evidence including configured arguments."
        ),
    ] = None,
    markdown: Markdown = None,
    require_reduction: Reduction = False,
    as_json: JsonFlag = False,
    explain_out: Annotated[
        Path | None,
        typer.Option(
            "--explain-out", help="Write PRIVATE numeric cost observations for the same calls."
        ),
    ] = None,
    compare_encoding: Annotated[
        str | None, typer.Option("--compare-encoding", help="Optional second supported encoding.")
    ] = None,
) -> None:
    """Run A then B in fresh connections. Exit 0 pass, 1 policy/correctness fail, 2 error."""
    selected = use_json(as_json)

    def action() -> int:
        if not allow_calls:
            raise InspectionError(
                "ab_permission", "Verified A/B run requires explicit --allow-calls."
            )
        if compare_encoding is not None and explain_out is None:
            raise InspectionError("ab_explain", "--compare-encoding requires --explain-out.")
        pair = prepare_pair(reference_config, candidate_config)
        check_outputs(pair, evidence_output=save_evidence, markdown=markdown)
        pending_profile(pair.reference.encoding)  # validate local metadata before either call
        if explain_out is not None:
            from ._cost_cli import run_explained

            return run_explained(
                pair,
                explain_out=explain_out,
                compare_encoding=compare_encoding,
                save_evidence=save_evidence,
                markdown=markdown,
                require_reduction=require_reduction,
                as_json=selected,
            )
        reference = suite.execute_workload(pair.reference, allow_calls=True, omit_timing=True)
        validate_live_side(reference, pair.reference)
        # A complete observation with semantic or budget failure still authorizes B;
        # transport/incomplete/validation exceptions above do not.
        candidate = suite.execute_workload(pair.candidate, allow_calls=True, omit_timing=True)
        validate_live_side(candidate, pair.candidate)
        evidence_bytes, evidence = form_evidence(reference, candidate, pair)
        report, rc = build_report(pair, evidence, require_reduction=require_reduction)
        public_bytes = (
            _report_bytes(report.to_payload()) if selected else render(report).encode("utf-8")
        )
        md = render(report, markdown=True).encode("utf-8") if markdown is not None else None
        check_outputs(pair, evidence_output=save_evidence, markdown=markdown)
        if save_evidence is not None:
            atomic_write_bytes(
                save_evidence,
                evidence_bytes,
                error_code="ab_output",
                error_message="Cannot write the private A/B evidence.",
            )
        if markdown is not None and md is not None:
            atomic_write_bytes(
                markdown,
                md,
                error_code="ab_output",
                error_message=(
                    "Cannot write Markdown. A requested private evidence file "
                    "may already have been written."
                ),
            )
        return rc if emit_stdout(public_bytes) else 2

    _operation(action, selected)


@ab_app.command("check", cls=ABCommand)
def ab_check(
    reference_config: Reference,
    candidate_config: Candidate,
    evidence: Annotated[
        Path, typer.Option("--evidence", help="Private paired v1 evidence from a trusted run.")
    ],
    markdown: Markdown = None,
    require_reduction: Reduction = False,
    as_json: JsonFlag = False,
) -> None:
    """Re-evaluate policy offline; no server execution or vocabulary load."""
    selected = use_json(as_json)

    def action() -> int:
        pair = prepare_pair(reference_config, candidate_config)
        check_outputs(pair, evidence_input=evidence, markdown=markdown)
        verified = read_evidence(evidence, pair)
        report, rc = build_report(pair, verified, require_reduction=require_reduction)
        public_bytes = (
            _report_bytes(report.to_payload()) if selected else render(report).encode("utf-8")
        )
        md = render(report, markdown=True).encode("utf-8") if markdown is not None else None
        if markdown is not None and md is not None:
            check_outputs(pair, evidence_input=evidence, markdown=markdown)
            atomic_write_bytes(
                markdown, md, error_code="ab_output", error_message="Cannot write Markdown."
            )
        return rc if emit_stdout(public_bytes) else 2

    _operation(action, selected)


@ab_app.command("explain", cls=ABCommand)
def ab_explain(
    input_path: Annotated[Path, typer.Option("--input", help="Private numeric cost evidence.")],
    markdown: Markdown = None,
    pair_path: Annotated[
        Path | None, typer.Option("--pair", help="Optional private ordinary A/B pair to match.")
    ] = None,
    reference_config: Annotated[
        Path | None, typer.Option("--reference-config", help="Reviewed A config for pair matching.")
    ] = None,
    candidate_config: Annotated[
        Path | None, typer.Option("--candidate-config", help="Reviewed B config for pair matching.")
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """Read and recompute saved diagnostics; no MCP calls or vocabulary load."""
    selected = use_json(as_json)

    def action() -> int:
        from ._cost_cli import replay

        return replay(
            input_path,
            pair_path=pair_path,
            reference_config=reference_config,
            candidate_config=candidate_config,
            markdown=markdown,
            as_json=selected,
        )

    _operation(action, selected)
