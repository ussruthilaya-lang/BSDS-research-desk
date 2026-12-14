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
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from typing import Awaitable, Callable

from researchdesk import contracts as c
from researchdesk.gateway import admission
from researchdesk.gateway.queueing import make_queue
from researchdesk.metrics import events

SERVICE = "gateway"
LATENCY_WINDOW = 100  # the p95 estimate looks at the last 100 provider latencies
SIM_MINUTE_MS = 60_000  # the per-user quota counts calls in a rolling simulated minute
GONE_POLL_REAL_S = 0.05  # how often a waiting search checks whether its caller has disconnected (real seconds)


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
    unsent: bool = False  # waiting for its next provider call (queued, or in a retry backoff)
    released: bool = False  # its first provider call is no longer owed (it was sent, or it was dropped)
    released_by_gone: bool = False  # already dropped as client_gone (so it is counted once)


@dataclass
class _Owed:
    """The provider calls an admitted job still owes the gateway, until its deadline."""
    calls: float
    expires_ms: float  # monotonic real ms: by then the job is over, whatever it still owed


def nearest_rank_p95(values: list[float]) -> float:
    """Nearest-rank 95th percentile: the value at rank ceil(0.95 n) of the sorted list."""
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


class Gateway:
    def __init__(self, settings: c.Settings, send: Send, mono_ms: Callable[[], float] | None = None):
        self.settings = settings
        self._send = send
        self._mono_ms = mono_ms or (lambda: time.monotonic() * 1000)
        self.queue = make_queue(settings.queue_policy)
        self._wake = asyncio.Event()
        self._next_allowed_ms = 0.0  # earliest monotonic real ms the next call may start
        self._latencies: deque[float] = deque(maxlen=LATENCY_WINDOW)  # simulated ms
        self.calls: Counter[str] = Counter()  # run_id -> provider calls sent
        self.drops: Counter[tuple[str, str]] = Counter()  # (run_id, reason) -> drops
        self.retries: Counter[str] = Counter()  # run_id -> retries scheduled
        self._rng = random.Random(settings.seed)  # retry backoff
        self._timers: set[asyncio.Task] = set()  # backoff waits in progress
        self._sent: defaultdict[str, deque[float]] = defaultdict(deque)  # user -> send times, monotonic real ms
        self._unsent: Counter[str] = Counter()  # user -> requests waiting for a provider call
        self._queued_by_user: Counter[str] = Counter()  # user -> requests in the queue itself
        self.admissions: Counter[tuple[str, str]] = Counter()  # (run_id, decision) -> /admit answers
        self._owed: dict[str, _Owed] = {}  # job_id -> calls an admitted job still owes (the admission backlog)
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

    async def dispatch(self, req: c.DispatchRequest,
                       is_gone: Callable[[], Awaitable[bool]] | None = None) -> c.DispatchResult:
        """Queue one search and hold until its result or a drop.

        `is_gone` (the HTTP layer passes the request's `is_disconnected`) is polled while the search waits. A caller that
        disconnects before its provider call is dropped as `client_gone` (contract section 5): no provider call is made,
        and the drop is counted and logged. A call already in flight finishes; its result is discarded.
        """
        self.last_run_id = req.run_id
        now = self._mono_ms()
        pending = _Pending(req, asyncio.get_running_loop().create_future(), now, now + self._real(req.deadline_ms))
        if self._over_user_quota(req.user, now):
            self._drop(pending, c.DropReason.USER_QUOTA)
            return pending.future.result()
        if len(self.queue) >= self.settings.queue_max:
            self._drop(pending, c.DropReason.QUEUE_FULL)
            return pending.future.result()
        self._set_unsent(pending, True)
        self._enqueue(pending)
        self._emit(c.EventName.GATEWAY_QUEUED.value, req, depth=len(self.queue))
        self._wake.set()
        try:
            if is_gone is not None:
                while not pending.future.done():
                    await asyncio.wait({pending.future}, timeout=GONE_POLL_REAL_S)
                    if not pending.future.done() and await is_gone():
                        self._client_gone(pending)
            return await pending.future
        except asyncio.CancelledError:  # the caller's task was cancelled: it is gone too
            self._client_gone(pending)
            raise

    def _client_gone(self, p: _Pending) -> None:
        """The caller left. If the search is still waiting for its provider call, drop it as `client_gone`: the
        dispatcher skips it, so it costs no call. If the call is already in flight, let it finish."""
        if p.unsent and not p.released_by_gone:
            p.released_by_gone = True
            self._drop(p, c.DropReason.CLIENT_GONE)

    # ------------------------------------------------- per-user quotas ---

    def _calls_in_window(self, user: str, now: float) -> int:
        """Provider calls sent for `user` in the last simulated minute."""
        sent = self._sent[user]
        cutoff = now - self._real(SIM_MINUTE_MS)
        while sent and sent[0] <= cutoff:
            sent.popleft()
        return len(sent)

    def _over_user_quota(self, user: str, now: float) -> bool:
        """At arrival: would this request push the user past either per-user limit?

        Calls already sent in the window plus requests still waiting for a call is what the user is about
        to use. The queue limit counts only requests sitting in the queue.
        """
        cap, queue_cap = self.settings.user_calls_per_min, self.settings.user_queue_max
        if cap > 0 and self._calls_in_window(user, now) + self._unsent[user] >= cap:
            return True
        return queue_cap > 0 and self._queued_by_user[user] >= queue_cap

    def _set_unsent(self, p: _Pending, unsent: bool) -> None:
        if p.unsent != unsent:
            self._unsent[p.req.user] += 1 if unsent else -1
            p.unsent = unsent

    def _enqueue(self, p: _Pending) -> None:
        self.queue.append(p)
        self._queued_by_user[p.req.user] += 1

    def _dequeue(self) -> _Pending:
        p = self.queue.popleft()
        self._queued_by_user[p.req.user] -= 1
        return p

    def _drop(self, p: _Pending, reason: c.DropReason) -> None:
        self._release_call(p)
        self._set_unsent(p, False)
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
            p = self._dequeue()
            if p.future.done():  # the caller gave up while it was queued
                self._release_call(p)
                self._set_unsent(p, False)
                continue
            await self._attempt(p)

    async def _attempt(self, p: _Pending) -> None:
        now = self._mono_ms()
        # Doomed requests are dropped here, before they take a pacing slot or a provider call.
        if self._sim(p.deadline_ms - now) < self.p95_sim_ms():
            self._drop(p, c.DropReason.DEADLINE_UNMEETABLE)
            return
        cap = self.settings.user_calls_per_min
        if cap > 0 and self._calls_in_window(p.req.user, now) >= cap:  # a retry can push a user over: stop it here
            self._drop(p, c.DropReason.USER_QUOTA)
            return
        self._release_call(p)
        self._set_unsent(p, False)
        self._sent[p.req.user].append(now)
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
        self._set_unsent(p, True)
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
            self._set_unsent(p, False)
            return
        self._enqueue(p)
        self._emit(c.EventName.GATEWAY_QUEUED.value, p.req, depth=len(self.queue), retry=p.failures)
        self._wake.set()

    # -------------------------------------------------------- admission ---

    def backlog_calls(self) -> int:
        """Provider calls the admitted jobs still owe, whether their searches are queued here, being thought about
        by a worker, or still waiting for a worker slot (the queue cannot see those). A job drops out at its deadline."""
        now = self._mono_ms()
        for job_id in [j for j, owed in self._owed.items() if owed.expires_ms <= now]:
            del self._owed[job_id]
        return math.ceil(sum(owed.calls for owed in self._owed.values()))

    def _release_call(self, p: _Pending) -> None:
        """One call less owed: this search made its first provider call, or never will (dropped, caller gone)."""
        if p.released:
            return
        p.released = True
        owed = self._owed.get(p.req.job_id) if p.req.job_id else None
        if owed is not None:
            owed.calls = max(owed.calls - 1, 0)

    def admit(self, req: c.AdmitRequest) -> c.AdmitResult:
        """POST /admit: estimate the job against the calls the admitted jobs still owe, and say yes or no.

        The contract used the gateway's queue depth here. With W workers at most W searches are ever at the gateway,
        so that depth never exceeded W and no job was ever rejected (docs/contracts.md section 5, experiments/e1).
        A rejected job owes nothing. An admitted job's calls are written off one by one as its searches are sent or
        dropped, and all at once at its deadline: a job that ends early with calls unspent (a cache hit, a failed
        subagent) keeps counting until then, which errs towards rejecting.
        """
        calls_ahead = self.backlog_calls()
        result = admission.decide(req, self.settings, calls_ahead)
        if result.admitted:
            self._owed[req.job_id] = _Owed(req.n_subagents * req.k * (1.0 - req.expected_hit_rate),
                                           self._mono_ms() + self._real(req.deadline_ms))
        decision = "admitted" if result.admitted else "rejected"
        self.admissions[(self.last_run_id, decision)] += 1
        # AdmitRequest carries no client or run id (contract gap): the event uses the run id of the latest
        # dispatch and client `test`, so it is for the live board, not for measured counts.
        events.emit(self.settings, c.EventRecord(
            ts_ms=events.now_ms(self.settings), run_id=self.last_run_id, client=c.Client.TEST.value, service=SERVICE,
            event=c.EventName.GATEWAY_ADMISSION.value, job_id=req.job_id, user=req.user,
            fields={"admitted": result.admitted, "estimated_ms": result.estimated_ms, "reason": result.reason,
                    "calls_ahead": calls_ahead}))
        return result
