"""Admission control in the simulator (contract section 5 estimate, section 6 step 2)."""
import statistics

import pytest

from gateway import Gateway
from sim import Backend, Sim, make_corpus
from system import System, run_jobs
from workload import Job

JOB_KW = dict(workers=2, rate_per_min=12, n_subagents=3, k=3, cluster_size=30, pool_size=5000, skew=0.0,
              duration_s=600, deadline_s=120.0)


def build(admission="on", workers=4, **kw):
    sim = Sim()
    corpus = make_corpus(50)
    backend = Backend(sim, corpus)
    gateway = Gateway(sim, backend)
    return sim, backend, gateway, System(sim, gateway, corpus, workers, think_time=1.0, admission=admission, **kw)


def job(id, deadline, n=3, k=3, arrival=0.0):
    """`deadline` is seconds after arrival, as in Job.deadline_s."""
    return Job(id, arrival, deadline, tuple(tuple(f"q{id}-{s}-{i}" for i in range(k)) for s in range(n)))


def test_a_job_that_cannot_fit_is_rejected_at_once_and_makes_no_provider_call():
    sim, backend, gateway, system = build()
    system.load([job(0, deadline=20.0)])  # 9 calls x 3 s = 27 s > 20 s
    sim.run()
    (o,) = system.outcomes
    assert (o.status, o.completeness, o.correct) == ("rejected", 0.0, False)
    assert o.latency == 0.0
    assert backend.calls == 0


def test_a_job_that_fits_is_admitted_and_finishes():
    sim, backend, gateway, system = build()
    system.load([job(0, deadline=100.0)])  # 27 s < 100 s
    sim.run()
    assert [o.status for o in system.outcomes] == ["on_time"]
    assert backend.calls == 9


def test_the_estimate_is_calls_plus_queue_depth_times_pacing():
    sim, backend, gateway, system = build()
    j = job(0, 100.0)
    assert system.estimate(j) == pytest.approx(9 * 3.0)
    gateway.queue.extend([object()] * 4)  # four calls already waiting
    assert system.estimate(j) == pytest.approx((9 + 4) * 3.0)


def test_planning_time_counts_against_the_deadline():
    # 27 s of calls fits in 30 s, but not once the lead has spent 5 s planning
    sim, backend, gateway, system = build(plan_time=5.0)
    system.load([job(0, deadline=30.0)])
    sim.run()
    assert system.outcomes[0].status == "rejected"
    assert backend.calls == 0


def test_a_rejected_job_does_not_get_a_second_outcome_from_the_gather_timer():
    sim, backend, gateway, system = build(gather="deadline_partial", margin=5.0, synth_time=4.0)
    system.load([job(0, deadline=20.0)])
    sim.run()
    assert len(system.outcomes) == 1


def test_admission_off_changes_nothing():
    off = run_jobs(**JOB_KW, seed=0, admission="off")
    default = run_jobs(**JOB_KW, seed=0)
    assert off == default
    assert off["rejected"] == 0


def test_invalid_admission_mode_is_refused():
    with pytest.raises(ValueError):
        build(admission="maybe")


def test_the_backlog_estimate_counts_calls_admitted_jobs_still_have_to_make():
    sim, backend, gateway, system = build(admission="backlog", workers=1)
    system.load([job(0, 1000.0)])
    sim.run(until=0.5)  # job 0 is admitted at t=0 with 9 calls still to make, one of them in flight
    assert system.estimate(job(2, 1000.0)) == pytest.approx((9 + 9) * 3.0)


def test_admission_cuts_wasted_calls_past_the_ceiling():
    """Past the ceiling, admission 'backlog' refuses the jobs that would only expire; fewer calls are wasted."""
    wasted = {}
    for mode in ("off", "backlog"):
        runs = [run_jobs(**JOB_KW, seed=s, admission=mode) for s in range(3)]
        wasted[mode] = statistics.median(r["wasted_calls"] for r in runs)
        assert all(r["violations"] == 0 for r in runs)
        if mode == "backlog":
            assert all(r["rejected"] > 0 for r in runs)
    assert wasted["backlog"] < wasted["off"]
