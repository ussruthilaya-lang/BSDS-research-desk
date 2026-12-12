"""The lead (task S8): `plan` (a fallback split of a question) and `gather` (both policies, synth time,
final status, completeness), against fakeredis. Muskan's Job API and worker run it end to end.

time_scale is 0.1, so a simulated second is 100 real ms.
"""
import json
import threading
import time

import fakeredis
import pytest

from researchdesk import contracts as c
from researchdesk.metrics import events
from researchdesk.workflow import lead, runner

FINAL = {"on_time", "late", "expired", "failed"}


@pytest.fixture
def r(monkeypatch):
    redis_client = fakeredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(events, "_redis", lambda settings: redis_client)
    return redis_client


def settings(**overrides):
    args = dict(run_id="r1", time_scale=0.1, plan_ms=0, synth_ms=0, think_ms=0, gather_margin_ms=5_000)
    args.update(overrides)
    return c.Settings(**args)


def make_job(r, s, statuses, job_id="j1", gather="wait_all", deadline_real_ms=60_000, reasons=None):
    """A job as the Job API writes it: the job hash and one hash per subagent."""
    now = events.now_ms(s)
    r.hset(c.job_key(job_id), mapping={
        "status": "admitted", "n_subagents": len(statuses), "done": 0, "failed": 0, "completeness": 0,
        "created_at_ms": now, "deadline_at_ms": now + deadline_real_ms, "gather": gather, "client": "test",
        "user": "alice", "run_id": "r1"})
    for i, status in enumerate(statuses):
        fields = {"status": status, "steps_done": 0, "k": 2, "stale_steps": 0, "worker_id": ""}
        if reasons and reasons.get(i):
            fields["reason"] = reasons[i]
        r.hset(c.subagent_key(job_id, i), mapping=fields)
    return now + deadline_real_ms


def set_sub(r, i, job_id="j1", **fields):
    r.hset(c.subagent_key(job_id, i), mapping=fields)


def later(seconds, fn):
    timer = threading.Timer(seconds, fn)
    timer.daemon = True
    timer.start()
    return timer


def events_named(r, name):
    out = []
    for _id, fields in r.xrange(c.EVENT_STREAM):
        record = c.EventRecord.from_json(fields[c.EVENT_FIELD])
        if record.event == name:
            out.append(record)
    return out


# ------------------------------------------------------------------- plan -----


QUESTIONS = ["raft", "How does Raft elect a leader?", "compare raft and paxos; what is a lease", "a, b, c, d, e, f, g, h",
             "  spaced   out  ", "???"]


@pytest.mark.parametrize("question", QUESTIONS)
def test_plan_returns_subagent_plans_with_distinct_queries_for_any_non_empty_question(question):
    plan = lead.plan(settings(), question)
    assert 1 <= len(plan) <= lead.MAX_SUBAGENTS
    assert [p.subagent_id for p in plan] == list(range(len(plan)))
    for p in plan:
        assert isinstance(p, c.SubagentPlan) and len(p.queries) == lead.QUERIES_PER_SUBAGENT
        assert len({q.lower() for q in p.queries}) == len(p.queries)  # a subagent never repeats a search


def test_plan_splits_a_question_with_several_topics_into_one_subagent_each():
    plan = lead.plan(settings(), "compare raft and paxos; what is a lease")
    assert len(plan) == 3
    assert any("raft" in p.queries[0].lower() for p in plan) and any("paxos" in p.queries[0].lower() for p in plan)


def test_plan_gives_a_single_topic_several_angles_so_the_work_still_fans_out():
    plan = lead.plan(settings(), "raft")
    assert len(plan) >= 2
    assert len({p.queries[0] for p in plan}) == len(plan)  # different angles, not the same search twice


def test_plan_caps_the_number_of_subagents():
    assert len(lead.plan(settings(), "a, b, c, d, e, f, g, h, i, j")) == lead.MAX_SUBAGENTS


def test_plan_is_deterministic():
    assert lead.plan(settings(), "compare raft and paxos") == lead.plan(settings(), "compare raft and paxos")


@pytest.mark.parametrize("question", ["", "   ", "\n\t"])
def test_plan_rejects_an_empty_question(question):
    with pytest.raises(ValueError):
        lead.plan(settings(), question)


