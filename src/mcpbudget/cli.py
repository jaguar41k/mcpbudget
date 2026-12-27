"""Command line entry point. Raw server diagnostics must stay out of CI logs."""

import asyncio
import json
import logging
import sys
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.table import Table
from rich.text import Text

from . import _markdown, _plan_report, _transparency, package_version, suite, workload
from ._ab_cli import ab_app
from ._cli_usage import JsonUsageGroup, StabilityCommand, inherit_json, use_json
from ._io import atomic_write_bytes, check_distinct_paths
from .config import Config, load_config
from .inspection import measure
from .models import InspectionError, Report
from .regression import Comparison, Delta, compare
from .snapshots import Snapshot, capture, read_snapshot, write_snapshot
from .tokenizers import Tiktoken, resolve_encoding
from .transports import discover

app = typer.Typer(
    cls=JsonUsageGroup, no_args_is_help=True, add_completion=False, pretty_exceptions_enable=False
)
workload_app = typer.Typer(
    cls=JsonUsageGroup,
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    help="Plan, run and compare generalized correctness-aware MCP response workloads.",
)
app.add_typer(workload_app, name="workload")
workload_app.add_typer(ab_app, name="ab")

JsonFlag = Annotated[bool, typer.Option("--json", help="Emit machine-readable JSON on stdout.")]
StrictPlanFlag = Annotated[
    bool, typer.Option("--strict", help="Reject local plan warnings about reliability.")
]
ExplainFlag = Annotated[
    bool,
    typer.Option(
        "--explain",
        help="Explain checked, unchecked, and evidenced properties in text output (text only).",
    ),
]


def _print_version(show: bool) -> None:
    if show:
        typer.echo(f"mcpbudget {package_version()}")
        raise typer.Exit(0)


@app.callback()
def main(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_print_version,
            is_eager=True,
            help="Show the installed MCPBudget version and exit.",
        ),
    ] = False,
    as_json: JsonFlag = False,
) -> None:
    """Measure estimated MCP context consumption."""
    inherit_json(ctx, as_json)


@workload_app.callback()
def workload_options(ctx: typer.Context, as_json: JsonFlag = False) -> None:
    """Apply shared options to workload subcommands."""
    inherit_json(ctx, as_json)


def _print_report(report: Report) -> None:
    console = Console()
    console.print(f"MCPBudget • {report.server_id} • {report.encoding}", style="bold")
    table = Table("Tool", "Name", "Description", "Input", "Output", "Definition", "Bytes")
    for column in table.columns[1:]:
        column.justify = "right"
    for tool in report.tools:
        table.add_row(
            Text(tool.name),
            str(tool.name_tokens),
            str(tool.description_tokens),
            str(tool.input_schema_tokens),
            str(tool.output_schema_tokens),
            str(tool.tokens),
            str(tool.bytes),
        )
    console.print(table)
    console.print(
        f"{report.tool_count} tools • {report.total_schema_tokens} estimated tokens "
        f"• {report.total_schema_bytes} bytes"
    )
    console.print("Serialized JSON estimate. Field counts are independent. Provider usage unknown.")


ConfigPath = Annotated[Path, typer.Option("--config", "-c", help="Reviewed TOML configuration.")]


def _utf8_report(text: str) -> None:
    """Emit the same report bytes on pipes with legacy console code pages."""
    from ._stability_output import _write

    try:
        _write(sys.stdout, (text + "\n").encode("utf-8"))
    except (OSError, ValueError, TypeError):
        raise InspectionError("write", "Could not write the complete report.") from None


def _json(value: object) -> None:
    typer.echo(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False))


@contextmanager
def _operation(as_json: bool, *, stability_output: bool = False) -> Iterator[None]:
    # SDK and HTTP diagnostics can contain URLs, server messages or invalid input.
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    except InspectionError as exc:
        if stability_output:
            from ._stability_output import emit_error

            emit_error(exc.code, exc.message, as_json)
        elif as_json:
            _json({"error": {"code": exc.code, "message": exc.message}})
        else:
            typer.echo(f"MCPBudget [{exc.code}] {exc.message}", err=True)
        raise typer.Exit(2) from None
    finally:
        logging.disable(previous)


