"""The service runner (task S7): search_once (cache, in-flight merge, staleness), run_subagent
(checkpoints, resume) and resume_step, against fakeredis and a fake gateway.

time_scale is 0.1, so a simulated second is 100 real ms and the tests stay quick. Threads stand in for
workers; the merge tests need a real second caller waiting on the first.
"""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import fakeredis
import pytest

from researchdesk import contracts as c
from researchdesk.metrics import events
from researchdesk.workflow import runner


@pytest.fixture
def r(monkeypatch):
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(events, "_redis", lambda settings: redis_client)
    return redis_client


def settings(**overrides):
    args = dict(run_id="r1", time_scale=0.1, think_ms=0, reuse_mode="cache_merge", inflight_lease_ms=15_000,
                cache_ttl_ms=600_000)
    args.update(overrides)
    return c.Settings(**args)


class FakeGateway:
    """Stands in for POST /dispatch: records every request, answers after `delay_s`, scripted by `script`."""

    def __init__(self, delay_s=0.0, script=None):
        self.delay_s, self.script, self.calls = delay_s, list(script or []), []
        self._lock = threading.Lock()

    def __call__(self, s, req):
        with self._lock:
            self.calls.append(req)
            n = len(self.calls)
            scripted = self.script.pop(0) if self.script else None
        time.sleep(self.delay_s)
        if scripted is not None:
            return scripted(req) if callable(scripted) else scripted
        return c.DispatchResult("ok", req.key, [n], 0.0, 1.0, 0, request_id=f"p{n}")


def dropped(reason="queue_full"):
    return c.DispatchResult("dropped", "", [], 0.0, 0.0, reason=reason)


def search(s, query="raft", deadline_ms=60_000, gw=None, trace_id="t1", **kw):
    """One search. Concurrent callers pass different trace ids, as POST /search does (a waiter's id is api:{trace_id})."""
    kw.setdefault("user", "alice")
    return runner.search_once(s, query, deadline_ms, "test", "r1", trace_id, dispatch=gw, **kw)


def events_named(r, name):
    out = []
    for _id, fields in r.xrange(c.EVENT_STREAM):
        record = c.EventRecord.from_json(fields[c.EVENT_FIELD])
        if record.event == name:
            out.append(record)
    return out


def counters(r, run_id="r1"):
    return r.hgetall(c.metrics_key(run_id))


# ----------------------------------------------------------- one search ------


def test_a_miss_dispatches_once_and_fills_the_cache_with_the_request_id(r):
    gw = FakeGateway()
    result = search(settings(), gw=gw)
    assert (result.status, result.source, result.key, result.paper_ids) == ("ok", "provider", "raft", [1])
    assert len(gw.calls) == 1
    entry = json.loads(r.get(c.cache_key("raft")))
    assert entry == {"paper_ids": [1], "corpus_version": 0, "request_id": "p1"}
    assert r.pttl(c.cache_key("raft")) > 0  # the entry has a lifetime
    assert not r.exists(c.inflight_key("raft")) and not r.exists(c.waiters_key("raft"))  # claim released


def test_the_query_key_is_used_not_the_raw_text(r):
    gw = FakeGateway()
    search(settings(), "Distributed  Caching!", gw=gw)
    assert gw.calls[0].key == "caching distributed"
    again = search(settings(), "caching distributed", gw=gw)
    assert again.source == "cache" and len(gw.calls) == 1


def test_the_dispatch_carries_user_client_run_trace_job_and_a_remaining_time_deadline(r):
    gw = FakeGateway()
    search(settings(), deadline_ms=60_000, gw=gw, job_id="j1", subagent_id=2, user="bob")
    req = gw.calls[0]
    assert (req.user, req.client, req.run_id, req.trace_id, req.job_id, req.subagent_id) == ("bob", "test", "r1", "t1", "j1", 2)
    assert 55_000 <= req.deadline_ms <= 60_000  # remaining simulated ms, a little less than it started with


def test_a_second_search_is_a_cache_hit_with_no_dispatch(r):
    gw = FakeGateway()
    search(settings(), gw=gw)
    hit = search(settings(), gw=gw)
    assert (hit.status, hit.source, hit.paper_ids) == ("ok", "cache", [1])
    assert len(gw.calls) == 1
    assert len(events_named(r, "search.cache_hit")) == 1


