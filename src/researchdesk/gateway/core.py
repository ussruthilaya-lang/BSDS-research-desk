"""Gateway core (contract section 5): one dispatcher loop, a bounded queue, one provider call in flight.

The gateway is the only thing that paces provider calls. Call starts are at least `RD_PACING_MS`
(simulated) plus `RD_PACING_SAFETY_REAL_MS` (real) apart. A request whose remaining time is below the
p95 latency estimate is dropped **before** it takes a pacing slot, so a doomed request costs no call
and no slot.

Times: every duration the gateway keeps is real ms on this process's monotonic clock, converted with
`RD_TIME_SCALE` only where a simulated value goes in or out (docs/contracts.md section 2).
"""
from __future__ import annotations

import asyncio
import math
import random
import time
import uuid
from collections import Counter, deque
from dataclasses import dataclass
from typing import Awaitable, Callable

from researchdesk import contracts as c
from researchdesk.metrics import events

SERVICE = "gateway"
LATENCY_WINDOW = 100  # the p95 estimate looks at the last 100 provider latencies


@dataclass
class Outcome:
    """What one provider attempt came back with: a result, or None when it failed."""
    result: c.ProviderSearchResult | None
    elapsed_real_ms: float


Send = Callable[[str, c.DispatchRequest], Awaitable[Outcome]]  # (request_id, request) -> Outcome


@dataclass
class _Pending:
    req: c.DispatchRequest
    future: asyncio.Future
    arrived_ms: float  # monotonic real ms
    deadline_ms: float  # absolute, monotonic real ms
    failures: int = 0  # provider attempts that failed so far


