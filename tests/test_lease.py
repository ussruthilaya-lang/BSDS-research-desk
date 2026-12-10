"""Task leases (task T7, docs/contracts.md section 8): claim, heartbeat, ack, and reclaim of a dead worker's task.

time_scale is 0.1 and lease_ms 1000, so a lease is 100 real ms and the tests stay quick. A worker "dies" in these
tests by simply never heartbeating again; its pending entry and its heartbeat key behave as a crashed worker's do.
"""
import json
import threading
import time

import fakeredis
import pytest

from researchdesk import contracts as c
from researchdesk.metrics import events
from researchdesk.workflow import lease, runner, worker

LEASE_REAL_S = 0.1  # settings(): lease_ms 1000 at time_scale 0.1


@pytest.fixture
def r(monkeypatch):
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(events, "_redis", lambda settings: redis_client)
    return redis_client


def settings(**overrides):
    args = dict(run_id="r1", time_scale=0.1, lease_ms=1_000, heartbeat_ms=300, think_ms=0, leases=True)
    args.update(overrides)
    return c.Settings(**args)


def add_task(r, job_id="j1", sub=0, queries=("a one", "b two", "c three")):
    return r.xadd(c.TASK_STREAM, {
        "job_id": job_id, "subagent_id": sub, "queries": json.dumps(list(queries)),
        "deadline_at_ms": events.now_ms(settings()) + 600_000, "trace_id": job_id, "client": "test", "user": "alice",
        "run_id": "r1", "attempt": 0})


def expire_lease():
    time.sleep(LEASE_REAL_S * 1.5)


def pending(r):
    return r.xpending_range(c.TASK_STREAM, c.TASK_GROUP, "-", "+", 100)


def events_named(r, name):
    out = []
    for _id, fields in r.xrange(c.EVENT_STREAM):
        record = c.EventRecord.from_json(fields[c.EVENT_FIELD])
        if record.event == name:
            out.append(record)
    return out


# ------------------------------------------------------ claim, heartbeat, ack ---


def test_claim_on_an_empty_stream_returns_none_and_creates_the_consumer_group(r):
    assert lease.claim(settings(), "w1") is None
    assert r.xinfo_groups(c.TASK_STREAM)[0]["name"] == c.TASK_GROUP


def test_claim_returns_a_new_task_with_attempt_zero_and_makes_it_pending_for_that_worker(r):
    entry = add_task(r)
    entry_id, task = lease.claim(settings(), "w1")
    assert entry_id == entry and task["job_id"] == "j1" and task["attempt"] == "0"
    assert [(p["message_id"], p["consumer"]) for p in pending(r)] == [(entry, "w1")]
    assert lease.claim(settings(), "w2") is None  # the one task is taken


def test_tasks_are_handed_out_in_order_one_per_claim(r):
    first, second = add_task(r, "j1"), add_task(r, "j2")
    assert lease.claim(settings(), "w1")[0] == first
    assert lease.claim(settings(), "w2")[0] == second


def test_heartbeat_writes_the_workers_key_with_the_lease_as_its_lifetime(r):
    entry = add_task(r)
    lease.claim(settings(), "w1")
    lease.heartbeat(settings(), "w1", entry)
    assert r.get(c.heartbeat_key("w1")) == entry
    assert 0 < r.pttl(c.heartbeat_key("w1")) <= 100
    time.sleep(0.06)
    lease.heartbeat(settings(), "w1", entry)  # a heartbeat renews the lease
    assert r.pttl(c.heartbeat_key("w1")) > 60
    expire_lease()
    assert not r.exists(c.heartbeat_key("w1"))  # and it lapses when the worker stops


def test_ack_removes_the_task_from_the_pending_list(r):
    entry = add_task(r)
    lease.claim(settings(), "w1")
    lease.ack(settings(), entry)
    assert pending(r) == []


# --------------------------------------------------------------- reclaiming ----


def test_with_leases_off_a_dead_workers_task_is_never_reclaimed(r):
    """The E4 baseline: the crashed worker's subagent never finishes."""
    off = settings(leases=False)
    entry = add_task(r)
    lease.claim(off, "w1")
    expire_lease()
    assert lease.claim(off, "w2") is None
    assert [(p["message_id"], p["consumer"]) for p in pending(r)] == [(entry, "w1")]