def test_the_cache_entry_expires_after_its_lifetime(r):
    gw = FakeGateway()
    s = settings(cache_ttl_ms=300)  # 30 real ms
    search(s, gw=gw)
    time.sleep(0.08)
    assert search(s, gw=gw).source == "provider"
    assert len(gw.calls) == 2


def test_reuse_mode_none_neither_reads_nor_writes_the_cache(r):
    gw = FakeGateway()
    s = settings(reuse_mode="none")
    search(s, gw=gw)
    search(s, gw=gw)
    assert len(gw.calls) == 2 and not r.exists(c.cache_key("raft"))


def test_reuse_mode_cache_caches_but_does_not_merge(r):
    gw = FakeGateway(delay_s=0.15)
    s = settings(reuse_mode="cache")
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(lambda i: search(s, gw=gw, trace_id=f"t{i}"), range(3)))
    assert len(gw.calls) == 3  # simultaneous identical searches each call the provider
    assert all(x.source == "provider" for x in results)
    assert search(s, gw=gw).source == "cache"


def test_search_events_and_counters_are_written_by_search_once(r):
    gw = FakeGateway()
    search(settings(), gw=gw, job_id="j1", subagent_id=0, step=2, user="alice")
    search(settings(), gw=gw, job_id="j1", subagent_id=0, step=3, user="alice")
    names = [c.EventRecord.from_json(f[c.EVENT_FIELD]).event for _, f in r.xrange(c.EVENT_STREAM)]
    assert names == ["search.claimed", "search.done", "search.cache_hit", "search.done"]
    done = events_named(r, "search.done")
    assert done[0].fields["source"] == "provider" and done[1].fields["source"] == "cache"
    assert (done[0].user, done[0].job_id, done[0].subagent_id, done[0].step, done[0].key) == ("alice", "j1", 0, 2, "raft")
    assert counters(r) == {'rd_searches_total{source="provider"}': "1", 'rd_searches_total{source="cache"}': "1"}


# ------------------------------------------------------------- merging -------


def start_claimant(pool, r, s, gw, query="raft", **kw):
    """Start one search and wait until it holds the claim, so the next callers really do wait."""
    future = pool.submit(search, s, query, gw=gw, **kw)
    for _ in range(200):
        if r.exists(c.inflight_key(c.query_key(query))):
            return future
        time.sleep(0.005)
    raise AssertionError("the claimant never took the claim")


def test_five_simultaneous_searches_for_one_key_cause_exactly_one_provider_call(r):
    gw = FakeGateway(delay_s=0.3)
    s = settings()
    with ThreadPoolExecutor(5) as pool:
        first = start_claimant(pool, r, s, gw, trace_id="t0")
        others = [pool.submit(search, s, gw=gw, trace_id=f"t{i}") for i in range(1, 5)]
        results = [first.result()] + [f.result() for f in others]
    assert len(gw.calls) == 1
    assert [x.status for x in results] == ["ok"] * 5
    assert all(x.paper_ids == [1] for x in results)
    sources = sorted(x.source for x in results)
    assert sources[-1] == "provider" and sources.count("merged") + sources.count("cache") == 4
    assert counters(r)['rd_merge_waiters_total'] == "4"
    assert not r.exists(c.inflight_key("raft")) and not r.exists(c.waiters_key("raft"))


def test_the_shared_call_carries_the_latest_deadline_among_the_waiters(r):
    gw = FakeGateway()
    s = settings()
    later = events.now_ms(s) + 5_000  # real ms from now: a waiter that is already registered, with a later deadline
    r.zadd(c.waiters_key("raft"), {"other-waiter": later})
    search(s, deadline_ms=1_000, gw=gw)  # the claimant's own deadline is 100 real ms from now
    assert gw.calls[0].deadline_ms > 40_000  # about 5 real seconds = 50 000 simulated ms, not its own 1 000


