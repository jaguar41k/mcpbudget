"""Bounded acquisition process for the fixed demo, using normal workload execution."""

import _thread
import argparse
import json
import logging
import os
import signal
import time
import warnings
from typing import Any

from . import suite
from ._demo import CLEANUP_GRACE, _plan
from ._demo_lifetime import watch_parent
from .models import InspectionError


def _interrupt(signum: int, frame: Any) -> None:
    raise KeyboardInterrupt


def _parent_exited() -> None:
    _thread.interrupt_main()
    # If e.g. a native dependency never returns to Python, the built-in server
    # also watches this process. No process selected by the user is involved.
    time.sleep(CLEANUP_GRACE)
    os._exit(2)


def _collect(size: int) -> dict[str, Any]:
    before = suite.execute_workload(_plan("baseline", size), allow_calls=True, omit_timing=True)
    after = suite.execute_workload(_plan("current", size), allow_calls=True, omit_timing=True)
    return {"kind": "demo_measurements", "baseline": before, "current": after}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-pid", type=int, required=True)
    parser.add_argument("--size", type=int, choices=range(2, 17), required=True)
    args = parser.parse_args()
    watch_parent(args.owner_pid, _parent_exited)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, _interrupt)
    logging.disable(logging.CRITICAL)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            payload = _collect(args.size)
            code = 0
        except InspectionError as exc:
            # Never forward error messages/exception details from a server.
            payload, code = {"error": exc.code}, 2
        except KeyboardInterrupt:
            payload, code = {"error": "interrupted"}, 2
        except Exception:
            payload, code = {"error": "demo_execution"}, 2
        print(json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
