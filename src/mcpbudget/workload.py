"""One fixed synthetic search experiment. No configurable commands or endpoints."""

import asyncio
import csv
import hashlib
import io
import os
import sys
import tempfile
from fractions import Fraction
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal, TextIO

from anyio import fail_after
from mcp import Client, StdioServerParameters, stdio_client
from mcp.types import CallToolResult
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import package_version
from ._search_server import REVISIONS
from .config import Count, TokenizerConfig, read_toml_file
from .inspection import canonical_json
from .models import InspectionError, unwrap_exception
from .tokenizers import Tiktoken, Tokenizer
from .transports import _list_tools


class Workload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    version: int = Field(ge=1, le=1)
    fixture: Literal["synthetic-search-v1"]
    allow_tools: list[Literal["search"]] = Field(min_length=1, max_length=1)
    limits: list[Annotated[int, Field(ge=1, le=100)]] = Field(min_length=2, max_length=10)
    timeout_seconds: float = Field(default=15.0, gt=0, le=60)
    max_response_bytes: int = Field(default=262144, ge=1, le=1048576)
    max_growth_tokens: Count | None = None
    max_growth_percent: float | None = Field(default=None, ge=0)
    max_response_tokens: Count | None = None
    tokenizer: TokenizerConfig = Field(default_factory=TokenizerConfig)

    @field_validator("limits")
    @classmethod
    def increasing(cls, limits: list[int]) -> list[int]:
        if limits != sorted(set(limits)):
            raise ValueError("Expected distinct increasing limits")
        return limits


def _check_records(structured: object, limit: int) -> dict[str, Any]:
    """Independently check the fixture contract. Never echo arbitrary identifiers."""
    records = structured.get("results") if isinstance(structured, dict) else None
    if not isinstance(records, list):
        raise InspectionError("workload", "Expected a structured search results array.")
    expected = [f"doc-{i:03d}" for i in range(1, limit + 1)]
    ids = [row.get("id") if isinstance(row, dict) else None for row in records]
    seen: set[str] = set()
    has_duplicates = False
    for item in ids:
        if isinstance(item, str):
            if item in seen:
                has_duplicates = True
                break
            seen.add(item)
    errors = []
    if len(records) != limit:
        errors.append("count")
    if has_duplicates:
        errors.append("duplicates")
    if ids != expected:
        errors.append("ids_or_order")
    if any(
        not isinstance(row, dict) or row.get("title") != f"Record {i}"
        for i, row in enumerate(records, 1)
    ):
        errors.append("title")
    return {
        "result_count": len(records),
        "result_ids": [item if item in expected else None for item in ids],
        "correct": not errors,
        "errors": errors,
    }


def _evaluate_budget(tokens: int, base: int, config: Workload) -> list[str]:
    """Evaluate configured response token budgets against baseline and ceiling."""
    violations: list[str] = []
    delta = tokens - base
    has_explicit_budget = any(
        value is not None
        for value in (
            config.max_growth_tokens,
            config.max_growth_percent,
            config.max_response_tokens,
        )
    )
    max_growth = config.max_growth_tokens if has_explicit_budget else 0
    if max_growth is not None and delta > max_growth:
        violations.append("max_growth_tokens")
    if (
        config.max_growth_percent is not None
        and delta > 0
        and 100 * delta > base * Fraction(str(config.max_growth_percent))
    ):
        violations.append("max_growth_percent")
    if config.max_response_tokens is not None and tokens > config.max_response_tokens:
        violations.append("max_response_tokens")
    return violations


def _measure_result(
    result: CallToolResult, limit: int, config: Workload, tokenizer: Tokenizer
) -> dict[str, Any]:
    if result.is_error or result.result_type != "complete":
        raise InspectionError("workload", "Search did not return a successful complete result.")
    payload = result.model_dump(mode="json", by_alias=True, exclude_unset=True)
    if len(canonical_json(payload).encode()) > config.max_response_bytes:
        raise InspectionError("response_limit", "Search response exceeded max_response_bytes.")
    # Exclude the revision-dependent serverInfo stamp from the compared response.
    payload.pop("_meta", None)
    response = canonical_json(payload)
    structured = canonical_json(result.structured_content)
    tokens = tokenizer.count(response)
    checks = _check_records(result.structured_content, limit)
    return {
        **checks,
        "response_bytes": len(response.encode()),
        "response_tokens": tokens,
        "structured_bytes": len(structured.encode()),
        "structured_tokens": tokenizer.count(structured),
        "text_tokens": sum(tokenizer.count(c.text) for c in result.content if c.type == "text"),
        "tokens_per_useful_result": round(tokens / limit, 2) if checks["correct"] else None,
    }