def test_the_first_asker_giving_up_does_not_cancel_the_call_for_a_later_waiter(r):
    gw = FakeGateway(delay_s=0.4)
    s = settings()
    with ThreadPoolExecutor(2) as pool:
        # a waiter with a short deadline joins an in-flight call: it gives up, the call carries on
        first = start_claimant(pool, r, s, gw, deadline_ms=60_000, trace_id="t0")
        impatient = pool.submit(search, s, gw=gw, deadline_ms=300, trace_id="t1")  # 30 real ms
        gave_up = impatient.result()
        completed = first.result()
    assert (gave_up.status, gave_up.reason) == ("dropped", "deadline_unmeetable")
    assert completed.status == "ok" and len(gw.calls) == 1
    assert r.exists(c.cache_key("raft"))  # the call still filled the cache for everyone else


def test_a_dropped_call_is_retried_by_a_waiter_whose_deadline_is_still_ahead(r):
    gw = FakeGateway(delay_s=0.15, script=[dropped("queue_full")])
    s = settings()
    with ThreadPoolExecutor(2) as pool:
        first = start_claimant(pool, r, s, gw, trace_id="t0")
        patient = pool.submit(search, s, gw=gw, trace_id="t1")
        results = (first.result(), patient.result())
    assert (results[0].status, results[0].reason) == ("dropped", "queue_full")
    assert results[1].status == "ok" and results[1].source == "provider"
    assert len(gw.calls) == 2  # the waiter claimed again, which costs one more provider call


def test_a_waiter_takes_over_when_the_claimant_dies_and_its_claim_expires(r):
    gw = FakeGateway()
    s = settings()
    r.set(c.inflight_key("raft"), "dead-worker:1", px=60)  # a claimant that crashed: nobody renews this
    result = search(s, gw=gw)
    assert result.status == "ok" and result.source == "provider" and len(gw.calls) == 1


def test_the_claimant_renews_its_claim_while_the_dispatch_is_open(r):
    seen = []

    def slow(s, req):
        time.sleep(0.4)  # longer than the 150 real ms lease: only renewal keeps the claim alive
        seen.append(bool(r.exists(c.inflight_key("raft"))))
        return c.DispatchResult("ok", req.key, [1], 0.0, 1.0, 0, request_id="p1")

    # 150 real ms lease, renewed every 50 ms: a 100 ms thread stall on a busy Windows laptop cannot lapse it
    search(settings(inflight_lease_ms=1_500), gw=slow)
    assert seen == [True]


def test_a_dispatch_that_raises_releases_the_claim_and_reports_a_provider_error(r):
    def broken(s, req):
        raise RuntimeError("gateway unreachable")

    result = search(settings(), gw=broken)
    assert (result.status, result.reason) == ("dropped", "provider_error")
    assert not r.exists(c.inflight_key("raft"))


# ------------------------------------------------------------ staleness ------


def test_a_cache_hit_from_an_older_corpus_version_is_served_and_counted_as_stale(r):
    s = settings()
    r.set(c.CORPUS_VERSION_KEY, 2)
    r.set(c.cache_key("raft"), json.dumps({"paper_ids": [9], "corpus_version": 1, "request_id": "old"}))
    gw = FakeGateway()
    result = search(s, gw=gw)
    assert (result.source, result.paper_ids, result.corpus_version) == ("cache", [9], 1)  # served, not refetched
    assert len(gw.calls) == 0
    (stale,) = events_named(r, "search.stale")
    assert stale.fields == {"cached_version": 1, "current_version": 2}
    assert counters(r)["rd_stale_answers_total"] == "1"


def test_a_current_cache_hit_is_not_stale(r):
    r.set(c.CORPUS_VERSION_KEY, 1)
    r.set(c.cache_key("raft"), json.dumps({"paper_ids": [9], "corpus_version": 1, "request_id": "ok"}))
    search(settings(), gw=FakeGateway())
    assert events_named(r, "search.stale") == [] and "rd_stale_answers_total" not in counters(r)


# ------------------------------------------------------------ run_subagent ----


def task(r, queries=("a one", "b two", "c three"), **overrides):
    fields = dict(job_id="j1", subagent_id="0", queries=json.dumps(list(queries)), trace_id="j1", client="test",
                  user="alice", run_id="r1", attempt="0", deadline_at_ms=str(events.now_ms(settings()) + 600_000))
    fields.update(overrides)
    return fields


