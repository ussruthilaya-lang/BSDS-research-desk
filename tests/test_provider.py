"""Provider simulator service (task T4, contract section 4)."""
import asyncio
import statistics
import time

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

from researchdesk import contracts as c
from researchdesk.metrics import events
from researchdesk.simulator.app import create_app
from sim import make_corpus, search

# time_scale 0.01: a 1000 ms latency sleeps 10 ms and the 3000 ms pacing gap is 30 ms, so tests are fast
FAST = dict(time_scale=0.01, run_id="t")


@pytest.fixture
def r(monkeypatch):
    client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(events, "_redis", lambda settings: client)
    return client


def body(key="raft", request_id="r1", run_id="t", client="test"):
    return {"key": key, "request_id": request_id, "client": client, "run_id": run_id, "trace_id": "tr"}


def served_events(r):
    out = []
    for _id, f in r.xrange(c.EVENT_STREAM):
        out.append(c.EventRecord.from_json(f[c.EVENT_FIELD]))
    return out


def test_health(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        assert client.get("/health").json() == {"status": "ok", "service": "provider", "contract_version": "1"}


def test_search_matches_the_prototype_ranking_at_version_zero(r):
    s = c.Settings(**FAST)
    with TestClient(create_app(s)) as client:
        res = client.post("/search", json=body("raft consensus")).json()
    parsed = c.ProviderSearchResult.from_dict(res)
    assert parsed.paper_ids == list(search(make_corpus(s.corpus_size), "raft consensus"))
    assert parsed.corpus_version == 0
    assert parsed.finished_at_ms >= parsed.started_at_ms


def test_two_back_to_back_calls_count_one_pacing_violation(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        client.post("/search", json=body(request_id="a"))
        client.post("/search", json=body(request_id="b"))  # starts ~10 ms after the first, gap needed 30 ms
        stats = c.ProviderStats.from_dict(client.get("/stats", params={"run_id": "t"}).json())
    assert (stats.calls, stats.pacing_violations, stats.overlap_violations) == (2, 1, 0)
    kinds = [e.fields["kind"] for e in served_events(r) if e.event == "provider.violation"]
    assert kinds == ["pacing"]


def test_calls_spaced_by_the_pacing_gap_count_no_violation(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        for i in range(3):
            client.post("/search", json=body(request_id=str(i)))
            time.sleep(0.04)  # 10 ms latency + 40 ms > the 30 ms gap
        stats = client.get("/stats", params={"run_id": "t"}).json()
    assert stats["calls"] == 3 and stats["pacing_violations"] == 0 and stats["overlap_violations"] == 0


def test_two_overlapping_calls_count_an_overlap_violation(r):
    app = create_app(c.Settings(**FAST))

    async def go():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://p") as client:
            await asyncio.gather(client.post("/search", json=body(request_id="a")),
                                 client.post("/search", json=body(request_id="b")))
            return (await client.get("/stats", params={"run_id": "t"})).json()

    stats = asyncio.run(go())
    assert stats["overlap_violations"] == 1 and stats["calls"] == 2


def _median_latency_ms(client, n=10):
    out = []
    for i in range(n):
        t0 = time.perf_counter()
        client.post("/search", json=body(request_id=str(i)))
        out.append((time.perf_counter() - t0) * 1000)
    return statistics.median(out)


def test_slowdown_two_at_least_1_8_times_the_median_latency(r):
    s = c.Settings(time_scale=0.05, run_id="t")  # 50 ms per call, so the 2x gap beats timer noise
    with TestClient(create_app(s)) as client:
        base = _median_latency_ms(client)
        client.post("/faults", json={"slowdown": 2.0})
        slow = _median_latency_ms(client)
        client.post("/faults", json={})  # {} clears the plan
        cleared = _median_latency_ms(client)
    assert slow >= 1.8 * base
    assert cleared < 1.3 * base


def test_jitter_is_seeded_and_stays_in_the_band(r):
    from researchdesk.simulator.core import ProviderState
    s = c.Settings(provider_latency_jitter=0.5, seed=7)
    a, b = ProviderState(s), ProviderState(s)
    first = [a.latency_sim_ms() for _ in range(20)]
    assert first == [b.latency_sim_ms() for _ in range(20)]
    assert all(500 <= x <= 1500 for x in first)
    assert first != [ProviderState(c.Settings(provider_latency_jitter=0.5, seed=8)).latency_sim_ms() for _ in range(20)]


def test_error_rate_one_returns_500_injected_fault_and_still_counts_the_call(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        client.post("/faults", json={"error_rate": 1.0})
        res = client.post("/search", json=body())
        stats = client.get("/stats", params={"run_id": "t"}).json()
    assert res.status_code == 500 and res.json() == {"error": "injected_fault"}
    assert stats["calls"] == 1
    assert [e.fields["fault"] for e in served_events(r) if e.event == "provider.fault"] == ["error"]


def test_a_pause_window_holds_a_call_until_the_window_ends(r):
    s = c.Settings(time_scale=0.05, run_id="t")
    with TestClient(create_app(s)) as client:
        client.post("/faults", json={"pause_windows_ms": [[0, 2000]]})  # 100 ms real
        t0 = time.perf_counter()
        client.post("/search", json=body())
        waited = (time.perf_counter() - t0) * 1000
    assert waited >= 100  # the pause (about 100 ms) plus the 50 ms latency


def test_reset_zeroes_that_runs_counters_only(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        client.post("/search", json=body(run_id="a"))
        client.post("/search", json=body(run_id="b"))
        assert client.post("/reset", json={"run_id": "a"}).json()["calls"] == 0
        assert client.get("/stats", params={"run_id": "a"}).json()["calls"] == 0
        assert client.get("/stats", params={"run_id": "b"}).json()["calls"] == 1


def test_reset_forgets_the_last_start_so_the_next_run_starts_clean(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        client.post("/search", json=body(run_id="a"))
        client.post("/reset", json={"run_id": "b"})
        client.post("/search", json=body(run_id="b"))  # right after the other run's call
        assert client.get("/stats", params={"run_id": "b"}).json()["pacing_violations"] == 0


def test_corpus_version_is_written_at_start_up(r):
    with TestClient(create_app(c.Settings(**FAST))):
        assert r.get(c.CORPUS_VERSION_KEY) == "0"


def test_corpus_version_rises_on_schedule_with_no_calls_sent(r):
    s = c.Settings(time_scale=0.01, corpus_version_every_ms=1000, run_id="t")  # a bump every 10 ms real
    with TestClient(create_app(s)) as client:
        deadline = time.time() + 3
        while int(r.get(c.CORPUS_VERSION_KEY)) < 3 and time.time() < deadline:
            time.sleep(0.01)
        assert int(r.get(c.CORPUS_VERSION_KEY)) >= 3
        assert client.get("/stats", params={"run_id": "t"}).json()["calls"] == 0


def test_results_change_after_a_bump_and_carry_the_version(r):
    s = c.Settings(time_scale=0.01, corpus_version_every_ms=1000, run_id="t")
    with TestClient(create_app(s)) as client:
        time.sleep(0.1)  # several bumps
        res = c.ProviderSearchResult.from_dict(client.post("/search", json=body("raft")).json())
    assert res.corpus_version >= 1
    assert res.paper_ids == list(search(make_corpus(s.corpus_size), "raft", version=res.corpus_version))
    assert res.paper_ids != list(search(make_corpus(s.corpus_size), "raft", version=0))


def test_reset_returns_the_version_to_zero_and_rewrites_the_key(r):
    from researchdesk.simulator.core import ProviderState
    s = c.Settings(**FAST)
    state = ProviderState(s)
    state.version = 5  # as if five bumps had happened
    with TestClient(create_app(s, state)) as client:
        assert r.get(c.CORPUS_VERSION_KEY) == "5"  # written at start-up
        assert client.post("/reset", json={"run_id": "t"}).json()["corpus_version"] == 0
        assert r.get(c.CORPUS_VERSION_KEY) == "0"  # rewritten on reset


def test_without_bumps_the_version_stays_zero(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        time.sleep(0.05)
        assert client.get("/stats").json()["corpus_version"] == 0


def test_served_event_carries_latency_and_version(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        client.post("/search", json=body(client="harness"))
    ev = [e for e in served_events(r) if e.event == "provider.served"]
    assert len(ev) == 1 and ev[0].client == "harness" and ev[0].service == "provider"
    assert ev[0].fields["latency_ms"] == 1000 and ev[0].fields["corpus_version"] == 0


def test_bad_requests_get_400(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        assert client.post("/search", json={"key": "x"}).status_code == 400
        assert client.post("/search", json=body(client="nobody")).status_code == 400
        assert client.post("/faults", json={"slowdown": 0}).status_code == 400
        assert client.post("/faults", json={"error_rate": 2}).status_code == 400
        assert client.post("/faults", json={"pause_windows_ms": [[5, 1]]}).status_code == 400
        assert client.post("/reset", json={}).status_code == 400
        assert client.post("/search", content="not json").status_code == 400


def test_metrics_text_has_the_provider_counters(r):
    with TestClient(create_app(c.Settings(**FAST))) as client:
        client.post("/search", json=body())
        text = client.get("/metrics").text
    assert 'rd_provider_calls_total{run_id="t"} 1' in text
    assert 'rd_provider_violations_total{run_id="t",kind="pacing"} 0' in text