async def _experiment(
    config: Workload, tokenizer: Tokenizer, stderr: TextIO, revisions: tuple[str, ...]
) -> dict[str, Any]:
    scenarios: list[dict[str, Any]] = [{"limit": n} for n in config.limits]
    catalogs: dict[str, Any] = {}
    passed = True
    for revision in revisions:
        params = StdioServerParameters(
            command=sys.executable, args=["-I", "-m", "mcpbudget._search_server", revision]
        )
        with fail_after(config.timeout_seconds):
            async with Client(stdio_client(params, errlog=stderr), cache=None) as client:
                catalog = await _list_tools(client, max_pages=1)
                if [tool["name"] for tool in catalog.tools] != config.allow_tools:
                    raise InspectionError("workload", "Expected exactly one search tool.")
                if catalog.server_name != "synthetic-search" or catalog.server_version != revision:
                    raise InspectionError("workload", "Unexpected synthetic server revision.")
                definitions = canonical_json(catalog.tools)
                catalogs[revision] = {
                    "protocol_version": catalog.protocol_version,
                    "sha256": hashlib.sha256(definitions.encode()).hexdigest(),
                    "tokens": tokenizer.count(definitions),
                }
                if catalogs[revision] != catalogs["baseline"]:
                    raise InspectionError("workload", "Synthetic server catalogs differ.")
                previous = None
                for scenario in scenarios:
                    limit = scenario["limit"]
                    args = {"query": "record", "limit": limit}
                    scenario["argument_tokens"] = tokenizer.count(canonical_json(args))
                    # The session API fails on input_required instead of retrying.
                    result = await client.session.call_tool("search", args)
                    row = _measure_result(result, limit, config, tokenizer)
                    if revision == "baseline" and not row["correct"]:
                        raise InspectionError("workload", "Baseline failed the fixture assertions.")
                    scenario[revision] = row
                    tokens = row["response_tokens"]
                    base = scenario["baseline"]["response_tokens"]
                    row["delta_tokens"] = tokens - base
                    row["delta_percent"] = round((tokens - base) * 100 / base, 2) if base else None
                    row["step_tokens"] = tokens - previous if previous is not None else None
                    previous = tokens
                    budget_violations = _evaluate_budget(tokens, base, config)
                    row["budget_passed"] = not budget_violations
                    row["budget_violations"] = budget_violations
                    failure_reasons: list[str] = []
                    if not row["correct"]:
                        failure_reasons.append("correctness")
                    if not row["budget_passed"]:
                        failure_reasons.append("budget")
                    row["failure_reasons"] = failure_reasons
                    row["passed"] = not failure_reasons
                    passed = passed and row["passed"]
    return {
        "format_version": 1,
        "synthetic": True,
        "revisions": list(revisions),
        "config": config.model_dump(exclude={"tokenizer"}),
        "tokenizer": tokenizer.name,
        "encoding": tokenizer.encoding,
        "sdk_version": version("mcp"),
        "mcpbudget_version": package_version(),
        "serialization": "sdk-call-result-no-meta-v1",
        "measurement": "estimated_serialized_json",
        "catalogs": catalogs,
        "catalogs_identical": all(item == catalogs["baseline"] for item in catalogs.values()),
        "scenarios": scenarios,
        "passed": passed,
    }


def _select_revisions(revision: str | None) -> tuple[str, ...]:
    if revision is None:
        return REVISIONS
    if revision not in REVISIONS:
        raise InspectionError(
            "config", "Choose revision from baseline, inflated or missing, or omit for all."
        )
    return ("baseline",) if revision == "baseline" else ("baseline", revision)


