"""Bounded read-only replay and staged, individually atomic diagnostic outputs."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from pydantic import Field

from . import suite
from ._ab_evidence import canonical_bytes
from ._ab_output import emit_stdout
from ._cost_model import MAX_FILE_BYTES, Closed, Facts, require
from ._cost_report import Report, build_report
from ._io import atomic_write_bytes, check_distinct_paths
from ._stability_output import diagnostic
from .assertions import _validate_json_value
from .models import InspectionError

KIND: Final = "workload_ab_cost_evidence"


class Envelope(Closed):
    kind: Literal["workload_ab_cost_evidence"] = KIND
    evidence_version: Literal[1] = 1
    facts: Facts
    # Checks accidental corruption of the anonymous numeric trace. NOT a hash of
    # the response, arguments, or private pair, and NOT authentication.
    facts_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    report: Report


def _digest(facts: Facts) -> str:
    return hashlib.sha256(canonical_bytes(facts.model_dump(mode="json"))).hexdigest()


def _invalid() -> InspectionError:
    return InspectionError(
        "ab_explain", "Invalid, unsupported or internally inconsistent cost evidence."
    )


def decode(data: bytes) -> Envelope:
    if len(data) > MAX_FILE_BYTES:
        raise InspectionError("ab_explain_limit", "Cost evidence exceeds 16 MiB.")
    try:
        raw = json.loads(
            data.decode("utf-8"),
            object_pairs_hook=suite._unique_json_pairs,
            parse_constant=suite._reject_json_constant,
        )
        if isinstance(raw, dict) and raw.get("kind") == "workload_ab_evidence":
            raise InspectionError(
                "ab_explain",
                "A/B pairs lack cost observations. Rerun workload ab run with --explain-out.",
            )
        # Bound our post-parse traversal and models before expanding a huge
        # collection into another stack. The input file itself is size-bounded.
        stack = [(raw, 0)]
        nodes = 0
        while stack:
            item, depth = stack.pop()
            nodes += 1
            if nodes > 400_000 or depth > 32:
                raise ValueError("Evidence nesting or node limit exceeded.")
            if isinstance(item, (list, dict)):
                if nodes + len(stack) + len(item) > 400_000:
                    raise ValueError("Too many evidence nodes.")
                children = item if isinstance(item, list) else item.values()
                stack.extend((child, depth + 1) for child in children)
        _validate_json_value(raw, max_depth=32)
        envelope = Envelope.model_validate(raw)
        require(
            canonical_bytes(raw) == canonical_bytes(envelope.model_dump(mode="json")),
            "Evidence fields or strict JSON types differ.",
        )
        require(envelope.facts_sha256 == _digest(envelope.facts), "Numeric trace checksum differs.")
        derived = build_report(envelope.facts)
        require(
            canonical_bytes(envelope.report.model_dump(mode="json"))
            == canonical_bytes(derived.model_dump(mode="json")),
            "Saved report differs from derived facts.",
        )
        return envelope
    except InspectionError:
        raise
    except (ValueError, RecursionError, TypeError, OverflowError, KeyError):
        raise _invalid() from None


def encode(facts: Facts) -> tuple[bytes, Envelope]:
    try:
        envelope = Envelope(facts=facts, facts_sha256=_digest(facts), report=build_report(facts))
        data = canonical_bytes(envelope.model_dump(mode="json")) + b"\n"
        return data, decode(data)
    except InspectionError:
        raise
    except (ValueError, TypeError, RecursionError, OverflowError, KeyError):
        raise _invalid() from None


def read_cost(path: Path) -> Envelope:
    try:
        if not path.is_file():
            raise _invalid()
        if path.stat().st_size > MAX_FILE_BYTES:
            raise InspectionError("ab_explain_limit", "Cost evidence exceeds 16 MiB.")
        with path.open("rb") as stream:
            data = stream.read(MAX_FILE_BYTES + 1)
    except InspectionError:
        raise
    except (ValueError, OSError, RecursionError):
        raise _invalid() from None
    return decode(data)


def check_cost_targets(outputs: list[Path], protected: list[Path]) -> None:
    seen = list(protected)
    for path in outputs:
        check_distinct_paths(path, seen, "cost diagnostics")
        try:
            if (
                not path.parent.is_dir()
                or path.is_symlink()
                or (path.exists() and not path.is_file())
            ):
                raise InspectionError(
                    "ab_explain_output",
                    "Cost outputs require regular non-symlink files and "
                    "existing parent directories.",
                )
        except OSError:
            raise InspectionError(
                "ab_explain_output", "Cannot inspect cost output paths."
            ) from None
        seen.append(path)


def _identity(path: Path) -> tuple[int, int] | None:
    try:
        s = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(s.st_mode):
        raise OSError("Non-regular output.")
    return s.st_dev, s.st_ino


@dataclass(slots=True)
class _Prepared:
    target: Path
    directory: Path
    staged: Path
    backup: Path
    original: tuple[int, int] | None
    new: tuple[int, int]


def _rollback(prepared: list[_Prepared]) -> bool:
    """Only restore an entry we can still identify as our own replacement."""
    okay = True
    for item in reversed(prepared):
        try:
            current = _identity(item.target)
            if current == item.new:
                if item.original is None:
                    item.target.unlink()
                else:
                    if _identity(item.backup) != item.original:
                        raise OSError("Recovery identity differs.")
                    os.replace(item.backup, item.target)
            elif current != item.original:
                # A concurrent writer changed the directory entry. Leave it
                # alone and retain any backup rather than guessing ownership.
                okay = False
        except (OSError, KeyboardInterrupt):
            okay = False
    return okay


def publish(
    outputs: list[tuple[Path, bytes]], public: bytes, rc: int, protected: list[Path]
) -> int:
    """Stage all outputs, then replace each atomically; roll back normal failures.

    Not a cross-path filesystem transaction. A concurrent writer, fatal kill,
    power loss, or failed rollback can leave some individually valid files.
    The actual exit code applies to the whole attempt, not a stale file.
    """
    check_cost_targets([path for path, _ in outputs], protected)
    prepared: list[_Prepared] = []
    directories: list[Path] = []
    keep_recovery = False
    failure: BaseException | None = None
    delivered = False
    try:
        for path, data in outputs:
            target = path.absolute()
            original = _identity(target)
            directory = Path(tempfile.mkdtemp(prefix=".mcpbudget-cost-", dir=target.parent))
            directories.append(directory)
            stage, backup = directory / "new", directory / "previous"
            atomic_write_bytes(
                stage,
                data,
                error_code="ab_explain_output",
                error_message="Cannot stage cost diagnostics.",
            )
            new = _identity(stage)
            if new is None:
                raise OSError("Staged output disappeared.")
            if original is not None:
                # Same-directory hardlink retains the old exact inode without
                # reading it or creating a public copy of previous evidence.
                os.link(target, backup, follow_symlinks=False)
                if _identity(backup) != original:
                    raise OSError("Previous output changed.")
            prepared.append(_Prepared(target, directory, stage, backup, original, new))
        check_cost_targets([path for path, _ in outputs], protected)
        for item in prepared:
            if _identity(item.target) != item.original:
                raise OSError("Output changed.")
            os.replace(item.staged, item.target)
        # Do not keep a newly successful report if stdout failed to deliver.
        delivered = emit_stdout(public)
    except (OSError, InspectionError, KeyboardInterrupt) as exc:
        failure = exc
    finally:
        if not delivered:
            keep_recovery = not _rollback(prepared)
        if not keep_recovery:
            for directory in directories:
                try:
                    shutil.rmtree(directory)
                except (OSError, KeyboardInterrupt):
                    # Avoid a second JSON document after a complete or partial
                    # stdout; disclose cleanup failure on the safe stderr path.
                    keep_recovery = True
        if keep_recovery:
            diagnostic(
                "MCPBudget [ab_explain_output] Cleanup or rollback failed; "
                "check private outputs and recovery files."
            )
    if keep_recovery:
        return 2
    if failure is not None:
        if isinstance(failure, KeyboardInterrupt):
            raise failure
        raise InspectionError(
            "ab_explain_output",
            "Cannot write complete cost diagnostics; previous outputs retained.",
        ) from None
    return rc if delivered else 2