def run(s, t, gw, worker="w1"):
    return runner.run_subagent(s, t, worker, dispatch=gw)


def test_run_subagent_searches_in_order_checkpoints_each_step_and_finishes(r):
    gw = FakeGateway()
    assert run(settings(), task(r), gw) == "done"
    assert [req.key for req in gw.calls] == ["a one", "b two", "c three"]
    for step in range(3):
        ckpt = json.loads(r.get(c.checkpoint_key("j1", 0, step)))
        assert ckpt == {"paper_ids": [step + 1], "corpus_version": 0, "source": "provider", "stale": False,
                        "request_id": f"p{step + 1}"}
    sub = r.hgetall(c.subagent_key("j1", 0))
    assert (sub["status"], sub["steps_done"], sub["worker_id"]) == ("done", "3", "w1")
    assert sub.get("stale_steps", "0") == "0"


def test_step_done_events_carry_the_source_and_the_request_id_and_the_task_done_event_follows(r):
    run(settings(), task(r), FakeGateway())
    steps = events_named(r, "task.step_done")
    assert [e.fields["request_id"] for e in steps] == ["p1", "p2", "p3"]
    assert all(e.fields["source"] == "provider" and e.user == "alice" and e.job_id == "j1" for e in steps)
    assert [e.step for e in steps] == [0, 1, 2]
    (done,) = events_named(r, "task.done")
    assert done.fields["steps"] == 3 and done.subagent_id == 0


def test_resume_step_is_the_first_step_without_a_checkpoint(r):
    s = settings()
    assert runner.resume_step(s, "j1", 0) == 0
    r.set(c.checkpoint_key("j1", 0, 0), "{}")
    r.set(c.checkpoint_key("j1", 0, 1), "{}")
    assert runner.resume_step(s, "j1", 0) == 2
    assert runner.resume_step(s, "j1", 1) == 0  # another subagent of the job is unaffected


def test_a_task_that_crashed_part_way_resumes_after_its_last_checkpoint(r):
    s, gw = settings(), FakeGateway()
    r.set(c.checkpoint_key("j1", 0, 0), json.dumps({"paper_ids": [7], "corpus_version": 0, "source": "provider",
                                                    "stale": False, "request_id": "old"}))
    assert run(s, task(r), gw) == "done"
    assert [req.key for req in gw.calls] == ["b two", "c three"]  # step 0 is not searched again
    assert json.loads(r.get(c.checkpoint_key("j1", 0, 0)))["paper_ids"] == [7]  # first write wins
    assert r.hget(c.subagent_key("j1", 0), "steps_done") == "3"


def test_rerunning_a_finished_task_makes_no_provider_call(r):
    s, gw = settings(), FakeGateway()
    t = task(r)
    assert run(s, t, gw) == "done"
    before = len(gw.calls)
    assert run(s, t, gw, worker="w2") == "done"
    assert len(gw.calls) == before  # every step already has a checkpoint
    assert r.hget(c.subagent_key("j1", 0), "status") == "done"


def test_a_checkpoint_is_never_overwritten(r):
    s = settings()
    first = {"paper_ids": [1], "corpus_version": 0, "source": "provider", "stale": False, "request_id": "keep"}
    r.set(c.checkpoint_key("j1", 0, 1), json.dumps(first))
    r.set(c.checkpoint_key("j1", 0, 0), json.dumps(first))
    run(s, task(r, queries=("a", "b")), FakeGateway())  # both steps already done
    assert json.loads(r.get(c.checkpoint_key("j1", 0, 1)))["request_id"] == "keep"


def test_a_dropped_search_fails_the_subagent_and_says_why(r):
    gw = FakeGateway(script=[None, dropped("queue_full")])
    assert run(settings(), task(r), gw) == "failed"
    assert r.hget(c.subagent_key("j1", 0), "status") == "failed"
    assert r.hget(c.subagent_key("j1", 0), "reason") == "queue_full"  # the lead tells expired from failed by this
    assert r.exists(c.checkpoint_key("j1", 0, 0)) and not r.exists(c.checkpoint_key("j1", 0, 1))
    (failed,) = events_named(r, "task.failed")
    assert failed.fields["reason"] == "queue_full" and failed.step == 1


