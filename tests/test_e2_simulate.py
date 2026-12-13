"""The simulator reference for the deployed Experiment 2 points (task S9), counted like the replay harness."""
from pathlib import Path

import pytest

import sweep
from experiments.e2 import points, simulate
from researchdesk import contracts as c
from system import run_jobs

RESULTS = Path(__file__).resolve().parents[1] / "results" / "prototype"
DRAIN_CSV = RESULTS / "e2_points_sim_drain_2026-11-28.csv"
WINDOW_CSV = RESULTS / "exp2_sweep_2026-11-28.csv"  # the frozen E2 sweep: window counting, the same settings


def test_a_small_build_has_one_contract_row_per_mode_and_seed_and_is_clean():
    rows = simulate.build_rows(names=["base"], seeds=(0,))
    assert [r["setting"] for r in rows] == [points.label("base", m) for m in points.REUSE_MODES]
    for row in rows:
        assert list(row) == list(c.HARNESS_CSV_COLUMNS)
        assert row["violations"] == 0 and row["wrong_briefs"] == 0


def test_the_frozen_reference_covers_every_point_mode_and_seed():
    rows = sweep.read_rows(DRAIN_CSV)
    assert len(rows) == len(points.POINTS) * len(points.REUSE_MODES) * len(points.SEEDS)
    assert {r["setting"] for r in rows} == {points.label(n, m) for n in points.POINTS for m in points.REUSE_MODES}
    assert all(r["violations"] == 0 and r["wrong_briefs"] == 0 for r in rows)


@pytest.mark.parametrize("name,mode", [("base", "cache_merge"), ("wide", "none")])
def test_reruns_match_the_frozen_reference(name, mode):
    frozen = {(r["setting"], r["seed"]): r for r in sweep.read_rows(DRAIN_CSV)}
    for seed in points.SEEDS:
        result = run_jobs(seed=seed, drain=True, **points.sim_params(name, mode))
        row = frozen[(points.label(name, mode), seed)]
        assert round(result["briefs_per_min"], 4) == row["briefs_per_min"]
        assert result["upstream_calls"] == row["upstream_calls"] and result["cache_hits"] == row["cache_hits"]


def test_counting_like_the_harness_never_gives_fewer_briefs_than_counting_the_window():
    """Same jobs, same simulation: draining only adds jobs that finish after the window."""
    window = {(r["setting"], r["seed"]): r for r in sweep.read_rows(WINDOW_CSV)}
    for r in sweep.read_rows(DRAIN_CSV):
        w = window[(r["setting"], r["seed"])]
        assert r["briefs_per_min"] >= w["briefs_per_min"] - 1e-9, r["run_id"]
        assert r["upstream_calls"] >= w["upstream_calls"], r["run_id"]