def test_with_leases_on_a_task_whose_owner_stopped_heartbeating_is_reclaimed_with_the_next_attempt(r):
    entry = add_task(r)
    lease.claim(settings(), "w1")
    lease.heartbeat(settings(), "w1", entry)
    expire_lease()  # the heartbeat key has expired and the entry has been idle for longer than the lease
    entry_id, task = lease.claim(settings(), "w2")
    assert entry_id == entry and task["attempt"] == "1" and task["job_id"] == "j1"
    assert [(p["message_id"], p["consumer"]) for p in pending(r)] == [(entry, "w2")]  # w2 owns it now


def test_reclaiming_emits_lease_expired_then_reclaimed_and_counts_the_expiry(r):
    entry = add_task(r)
    r.set(c.checkpoint_key("j1", 0, 0), "{}")
    r.set(c.checkpoint_key("j1", 0, 1), "{}")
    lease.claim(settings(), "w1")
    expire_lease()
    lease.claim(settings(), "w2")
    (expired,) = events_named(r, "task.lease_expired")
    (reclaimed,) = events_named(r, "task.reclaimed")
    assert expired.fields["idle_ms"] > 0 and (expired.job_id, expired.subagent_id) == ("j1", 0)
    assert reclaimed.fields == {"from_worker": "w1", "resume_step": 2}  # steps 0 and 1 already have checkpoints
    assert (reclaimed.worker_id, reclaimed.user, reclaimed.client) == ("w2", "alice", "test")
    assert expired.ts_ms <= reclaimed.ts_ms
    assert r.hgetall(c.metrics_key("r1"))["rd_lease_expiries_total"] == "1"


def test_a_healthy_owner_that_keeps_heartbeating_is_never_reclaimed_however_long_the_task_runs(r):
    """Liveness comes from the heartbeat key, not from how long the entry has been idle on the stream."""
    entry = add_task(r)
    lease.claim(settings(), "w1")
    for _ in range(8):  # 240 real ms, well past the 100 ms lease
        lease.heartbeat(settings(), "w1", entry)
        assert lease.claim(settings(), "w2") is None
        time.sleep(0.03)
    assert pending(r)[0]["consumer"] == "w1"


def test_a_task_delivered_a_moment_ago_is_not_reclaimed_before_its_owner_has_had_time_to_heartbeat(r):
    add_task(r)
    lease.claim(settings(), "w1")  # no heartbeat written yet
    assert lease.claim(settings(), "w2") is None


def test_only_one_of_two_workers_reclaims_the_same_task(r):
    add_task(r)
    lease.claim(settings(), "w1")
    expire_lease()
    assert lease.claim(settings(), "w2") is not None
    assert lease.claim(settings(), "w3") is None  # the reclaim reset the idle time


def test_the_attempt_counts_every_delivery(r):
    add_task(r)
    lease.claim(settings(), "w1")
    expire_lease()
    assert lease.claim(settings(), "w2")[1]["attempt"] == "1"
    expire_lease()
    assert lease.claim(settings(), "w3")[1]["attempt"] == "2"


def test_a_dead_workers_task_is_reclaimed_even_when_a_live_workers_task_is_pending_too(r):
    alive, dead = add_task(r, "j1"), add_task(r, "j2")
    lease.claim(settings(), "w-alive")
    lease.claim(settings(), "w-dead")
    expire_lease()
    lease.heartbeat(settings(), "w-alive", alive)  # alive renews at the last moment
    entry_id, task = lease.claim(settings(), "w3")
    assert (entry_id, task["job_id"]) == (dead, "j2")
    owners = {p["message_id"]: p["consumer"] for p in pending(r)}
    assert owners == {alive: "w-alive", dead: "w3"}


def test_a_worker_whose_run_raised_can_reclaim_its_own_task_once_its_heartbeat_has_expired(r):
    entry = add_task(r)
    lease.claim(settings(), "w1")
    lease.heartbeat(settings(), "w1", entry)  # the run then raised: the entry stays pending, the heartbeat stops
    expire_lease()
    assert lease.claim(settings(), "w1")[0] == entry


def test_a_reclaimable_task_is_taken_before_a_new_one(r):
    orphan = add_task(r, "j1")
    lease.claim(settings(), "w1")
    fresh = add_task(r, "j2")
    expire_lease()
    assert lease.claim(settings(), "w2")[0] == orphan
    assert lease.claim(settings(), "w2")[0] == fresh


