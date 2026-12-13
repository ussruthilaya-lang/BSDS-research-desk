"""The Experiment 2 points that run on the deployed system (task S9) and their workload files."""
import pytest

import exp2_sweep
from experiments.e2 import make_workloads, points
from researchdesk import contracts as c
from system import run_jobs
from workload import from_json, repeat_fraction_across, repeat_fraction_within


def test_every_point_and_reuse_mode_is_a_setting_of_the_simulator_sweep():
    grid = dict(exp2_sweep.settings())
    for name in points.POINTS:
        for mode in points.REUSE_MODES:
            assert points.label(name, mode) in grid


def test_there_are_two_or_three_points_covering_the_cases_the_report_makes():
    assert 2 <= len(points.POINTS) <= 3
    pools = {p["pool"] for p in points.POINTS.values()}
    assert pools == {"hot", "mostly_unique"}  # reuse across jobs, and only inside a job
    assert any(p["n"] >= 10 for p in points.POINTS.values())  # one wide-job point


def test_labels_match_the_simulator_sweep_and_parse_back():
    from sweep import parse_setting

    parsed = parse_setting(points.label("base", "cache_merge"))
    assert parsed == {"reuse": "cache_merge", "N": "3", "c": "9", "pool": "hot"}


def test_workload_json_passes_the_contract_and_records_the_window():
    wf = c.WorkloadFile.from_json(points.workload_json("base", 1))
    assert wf.seed == 1 and wf.params["duration_s"] == exp2_sweep.DURATION_S
    assert wf.params["n_subagents"] == 3 and wf.params["cluster_size"] == 9
    assert all(job.arrival_s <= exp2_sweep.DURATION_S for job in wf.jobs)  # the harness posts every job in the file
    assert all(len(job.plan) == 3 for job in wf.jobs)
    assert len({job.job_id for job in wf.jobs}) == len(wf.jobs)


def test_the_workload_is_the_same_for_every_reuse_mode_and_reproducible():
    assert points.workload_json("merge", 0) == points.workload_json("merge", 0)
    assert points.workload_json("merge", 0) != points.workload_json("merge", 1)


@pytest.mark.parametrize("name", list(points.POINTS))
def test_the_file_holds_exactly_the_jobs_the_simulator_runs(name):
    """repeat_within and repeat_across are measured on the jobs run_jobs simulated, so equal values mean equal jobs."""
    jobs = from_json(points.workload_json(name, 2))
    sim = run_jobs(seed=2, drain=True, **points.sim_params(name, "none"))
    assert sim["repeat_within"] == pytest.approx(repeat_fraction_within(jobs))
    assert sim["repeat_across"] == pytest.approx(repeat_fraction_across(jobs))
    assert sim["on_time_correct"] + sim["wrong_briefs"] + sim["late"] + sim["expired"] + sim["failed"] == len(jobs)


def test_sim_params_are_the_sweeps_own_with_the_reuse_mode_set():
    params = points.sim_params("wide", "cache")
    assert params == dict(exp2_sweep.settings())[points.label("wide", "cache")]
    assert params["reuse_mode"] == "cache" and params["workers"] == exp2_sweep.WORKERS


def test_make_workloads_writes_one_file_per_point_and_seed(tmp_path):
    written = make_workloads.write_all(tmp_path)
    assert len(written) == len(points.POINTS) * len(points.SEEDS)
    for path in written:
        assert path.parent == tmp_path and path.suffix == ".json"
        c.WorkloadFile.from_json(path.read_text())
    assert (tmp_path / "base-seed0.json").exists()


def test_the_run_is_short_enough_to_repeat_at_the_deployed_time_scale():
    assert points.TIME_SCALE >= 0.1  # the contract: below this the HTTP overhead is a large share of each gap
    assert exp2_sweep.DURATION_S * points.TIME_SCALE <= 300  # a point is five real minutes at most, plus the drain
