"""The catalog-stability CLI's byte-exact, scoped output boundary.

Ordinary CLI commands keep their existing Typer streams. Stability reports are
already normalized; writing them via a text wrapper would re-encode or translate
newlines. Output failure is a delivery error, not a catalog policy violation.
"""

from __future__ import annotations

import io
import json
import sys
from typing import BinaryIO, TextIO


def _write(stream: TextIO | None, data: bytes) -> None:
    if stream is None:
        raise OSError("no output stream")
    binary = getattr(stream, "buffer", None)
    if binary is None:
        # In-process text-only capture (not a platform byte stream).
        if not isinstance(stream, io.StringIO):
            raise OSError("no binary output stream")
        value = data.decode("utf-8")
        if stream.write(value) != len(value):
            raise OSError("short text write")
        stream.flush()
        return

    # Start with an empty buffer. For the standard CLI use its unbuffered binary
    # sink: a failed write must not leave pending report bytes to be retried at
    # interpreter shutdown (which could otherwise mask exit 2 with exit 120).
    stream.flush()
    sink: BinaryIO = getattr(binary, "raw", binary)
    remaining = memoryview(data)
    while remaining:
        written = sink.write(remaining)
        if type(written) is not int or not 0 < written <= len(remaining):
            raise OSError("incomplete binary write")
        remaining = remaining[written:]
    sink.flush()


def diagnostic(message: str) -> None:
    # Fixed labels/safe existing InspectionError messages only. A broken stderr
    # may make a diagnostic impossible; it must never change the error exit.
    try:
        _write(sys.stderr, (message + "\n").encode("ascii", "backslashreplace"))
    except (OSError, ValueError, TypeError, KeyboardInterrupt):
        pass


def emit_stdout(data: bytes, *, context: str = "") -> bool:
    try:
        _write(sys.stdout, data)
        return True
    except KeyboardInterrupt:
        diagnostic(
            f"MCPBudget [cancelled] Catalog stability stdout was cancelled. {context}".rstrip()
        )
    except (OSError, ValueError, TypeError):
        diagnostic(
            f"MCPBudget [write] Cannot write complete catalog stability stdout. {context}".rstrip()
        )
    # Never append a second JSON document after a potentially partial write.
    return False


def emit_error(code: str, message: str, as_json: bool) -> None:
    if as_json:
        raw = (
            json.dumps(
                {"error": {"code": code, "message": message}},
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
        # If stdout fails, the original safe error retains file-state information.
        emit_stdout(raw, context=message)
    else:
        diagnostic(f"MCPBudget [{code}] {message}")