def nearest_rank_p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile: the value at rank ceil(0.95 n) of the sorted list."""
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


class Gateway:
    def __init__(self, settings: c.Settings, send: Send, mono_ms: Callable[[], float] | None = None):
        self.settings = settings
        self._send = send
        self._mono_ms = mono_ms or (lambda: time.monotonic() * 1000)
        self.queue: deque[_Pending] = deque()
        self._wake = asyncio.Event()
        self._next_allowed_ms = 0.0  # earliest monotonic real ms the next call may start
        self._latencies: deque[float] = deque(maxlen=LATENCY_WINDOW)  # simulated ms
        self.calls: Counter[str] = Counter()  # run_id -> provider calls sent
        self.drops: Counter[tuple[str, str]] = Counter()  # (run_id, reason) -> drops
        self.retries: Counter[str] = Counter()  # run_id -> retries scheduled
        self._rng = random.Random(settings.seed)  # retry backoff
        self._timers: set[asyncio.Task] = set()  # backoff waits in progress
        self.last_run_id = settings.run_id
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------ time ---

    def _sim(self, real_ms: float) -> float:
        return c.to_sim_ms(real_ms, self.settings.time_scale)

    def _real(self, sim_ms: float) -> float:
        return c.to_real_ms(sim_ms, self.settings.time_scale)

    def p95_sim_ms(self) -> float:
        """Nearest-rank p95 of the last 100 provider latencies (simulated ms); the setting until a sample."""
        if not self._latencies:
            return float(self.settings.provider_latency_ms)
        return nearest_rank_p95(list(self._latencies))

    # ---------------------------------------------------------- events ---

    def _emit(self, name: str, req: c.DispatchRequest, **fields) -> None:
        events.emit(self.settings, c.EventRecord(
            ts_ms=events.now_ms(self.settings), run_id=req.run_id, client=req.client, service=SERVICE, event=name,
            trace_id=req.trace_id, job_id=req.job_id or "", subagent_id=req.subagent_id, key=req.key,
            fields=fields, user=req.user))

    # -------------------------------------------------------- lifecycle ---

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        for timer in list(self._timers):
            timer.cancel()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    # --------------------------------------------------------- dispatch ---

    async def dispatch(self, req: c.DispatchRequest) -> c.DispatchResult:
        """Queue one search and hold until its result or a drop."""
        self.last_run_id = req.run_id
        now = self._mono_ms()
        pending = _Pending(req, asyncio.get_running_loop().create_future(), now, now + self._real(req.deadline_ms))
        if len(self.queue) >= self.settings.queue_max:
            self._drop(pending, c.DropReason.QUEUE_FULL)
            return pending.future.result()
        self.queue.append(pending)
        self._emit(c.EventName.GATEWAY_QUEUED.value, req, depth=len(self.queue))
        self._wake.set()
        return await pending.future  # a caller that gives up cancels the future; the loop skips it

    def _drop(self, p: _Pending, reason: c.DropReason) -> None:
        self.drops[(p.req.run_id, reason.value)] += 1
        self._emit(c.EventName.GATEWAY_DROPPED.value, p.req, reason=reason.value)
        if not p.future.done():
            p.future.set_result(c.DispatchResult(
                status="dropped", key=p.req.key, paper_ids=[], queue_wait_ms=self._sim(self._mono_ms() - p.arrived_ms),
                provider_ms=0.0, reason=reason.value, request_id=None))

    # ------------------------------------------------------------- loop ---

    async def _run(self) -> None:
        while True:
            while not self.queue:
                self._wake.clear()
                await self._wake.wait()
            wait_ms = self._next_allowed_ms - self._mono_ms()
            if wait_ms > 0:
                await asyncio.sleep(wait_ms / 1000)
                continue  # look again: the queue may have changed while we waited
            p = self.queue.popleft()
            if p.future.done():  # the caller gave up while it was queued
                continue
            await self._attempt(p)

    async def _attempt(self, p: _Pending) -> None:
        now = self._mono_ms()
        # Doomed requests are dropped here, before they take a pacing slot or a provider call.
        if self._sim(p.deadline_ms - now) < self.p95_sim_ms():
            self._drop(p, c.DropReason.DEADLINE_UNMEETABLE)
            return
        self._next_allowed_ms = now + self._real(self.settings.pacing_ms) + self.settings.pacing_safety_real_ms
        request_id = uuid.uuid4().hex
        queue_wait = self._sim(now - p.arrived_ms)
        self.calls[p.req.run_id] += 1
        self._emit(c.EventName.GATEWAY_SENT.value, p.req, queue_wait_ms=round(queue_wait, 1), request_id=request_id)
        outcome = await self._send(request_id, p.req)  # one call in flight: the loop waits here
        if outcome.result is None:
            self._on_provider_error(p)
            return
        res = outcome.result
        provider_real = res.finished_at_ms - res.started_at_ms
        # The call started at the provider no later than (reply time - its latency), however long it took
        # to arrive. Counting the gap from that bound, not from our send time, means a slow first request
        # (a cold start, a busy network) cannot make two provider starts closer than the pacing gap.
        gap = self._real(self.settings.pacing_ms) + self.settings.pacing_safety_real_ms
        self._next_allowed_ms = max(self._next_allowed_ms, self._mono_ms() - provider_real + gap)
        provider_ms = self._sim(provider_real)
        if provider_ms <= 0:  # clocks disagree; use what this side measured
            provider_ms = self._sim(outcome.elapsed_real_ms)
        self._latencies.append(provider_ms)
        if not p.future.done():
            p.future.set_result(c.DispatchResult(
                status="ok", key=p.req.key, paper_ids=res.paper_ids, queue_wait_ms=queue_wait, provider_ms=provider_ms,
                corpus_version=res.corpus_version, request_id=request_id))

    def backoff_sim_ms(self, failures: int) -> float:
        """Uniform between 0 and min(RD_PACING_MS x 2^failures, 4 x RD_PACING_MS), in simulated ms."""
        pacing = self.settings.pacing_ms
        return self._rng.uniform(0, min(pacing * 2**failures, 4 * pacing))

    def _on_provider_error(self, p: _Pending) -> None:
        """Retry after a backoff, unless the budget is spent or the deadline leaves no time for one."""
        p.failures += 1
        if p.failures > self.settings.retry_budget:
            self._drop(p, c.DropReason.RETRY_BUDGET_EXHAUSTED)
            return
        backoff = self.backoff_sim_ms(p.failures)
        remaining = self._sim(p.deadline_ms - self._mono_ms())
        if remaining - backoff < self.p95_sim_ms():  # not enough time left to wait and then make a call
            self._drop(p, c.DropReason.PROVIDER_ERROR)
            return
        self.retries[p.req.run_id] += 1
        self._emit(c.EventName.GATEWAY_RETRY.value, p.req, attempt=p.failures, backoff_ms=round(backoff, 1))
        timer = asyncio.get_running_loop().create_task(self._requeue_after(p, self._real(backoff) / 1000))
        self._timers.add(timer)
        timer.add_done_callback(self._timers.discard)

    async def _requeue_after(self, p: _Pending, delay_s: float) -> None:
        """Wait out the backoff without holding the dispatcher, then queue the request again.

        A retry goes to the back of the queue and still waits for a pacing slot. It does not count
        against the queue bound: it was already admitted.
        """
        await asyncio.sleep(delay_s)
        if p.future.done():
            return
        self.queue.append(p)
        self._emit(c.EventName.GATEWAY_QUEUED.value, p.req, depth=len(self.queue), retry=p.failures)
        self._wake.set()