def _capture(config: Config, include_definitions: bool = False) -> Snapshot:
    tokenizer = Tiktoken(config.tokenizer)
    return capture(
        asyncio.run(discover(config.server)),
        tokenizer,
        config,
        include_definitions=include_definitions,
    )


@app.command()
def inspect(config: ConfigPath, as_json: JsonFlag = False) -> None:
    """List and measure all tool definitions without invoking any tools."""
    as_json = use_json(as_json)
    with _operation(as_json):
        settings = load_config(config)
        tokenizer = Tiktoken(settings.tokenizer)
        report = measure(
            asyncio.run(discover(settings.server)),
            tokenizer,
            server_id=settings.server_id,
            transport=settings.server.transport,
        )
        if as_json:
            _json(asdict(report))
        else:
            _print_report(report)


@app.command(cls=StabilityCommand)
def stability(
    config: ConfigPath,
    profile: Annotated[
        str,
        typer.Option(
            "--profile",
            help="quick: 2x2; standard: 5x2; deep: 30x2 fresh processes x complete traversals.",
        ),
    ] = "standard",
    runs: Annotated[
        int | None, typer.Option("--runs", help="Override fresh processes (2-100).")
    ] = None,
    in_process: Annotated[
        int | None,
        typer.Option(
            "--in-process",
            help="Override complete traversals per process (1-10); pages can add more requests.",
        ),
    ] = None,
    max_total_seconds: Annotated[
        float,
        typer.Option(
            "--max-total-seconds",
            help="Total monotonic deadline including cleanup/comparison (1-3600 s).",
        ),
    ] = 300.0,
    fail_on: Annotated[
        list[str] | None,
        typer.Option(
            "--fail-on",
            help=(
                "Repeat for order, membership, description, input_schema, output_schema "
                "or tool_metadata. Default: observe only."
            ),
        ),
    ] = None,
    assume_swap_probability: Annotated[
        float | None,
        typer.Option(
            "--assume-swap-probability", help="Optional conditional two-order model, 0 < p < 1."
        ),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Save versioned JSON atomically on exit 0 or 1."),
    ] = None,
    markdown: Annotated[
        Path | None,
        typer.Option("--markdown", help="Save matching Markdown atomically on exit 0 or 1."),
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """Observe catalog changes across fresh stdio processes and repeated complete lists.

    For example, --profile quick plans four complete traversals, standard ten,
    deep sixty. Each traversal may require multiple tools/list pages. No tool calls.
    Exit 0: policy satisfied; 1: policy violated; 2: error or inconclusive evidence.
    """
    from . import _stability, _stability_output
    from ._stability_model import Settings

    as_json = use_json(as_json)
    with _operation(as_json, stability_output=True):
        try:
            chosen = Settings.resolve(
                profile, runs, in_process, max_total_seconds, fail_on or [], assume_swap_probability
            )
        except KeyboardInterrupt:
            raise InspectionError(
                "cancelled",
                "Catalog stability was cancelled before observation. No report was replaced.",
            ) from None
        report, raw, text = _stability.run(config, chosen, output, markdown)

        def output_context() -> str:
            notes = []
            if report.exit_code in (0, 1):
                if output is not None:
                    notes.append("JSON was already replaced.")
                if markdown is not None:
                    notes.append("Markdown was already replaced.")
            elif output is not None or markdown is not None:
                notes.append("No report was replaced for this inconclusive observation.")
            return " ".join(notes)

        try:
            data = raw if as_json else text.encode("ascii", "backslashreplace")
            if not _stability_output.emit_stdout(data, context=output_context()):
                raise typer.Exit(2)
        except KeyboardInterrupt:
            # Cover cancellation between successful file writes and entry to
            # the byte writer as well. A partial stdout may already exist.
            _stability_output.diagnostic(
                f"MCPBudget [cancelled] Catalog stability stdout was cancelled. {output_context()}"
            )
            raise typer.Exit(2) from None
        if report.exit_code != 0:
            raise typer.Exit(report.exit_code)


@app.command()
def snapshot(
    config: ConfigPath,
    output: Annotated[
        Path, typer.Option("--output", "-o", help="JSON path to replace atomically.")
    ],
    include_definitions: Annotated[
        bool,
        typer.Option(
            "--include-definitions",
            help="Include raw definitions in the file only. May expose secrets.",
        ),
    ] = False,
    as_json: JsonFlag = False,
) -> None:
    """Save discovery measurements and hashes. No tool calls or policy checks."""
    as_json = use_json(as_json)
    with _operation(as_json):
        check_distinct_paths(output, [config], "snapshot")
        result = _capture(load_config(config), include_definitions)
        write_snapshot(output, result)
        if as_json:
            _json(result.model_dump(exclude={"definitions"}))
        else:
            typer.echo(
                f"Saved {result.tool_count} tools, {result.total_schema_tokens} estimated tokens."
            )


def _format_delta(label: str, change: Delta) -> str:
    percent = f"{change.percent:+.2f}%" if change.percent is not None else "n/a"
    before = change.baseline if change.baseline is not None else "-"
    after = change.current if change.current is not None else "-"
    return f"{label}  {before} -> {after}  ({change.delta:+d}, {percent})"


def _comparison(report: Comparison, as_json: bool, *, checking: bool) -> None:
    if as_json:
        _json(asdict(report))
    else:
        typer.echo(f"MCPBudget | {report.server_id} | {report.encoding} estimated tokens")
        typer.echo(_format_delta("Catalog", report.catalog))
        for tool in report.tools:
            typer.echo(_format_delta(f"[{tool.status}] {tool.name}", tool.definition))
            for label, change in (
                ("Input schema", tool.input_schema),
                ("Output schema", tool.output_schema),
            ):
                if change.delta:
                    typer.echo(_format_delta(f"  {label}", change))
        for failure in report.violations:
            target = f"{failure.tool} {failure.metric}" if failure.tool else failure.metric
            reason = f"{target} violates {failure.policy}"
            if failure.limit is not None:
                if failure.policy == "max_growth_percent":
                    actual = (
                        f"{failure.actual:+.6g}%"
                        if failure.actual is not None
                        else "growth from zero"
                    )
                    reason += f" (observed {actual}, limit {failure.limit:g}%)"
                else:
                    reason += f" (observed {failure.actual}, limit {failure.limit})"
            typer.echo(f"FAIL  {reason}")
        if checking and report.passed:
            typer.echo("PASS  All configured budgets satisfied.")
    if not report.passed:
        raise typer.Exit(1)


@app.command()
def diff(
    baseline: Annotated[Path, typer.Argument(help="Earlier snapshot JSON.")],
    current: Annotated[Path, typer.Argument(help="Later snapshot JSON.")],
    as_json: JsonFlag = False,
) -> None:
    """Compare two snapshots offline. Changes alone do not fail this command."""
    as_json = use_json(as_json)
    with _operation(as_json):
        _comparison(
            compare(read_snapshot(baseline), read_snapshot(current)), as_json, checking=False
        )


@app.command()
def check(
    config: ConfigPath,
    baseline: Annotated[Path, typer.Option("--baseline", help="Trusted reference snapshot JSON.")],
    current: Annotated[
        Path | None,
        typer.Option(
            "--current", help="Use this snapshot offline instead of starting the configured server."
        ),
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """Enforce configured budgets. Exit 0 on pass, 1 on violations, 2 on errors."""
    as_json = use_json(as_json)
    with _operation(as_json):
        settings = load_config(config)
        policy = settings.budgets
        policy.require_policy()
        before = read_snapshot(baseline)
        if (
            before.server_id != settings.server_id
            or before.fixture_id != settings.fixture_id
            or before.transport != settings.server.transport
            or before.encoding != resolve_encoding(settings.tokenizer)
        ):
            raise InspectionError(
                "incompatible",
                "Match server_id, fixture_id, transport and encoding to the baseline.",
            )
        after = read_snapshot(current) if current is not None else _capture(settings)
        _comparison(compare(before, after, policy), as_json, checking=True)


@app.command()
def benchmark(
    config: ConfigPath,
    allow_calls: Annotated[
        bool,
        typer.Option(
            "--allow-calls", help="Permit configured search calls on bundled local fixtures only."
        ),
    ] = False,
    revision: Annotated[
        str | None,
        typer.Option(
            "--revision",
            help="Evaluate one synthetic revision (baseline, inflated or missing).",
        ),
    ] = None,
    csv_output: Annotated[
        Path | None,
        typer.Option("--csv", help="Write clearly labeled synthetic benchmark rows to a CSV file."),
    ] = None,
    as_json: JsonFlag = False,
) -> None:
    """Run the synthetic search prototype. Exit 0 on pass, 1 on regression, 2 on errors."""
    as_json = use_json(as_json)
    with _operation(as_json):
        if csv_output is not None:
            check_distinct_paths(csv_output, [config], "CSV")
        result = workload.run(config, allow_calls=allow_calls, revision=revision)
        if csv_output is not None:
            workload.write_csv(csv_output, result)
        if as_json:
            _json(result)
        else:
            typer.echo(workload.render(result))
        if not result["passed"]:
            raise typer.Exit(1)


@app.command()
def demo(as_json: JsonFlag = False) -> None:
    """Run a self-checking demonstration on a bundled synthetic dataset."""
    from . import _demo

    as_json = use_json(as_json)
    with _operation(as_json):
        report = _demo.run()
        if as_json:
            _json(report)
        else:
            _utf8_report(_demo.render(report))
        if not report["passed"]:
            raise typer.Exit(1)


def _check_distinct_paths(target: Path, protected: list[Path], label: str) -> None:
    check_distinct_paths(target, protected, label)


@workload_app.command("plan")
def workload_plan(
    config: ConfigPath,
    strict: StrictPlanFlag = False,
    show_arguments: Annotated[
        bool, typer.Option("--show-arguments", help="Include configured tool arguments in JSON.")
    ] = False,
    explain: ExplainFlag = False,
    as_json: JsonFlag = False,
) -> None:
    """Preview a workload without contacting its MCP server. Exit 0 accepted, 2 rejected."""
    as_json = use_json(as_json)
    with _operation(as_json):
        if explain and as_json:
            raise InspectionError("config", "--explain cannot be combined with --json.")
        if show_arguments and not as_json:
            raise InspectionError("config", "--show-arguments requires --json.")
        report, plan = _plan_report.compile_report(
            config, strict=strict, show_arguments=show_arguments
        )
        if as_json:
            _json(report)
        elif explain:
            _utf8_report(
                _transparency.render_explanation(_transparency.build_plan_explanation(plan, report))
            )
        else:
            typer.echo(_plan_report.render(report))
        if not report["valid"]:
            raise typer.Exit(2)


@workload_app.command("run")
def workload_run(
    config: ConfigPath,
    allow_calls: Annotated[
        bool,
        typer.Option("--allow-calls", help="Explicitly permit invoking allowlisted MCP tools."),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help=(
                "Save versioned workload JSON atomically (includes configured canonical_arguments)."
            ),
        ),
    ] = None,
    csv_output: Annotated[
        Path | None,
        typer.Option("--csv", help="Write workload metrics as CSV atomically."),
    ] = None,
    omit_timing: Annotated[
        bool,
        typer.Option("--omit-timing", help="Omit volatile timing metadata from JSON output."),
    ] = False,
    strict: StrictPlanFlag = False,
    as_json: JsonFlag = False,
) -> None:
    """Execute configured scenarios on an explicit MCP server. Exit 0 pass, 1 fail, 2 error."""
    as_json = use_json(as_json)
    with _operation(as_json):
        if not allow_calls:
            raise InspectionError(
                "config", "Active workload execution requires explicit --allow-calls."
            )
        if output is not None:
            _check_distinct_paths(output, [config], "JSON")
        if csv_output is not None:
            _check_distinct_paths(
                csv_output, [config] + ([output] if output is not None else []), "CSV"
            )
        plan, paths = suite.prepare_workload(config)
        suite.require_valid_plan(plan, strict=strict)
        protected = list(paths)
        if output is not None:
            _check_distinct_paths(output, protected, "JSON")
        if csv_output is not None:
            _check_distinct_paths(
                csv_output, protected + ([output] if output is not None else []), "CSV"
            )
        report = suite.execute_workload(plan, allow_calls=allow_calls, omit_timing=omit_timing)
        if output is not None:
            suite.write_workload_baseline(output, report, omit_timing=omit_timing)
        if csv_output is not None:
            suite.write_suite_csv(csv_output, report)
        if as_json:
            _json(report)
        else:
            typer.echo(suite.render_suite_run(report))
        if not report["passed"]:
            raise typer.Exit(1)


@workload_app.command("diff")
def workload_diff(
    baseline: Annotated[Path, typer.Argument(help="Earlier workload baseline JSON.")],
    current: Annotated[Path, typer.Argument(help="Later workload result JSON.")],
    as_json: JsonFlag = False,
) -> None:
    """Compare two compatible workload JSON files offline without executing tools."""
    as_json = use_json(as_json)
    with _operation(as_json):
        report = suite.compare_workloads(
            suite.read_workload_baseline(baseline),
            suite.read_workload_baseline(current),
            enforce_budgets=False,
        )
        if as_json:
            _json(report)
        else:
            typer.echo(suite.render_suite_comparison(report, checking=False))


@workload_app.command("check")
def workload_check(
    config: ConfigPath,
    baseline: Annotated[Path, typer.Option("--baseline", help="Trusted workload baseline JSON.")],
    current: Annotated[
        Path | None,
        typer.Option("--current", help="Compare an existing workload result JSON offline."),
    ] = None,
    allow_calls: Annotated[
        bool,
        typer.Option("--allow-calls", help="Explicitly permit invoking allowlisted MCP tools."),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option(
            "--output",
            "-o",
            help="Save the measured current run JSON atomically "
            "(includes configured canonical_arguments).",
        ),
    ] = None,
    csv_output: Annotated[
        Path | None,
        typer.Option("--csv", help="Write the measured current run metrics as CSV atomically."),
    ] = None,
    markdown: Annotated[
        Path | None,
        typer.Option("--markdown", help="Write the check decision as an atomic Markdown report."),
    ] = None,
    omit_timing: Annotated[
        bool,
        typer.Option("--omit-timing", help="Omit volatile timing metadata when saving --output."),
    ] = False,
    strict: StrictPlanFlag = False,
    explain: ExplainFlag = False,
    as_json: JsonFlag = False,
) -> None:
    """Enforce workload correctness and budgets against a baseline. Exit 0/1/2."""
    as_json = use_json(as_json)
    with _operation(as_json):
        if explain and as_json:
            raise InspectionError("config", "--explain cannot be combined with --json.")
        if current is None and not allow_calls:
            raise InspectionError(
                "config",
                "Live workload check requires --allow-calls, or pass --current for offline check.",
            )

        def check_outputs(inputs: list[Path]) -> None:
            protected = [*inputs, baseline]
            if current is not None:
                protected.append(current)
            for path, label in ((output, "JSON"), (csv_output, "CSV"), (markdown, "Markdown")):
                if path is not None:
                    _check_distinct_paths(path, protected, label)
                    protected.append(path)

        check_outputs([config])
        plan, paths = suite.prepare_workload(config)
        suite.require_valid_plan(plan, strict=strict)
        check_outputs(list(paths))
        before = suite.read_workload_baseline(baseline)
        suite.ensure_artifact_matches_plan(before, plan, label="baseline")

        measured_payload: dict[str, object] | None = None
        if current is not None:
            after = suite.read_workload_baseline(current)
            measured_payload = after.to_payload(omit_timing=omit_timing)
        else:
            measured = suite.execute_workload(
                plan, allow_calls=allow_calls, omit_timing=omit_timing
            )
            after = suite.WorkloadBaseline.model_validate(measured)
            measured_payload = measured

        comparison = suite.compare_workloads(
            before,
            after,
            enforce_budgets=True,
            plan=plan,
        )
        view = (
            _transparency.build_check_explanation(plan, before, after, comparison)
            if explain or markdown is not None
            else None
        )
        report = _markdown.render(view) if markdown is not None and view is not None else None
        if output is not None and measured_payload is not None:
            suite.write_workload_baseline(output, measured_payload, omit_timing=omit_timing)
        if csv_output is not None and measured_payload is not None:
            suite.write_suite_csv(csv_output, measured_payload)
        if markdown is not None and report is not None:
            atomic_write_bytes(
                markdown,
                report.encode("utf-8"),
                error_code="workload",
                error_message="Cannot write Markdown report.",
            )
        if as_json:
            _json(comparison)
        elif explain and view is not None:
            _utf8_report(_transparency.render_explanation(view))
        else:
            typer.echo(suite.render_suite_comparison(comparison, checking=True))
        if not comparison["passed"]:
            raise typer.Exit(1)
