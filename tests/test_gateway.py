"""Gateway service, first part (task T5, contract section 5): dispatcher loop, pacing, bounded queue,
deadline drop, request ids."""
import asyncio
import time

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

from researchdesk import contracts as c
from researchdesk.gateway.app import create_app, provider_send
from researchdesk.gateway.core import Gateway, Outcome, nearest_rank_p95
from researchdesk.metrics import events
from researchdesk.simulator.app import create_app as create_provider

# time_scale 0.01: provider latency 1000 sim ms = 10 ms real; the pacing gap 3000 sim ms = 30 ms (+5 safety)
SCALE = 0.01
S = c.Settings(time_scale=SCALE, run_id="t")


@pytest.fixture(autouse=True)
def r(monkeypatch):
    client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(events, "_redis", lambda settings: client)
    return client


def req(key="raft", deadline_ms=60_000, user="anon", job_id="j1", **kw):
    base = dict(key=key, deadline_ms=deadline_ms, client="test", run_id="t", trace_id="tr", job_id=job_id, user=user)
    return c.DispatchRequest(**{**base, **kw})


class FakeProvider:
    """A stand-in provider: records every call start and how many were in flight."""

    def __init__(self, latency_sim_ms=1000, fail=False, hold: asyncio.Event | None = None, late_first_ms=0):
        self.latency_sim_ms, self.fail, self.hold, self.late_first_ms = latency_sim_ms, fail, hold, late_first_ms
        self.starts, self.ids, self.in_flight, self.max_in_flight = [], [], 0, 0

    async def __call__(self, request_id, r_):
        if self.late_first_ms and not self.starts:  # the first request takes a while to reach the provider
            await asyncio.sleep(self.late_first_ms / 1000)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.starts.append(time.monotonic() * 1000)
        self.ids.append(request_id)
        if self.hold is not None:
            await self.hold.wait()
        await asyncio.sleep(self.latency_sim_ms * SCALE / 1000)
        self.in_flight -= 1
        real = int(self.latency_sim_ms * SCALE)
        if self.fail:
            return Outcome(None, real)
        return Outcome(c.ProviderSearchResult(r_.key, [1, 2, 3], 0, 0, real), real)


def run(coro_fn, settings=S, provider=None):
    """Start a gateway on a fake provider, run `coro_fn(gateway, provider)`, stop it."""
    provider = provider or FakeProvider()

    async def go():
        gw = Gateway(settings, provider)
        gw.start()
        try:
            return await coro_fn(gw, provider)
        finally:
            await gw.stop()

    return asyncio.run(go())


def test_one_search_returns_ok_with_the_provider_result_and_request_id():
    async def go(gw, p):
        return await gw.dispatch(req())

    res, = [run(go)]
    assert res.status == "ok" and res.paper_ids == [1, 2, 3] and res.reason is None
    assert res.provider_ms == pytest.approx(1000, rel=0.01)
    assert res.corpus_version == 0 and res.request_id and len(res.request_id) >= 8


def test_the_returned_request_id_is_the_one_the_provider_saw_and_each_call_has_its_own():
    async def go(gw, p):
        out = await asyncio.gather(*[gw.dispatch(req(key=f"q{i}")) for i in range(3)])
        return out, p

    out, p = run(go)
    assert sorted(r_.request_id for r_ in out) == sorted(p.ids)
    assert len(set(p.ids)) == 3


def test_call_starts_are_at_least_the_pacing_gap_apart_with_one_in_flight():
    async def go(gw, p):
        await asyncio.gather(*[gw.dispatch(req(key=f"q{i}")) for i in range(6)])
        return p

    p = run(go)
    gaps = [b - a for a, b in zip(p.starts, p.starts[1:])]
    assert len(gaps) == 5 and min(gaps) >= 30  # 3000 sim ms x 0.01
    assert p.max_in_flight == 1


def test_a_slow_first_request_cannot_make_two_provider_starts_closer_than_the_gap():
    p = FakeProvider(late_first_ms=15)  # arrives 15 ms late; the gap is 30 ms (+5 safety), so a send-time gap gives 20

    async def go(gw, p):
        await asyncio.gather(*[gw.dispatch(req(key=f"q{i}")) for i in range(3)])
        return p

    p = run(go, provider=p)
    gaps = [b - a for a, b in zip(p.starts, p.starts[1:])]
    assert min(gaps) >= 30


def test_a_burst_of_20_against_the_real_provider_leaves_zero_violations():
    provider_app = create_provider(S)

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=provider_app), base_url="http://provider") as http:
            s = c.Settings(time_scale=SCALE, run_id="t", provider_url="http://provider")
            gw = Gateway(s, provider_send(s, http))
            gw.start()
            try:
                out = await asyncio.gather(*[gw.dispatch(req(key=f"q{i}", deadline_ms=600_000)) for i in range(20)])
            finally:
                await gw.stop()
            stats = (await http.get("/stats", params={"run_id": "t"})).json()
            return out, stats

    out, stats = asyncio.run(go())
    assert all(o.status == "ok" for o in out)
    assert stats["calls"] == 20 and stats["pacing_violations"] == 0 and stats["overlap_violations"] == 0


def test_a_request_that_cannot_meet_its_deadline_is_dropped_without_a_provider_call():
    async def go(gw, p):
        res = await gw.dispatch(req(deadline_ms=500))  # p95 estimate is 1000 sim ms until there is a sample
        return res, p

    res, p = run(go)
    assert (res.status, res.reason, res.request_id) == ("dropped", "deadline_unmeetable", None)
    assert p.starts == []


