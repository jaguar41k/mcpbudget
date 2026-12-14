"""Shared atomic file writes and input/output path collision guards."""

from __future__ import annotations

import os
import stat
import tempfile
import unicodedata
from pathlib import Path

from .models import InspectionError


def _paths_collide(target: Path, existing: Path) -> bool:
    """Return True if target and existing alias the same path, symlink target, or inode."""
    resolved_target = target.resolve()
    resolved_existing = existing.resolve()
    if resolved_target == resolved_existing:
        return True
    # Check normalized lexical/parent-resolved path without following the final symlink so
    # an output cannot replace a symlink path that was explicitly passed as an input.
    target_link_loc = target.parent.resolve() / target.name
    existing_link_loc = existing.parent.resolve() / existing.name

    # New outputs have no inode yet. Conservatively reserve equivalent names
    # even on case-sensitive volumes, including decomposed Unicode aliases.
    def portable(path: Path) -> str:
        normalized = unicodedata.normalize("NFD", str(path))
        return unicodedata.normalize("NFD", normalized.casefold())

    if (
        portable(target_link_loc) == portable(existing_link_loc)
        or target_link_loc == resolved_existing
    ):
        return True
    if os.path.abspath(target) == os.path.abspath(existing):
        return True
    # Catch hard links and case-insensitive filesystem aliases when both paths exist.
    if target.exists() and existing.exists():
        try:
            if os.path.samefile(target, existing):
                return True
        except OSError:
            pass
    return False


def check_distinct_paths(target: Path, protected: list[Path], label: str) -> None:
    """Ensure an output path cannot overwrite any input path or another output."""
    try:
        # Every traversable ancestor of every input, including a symlink
        # anywhere in its directory chain, resolves to a directory. Follow
        # the final link here even though os.replace would replace the link.
        try:
            if stat.S_ISDIR(target.stat().st_mode):
                raise InspectionError("config", f"Output {label} cannot replace a directory.")
        except FileNotFoundError:
            pass
        for existing in protected:
            if _paths_collide(target, existing):
                raise InspectionError("config", f"Output {label} path must not overwrite inputs.")
    except InspectionError:
        raise
    except (OSError, RuntimeError):
        raise InspectionError("config", f"Cannot resolve {label} path.") from None


def atomic_write_bytes(
    path: Path,
    raw: bytes,
    *,
    error_code: str,
    error_message: str,
) -> None:
    """Atomically write bytes via temporary file in the destination directory + fsync + replace."""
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
        raise InspectionError(error_code, error_message) from None
