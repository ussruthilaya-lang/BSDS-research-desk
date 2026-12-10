"""Provider simulator service (contract section 4, task T4): POST /search, GET /stats, POST /faults,
POST /reset, GET /health, GET /metrics.

It serves every call and counts violations; it never refuses for rate limits. It owns
`rd:corpus_version`: it writes the key at start-up, on every bump from a timer (so the key rises even
when no call arrives), and on POST /reset. No other service writes it.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import sys

import redis
from fastapi import Body, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse

from researchdesk import contracts as c
from researchdesk.metrics import events
from researchdesk.simulator.core import ProviderState

SERVICE = "provider"


def _bad(message: str):
    raise HTTPException(400, message)


def _parse_faults(payload: dict) -> c.FaultPlan:
    try:
        plan = c.FaultPlan.from_dict(payload)
    except ValueError as err:
        _bad(str(err))
    if plan.slowdown <= 0:
        _bad("slowdown must be positive")
    if not 0 <= plan.error_rate <= 1:
        _bad("error_rate must be between 0 and 1")
    for window in plan.pause_windows_ms:
        if len(window) != 2 or window[0] >= window[1]:
            _bad("each pause window is [start_ms, end_ms] with start < end")
    return plan


def create_app(settings: c.Settings, state: ProviderState | None = None) -> FastAPI:
    state = state or ProviderState(settings)
    timer: dict[str, asyncio.Task | None] = {"task": None}

    def publish_version() -> None:
        try:
            events.client(settings).set(c.CORPUS_VERSION_KEY, state.version)
        except redis.RedisError as err:
            print(f"provider: cannot write {c.CORPUS_VERSION_KEY}: {err}", file=sys.stderr, flush=True)

    async def bump_forever() -> None:
        period_s = c.to_real_ms(settings.corpus_version_every_ms, settings.time_scale) / 1000
        while True:
            await asyncio.sleep(period_s)
            state.version += 1
            publish_version()

    def restart_timer() -> None:
        if timer["task"] is not None:
            timer["task"].cancel()
            timer["task"] = None
        if settings.corpus_version_every_ms > 0:
            timer["task"] = asyncio.get_running_loop().create_task(bump_forever())

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        publish_version()
        restart_timer()
        yield
        if timer["task"] is not None:
            timer["task"].cancel()

    app = FastAPI(title="researchdesk provider", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def _validation_to_400(request, exc):
        return JSONResponse({"detail": "invalid request"}, status_code=400)

    def emit(name: str, req: c.ProviderSearchRequest, **fields) -> None:
        events.emit(settings, c.EventRecord(
            ts_ms=events.now_ms(settings), run_id=req.run_id, client=req.client, service=SERVICE, event=name,
            trace_id=req.trace_id, key=req.key, fields=fields))

    @app.get("/health")
    def health():
        return {"status": "ok", "service": SERVICE, "contract_version": c.CONTRACT_VERSION}

    @app.post("/search")
    async def post_search(payload: dict = Body(...)):
        try:
            req = c.ProviderSearchRequest.from_dict(payload)
        except ValueError as err:
            _bad(str(err))
        if req.client not in {x.value for x in c.Client}:
            _bad(f"unknown client {req.client!r}")
        kinds = state.start_call(req.run_id)  # first, so the count does not wait for anything below
        try:
            for kind in kinds:
                emit(c.EventName.PROVIDER_VIOLATION.value, req, kind=kind)
            started_at = events.now_ms(settings)
            version = state.version  # the corpus as it is when the call starts
            paused = state.pause_wait_sim_ms()
            if paused > 0:
                emit(c.EventName.PROVIDER_FAULT.value, req, fault="pause", wait_ms=round(paused))
                await asyncio.sleep(c.to_real_ms(paused, settings.time_scale) / 1000)
            latency = state.latency_sim_ms()
            await asyncio.sleep(c.to_real_ms(latency, settings.time_scale) / 1000)
            if state.inject_error():
                emit(c.EventName.PROVIDER_FAULT.value, req, fault="error")
                return JSONResponse({"error": "injected_fault"}, status_code=500)
            result = c.ProviderSearchResult(
                key=req.key, paper_ids=state.results(req.key, version), corpus_version=version,
                started_at_ms=started_at, finished_at_ms=events.now_ms(settings))
            emit(c.EventName.PROVIDER_SERVED.value, req, latency_ms=round(latency, 1), corpus_version=version)
            return result.to_dict()
        finally:
            state.finish_call()

    @app.get("/stats")
    def stats(run_id: str | None = None):
        run = run_id or settings.run_id
        n = state.counters(run)
        return c.ProviderStats(run, n.calls, n.overlap_violations, n.pacing_violations, state.version).to_dict()

    @app.post("/faults")
    def post_faults(payload: dict = Body(...)):
        state.set_faults(_parse_faults(payload))
        return state.faults.to_dict()

    @app.post("/reset")
    async def post_reset(payload: dict = Body(...)):
        run_id = payload.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            _bad("run_id is required")
        state.reset(run_id)
        publish_version()
        restart_timer()
        return stats(run_id)

    @app.get("/metrics")
    def metrics():
        lines = ["# TYPE rd_provider_calls_total counter"]
        for run, n in sorted(state.runs.items()):
            lines.append(f'rd_provider_calls_total{{run_id="{run}"}} {n.calls}')
        lines.append("# TYPE rd_provider_violations_total counter")
        for run, n in sorted(state.runs.items()):
            lines.append(f'rd_provider_violations_total{{run_id="{run}",kind="overlap"}} {n.overlap_violations}')
            lines.append(f'rd_provider_violations_total{{run_id="{run}",kind="pacing"}} {n.pacing_violations}')
        return PlainTextResponse("\n".join(lines) + "\n")

    return app


app = create_app(c.Settings.from_env(os.environ))
