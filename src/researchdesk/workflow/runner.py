"""The service runner (docs/contracts.md section 8): `search_once`, `run_subagent` and `resume_step`.

One search goes: query key -> cache -> in-flight claim -> gateway -> cache -> wake the waiters.

  * RD_REUSE_MODE `none`: every search goes to the gateway; nothing is cached.
  * `cache`: a recent result is reused; simultaneous identical searches each call the gateway.
  * `cache_merge`: also, the first caller to `SET NX` the claim dispatches for everyone; the others
    wait on `rd:done:{qkey}` *and* poll the cache and the claim, because pub/sub can lose messages.

Merge rules, as in the contract: the claimant dispatches with the latest deadline among the waiters
at that moment (fixed once the dispatch starts); it renews its claim while the dispatch is open; it
writes the cache before it publishes and releases the claim; a waiter whose deadline is still ahead
claims again if the dispatch was dropped or the claim vanished; one whose deadline has passed gives up
without cancelling the shared call. Checkpoints use `SET NX`, so the first write wins and a task that
is re-run never overwrites a finished step.

`search_once` is the only emitter of `search.*` events. `rd_tasks_total` is counted by the worker.
The contract's signatures take the keyword arguments below as extras: `step` and `worker_id` (for
the waiter id and the events), `attempt` (the task's delivery attempt) and `dispatch` (a stand-in for
`POST /dispatch`, as in the stub runner).
"""
from __future__ import annotations

import dataclasses
import json
import os
import socket
import sys
import threading
import time
import uuid
from typing import Callable, Optional

import httpx
import redis

from researchdesk import contracts as c
from researchdesk.metrics import events

POLL_S = 0.02  # how often a waiter looks at the cache and the claim, in real seconds


def gateway_dispatch(settings: c.Settings, req: c.DispatchRequest) -> c.DispatchResult:
    """POST /dispatch. The gateway holds the request open until the result or a drop."""
    timeout = c.to_real_ms(req.deadline_ms, settings.time_scale) / 1000 + 5
    response = httpx.post(f"{settings.gateway_url}/dispatch", json=req.to_dict(), timeout=timeout)
    return c.DispatchResult.from_dict(response.json())


def default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


# ----------------------------------------------------------------- context -----


@dataclasses.dataclass(frozen=True)
class _Ctx:
    """Who is searching, for events and counters."""

    settings: c.Settings
    client: str
    run_id: str
    trace_id: str
    job_id: Optional[str]
    subagent_id: Optional[int]
    step: Optional[int]
    user: str
    worker_id: str
    qkey: str = ""


def _emit(ctx: _Ctx, name: str, **fields) -> None:
    events.emit(ctx.settings, c.EventRecord(
        ts_ms=events.now_ms(ctx.settings), run_id=ctx.run_id, client=ctx.client, service="runner", event=name,
        trace_id=ctx.trace_id, job_id=ctx.job_id or "", subagent_id=ctx.subagent_id, step=ctx.step,
        worker_id=ctx.worker_id, key=ctx.qkey, fields=fields, user=ctx.user))


def _count(ctx: _Ctx, metric: str, labels: dict) -> None:
    # events.count writes to rd:metrics:{settings.run_id}; a task or request carries its own run id
    events.count(dataclasses.replace(ctx.settings, run_id=ctx.run_id), metric, labels)


def _real_px(settings: c.Settings, sim_ms: float) -> int:
    return max(int(c.to_real_ms(sim_ms, settings.time_scale)), 1)


# ------------------------------------------------------------ cache and claim ---


def _cache_get(r: redis.Redis, qkey: str) -> Optional[dict]:
    raw = r.get(c.cache_key(qkey))
    return json.loads(raw) if raw else None


def _cache_put(r: redis.Redis, settings: c.Settings, qkey: str, res: c.DispatchResult) -> None:
    entry = {"paper_ids": res.paper_ids, "corpus_version": res.corpus_version or 0, "request_id": res.request_id}
    r.set(c.cache_key(qkey), json.dumps(entry), px=_real_px(settings, settings.cache_ttl_ms))


def _current_version(r: redis.Redis) -> int:
    raw = r.get(c.CORPUS_VERSION_KEY)
    return int(raw) if raw is not None else 0


def _extend(r: redis.Redis, key: str, token: str, px: int) -> None:
    """Renew the claim, but only while it still holds our own token."""
    with r.pipeline() as pipe:
        try:
            pipe.watch(key)
            if pipe.get(key) == token:
                pipe.multi()
                pipe.pexpire(key, px)
                pipe.execute()
        except redis.WatchError:
            pass