def test_plan_output_is_what_the_job_api_takes_as_a_plan():
    plan = lead.plan(settings(), "compare raft and paxos; what is a lease")
    request = c.JobRequest("q", 60_000, "test", "r1", plan=plan)
    assert c.JobRequest.from_json(request.to_json()).plan == plan


# ----------------------------------------------------------------- gather -----


def test_wait_all_finishes_when_every_subagent_is_done_and_writes_the_final_state(r):
    s = settings()
    deadline_at = make_job(r, s, ["done", "done", "done"])
    r.set(c.checkpoint_key("j1", 0, 0), json.dumps({"paper_ids": [4, 5]}))
    set_sub(r, 0, steps_done=1)
    view = lead.gather(s, "j1", poll_s=0.01)
    job = r.hgetall(c.job_key("j1"))
    assert (job["status"], job["done"], job["failed"], float(job["completeness"])) == ("on_time", "3", "0", 1.0)
    assert int(job["finished_at_ms"]) <= deadline_at
    assert (view.status, view.completeness, view.n_subagents) == ("on_time", 1.0, 3)
    assert view.finished_at_ms == int(job["finished_at_ms"])
    assert [sv.status for sv in view.subagents] == ["done", "done", "done"]
    assert view.subagents[0].paper_ids == [[4, 5]]  # built from the checkpoints, like GET /jobs/{id}


def test_gather_writes_its_events_and_counts_the_job(r):
    s = settings()
    make_job(r, s, ["done", "done"])
    lead.gather(s, "j1", poll_s=0.01)
    (gathered,) = events_named(r, "job.gathered")
    (finished,) = events_named(r, "job.finished")
    assert gathered.fields == {"policy": "wait_all", "completeness": 1.0}
    assert finished.fields["status"] == "on_time" and finished.fields["completeness"] == 1.0
    assert finished.fields["latency_ms"] >= 0
    assert (finished.job_id, finished.trace_id, finished.user, finished.client) == ("j1", "j1", "alice", "test")
    assert r.hgetall(c.metrics_key("r1"))['rd_jobs_total{status="on_time"}'] == "1"


def test_gather_waits_for_subagents_that_are_still_running(r):
    s = settings()
    make_job(r, s, ["running", "queued"])
    later(0.15, lambda: set_sub(r, 0, status="done"))
    later(0.30, lambda: set_sub(r, 1, status="done"))
    started = time.monotonic()
    view = lead.gather(s, "j1", poll_s=0.01)
    assert time.monotonic() - started >= 0.28
    assert (view.status, view.completeness) == ("on_time", 1.0)


def test_the_job_becomes_running_once_a_subagent_has_started(r):
    s = settings()
    make_job(r, s, ["queued", "queued"])
    seen = []
    later(0.1, lambda: set_sub(r, 0, status="running"))
    later(0.2, lambda: seen.append(r.hget(c.job_key("j1"), "status")))
    later(0.3, lambda: (set_sub(r, 0, status="done"), set_sub(r, 1, status="done")))
    lead.gather(s, "j1", poll_s=0.01)
    assert seen == ["running"]


def test_the_brief_takes_the_synth_time_to_write(r):
    s = settings(synth_ms=1_000)  # 100 real ms
    make_job(r, s, ["done"])
    started = events.now_ms(s)
    lead.gather(s, "j1", poll_s=0.01)
    assert int(r.hget(c.job_key("j1"), "finished_at_ms")) - started >= 95


def test_deadline_partial_stops_at_the_margin_and_returns_an_on_time_partial_brief(r):
    s = settings(gather_margin_ms=3_000, synth_ms=1_000)  # stop 300 real ms before the deadline, 100 ms to write
    deadline_at = make_job(r, s, ["done", "running"], gather="deadline_partial", deadline_real_ms=800)
    view = lead.gather(s, "j1", poll_s=0.01)  # the second subagent never finishes
    job = r.hgetall(c.job_key("j1"))
    assert (job["status"], float(job["completeness"]), job["done"]) == ("on_time", 0.5, "1")
    assert int(job["finished_at_ms"]) <= deadline_at  # written before the deadline
    assert int(job["finished_at_ms"]) >= deadline_at - 400  # but it did wait for the margin, not for the subagent
    assert (view.status, view.completeness) == ("on_time", 0.5)