def test_a_task_whose_deadline_has_passed_fails_without_a_dispatch(r):
    gw = FakeGateway()
    t = task(r, deadline_at_ms=str(events.now_ms(settings()) - 1))
    assert run(settings(), t, gw) == "failed"
    assert gw.calls == []
    assert events_named(r, "task.failed")[0].fields["reason"] == "deadline_unmeetable"
    assert r.hget(c.subagent_key("j1", 0), "reason") == "deadline_unmeetable"


def test_the_remaining_deadline_shrinks_from_step_to_step(r):
    gw = FakeGateway(delay_s=0.1)
    run(settings(), task(r, queries=("a", "b")), gw)
    first, second = (req.deadline_ms for req in gw.calls)
    assert second < first  # 0.1 real s is 1 000 simulated ms at this scale


def test_stale_answers_are_counted_in_the_subagent_hash_and_the_checkpoint(r):
    r.set(c.CORPUS_VERSION_KEY, 3)
    r.set(c.cache_key("a one"), json.dumps({"paper_ids": [5], "corpus_version": 1, "request_id": "old"}))
    run(settings(), task(r, queries=("a one", "b two")), FakeGateway())
    assert r.hget(c.subagent_key("j1", 0), "stale_steps") == "1"
    assert json.loads(r.get(c.checkpoint_key("j1", 0, 0)))["stale"] is True
    assert json.loads(r.get(c.checkpoint_key("j1", 0, 1)))["stale"] is False


def test_the_user_from_the_task_reaches_every_dispatch(r):
    gw = FakeGateway()
    run(settings(), task(r, user="carol"), gw)
    assert {req.user for req in gw.calls} == {"carol"}


def test_two_subagents_of_one_job_share_a_search_through_the_cache(r):
    gw = FakeGateway()
    s = settings()
    run(s, task(r, subagent_id="0", queries=("topic a", "topic b")), gw)
    run(s, task(r, subagent_id="1", queries=("topic b", "topic a")), gw)
    assert len(gw.calls) == 2  # four steps, two provider calls
    steps = events_named(r, "task.step_done")
    assert [e.fields["source"] for e in steps] == ["provider", "provider", "cache", "cache"]
    assert steps[2].fields["request_id"] == "p2" and steps[3].fields["request_id"] == "p1"  # the call that made the entry


def test_the_think_time_is_waited_after_every_step(r):
    s = settings(think_ms=500)  # 50 real ms
    started = time.monotonic()
    run(s, task(r, queries=("a", "b")), FakeGateway())
    assert time.monotonic() - started >= 0.09


# ------------------------------------------------ the other lanes' callers -----


def test_the_worker_loop_runs_the_real_runner_end_to_end(r):
    from researchdesk.workflow import stubs, worker

    s = settings()
    gw = FakeGateway()
    r.xadd(c.TASK_STREAM, task(r))
    run_fn = lambda settings_, t, wid: runner.run_subagent(settings_, t, wid, dispatch=gw)
    assert worker.process_one(s, "w1", stubs.claim, run_fn, stubs.heartbeat, stubs.ack)
    assert r.hget(c.subagent_key("j1", 0), "status") == "done"
    assert counters(r)['rd_tasks_total{status="done"}'] == "1"  # the worker counts tasks, not the runner


def test_the_job_api_search_endpoint_uses_the_real_search_once(r, monkeypatch):
    from fastapi.testclient import TestClient

    from researchdesk.api.app import Deps, create_app

    gw = FakeGateway()
    monkeypatch.setattr(runner, "gateway_dispatch", gw)
    client = TestClient(create_app(settings(), Deps(admit=lambda s, req: c.AdmitResult(True, 0))))
    body = {"query": "raft", "deadline_ms": 60_000, "client": "test", "run_id": "r1", "user": "dana"}
    first = client.post("/search", json=body)
    second = client.post("/search", json=body)
    assert first.status_code == second.status_code == 200
    assert (first.json()["source"], second.json()["source"]) == ("provider", "cache")
    assert gw.calls[0].user == "dana"
