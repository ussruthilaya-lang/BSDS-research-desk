"""Harness-compatible counting in the simulator (task S9).

Muskan's replay harness posts every job in the workload file and counts every job that ever finishes,
using the run length only as the denominator of the rate. The simulator's default counts only what
finishes inside the window. `drain=True` counts like the harness, so simulator and deployed numbers
compare like with like; the gap between the two modes is the edge effect, and it is reported on its own.
"""
import pytest

from system import jobs_for_run, run_jobs

BASE = dict(workers=16, rate_per_min=2, n_subagents=3, k=3, cluster_size=6, pool_size=200, skew=1.0, duration_s=600)


def total_jobs(result):
    """Every job ends in exactly one of these: a brief (right or wrong), late, expired or failed."""
    return (result["on_time_correct"] + result["wrong_briefs"] + result["late"] + result["expired"]
            + result["failed"] + result["rejected"])


# ------------------------------------------------------------ the workload -----


def test_jobs_for_run_uses_the_default_job_count_and_is_reproducible():
    jobs = jobs_for_run(rate_per_min=2, n_subagents=3, k=3, cluster_size=6, pool_size=200, skew=1.0, duration_s=600,
                        seed=1)
    assert len(jobs) == int(2 * 600 / 60 * 1.5) + 5  # enough to outlast the window
    again = jobs_for_run(rate_per_min=2, n_subagents=3, k=3, cluster_size=6, pool_size=200, skew=1.0, duration_s=600,
                         seed=1)
    assert jobs == again and (jobs.seed, jobs.params["n_jobs"]) == (1, len(jobs))


def test_within_window_keeps_only_jobs_that_arrive_by_the_end_of_the_run_and_updates_the_params():
    kwargs = dict(rate_per_min=2, n_subagents=3, k=3, cluster_size=6, pool_size=200, skew=1.0, duration_s=600, seed=1)
    everything = jobs_for_run(**kwargs)
    kept = jobs_for_run(within_window=True, **kwargs)
    assert 0 < len(kept) < len(everything)
    assert all(j.arrival <= 600 for j in kept)
    assert list(kept) == list(everything[: len(kept)])  # the same jobs, cut at the window
    assert everything[len(kept)].arrival > 600
    assert (kept.seed, kept.params["n_jobs"]) == (1, len(kept))
    assert kept.params["duration_s"] == 600


# --------------------------------------------------------------- counting ------


def test_drain_counts_every_job_the_window_run_counts_and_more():
    window = run_jobs(seed=0, **BASE)
    drain = run_jobs(seed=0, drain=True, **BASE)
    assert drain["on_time_correct"] >= window["on_time_correct"]
    assert drain["upstream_calls"] >= window["upstream_calls"]
    assert drain["violations"] == 0 and drain["wrong_briefs"] == 0


def test_drain_gives_every_job_exactly_one_outcome():
    jobs = jobs_for_run(within_window=True, seed=0, **{k: v for k, v in BASE.items() if k not in ("workers",)})
    drain = run_jobs(seed=0, drain=True, **BASE)
    assert total_jobs(drain) == len(jobs)
    window = run_jobs(seed=0, **BASE)
    assert total_jobs(window) <= len(jobs)  # some jobs are still running when the clock stops


def test_the_rate_still_divides_by_the_window_not_by_the_time_the_last_job_took():
    drain = run_jobs(seed=0, drain=True, **BASE)
    assert drain["briefs_per_min"] == pytest.approx(drain["on_time_correct"] / (BASE["duration_s"] / 60))


def test_the_edge_effect_is_small_on_a_load_the_system_can_carry():
    """Below the ceiling nearly every job finishes inside the window, so the two modes agree closely."""
    light = dict(BASE, rate_per_min=1, duration_s=1800)
    window, drain = run_jobs(seed=0, **light), run_jobs(seed=0, drain=True, **light)
    assert drain["briefs_per_min"] >= window["briefs_per_min"]
    assert drain["briefs_per_min"] - window["briefs_per_min"] <= 0.1 * drain["briefs_per_min"]


def test_without_drain_nothing_changes():
    """The frozen sweeps use the default mode; its results must not move."""
    a = run_jobs(seed=2, **BASE)
    b = run_jobs(seed=2, drain=False, **BASE)
    assert repr(a) == repr(b)
