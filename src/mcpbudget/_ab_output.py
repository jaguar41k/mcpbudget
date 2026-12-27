"""Scoped byte-exact A/B output; never turn a delivery error into a policy pass."""

from __future__ import annotations

import sys

from ._stability_output import _write, diagnostic
from .inspection import canonical_json


def emit_stdout(raw: bytes) -> bool:
    try:
        _write(sys.stdout, raw)
        return True
    except KeyboardInterrupt:
        diagnostic("MCPBudget [cancelled] Verified A/B stdout was interrupted.")
    except (OSError, ValueError, TypeError):
        diagnostic("MCPBudget [write] Cannot write complete Verified A/B stdout.")
    # No second JSON document after a potentially partial write.
    return False


def emit_error(code: str, message: str, as_json: bool) -> None:
    if as_json:
        emit_stdout(
            (canonical_json({"error": {"code": code, "message": message}}) + "\n").encode("utf-8")
        )
    else:
        diagnostic(f"MCPBudget [{code}] {message}")