def _release(r: redis.Redis, key: str, token: str) -> None:
    """Delete the claim, but only if it is still ours (it may have expired and been taken over)."""
    with r.pipeline() as pipe:
        try:
            pipe.watch(key)
            if pipe.get(key) == token:
                pipe.multi()
                pipe.delete(key)
                pipe.execute()
        except redis.WatchError:
            pass


class _Renewer(threading.Thread):
    """Keeps the claim alive for as long as the dispatch is open, so a long gateway queue cannot lapse it."""

    def __init__(self, r: redis.Redis, key: str, token: str, px: int):
        super().__init__(daemon=True)
        self._r, self._key, self._token, self._px = r, key, token, px
        self._period_s = px / 1000 / 3
        self._halt = threading.Event()

    def run(self) -> None:
        while not self._halt.wait(self._period_s):
            try:
                _extend(self._r, self._key, self._token, self._px)
            except redis.RedisError as err:
                print(f"runner: could not renew the claim: {err}", file=sys.stderr, flush=True)

    def stop(self) -> None:
        self._halt.set()
        self.join()


# --------------------------------------------------------------- one search ----


def _latency_ms(ctx: _Ctx, started_ms: int) -> float:
    return c.to_sim_ms(events.now_ms(ctx.settings) - started_ms, ctx.settings.time_scale)


def _dropped(ctx: _Ctx, started_ms: int, reason: str) -> tuple[c.SearchResult, None]:
    return c.SearchResult("dropped", ctx.qkey, [], _latency_ms(ctx, started_ms), reason=reason), None


def _served(ctx: _Ctx, r: redis.Redis, entry: dict, source: str, started_ms: int):
    version = entry["corpus_version"]
    if source == c.SearchSource.CACHE.value:
        _emit(ctx, c.EventName.SEARCH_CACHE_HIT.value, corpus_version=version)
        current = _current_version(r)
        if version < current:  # served anyway, and counted: the answer is older than the corpus
            _emit(ctx, c.EventName.SEARCH_STALE.value, cached_version=version, current_version=current)
            _count(ctx, "rd_stale_answers_total", {})
    return _done(ctx, started_ms, source, entry["paper_ids"], version, entry.get("request_id"))


def _done(ctx: _Ctx, started_ms: int, source: str, paper_ids, version, request_id):
    latency = _latency_ms(ctx, started_ms)
    _emit(ctx, c.EventName.SEARCH_DONE.value, source=source, latency_ms=latency)
    _count(ctx, "rd_searches_total", {"source": source})
    return c.SearchResult("ok", ctx.qkey, paper_ids, latency, source, version), request_id


def _call_gateway(ctx: _Ctx, dispatch: Callable, deadline_ms: int, attempt: int) -> c.DispatchResult:
    req = c.DispatchRequest(
        key=ctx.qkey, deadline_ms=deadline_ms, client=ctx.client, run_id=ctx.run_id, trace_id=ctx.trace_id,
        attempt=attempt, job_id=ctx.job_id, subagent_id=ctx.subagent_id, user=ctx.user)
    try:
        return dispatch(ctx.settings, req)
    except Exception as err:  # unreachable gateway, a timeout, or a body that is not a DispatchResult
        print(f"runner: dispatch failed: {err!r}", file=sys.stderr, flush=True)
        return c.DispatchResult("dropped", ctx.qkey, [], 0.0, 0.0, reason=c.DropReason.PROVIDER_ERROR.value)


def _from_gateway(ctx: _Ctx, started_ms: int, res: c.DispatchResult):
    if res.status != "ok":
        return _dropped(ctx, started_ms, res.reason or c.DropReason.PROVIDER_ERROR.value)
    return _done(ctx, started_ms, c.SearchSource.PROVIDER.value, res.paper_ids, res.corpus_version, res.request_id)


