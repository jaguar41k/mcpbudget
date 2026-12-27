"""Lifetime guard for our two fixed demo subprocesses, not a general launcher."""

import os
import threading
import time
from collections.abc import Callable


def _wait_for_parent_exit(pid: int) -> None:
    if os.name == "nt":  # pragma: no cover - run on Windows in installed CLI acceptance
        # getppid() does not change on Windows. Hold a handle to the exact
        # parent, with SYNCHRONIZE access only; no PID-based termination.
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if handle:
            try:
                kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
            finally:
                kernel.CloseHandle(handle)
        return
    # On POSIX reparenting identifies the loss of our exact parent, even if a
    # different process later reuses its PID. We never signal that PID.
    while os.getppid() == pid:
        time.sleep(0.1)


def watch_parent(pid: int, on_exit: Callable[[], None]) -> None:
    """The subprocess itself stops if its known direct parent disappears."""
    # PID 1 can be the real, live direct parent inside a POSIX PID namespace.
    # An orphan whose expected parent was another PID is still rejected when
    # reparented to 1 (or another subreaper). Never signal a numeric parent PID.
    if type(pid) is not int or pid <= 0 or pid != os.getppid():
        os._exit(2)  # no subprocesses have been created yet

    def watch() -> None:
        _wait_for_parent_exit(pid)
        on_exit()

    threading.Thread(target=watch, name="mcpbudget-demo-parent", daemon=True).start()
