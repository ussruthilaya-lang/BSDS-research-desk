"""The Experiment 2 and 3 sweeps (task S5): grid shape, contract columns, clean rows, CSV helpers."""
import math
from pathlib import Path

import pytest

import exp2_sweep
import exp3
import sweep
from researchdesk import contracts as c
from system import run_jobs


def assert_clean(rows):
    for row in rows:
        assert list(row) == list(c.HARNESS_CSV_COLUMNS)
        assert row["violations"] == 0  # the provider's alarm: non-zero is a bug, not a result
        assert row["wrong_briefs"] == 0


# ------------------------------------------------------------- helpers ---------


def test_parse_setting_splits_key_value_pairs():
    assert sweep.parse_setting("reuse=cache,N=3,c=9,pool=hot") == {"reuse": "cache", "N": "3", "c": "9", "pool": "hot"}


def test_rows_keep_the_contract_columns_and_blank_values_that_do_not_exist(tmp_path):
    empty = dict(workers=1, rate_per_min=1, n_subagents=1, k=1, cluster_size=1, pool_size=5, skew=0.0,
                 duration_s=60, n_jobs=0)  # no jobs, so no brief: calls_per_brief and p95 have no value
    rows = sweep.run_sweep([("x=1", empty)], seeds=(0, 1), run=run_jobs, label="t")
    assert [r["run_id"] for r in rows] == ["t:x=1:seed0", "t:x=1:seed1"]  # one id per run
    path = tmp_path / "out.csv"
    sweep.write_rows(path, rows)
    assert path.read_text().splitlines()[0].split(",") == list(c.HARNESS_CSV_COLUMNS)
    back = sweep.read_rows(path)
    assert [r["seed"] for r in back] == [0, 1] and back[0]["setting"] == "x=1"
    assert math.isnan(back[0]["calls_per_brief"]) and math.isnan(back[0]["p95_latency_s"])
    assert back[0]["upstream_calls"] == 0.0


def test_median_by_groups_rows_and_takes_the_median():
    rows = [
        {"setting": "a", "seed": 0, "v": 1.0}, {"setting": "a", "seed": 1, "v": 5.0}, {"setting": "a", "seed": 2, "v": 3.0},
        {"setting": "b", "seed": 0, "v": 2.0},
    ]
    assert sweep.median_by(rows, lambda r: r["setting"], "v") == {"a": 3.0, "b": 2.0}


# ------------------------------------------------------------ Experiment 2 -----


def test_exp2_covers_every_combination_exactly_once():
    grid = list(exp2_sweep.settings())
    assert len(grid) == 3 * 4 * 3 * 2
    assert len({label for label, _ in grid}) == len(grid)
    assert {p["reuse_mode"] for _, p in grid} == {"none", "cache", "cache_merge"}
    assert {p["n_subagents"] for _, p in grid} == {1, 3, 5, 10}
    assert {p["cluster_size"] for _, p in grid} == {3, 9, 30}


def test_exp2_load_is_one_and_a_half_times_the_no_reuse_ceiling_for_every_fan_out():
    for _, p in exp2_sweep.settings():
        assert p["rate_per_min"] == pytest.approx(1.5 * 20 / (p["n_subagents"] * p["k"]))


def test_exp2_setting_labels_describe_their_parameters():
    for label, p in exp2_sweep.settings():
        parsed = sweep.parse_setting(label)
        assert parsed["reuse"] == p["reuse_mode"] and int(parsed["N"]) == p["n_subagents"]
        assert int(parsed["c"]) == p["cluster_size"] and parsed["pool"] in exp2_sweep.POOLS


def test_exp2_small_sweep_rows_are_clean_and_reproducible():
    grid = dict(fan_out=(1, 3), cluster_sizes=(3,), pools=("hot",))
    rows = exp2_sweep.build_rows(seeds=(0,), **grid)
    assert len(rows) == 3 * 2
    assert_clean(rows)
    assert repr(rows) == repr(exp2_sweep.build_rows(seeds=(0,), **grid))  # same seeds, same rows


# ------------------------------------------------------------ Experiment 3 -----


def test_exp3_covers_both_gather_policies_three_slowdowns_and_two_loads():
    grid = list(exp3.settings())
    assert len(grid) == 2 * 3 * 2
    assert {p["gather"] for _, p in grid} == {"wait_all", "deadline_partial"}
    assert {p["slowdown"] for _, p in grid} == {1.0, 2.0, 5.0}
    assert len({p["rate_per_min"] for _, p in grid}) == 2
    assert all(p["reuse_mode"] == "none" for _, p in grid)  # E3 isolates the gather policy


def test_exp3_small_sweep_rows_are_clean_and_reproducible():
    grid = dict(slowdowns=(1.0, 5.0), loads=("moderate",))
    rows = exp3.build_rows(seeds=(0,), **grid)
    assert len(rows) == 2 * 2 * 1
    assert_clean(rows)
    assert repr(rows) == repr(exp3.build_rows(seeds=(0,), **grid))


def test_exp3_partial_gather_never_has_a_late_brief():
    rows = exp3.build_rows(seeds=(0,), slowdowns=(1.0, 5.0), loads=("heavy",))
    for row in rows:
        if sweep.parse_setting(row["setting"])["gather"] == "deadline_partial":
            assert row["late"] == 0  # it stops at the deadline minus the margin and writes the brief in time