def test_a_dropped_deadline_request_does_not_use_a_pacing_slot():
    async def go(gw, p):
        doomed = await gw.dispatch(req(key="doomed", deadline_ms=10))
        t0 = time.monotonic() * 1000
        good = await gw.dispatch(req(key="good"))
        return doomed, good, p, t0

    doomed, good, p, t0 = run(go)
    assert doomed.status == "dropped" and good.status == "ok"
    assert p.starts[0] - t0 < 15  # sent at once; a used slot would have held it back 35 ms
    assert len(p.starts) == 1


def test_the_p95_estimate_is_learned_from_provider_latencies():
    slow = FakeProvider(latency_sim_ms=2000)

    async def go(gw, p):
        await gw.dispatch(req(key="a"))  # one 2000 ms sample: p95 becomes 2000
        assert gw.p95_sim_ms() == pytest.approx(2000, rel=0.02)
        return await gw.dispatch(req(key="b", deadline_ms=1500))

    res = run(go, provider=slow)
    assert res.reason == "deadline_unmeetable"
    assert len(slow.starts) == 1  # the second request never reached the provider


def test_nearest_rank_p95():
    assert nearest_rank_p95(list(range(1, 101))) == 95
    assert nearest_rank_p95(list(range(1, 11))) == 10
    assert nearest_rank_p95([7.0]) == 7.0
    assert nearest_rank_p95([5, 1, 3]) == 5


def test_p95_uses_the_setting_before_the_first_sample_and_only_the_last_100():
    gw = Gateway(c.Settings(provider_latency_ms=1234), FakeProvider())
    assert gw.p95_sim_ms() == 1234
    for v in [9999.0] * 10 + [100.0] * 100:  # the ten large values fall out of the window
        gw._latencies.append(v)
    assert gw.p95_sim_ms() == 100.0


def test_a_full_queue_drops_with_queue_full():
    hold = asyncio.Event()
    p = FakeProvider(hold=hold)

    async def go(gw, p):
        first = asyncio.create_task(gw.dispatch(req(key="in-flight")))
        await asyncio.sleep(0.02)  # it is now in flight, held
        queued = [asyncio.create_task(gw.dispatch(req(key=f"q{i}"))) for i in range(2)]
        await asyncio.sleep(0.01)
        overflow = await gw.dispatch(req(key="overflow"))
        hold.set()
        done = await asyncio.gather(first, *queued)
        return overflow, done

    overflow, done = run(go, settings=c.Settings(time_scale=SCALE, run_id="t", queue_max=2), provider=p)
    assert (overflow.status, overflow.reason, overflow.request_id) == ("dropped", "queue_full", None)
    assert all(d.status == "ok" for d in done)
    assert len(p.starts) == 3  # the dropped one never reached the provider


def test_a_caller_that_gives_up_while_queued_costs_no_provider_call():
    hold = asyncio.Event()
    p = FakeProvider(hold=hold)

    async def go(gw, p):
        first = asyncio.create_task(gw.dispatch(req(key="in-flight")))
        await asyncio.sleep(0.02)
        gone = asyncio.create_task(gw.dispatch(req(key="gone")))
        await asyncio.sleep(0.01)
        gone.cancel()
        hold.set()
        await first
        await asyncio.sleep(0.1)  # time for the loop to reach the cancelled request

    run(go, provider=p)
    assert len(p.starts) == 1


def test_a_provider_failure_drops_with_provider_error_for_now():
    async def go(gw, p):
        return await gw.dispatch(req())

    res = run(go, provider=FakeProvider(fail=True))
    assert (res.status, res.reason, res.request_id) == ("dropped", "provider_error", None)


def test_events_queued_sent_and_dropped(r):
    async def go(gw, p):
        await gw.dispatch(req(key="ok"))
        await gw.dispatch(req(key="late", deadline_ms=5))

    run(go)
    evs = [c.EventRecord.from_json(f[c.EVENT_FIELD]) for _i, f in r.xrange(c.EVENT_STREAM)]
    names = [e.event for e in evs]
    assert names.count("gateway.queued") == 2 and names.count("gateway.sent") == 1
    sent = next(e for e in evs if e.event == "gateway.sent")
    assert "queue_wait_ms" in sent.fields and sent.service == "gateway" and sent.trace_id == "tr"
    dropped = next(e for e in evs if e.event == "gateway.dropped")
    assert dropped.fields["reason"] == "deadline_unmeetable"
    assert next(e for e in evs if e.event == "gateway.queued").fields["depth"] == 1


# ----------------------------------------------------------------- HTTP ---


def test_http_health_dispatch_drop_codes_and_metrics():
    with TestClient(create_app(S, send=FakeProvider())) as client:
        assert client.get("/health").json() == {"status": "ok", "service": "gateway", "contract_version": "1"}
        ok = client.post("/dispatch", json=req().to_dict())
        assert ok.status_code == 200 and c.DispatchResult.from_dict(ok.json()).status == "ok"
        late = client.post("/dispatch", json=req(deadline_ms=5).to_dict())
        assert late.status_code == 503 and late.json()["reason"] == "deadline_unmeetable"
        text = client.get("/metrics").text
    assert 'rd_gateway_calls_total{run_id="t"} 1' in text
    assert 'rd_gateway_drops_total{run_id="t",reason="deadline_unmeetable"} 1' in text
    assert "rd_gateway_queue_depth" in text


def test_http_bad_requests_get_400():
    with TestClient(create_app(S, send=FakeProvider())) as client:
        assert client.post("/dispatch", json={"key": "x"}).status_code == 400
        assert client.post("/dispatch", json=req(client="nobody").to_dict()).status_code == 400
        assert client.post("/dispatch", json=req(user="Bad User!").to_dict()).status_code == 400
        assert client.post("/dispatch", content="not json").status_code == 400