def run(path: Path, *, allow_calls: bool, revision: str | None = None) -> dict[str, Any]:
    """Run the reviewed local fixture only with both opt-ins."""
    if not allow_calls:
        raise InspectionError("config", "Synthetic search requires explicit --allow-calls.")
    selected = _select_revisions(revision)
    try:
        config = Workload.model_validate(read_toml_file(path))
    except InspectionError:
        raise
    except (OSError, ValueError, RecursionError):
        raise InspectionError(
            "config",
            'Use examples/workload.toml with allow_tools = ["search"] and '
            "2 to 10 increasing limits from 1 to 100.",
        ) from None
    tokenizer = Tiktoken(config.tokenizer)
    try:
        with open(os.devnull, "w", encoding="utf-8") as stderr:
            return asyncio.run(_experiment(config, tokenizer, stderr, selected))
    except Exception as exc:
        # Keep raw SDK errors and server output out of reports.
        exc = unwrap_exception(exc)
        if isinstance(exc, InspectionError):
            raise exc from None
        if isinstance(exc, TimeoutError):
            raise InspectionError("timeout", "Search revision exceeded timeout_seconds.") from None
        raise InspectionError("workload", "Local synthetic search experiment failed.") from None


def render(report: dict[str, Any]) -> str:
    """Summarize measured results, distinguishing correctness and budget failures."""
    revisions = report.get("revisions") or list(REVISIONS)
    lines = [
        f"Synthetic search | {report['encoding']} estimated tokens | "
        f"identical catalogs ({report['catalogs']['baseline']['tokens']} tokens)",
        "Limit Revision  Rows   Bytes  Tokens   Change  Per row  Check",
    ]
    for scenario in report["scenarios"]:
        for revision in revisions:
            row = scenario[revision]
            if row["passed"]:
                status = "pass"
            else:
                parts: list[str] = []
                if row["errors"]:
                    parts.append(", ".join(row["errors"]))
                if not row.get("budget_passed", row["passed"]):
                    parts.append("growth")
                status = "FAIL " + ("; ".join(parts) or "growth")
            per_row = row["tokens_per_useful_result"]
            delta_percent = (
                f"{row['delta_percent']:>+7.2f}%" if row["delta_percent"] is not None else "    n/a"
            )
            lines.append(
                f"{scenario['limit']:>5} {revision:9} {row['result_count']:>4} "
                f"{row['response_bytes']:>7} {row['response_tokens']:>7} "
                f"{delta_percent} {per_row if per_row is not None else '-':>8}  "
                f"{status}"
            )
    return "\n".join(lines)


CSV_COLUMNS = (
    "synthetic",
    "fixture",
    "encoding",
    "catalog_tokens",
    "catalog_sha256",
    "limit",
    "revision",
    "result_count",
    "argument_tokens",
    "response_bytes",
    "response_tokens",
    "structured_bytes",
    "structured_tokens",
    "text_tokens",
    "delta_tokens",
    "delta_percent",
    "step_tokens",
    "tokens_per_useful_result",
    "correct",
    "budget_passed",
    "passed",
    "failure_reasons",
    "errors",
    "budget_violations",
)


def render_csv(report: dict[str, Any]) -> str:
    """Render clearly labeled synthetic benchmark metrics as deterministic CSV."""
    revisions = report.get("revisions") or list(REVISIONS)
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    fixture = report["config"]["fixture"]
    encoding = report["encoding"]
    for scenario in report["scenarios"]:
        for revision in revisions:
            row = scenario[revision]
            catalog = report["catalogs"][revision]
            writer.writerow(
                [
                    "true" if report.get("synthetic") else "false",
                    fixture,
                    encoding,
                    catalog["tokens"],
                    catalog["sha256"],
                    scenario["limit"],
                    revision,
                    row["result_count"],
                    scenario["argument_tokens"],
                    row["response_bytes"],
                    row["response_tokens"],
                    row["structured_bytes"],
                    row["structured_tokens"],
                    row["text_tokens"],
                    row["delta_tokens"],
                    "" if row["delta_percent"] is None else row["delta_percent"],
                    "" if row["step_tokens"] is None else row["step_tokens"],
                    ""
                    if row["tokens_per_useful_result"] is None
                    else row["tokens_per_useful_result"],
                    "true" if row["correct"] else "false",
                    "true" if row["budget_passed"] else "false",
                    "true" if row["passed"] else "false",
                    ";".join(row["failure_reasons"]),
                    ";".join(row["errors"]),
                    ";".join(row["budget_violations"]),
                ]
            )
    return buffer.getvalue()


def write_csv(path: Path, report: dict[str, Any]) -> None:
    """Atomically write benchmark CSV output to disk."""
    raw = render_csv(report).encode("utf-8")
    try:
        stream = tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".mcpbudget-", suffix=".tmp", delete=False
        )
        temp = Path(stream.name)
        try:
            with stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    except OSError:
        raise InspectionError(
            "workload", "Cannot write benchmark CSV. Check the output directory and permissions."
        ) from None
