"""E4 analysis on synthetic events (task T8)."""
import math

import pytest

from experiments.e4.analyze import analyze_point

SCALE = 0.1
KILL = 1_000_000  # real ms on the shared clock
VICTIM, SPARE = "w1-7", "w4-9"


def ev(event, ts, sub=0, worker="", step=None, **fields):
    return {"ts_ms": ts, "run_id": "r", "client": "harness", "service": "x", "event": event, "trace_id": "j",
            "job_id": "j", "subagent_id": sub, "step": step, "worker_id": worker, "key": "", "fields": fields,
            "user": "anon"}


def clean_recovery(k=4):
    """Victim dies; lease expires 500 real ms (5 sim s) later; the spare takes over and finishes."""
    sent = [ev("gateway.sent", KILL - 4000 + i, sub=0) for i in range(3)] + [ev("gateway.sent", KILL - 5, sub=0)]
    sent += [ev("gateway.sent", KILL + 900, sub=0)]  # the step in flight at the crash is searched again
    return sent + [
        ev("task.lease_expired", KILL + 500, worker=VICTIM, idle_ms=5000),
        ev("task.reclaimed", KILL + 510, worker=SPARE, from_worker=VICTIM, resume_step=2),
        ev("task.done", KILL + 2510, worker=SPARE, steps=k),
    ]


def run(events, **kw):
    base = dict(job_id="j", k=4, victim_worker=VICTIM, victim_sub=0, killed_at_ms=KILL, time_scale=SCALE)
    return analyze_point(events, **{**base, **kw})


def test_recovery_detection_and_finish_times_are_simulated_seconds():
    res = run(clean_recovery())
    assert res["recovered"] is True
    assert res["detection_s"] == pytest.approx(5.0)  # kill -> lease_expired: 500 real ms / 0.1 / 1000
    assert res["recovery_time_s"] == pytest.approx(20.1)  # lease_expired -> done: (2510 - 500) real ms
    assert res["finish_s"] == pytest.approx(25.1)  # kill -> done: 2510 real ms


def test_the_step_in_flight_at_the_crash_counts_as_one_duplicate_call():
    assert run(clean_recovery())["duplicate_calls"] == 1


def test_no_duplicate_when_the_crash_fell_between_steps():
    """Two steps finished before the crash and the new worker runs the other two: 4 sends for k = 4."""
    sends = [ev("gateway.sent", KILL - 9000 + i, sub=0) for i in range(2)]
    sends += [ev("gateway.sent", KILL + 1000 + i, sub=0) for i in range(2)]
    events = sends + [e for e in clean_recovery() if e["event"] != "gateway.sent"]
    assert run(events)["duplicate_calls"] == 0


def test_a_run_that_never_recovers_reports_nan_and_not_recovered():
    events = [ev("gateway.sent", KILL - 100, sub=0)]
    res = run(events)
    assert res["recovered"] is False and res["reclaims"] == 0 and res["false_takeovers"] == 0
    assert math.isnan(res["detection_s"]) and math.isnan(res["recovery_time_s"]) and math.isnan(res["finish_s"])


def test_a_takeover_that_never_finishes_has_a_detection_time_but_no_recovery_time():
    events = [e for e in clean_recovery() if e["event"] != "task.done"]
    res = run(events)
    assert res["recovered"] is False and res["detection_s"] == pytest.approx(5.0) and math.isnan(res["recovery_time_s"])


def test_a_takeover_of_a_healthy_worker_is_a_false_takeover():
    events = clean_recovery() + [
        ev("task.lease_expired", KILL + 700, sub=1, worker="w2-8", idle_ms=5000),
        ev("task.reclaimed", KILL + 710, sub=1, worker="w3-5", from_worker="w2-8", resume_step=1),
    ]
    res = run(events)
    assert res["false_takeovers"] == 1 and res["reclaims"] == 2
    assert res["recovered"] is True  # the real takeover is still found


def test_an_owner_that_keeps_working_after_a_takeover_makes_it_false_even_for_the_victims_name():
    events = clean_recovery() + [ev("task.step_done", KILL + 800, sub=0, worker=VICTIM, step=2)]
    assert run(events)["false_takeovers"] == 1  # the "dead" worker was in fact still running


def test_only_the_named_job_counts():
    other = [dict(e, job_id="other") for e in clean_recovery()]
    res = run(clean_recovery() + other)
    assert res["reclaims"] == 1 and res["duplicate_calls"] == 1


def test_the_takeover_must_be_by_the_victims_subagent_and_done_by_the_new_owner():
    events = clean_recovery()
    events[-1] = ev("task.done", KILL + 2510, worker="w9-9", steps=4)  # someone else finishing is not the recovery
    assert run(events)["recovered"] is False
