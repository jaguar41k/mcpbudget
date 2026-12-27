"""Catalog stability service: preflight, real observation, typed decision and output."""

from __future__ import annotations

import shutil
import stat
from pathlib import Path

from ._io import atomic_write_bytes, check_distinct_paths
from ._stability_collect import observe
from ._stability_model import Settings
from ._stability_report import (
    MARKDOWN_SENTINEL,
    MAX_REPORT_BYTES,
    StabilityReport,
    build,
    json_bytes,
    load_report,
    render_markdown,
    render_text,
)
from .config import StdioServer, load_config
from .models import InspectionError


def _input_paths(config: Path, server: StdioServer) -> list[Path]:
    paths = [config]
    # Protect existing explicitly named files (including executable resolution,
    # relative arguments and common --option=path forms). Do not read their data.
    resolved = shutil.which(server.command)
    if resolved is not None:
        paths.append(Path(resolved))
    for arg in [server.command, *server.args]:
        candidates = [arg]
        if arg.startswith("-") and "=" in arg:
            candidates.append(arg.split("=", 1)[1])
        for candidate in candidates:
            if not candidate:
                continue
            path = Path(candidate)
            try:
                if path.exists() or path.is_symlink():
                    paths.append(path)
            except OSError:
                # An ordinary argument need not be a valid path. Only detectable
                # existing input paths are protected; the server remains trusted.
                continue
    return paths


def preflight(
    config: Path, server: StdioServer, output: Path | None, markdown: Path | None
) -> None:
    try:
        protected = _input_paths(config, server)
        destinations = [
            (path, label)
            for path, label in ((output, "JSON"), (markdown, "Markdown"))
            if path is not None
        ]
        for index, (target, label) in enumerate(destinations):
            if not target.parent.is_dir():
                raise InspectionError(
                    "config", f"Output {label} parent must be an existing directory."
                )
            try:
                st = target.stat()
                if not stat.S_ISREG(st.st_mode):
                    raise InspectionError("config", f"Output {label} must be a regular file.")
            except FileNotFoundError:
                pass
            check_distinct_paths(
                target,
                protected + [other for j, (other, _) in enumerate(destinations) if j != index],
                label,
            )
    except (OSError, ValueError, RuntimeError):
        raise InspectionError(
            "config", "Cannot resolve a catalog stability input or output path."
        ) from None


def run(
    config: Path, settings: Settings, output: Path | None, markdown: Path | None
) -> tuple[StabilityReport, bytes, str]:
    # Normal user cancellation during SDK collection returns an inconclusive
    # observation. A later interrupt during report generation or file replacement
    # must also use the documented safe exit-2 error contract, not CLI abort 130.
    active: str | None = None
    json_done = False
    markdown_done = False
    try:
        try:
            if not config.is_file():
                raise InspectionError("config", "Configuration must be a readable regular file.")
        except (OSError, ValueError):
            raise InspectionError("config", "Cannot resolve the configuration file.") from None
        loaded = load_config(config)
        if not isinstance(loaded.server, StdioServer):
            raise InspectionError("config", "Catalog stability supports stdio only.")
        preflight(config, loaded.server, output, markdown)
        try:
            report = build(observe(settings, loaded.server))
            # Both documents must be generated and strictly validated before writes.
            raw = json_bytes(report)
            validated = load_report(raw)
            md = render_markdown(report).encode("utf-8")
            text = render_text(report)
            if (
                len(md) > MAX_REPORT_BYTES
                or md != render_markdown(validated).encode("utf-8")
                or text != render_text(validated)
                or (
                    report.exit_code in (0, 1)
                    and not md.endswith((MARKDOWN_SENTINEL + "\n").encode("utf-8"))
                )
            ):
                raise ValueError("inconsistent catalog report rendering")
        except (ValueError, UnicodeError, RecursionError):
            raise InspectionError(
                "report", "Cannot construct a complete catalog stability report."
            ) from None
        if report.exit_code in (0, 1):
            # Recheck detectable aliases after the local server ran. This is not a
            # sandbox or a claim about adversarial concurrent filesystem races.
            preflight(config, loaded.server, output, markdown)
            if output is not None:
                active = "JSON"
                atomic_write_bytes(
                    output,
                    raw,
                    error_code="write",
                    error_message="Cannot write catalog stability JSON report.",
                )
                json_done = True
                active = None
            if markdown is not None:
                message = "Cannot write catalog stability Markdown report."
                if output is not None:
                    message += " JSON was already replaced."
                active = "Markdown"
                atomic_write_bytes(markdown, md, error_code="write", error_message=message)
                markdown_done = True
                active = None
        return report, raw, text
    except KeyboardInterrupt:
        notes = ["Catalog stability was cancelled."]
        if json_done:
            notes.append("JSON was already replaced.")
        elif active == "JSON":
            notes.append("JSON replacement was interrupted; its old or new contents may remain.")
        elif output is not None:
            notes.append("JSON was not attempted.")
        if markdown_done:
            notes.append("Markdown was already replaced.")
        elif active == "Markdown":
            notes.append(
                "Markdown replacement was interrupted; its old or new contents may remain."
            )
        elif markdown is not None:
            notes.append("Markdown was not attempted.")
        raise InspectionError("cancelled", " ".join(notes)) from None
