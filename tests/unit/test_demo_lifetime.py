"""Regression controls for the fixed demo's exact direct-parent lifetime guard."""

import os
import sys
from collections.abc import Callable
from typing import Any, NoReturn

import pytest

from mcpbudget import _demo_lifetime as lifetime


class _ParentRejected(Exception):
    pass


def _reject(code: int) -> NoReturn:
    assert code == 2
    raise _ParentRejected


def _watch_test(monkeypatch: pytest.MonkeyPatch, actual: int, expected: Any) -> list[int]:
    seen: list[int] = []

    class ImmediateThread:
        def __init__(self, *, target: Callable[[], None], name: str, daemon: bool) -> None:
            assert name == "mcpbudget-demo-parent" and daemon
            self.target = target

        def start(self) -> None:
            self.target()

    monkeypatch.setattr("mcpbudget._demo_lifetime.os.getppid", lambda: actual)
    monkeypatch.setattr("mcpbudget._demo_lifetime.os._exit", _reject)
    monkeypatch.setattr("mcpbudget._demo_lifetime.threading.Thread", ImmediateThread)
    monkeypatch.setattr("mcpbudget._demo_lifetime._wait_for_parent_exit", seen.append)
    lifetime.watch_parent(expected, lambda: seen.append(-99))
    return seen


@pytest.mark.parametrize("pid", [1, 2, 73])
def test_exact_positive_parent_is_watched(monkeypatch: pytest.MonkeyPatch, pid: int) -> None:
    # PID 1 is legitimate. A real rootless Linux PID-namespace check is also
    # performed in the installed distribution acceptance; this is a unit guard.
    assert _watch_test(monkeypatch, pid, pid) == [pid, -99]


@pytest.mark.parametrize(
    ("actual", "expected"), [(1, 73), (73, 1), (0, 0), (1, True), (73, 73.0), (73, "73"), (0, -1)]
)
def test_parent_mismatch_or_invalid_id_is_rejected(
    monkeypatch: pytest.MonkeyPatch, actual: int, expected: Any
) -> None:
    with pytest.raises(_ParentRejected):
        _watch_test(monkeypatch, actual, expected)


def test_posix_orphan_reparenting_is_not_a_live_expected_parent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if os.name == "nt":
        pytest.skip("POSIX getppid reparenting only; Windows uses a synchronization handle")
    observed = iter([73, 73, 1])
    sleeps: list[float] = []
    monkeypatch.setattr("mcpbudget._demo_lifetime.os.getppid", lambda: next(observed))
    monkeypatch.setattr("mcpbudget._demo_lifetime.time.sleep", sleeps.append)
    lifetime._wait_for_parent_exit(73)
    assert len(sleeps) == 2


@pytest.mark.parametrize(
    ("info", "ok"),
    [
        (None, False),
        ((99, "python.exe"), False),
        ((72, "other.exe"), False),
        ((72, "PYTHON.EXE"), True),
    ],
)
def test_windows_redirector_requires_one_verified_hop(
    monkeypatch: pytest.MonkeyPatch, info: tuple[int, str] | None, ok: bool
) -> None:
    monkeypatch.setattr(sys, "prefix", "virtual-env")
    monkeypatch.setattr(sys, "base_prefix", "python-base")
    monkeypatch.setattr(sys, "executable", "python.exe")
    seen: list[int] = []

    def lookup(parent: int) -> tuple[int, str] | None:
        seen.append(parent)
        return info

    monkeypatch.setattr(lifetime, "_windows_launcher", lookup)
    assert lifetime._matches_launcher(72, 81) is ok
    assert seen == [81]
    monkeypatch.setattr(sys, "prefix", "python-base")
    assert not lifetime._matches_launcher(72, 81)
    assert seen == [81]