def _lead(ctx, r, token, waiter_id, deadline_at, dispatch, attempt, started_ms):
    """We hold the claim: dispatch for everyone waiting, fill the cache, wake the waiters, release."""
    s, qkey = ctx.settings, ctx.qkey
    px = _real_px(s, s.inflight_lease_ms)
    r.zadd(c.waiters_key(qkey), {waiter_id: deadline_at})
    (_, latest), = r.zrange(c.waiters_key(qkey), -1, -1, withscores=True)  # the latest deadline, ours included
    remaining = max(int(c.to_sim_ms(latest - events.now_ms(s), s.time_scale)), 0)
    _emit(ctx, c.EventName.SEARCH_CLAIMED.value, deadline_ms=remaining)
    renewer = _Renewer(r, c.inflight_key(qkey), token, px)
    renewer.start()
    try:
        res = _call_gateway(ctx, dispatch, remaining, attempt)
    finally:
        renewer.stop()
    try:
        if res.status == "ok":
            _cache_put(r, s, qkey, res)  # before the message and before the claim is released
            r.publish(c.done_channel(qkey), json.dumps({"status": "ok"}))
        else:
            r.publish(c.done_channel(qkey), json.dumps({"status": "dropped", "reason": res.reason}))
    finally:
        _release(r, c.inflight_key(qkey), token)
        r.delete(c.waiters_key(qkey))
    return _from_gateway(ctx, started_ms, res)


def _wait(ctx, r, waiter_id, deadline_at, first_join: bool):
    """Wait for the call someone else is making. Returns ("ok", entry), ("dropped", reason or None) or ("expired", None)."""
    s, qkey = ctx.settings, ctx.qkey
    pubsub = r.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(c.done_channel(qkey))  # subscribe first, then look: nothing can slip between the two
    try:
        r.zadd(c.waiters_key(qkey), {waiter_id: deadline_at})
        if first_join:
            _emit(ctx, c.EventName.SEARCH_MERGED.value, waiters=r.zcard(c.waiters_key(qkey)))
            _count(ctx, "rd_merge_waiters_total", {})
        while events.now_ms(s) < deadline_at:
            entry = _cache_get(r, qkey)
            if entry is not None:
                return "ok", entry
            message = pubsub.get_message(timeout=POLL_S)
            if message and message.get("type") == "message":
                outcome = json.loads(message["data"])
                if outcome["status"] != "ok":
                    return "dropped", outcome.get("reason")
                continue  # ok: the cache check at the top of the loop picks the entry up
            if not r.exists(c.inflight_key(qkey)):  # the claim is gone (it expired, or it was released)
                entry = _cache_get(r, qkey)
                return ("ok", entry) if entry is not None else ("dropped", None)
        return "expired", None
    finally:
        pubsub.close()


def _merge(ctx, r, deadline_at, dispatch, attempt, started_ms, waiter_id):
    s, qkey = ctx.settings, ctx.qkey
    first_join = True
    try:
        while True:
            token = f"{ctx.worker_id}:{uuid.uuid4().hex}"
            if r.set(c.inflight_key(qkey), token, nx=True, px=_real_px(s, s.inflight_lease_ms)):
                return _lead(ctx, r, token, waiter_id, deadline_at, dispatch, attempt, started_ms)
            outcome, payload = _wait(ctx, r, waiter_id, deadline_at, first_join)
            first_join = False
            if outcome == "ok":
                return _served(ctx, r, payload, c.SearchSource.MERGED.value, started_ms)
            if outcome == "expired" or events.now_ms(s) >= deadline_at:
                return _dropped(ctx, started_ms, c.DropReason.DEADLINE_UNMEETABLE.value)
            # dropped, or the claimant vanished, and our own deadline is still ahead: claim again
    finally:
        r.zrem(c.waiters_key(qkey), waiter_id)


def _search(settings, query, deadline_ms, client, run_id, trace_id, job_id, subagent_id, user, step, worker_id,
            attempt, dispatch):
    """The whole search. Returns (SearchResult, request_id of the provider call behind the answer)."""
    r = events.client(settings)
    qkey = c.query_key(query)
    wid = worker_id or default_worker_id()
    ctx = _Ctx(settings, client, run_id, trace_id, job_id, subagent_id, step, user, wid, qkey)
    started_ms = events.now_ms(settings)
    deadline_at = started_ms + int(c.to_real_ms(max(deadline_ms, 0), settings.time_scale))
    if deadline_ms <= 0:
        return _dropped(ctx, started_ms, c.DropReason.DEADLINE_UNMEETABLE.value)
    send = dispatch if dispatch is not None else gateway_dispatch  # looked up now, so tests can replace it
    mode = settings.reuse_mode
    if mode != c.ReuseMode.NONE.value:
        entry = _cache_get(r, qkey)
        if entry is not None:
            return _served(ctx, r, entry, c.SearchSource.CACHE.value, started_ms)
    if mode == c.ReuseMode.CACHE_MERGE.value:
        waiter_id = f"{wid}:{job_id}:{subagent_id}:{step}" if job_id else f"api:{trace_id}"
        return _merge(ctx, r, deadline_at, send, attempt, started_ms, waiter_id)
    # none or cache: no claim and no merging, every search that misses goes to the gateway
    _emit(ctx, c.EventName.SEARCH_CLAIMED.value, deadline_ms=deadline_ms)
    res = _call_gateway(ctx, send, deadline_ms, attempt)
    if res.status == "ok" and mode == c.ReuseMode.CACHE.value:
        _cache_put(r, settings, qkey, res)
    return _from_gateway(ctx, started_ms, res)


