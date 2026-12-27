"""Sequential real SDK collection; no tool calls, retry, raw diagnostics or disk payloads."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Iterator
from contextlib import aclosing
from dataclasses import dataclass, field

from anyio import fail_after
from mcp import Client

from ._stability_analysis import Analyzer
from ._stability_model import (
    MODERN,
    PROTOCOLS,
    Budget,
    Deadline,
    Digests,
    IdentityTable,
    Observation,
    Point,
    Protocol,
    Reason,
    Settings,
    Stop,
)
from .config import StdioServer
from .inspection import canonical_json
from .models import InspectionError, safe_identifier
from .transports import _open_client, _tool_pages


@dataclass
class ProcessState:
    index: int
    attempted: bool = False
    started: bool = False
    protocol: Protocol | None = None
    traversals_started: int = 0
    pages_requested: int = 0
    pages_received: int = 0
    observations: list[Observation] = field(default_factory=list)
    completed: bool = False
    failure: Reason | None = None
    failure_traversal: int | None = None
    current: int | None = None

    def mark_started(self) -> None:
        self.started = True

    def fail(self, reason: Reason) -> None:
        # Do not let a later cleanup exception replace the first confirmed error.
        if self.failure is None:
            self.failure = reason
            self.failure_traversal = self.current


@dataclass
class Series:
    settings: Settings
    server: StdioServer
    clock: Callable[[], float] = time.monotonic
    budget: Budget = field(default_factory=Budget)
    identities: IdentityTable = field(default_factory=IdentityTable, repr=False)
    processes: list[ProcessState] = field(init=False)
    deadline: Deadline = field(init=False)
    analyzer: Analyzer = field(init=False)
    reasons: set[Reason] = field(default_factory=set)
    started_at: float = field(init=False)
    collection_seconds: float = 0.0
    analysis_seconds: float = 0.0
    total_seconds: float = 0.0

    def __post_init__(self) -> None:
        self.processes = [ProcessState(i) for i in range(1, self.settings.runs + 1)]
        self.started_at = self.clock()
        self.deadline = Deadline(self.started_at + self.settings.max_total_seconds, self.clock)
        self.analyzer = Analyzer(self.deadline, cancelled=external_cancel_pending)

    def mark_series_reason(self, reason: Reason) -> None:
        self.reasons.add(reason)

    def check_time(self, process_deadline: Deadline) -> None:
        self.deadline.check("total_deadline")
        process_deadline.check("process_timeout")

    async def _walk(
        self, client: Client, state: ProcessState, traversal: int, process_deadline: Deadline
    ) -> Observation:
        def check() -> None:
            self.check_time(process_deadline)

        def before_request() -> None:
            check()
            self.budget.before_request()
            state.pages_requested += 1

        check()
        self.budget.begin()
        state.current = traversal
        state.traversals_started += 1
        names: list[int] = []
        tools: dict[int, Digests] = {}
        sizes: list[int] = []
        cache: list[bytes] = []
        result_meta: list[bytes] = []
        protocol = state.protocol
        if protocol is None:
            raise Stop("unsupported_protocol")

        async with aclosing(_tool_pages(client, self.server.max_pages, before_request)) as pages:
            async for page in pages:
                state.pages_received += 1
                check()
                if page.result_type != "complete":
                    raise Stop(
                        "input_required"
                        if page.result_type == "input_required"
                        else "unknown_result"
                    )
                sizes.append(len(page.tools))
                for tool in page.tools:
                    check()
                    self.budget.record()
                    try:
                        payload = tool.model_dump(mode="json", by_alias=True, exclude_unset=True)
                        size = len(canonical_json(payload).encode("utf-8"))
                    except Exception:
                        raise Stop("invalid_catalog") from None
                    self.budget.definition(size)
                    check()
                    if not safe_identifier(tool.name):
                        raise Stop("unsafe_tool_name")
                    name = self.identities.identity(tool.name)
                    if name in tools:
                        raise Stop("duplicate_tool")
                    try:
                        fingerprints = self.identities.tool(payload)
                    except Exception:
                        raise Stop("invalid_catalog") from None
                    check()
                    tools[name] = fingerprints
                    names.append(name)
                    del payload
                try:
                    # No tools or cursor in diagnostic metadata digests.
                    fields = page.model_dump(
                        mode="json",
                        by_alias=True,
                        exclude_unset=True,
                        exclude={"tools", "next_cursor", "result_type"},
                    )
                    result_meta.append(self.identities.field(fields, "_meta"))
                    if protocol == MODERN:
                        cache.append(
                            self.identities.digest(
                                {k: fields[k] for k in ("ttlMs", "cacheScope") if k in fields}
                            )
                        )
                except Exception:
                    raise Stop("invalid_catalog") from None
                check()
        try:
            info = client.server_info
            metadata = self.identities.digest(
                [
                    info.model_dump(mode="json", by_alias=True, exclude_unset=True)
                    if info is not None
                    else None,
                    client.instructions,
                ]
            )
        except Exception:
            raise Stop("invalid_catalog") from None
        check()
        return Observation(
            Point(state.index, traversal),
            protocol,
            tuple(names),
            tools,
            tuple(sizes),
            metadata,
            tuple(cache) if protocol == MODERN else None,
            tuple(result_meta),
        )

    async def _process(self, state: ProcessState) -> None:
        now = self.clock()
        process_deadline = Deadline(now + self.server.timeout_seconds, self.clock)
        timeout = min(self.deadline.remaining(), process_deadline.remaining())
        if timeout <= 0:
            self.mark_series_reason("total_deadline")
            return
        state.attempted = True
        try:
            with fail_after(timeout):
                self.check_time(process_deadline)
                async with _open_client(self.server, on_started=state.mark_started) as client:
                    try:
                        self.check_time(process_deadline)
                        protocol = client.protocol_version
                        if protocol not in PROTOCOLS:
                            raise Stop("unsupported_protocol")
                        state.protocol = protocol
                        if client.server_capabilities.tools is None:
                            raise Stop("no_tools_capability")
                        for traversal in range(1, self.settings.in_process + 1):
                            obs = await self._walk(client, state, traversal, process_deadline)
                            state.observations.append(obs)
                            state.current = None
                    except Stop as exc:
                        state.fail(exc.reason)
                        raise
            # SDK cleanup is shielded. Its actual elapsed time counts, even when
            # a timeout cannot interrupt a shielded cleanup await.
            self.check_time(process_deadline)
            state.completed = True
        except BaseException as exc:
            reason = classify_exception(exc, self.deadline, process_deadline)
            state.fail(reason)
            if reason in (
                "cancelled",
                "total_deadline",
                "series_bytes_limit",
                "series_records_limit",
            ):
                self.mark_series_reason(reason)
            # Never keep going on a system-exit request or unexpected BaseException.
            if any(
                not isinstance(leaf, (Exception, asyncio.CancelledError, KeyboardInterrupt))
                for leaf in leaves(exc)
            ):
                raise
        finally:
            self.collection_seconds += max(0.0, self.clock() - now)

    async def collect(self) -> None:
        for state in self.processes:
            try:
                if external_cancel_pending():
                    raise Stop("cancelled")
                self.deadline.check()
                self.budget.remaining()
            except Stop as exc:
                self.mark_series_reason(exc.reason)
                break
            await self._process(state)
            # Pure analysis happens after the SDK session has been cleaned up;
            # completed earlier observations/facts survive a failed later process.
            then = self.clock()
            try:
                self.analyzer.add_process(state.observations)
            except KeyboardInterrupt:
                self.mark_series_reason("cancelled")
                self.analyzer.interrupted = True
            finally:
                self.analysis_seconds += max(0.0, self.clock() - then)
            if self.analyzer.interrupted:
                self.mark_series_reason(
                    self.analyzer.interruption_reason
                    or ("analysis_deadline" if self.deadline.remaining() <= 0 else "cancelled")
                )
            if state.failure is not None:
                self.mark_series_reason(state.failure)
            if (
                "cancelled" in self.reasons
                or "total_deadline" in self.reasons
                or self.analyzer.interrupted
            ):
                break
        self.finish()

    def finish(self) -> None:
        self.total_seconds = max(0.0, self.clock() - self.started_at)
        if self.deadline.remaining() <= 0:
            self.mark_series_reason("total_deadline")
        if len({s.protocol for s in self.processes if s.protocol is not None}) > 1:
            self.mark_series_reason("protocol_mismatch")
        self.analyzer.finalize()


def external_cancel_pending() -> bool:
    try:
        task = asyncio.current_task()
    except RuntimeError:
        return False
    return task is not None and task.cancelling() > 0


def leaves(exc: BaseException) -> Iterator[BaseException]:
    pending = [exc]
    while pending:
        current = pending.pop()
        if isinstance(current, BaseExceptionGroup):
            pending.extend(reversed(current.exceptions))
        else:
            yield current


def classify_exception(exc: BaseException, total: Deadline, process: Deadline) -> Reason:
    """Explicit cancellation detection even under nested BaseExceptionGroups."""
    errors = list(leaves(exc))
    if any(isinstance(item, KeyboardInterrupt) for item in errors):
        return "cancelled"
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    if any(isinstance(item, asyncio.CancelledError) for item in errors):
        # AnyIO cancels through its own scope; after it exits, a surviving native
        # cancellation request is external and must not be hidden by another leaf.
        if (
            current is None
            or current.cancelling()
            or (total.remaining() > 0 and process.remaining() > 0)
        ):
            return "cancelled"
    for item in errors:
        if isinstance(item, Stop):
            return item.reason
        if isinstance(item, InspectionError) and item.code == "page_limit":
            return "page_limit"
    if total.remaining() <= 0:
        return "total_deadline"
    if process.remaining() <= 0 or any(isinstance(item, TimeoutError) for item in errors):
        return "process_timeout"
    return "transport"


def observe(settings: Settings, server: StdioServer) -> Series:
    series = Series(settings, server)
    try:
        asyncio.run(series.collect())
    except KeyboardInterrupt:
        # A second interruption or one between tasks may escape asyncio.run.
        # Still never announce completeness or publish stale results.
        series.mark_series_reason("cancelled")
        for state in series.processes:
            if state.attempted and not state.completed:
                state.fail("cancelled")
        recorded = {obs.point for obs in series.analyzer.observations}
        missing = [
            obs
            for state in series.processes
            for obs in state.observations
            if obs.point not in recorded
        ]
        if missing:
            series.analyzer.observations.extend(missing)
            series.analyzer.interrupted = True
        series.finish()
    return series