def test_deadline_partial_does_not_wait_for_the_margin_when_everyone_is_done(r):
    s = settings(gather_margin_ms=3_000)
    deadline_at = make_job(r, s, ["done", "done"], gather="deadline_partial", deadline_real_ms=5_000)
    lead.gather(s, "j1", poll_s=0.01)
    assert int(r.hget(c.job_key("j1"), "finished_at_ms")) < deadline_at - 4_000


def test_a_subagent_that_finishes_inside_the_synth_window_is_not_in_the_brief(r):
    s = settings(gather_margin_ms=3_000, synth_ms=2_000)  # stop 300 ms before the deadline, 200 ms to write
    make_job(r, s, ["done", "running"], gather="deadline_partial", deadline_real_ms=800)
    later(0.6, lambda: set_sub(r, 1, status="done"))  # after the stop, before the brief is written
    lead.gather(s, "j1", poll_s=0.01)
    assert float(r.hget(c.job_key("j1"), "completeness")) == 0.5  # decided at the stop, as in the simulator


def test_wait_all_finishing_after_the_deadline_is_late_and_complete(r):
    s = settings()
    make_job(r, s, ["running"], deadline_real_ms=150)
    later(0.3, lambda: set_sub(r, 0, status="done"))
    view = lead.gather(s, "j1", poll_s=0.01)
    assert (view.status, view.completeness) == ("late", 1.0)


@pytest.mark.parametrize(
    "statuses,reasons,expected",
    [
        (["failed", "failed"], {0: "deadline_unmeetable", 1: "deadline_unmeetable"}, "expired"),
        (["failed", "failed"], {0: "queue_full", 1: "queue_full"}, "failed"),
        (["failed", "failed"], {0: "deadline_unmeetable", 1: "provider_error"}, "failed"),
        (["failed"], {}, "failed"),  # a failure with no recorded reason counts as a provider error
        (["failed", "done"], {0: "queue_full"}, "on_time"),  # one finished subagent makes it a brief
    ],
)
def test_the_final_status_follows_the_contract_rule(r, statuses, reasons, expected):
    s = settings()
    make_job(r, s, statuses, reasons=reasons)
    view = lead.gather(s, "j1", poll_s=0.01)
    assert view.status == expected
    assert expected == c.final_job_status(
        statuses.count("done"), [reasons.get(i) or c.DropReason.PROVIDER_ERROR.value
                                 for i, st in enumerate(statuses) if st == "failed"], True)


def test_a_partial_job_with_nothing_finished_at_the_stop_is_expired_not_failed(r):
    s = settings(gather_margin_ms=3_000)
    make_job(r, s, ["running", "queued"], gather="deadline_partial", deadline_real_ms=500)
    view = lead.gather(s, "j1", poll_s=0.01)
    assert (view.status, view.completeness) == ("expired", 0.0)


def test_an_unrecognised_failure_reason_is_treated_as_a_provider_error(r):
    s = settings()
    make_job(r, s, ["failed"], reasons={0: "something_new"})
    assert lead.gather(s, "j1", poll_s=0.01).status == "failed"


def test_gather_on_a_job_that_is_already_final_changes_nothing(r):
    s = settings()
    make_job(r, s, ["done"])
    lead.gather(s, "j1", poll_s=0.01)
    before = r.hgetall(c.job_key("j1"))
    again = lead.gather(s, "j1", poll_s=0.01)
    assert r.hgetall(c.job_key("j1")) == before and again.status == "on_time"
    assert len(events_named(r, "job.finished")) == 1


def test_gather_for_an_unknown_job_says_so(r):
    with pytest.raises(KeyError):
        lead.gather(settings(), "nope", poll_s=0.01)


# --------------------------------------------- the whole path, other lanes' code --