def search_once(settings: c.Settings, query: str, deadline_ms: int, client: str, run_id: str, trace_id: str,
                job_id: Optional[str] = None, subagent_id: Optional[int] = None, user: str = "anon", *,
                step: Optional[int] = None, worker_id: Optional[str] = None, attempt: int = 0,
                dispatch: Optional[Callable] = None) -> c.SearchResult:
    """One search: cache, then merge with an identical search in flight, then the gateway."""
    result, _ = _search(settings, query, deadline_ms, client, run_id, trace_id, job_id, subagent_id, user, step,
                        worker_id, attempt, dispatch)
    return result


# ----------------------------------------------------------------- subagents ---


def resume_step(settings: c.Settings, job_id: str, subagent_id: int) -> int:
    """The first step with no checkpoint: where a new or reclaimed task carries on."""
    r = events.client(settings)
    step = 0
    while r.exists(c.checkpoint_key(job_id, subagent_id, step)):
        step += 1
    return step


def run_subagent(settings: c.Settings, task: dict, worker_id: str, dispatch: Optional[Callable] = None) -> str:
    """Run one rd:tasks entry from `resume_step` to the end: search, checkpoint, think. Returns a task status.

    A step that already has a checkpoint is never searched again, so a re-run of a finished task makes no
    provider call. A dropped search, or a deadline that has already passed, ends the subagent `failed`.
    """
    r = events.client(settings)
    job_id, sub = task["job_id"], int(task["subagent_id"])
    queries = json.loads(task["queries"])
    run_id, client, trace_id = task["run_id"], task["client"], task["trace_id"]
    user, deadline_at, attempt = task.get("user", "anon"), int(task["deadline_at_ms"]), int(task.get("attempt", 0))
    key = c.subagent_key(job_id, sub)
    start = resume_step(settings, job_id, sub)
    r.hset(key, mapping={"status": c.TaskStatus.RUNNING.value, "worker_id": worker_id, "k": len(queries),
                         "steps_done": start})
    r.hdel(key, "reason")  # a task taken over after a failure starts clean

    def ctx_for(step):
        return _Ctx(settings, client, run_id, trace_id, job_id, sub, step, user, worker_id)

    def fail(step, reason):
        # the reason lives on the subagent hash too: the lead needs it to tell `expired` from `failed`
        r.hset(key, mapping={"status": c.TaskStatus.FAILED.value, "reason": reason})
        _emit(ctx_for(step), c.EventName.TASK_FAILED.value, reason=reason)
        return c.TaskStatus.FAILED.value

    for step in range(start, len(queries)):
        remaining = int(c.to_sim_ms(deadline_at - events.now_ms(settings), settings.time_scale))
        if remaining <= 0:
            return fail(step, c.DropReason.DEADLINE_UNMEETABLE.value)
        result, request_id = _search(settings, queries[step], remaining, client, run_id, trace_id, job_id, sub, user,
                                     step, worker_id, attempt, dispatch)
        if result.status != "ok":
            return fail(step, result.reason or c.DropReason.PROVIDER_ERROR.value)
        # Contract section 8: stale is a CACHE HIT older than the corpus. A result just fetched is not a hit.
        stale = (result.source == c.SearchSource.CACHE.value and result.corpus_version is not None
                 and result.corpus_version < _current_version(r))
        written = r.set(c.checkpoint_key(job_id, sub, step), json.dumps({
            "paper_ids": result.paper_ids, "corpus_version": result.corpus_version, "source": result.source,
            "stale": stale, "request_id": request_id}), nx=True)  # first write wins
        if written and stale:
            r.hincrby(key, "stale_steps", 1)
        r.hset(key, "steps_done", step + 1)
        _emit(ctx_for(step), c.EventName.TASK_STEP_DONE.value, source=result.source, request_id=request_id)
        time.sleep(c.to_real_ms(settings.think_ms, settings.time_scale) / 1000)
    r.hset(key, "status", c.TaskStatus.DONE.value)
    _emit(ctx_for(None), c.EventName.TASK_DONE.value, steps=len(queries))
    return c.TaskStatus.DONE.value