# ------------------------------------------------- the worker and the runner ---


def test_the_worker_loop_picks_up_the_real_lease_functions():
    claim, _run, heartbeat, ack = worker._resolve()
    assert (claim, heartbeat, ack) == (lease.claim, lease.heartbeat, lease.ack)


class CountingGateway:
    def __init__(self):
        self.calls, self._lock = [], threading.Lock()

    def __call__(self, s, req):
        with self._lock:
            self.calls.append(req.key)
            n = len(self.calls)
        return c.DispatchResult("ok", req.key, [n], 0.0, 1.0, 0, request_id=f"p{n}")


def dies_on_the_second_search(gw):
    """A worker that is killed in the middle of its subagent: step 0 is checkpointed, then the second search
    ends the process (SystemExit is not caught by the runner, as a kill is not). The entry is never acknowledged
    and the subagent stays `running`."""
    def dispatch(s, req):
        if gw.calls:
            raise SystemExit("the worker was killed")
        return gw(s, req)

    return lambda settings_, task, wid: runner.run_subagent(settings_, task, wid, dispatch=dispatch)


def process(s, wid, run):
    return worker.process_one(s, wid, lease.claim, run, lease.heartbeat, lease.ack)


def test_a_worker_killed_mid_subagent_with_leases_on_the_job_finishes_and_finished_steps_are_not_repeated(r):
    s, gw = settings(), CountingGateway()
    add_task(r)
    with pytest.raises(SystemExit):
        process(s, "w1", dies_on_the_second_search(gw))
    expire_lease()
    finish = lambda settings_, task, wid: runner.run_subagent(settings_, task, wid, dispatch=gw)
    assert process(s, "w2", finish)
    assert r.hget(c.subagent_key("j1", 0), "status") == "done"
    assert gw.calls == ["a one", "b two", "c three"]  # three provider calls for three steps: step 0 was not searched twice
    assert pending(r) == []  # acknowledged only when done
    assert events_named(r, "task.reclaimed")[0].fields["resume_step"] == 1


def test_the_same_crash_with_leases_off_means_the_subagent_never_finishes(r):
    off, gw = settings(leases=False), CountingGateway()
    add_task(r)
    with pytest.raises(SystemExit):
        process(off, "w1", dies_on_the_second_search(gw))
    expire_lease()
    finish = lambda settings_, task, wid: runner.run_subagent(settings_, task, wid, dispatch=gw)
    assert process(off, "w2", finish) is False  # nothing to claim
    assert r.hget(c.subagent_key("j1", 0), "status") == "running"
    assert len(pending(r)) == 1


def test_a_healthy_subagent_running_longer_than_the_lease_is_never_reclaimed(r):
    s = settings(lease_ms=3_000)  # 300 ms real, 10 heartbeats per lease: thread jitter cannot expire it
    add_task(r)
    started, stolen = threading.Event(), []

    def slow_run(settings_, task, wid):
        started.set()
        time.sleep(0.9)  # three leases long
        return "done"

    runner_thread = threading.Thread(target=process, args=(s, "w1", slow_run), daemon=True)
    runner_thread.start()
    assert started.wait(2)
    deadline = time.monotonic() + 0.8
    while time.monotonic() < deadline:
        got = lease.claim(s, "w2")
        if got is not None:
            stolen.append(got)
        time.sleep(0.03)
    runner_thread.join(timeout=3)
    assert not runner_thread.is_alive() and stolen == []
    assert pending(r) == []  # w1 finished and acknowledged it


def test_recovery_time_can_be_read_from_the_events(r):
    """Contract section 10: from task.lease_expired to the task.done that follows task.reclaimed."""
    s, gw = settings(), CountingGateway()
    add_task(r)
    with pytest.raises(SystemExit):
        process(s, "w1", dies_on_the_second_search(gw))
    expire_lease()
    process(s, "w2", lambda settings_, task, wid: runner.run_subagent(settings_, task, wid, dispatch=gw))
    (expired,), (reclaimed,) = events_named(r, "task.lease_expired"), events_named(r, "task.reclaimed")
    done = [e for e in events_named(r, "task.done") if e.ts_ms >= reclaimed.ts_ms]
    assert done and expired.ts_ms <= reclaimed.ts_ms <= done[0].ts_ms
    assert done[0].worker_id == "w2"
