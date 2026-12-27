"""Lifetime guard for our two fixed demo subprocesses, not a general launcher."""

import os
import sys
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


def _windows_launcher(pid: int) -> tuple[int, str] | None:
    """Get the direct parent's creator and image name from a single snapshot."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [
            ("size", wintypes.DWORD),
            ("usage", wintypes.DWORD),
            ("pid", wintypes.DWORD),
            ("heap", ctypes.c_size_t),
            ("module", wintypes.DWORD),
            ("threads", wintypes.DWORD),
            ("parent", wintypes.DWORD),
            ("priority", wintypes.LONG),
            ("flags", wintypes.DWORD),
            ("image", wintypes.WCHAR * 260),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    snapshot.restype = wintypes.HANDLE
    first, following = kernel.Process32FirstW, kernel.Process32NextW
    for func in (first, following):
        func.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
        func.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if not handle or handle == ctypes.c_void_p(-1).value:
        return None
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(entry)
        ok = first(handle, ctypes.byref(entry))
        while ok:
            if entry.pid == pid:
                return int(entry.parent), str(entry.image)
            ok = following(handle, ctypes.byref(entry))
        return None
    finally:
        kernel.CloseHandle(handle)


def _matches_launcher(owner: int, parent: int) -> bool:
    # A Windows venv's python.exe can forward the launch to the underlying
    # interpreter. Permit exactly one such hop and watch the original owner.
    if parent <= 0 or sys.prefix == sys.base_prefix:
        return False
    info = _windows_launcher(parent)
    return (
        info is not None
        and info[0] == owner
        and info[1].casefold() == os.path.basename(sys.executable).casefold()
    )


def watch_parent(pid: int, on_exit: Callable[[], None]) -> None:
    """The subprocess itself stops if its known direct parent disappears."""
    # PID 1 can be the real, live direct parent inside a POSIX PID namespace.
    # An orphan whose expected parent was another PID is still rejected when
    # reparented to 1 (or another subreaper). Never signal a numeric parent PID.
    parent = os.getppid()
    if (
        type(pid) is not int
        or pid <= 0
        or (pid != parent and (os.name != "nt" or not _matches_launcher(pid, parent)))
    ):
        os._exit(2)  # no subprocesses have been created yet

    def watch() -> None:
        _wait_for_parent_exit(pid)
        on_exit()

    threading.Thread(target=watch, name="mcpbudget-demo-parent", daemon=True).start()