def run_job_through_the_api(r, monkeypatch, s, plan, gather, gateway, job_id="j1", deadline_ms=10_000):
    """POST /jobs with Muskan's Job API (which picks my lead), then run each task on her worker loop with my runner."""
    from fastapi.testclient import TestClient

    from researchdesk.api.app import Deps, create_app
    from researchdesk.workflow import stubs, worker

    monkeypatch.setattr(runner, "gateway_dispatch", gateway)
    client = TestClient(create_app(s, Deps(admit=lambda settings_, req: c.AdmitResult(True, 0))))
    body = {"question": "q", "deadline_ms": deadline_ms, "client": "test", "run_id": "r1", "job_id": job_id,
            "gather": gather}
    if plan is not None:
        body["plan"] = plan
    assert client.post("/jobs", json=body).status_code == 202
    run = lambda settings_, task, wid: runner.run_subagent(settings_, task, wid)
    n = int(r.hget(c.job_key(job_id), "n_subagents"))
    threads = [threading.Thread(daemon=True, target=worker.process_one,
                                args=(s, f"w{i}", stubs.claim, run, stubs.heartbeat, stubs.ack)) for i in range(n)]
    for t in threads:
        t.start()
    return client, threads


def wait_final(client, job_id="j1", seconds=4.0):
    view = {}
    for _ in range(int(seconds / 0.05)):
        view = client.get(f"/jobs/{job_id}").json()
        if view["status"] in FINAL:
            return view
        time.sleep(0.05)
    raise AssertionError(f"job never finished: {view}")


def test_a_job_with_one_slow_subagent_finishes_on_time_but_incomplete_under_deadline_partial(r, monkeypatch):
    release = threading.Event()

    def gateway(s, req):
        if req.key == c.query_key("slow query"):  # a provider fault: this search takes far too long
            release.wait(timeout=5)
        return c.DispatchResult("ok", req.key, [1], 0.0, 1.0, 0, request_id="p")

    s = settings(synth_ms=1_000, gather_margin_ms=3_000)  # deadline 1.0 s, stop at 0.7 s, brief written by 0.8 s
    plan = [{"subagent_id": 0, "queries": ["fast one"]}, {"subagent_id": 1, "queries": ["slow query"]}]
    client, workers = run_job_through_the_api(r, monkeypatch, s, plan, "deadline_partial", gateway)
    try:
        view = wait_final(client)
    finally:
        release.set()
        for t in workers:  # no thread may outlive the test: it would reach for a real Redis after the fixture is gone
            t.join(timeout=5)
    assert not any(t.is_alive() for t in workers)
    assert view["status"] == "on_time" and view["completeness"] == 0.5
    assert [sv["status"] for sv in view["subagents"]] == ["done", "running"]
    assert view["finished_at_ms"] <= int(r.hget(c.job_key("j1"), "deadline_at_ms"))  # before the deadline


def test_a_fully_successful_job_through_the_api_is_complete_under_both_policies(r, monkeypatch):
    gateway = lambda s_, req: c.DispatchResult("ok", req.key, [1], 0.0, 1.0, 0, request_id="p")
    for policy in ("wait_all", "deadline_partial"):
        job_id = f"j-{policy}"
        s = settings(synth_ms=500, gather_margin_ms=3_000)
        plan = [{"subagent_id": i, "queries": [f"q{i} a", f"q{i} b"]} for i in range(3)]
        client, workers = run_job_through_the_api(r, monkeypatch, s, plan, policy, gateway, job_id=job_id,
                                                  deadline_ms=20_000)
        view = wait_final(client, job_id)
        for t in workers:
            t.join(timeout=5)
        assert not any(t.is_alive() for t in workers)
        assert (view["status"], view["completeness"]) == ("on_time", 1.0)
        assert all(sv["status"] == "done" and sv["steps_done"] == 2 for sv in view["subagents"])


def test_a_job_posted_without_a_plan_gets_the_leads_plan(r, monkeypatch):
    from fastapi.testclient import TestClient

    from researchdesk.api.app import Deps, create_app

    s = settings()
    client = TestClient(create_app(s, Deps(admit=lambda settings_, req: c.AdmitResult(True, 0))))
    body = {"question": "compare raft and paxos; what is a lease", "deadline_ms": 60_000, "client": "test",
            "run_id": "r1", "job_id": "jp"}
    assert client.post("/jobs", json=body).status_code == 202
    assert int(r.hget(c.job_key("jp"), "n_subagents")) == len(lead.plan(s, body["question"]))
    queued = [json.loads(f["queries"]) for _, f in r.xrange(c.TASK_STREAM)]
    assert queued == [p.queries for p in lead.plan(s, body["question"])]
