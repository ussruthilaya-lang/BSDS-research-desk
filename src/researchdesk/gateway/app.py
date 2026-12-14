"""Gateway service (contract section 5): POST /dispatch, POST /admit, GET /health, GET /metrics.

POST /dispatch holds the HTTP request open until the result or a drop, so a caller's HTTP timeout
must be longer than its deadline (converted to real time).
"""
from __future__ import annotations

import contextlib
import os
import time

import httpx
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse

from researchdesk import contracts as c
from researchdesk.gateway.core import SERVICE, Gateway, Outcome

PROVIDER_TIMEOUT_SIM_MS = 30_000  # a provider call that takes longer than this counts as failed


def provider_send(settings: c.Settings, client: httpx.AsyncClient):
    """The real send: POST the provider's /search. A transport error or a non-200 reply is a failure."""
    timeout_s = c.to_real_ms(PROVIDER_TIMEOUT_SIM_MS, settings.time_scale) / 1000

    async def send(request_id: str, req: c.DispatchRequest) -> Outcome:
        body = c.ProviderSearchRequest(key=req.key, request_id=request_id, client=req.client, run_id=req.run_id,
                                       trace_id=req.trace_id)
        t0 = time.monotonic()
        try:
            reply = await client.post(f"{settings.provider_url}/search", json=body.to_dict(), timeout=timeout_s)
            result = c.ProviderSearchResult.from_dict(reply.json()) if reply.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            result = None
        return Outcome(result, (time.monotonic() - t0) * 1000)

    return send


def _bad(message: str):
    raise HTTPException(400, message)


def create_app(settings: c.Settings, send=None) -> FastAPI:
    holder: dict = {}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        http = httpx.AsyncClient()
        gateway = Gateway(settings, send or provider_send(settings, http))
        gateway.start()
        holder["gateway"] = gateway
        yield
        await gateway.stop()
        await http.aclose()

    app = FastAPI(title="researchdesk gateway", lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def _validation_to_400(request, exc):
        return JSONResponse({"detail": "invalid request"}, status_code=400)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": SERVICE, "contract_version": c.CONTRACT_VERSION}

    @app.post("/dispatch")
    async def post_dispatch(request: Request, payload: dict = Body(...)):
        try:
            req = c.DispatchRequest.from_dict(payload)
        except ValueError as err:
            _bad(str(err))
        if req.client not in {x.value for x in c.Client}:
            _bad(f"unknown client {req.client!r}")
        if not c.valid_user(req.user):
            _bad("user must match [a-z0-9-]{1,32}")
        res = await holder["gateway"].dispatch(req, is_gone=request.is_disconnected)  # a crashed caller: client_gone
        if res.status == "ok":
            code = 200
        else:
            code = 429 if res.reason == c.DropReason.USER_QUOTA.value else 503
        return JSONResponse(res.to_dict(), status_code=code)

    @app.post("/admit")
    async def post_admit(payload: dict = Body(...)):  # on the event loop: admit() edits the backlog ledger the loop also reads
        try:
            req = c.AdmitRequest.from_dict(payload)
        except ValueError as err:
            _bad(str(err))
        if req.n_subagents < 1 or req.k < 1 or req.deadline_ms < 0 or not 0 <= req.expected_hit_rate <= 1:
            _bad("n_subagents and k must be at least 1, deadline_ms not negative, expected_hit_rate in [0, 1]")
        if not c.valid_user(req.user):
            _bad("user must match [a-z0-9-]{1,32}")
        return holder["gateway"].admit(req).to_dict()  # always 200: the answer is in `admitted`

    @app.get("/metrics")
    def metrics():
        g = holder["gateway"]
        lines = ["# TYPE rd_gateway_queue_depth gauge", f'rd_gateway_queue_depth{{run_id="{g.last_run_id}"}} {len(g.queue)}',
                 "# TYPE rd_gateway_calls_total counter"]
        lines += [f'rd_gateway_calls_total{{run_id="{run}"}} {n}' for run, n in sorted(g.calls.items())]
        lines.append("# TYPE rd_gateway_retries_total counter")
        lines += [f'rd_gateway_retries_total{{run_id="{run}"}} {n}' for run, n in sorted(g.retries.items())]
        lines.append("# TYPE rd_admission_total counter")
        lines += [f'rd_admission_total{{run_id="{run}",decision="{decision}"}} {n}'
                  for (run, decision), n in sorted(g.admissions.items())]
        lines.append("# TYPE rd_gateway_drops_total counter")
        lines += [f'rd_gateway_drops_total{{run_id="{run}",reason="{reason}"}} {n}'
                  for (run, reason), n in sorted(g.drops.items())]
        return PlainTextResponse("\n".join(lines) + "\n")

    return app


app = create_app(c.Settings.from_env(os.environ))
