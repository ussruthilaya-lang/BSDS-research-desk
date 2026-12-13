"""Simulator against deployed (task S9): the percentage difference per point and the 15% rule."""
import math

import pytest

import sweep
from experiments.e2 import compare, points

LABEL_A = points.label("base", "cache")
LABEL_B = points.label("merge", "cache_merge")


def rows(label, values, metric="briefs_per_min", **extra):
    """One row per seed, with the metric and any other column given as a list or a single value."""
    out = []
    for seed, value in enumerate(values):
        row = {"run_id": f"{label}:{seed}", "setting": label, "seed": seed, metric: value}
        row.update({k: (v[seed] if isinstance(v, list) else v) for k, v in extra.items()})
        out.append(row)
    return out


def point(result, label=LABEL_A):
    return next(p for p in result.points if p.setting == label)


# ---------------------------------------------------------- the difference -----


def test_identical_results_differ_by_zero_and_are_within_tolerance():
    sim = rows(LABEL_A, [3.0, 3.2, 3.1])
    result = compare.compare(sim, rows(LABEL_A, [3.0, 3.2, 3.1]))
    p = point(result)
    assert (p.simulator, p.deployed, p.difference, p.within) == (3.1, 3.1, 0.0, True)


def test_the_difference_is_deployed_minus_simulator_over_simulator():
    result = compare.compare(rows(LABEL_A, [2.0, 2.0, 2.0]), rows(LABEL_A, [2.2, 2.2, 2.2]))
    assert point(result).difference == pytest.approx(0.10)  # deployed is 10% above the simulator
    result = compare.compare(rows(LABEL_A, [2.0] * 3), rows(LABEL_A, [1.5] * 3))
    assert point(result).difference == pytest.approx(-0.25)


@pytest.mark.parametrize("deployed,within", [(2.3, True), (2.31, False), (1.7, True), (1.69, False), (2.0, True)])
def test_a_point_is_within_tolerance_up_to_and_including_fifteen_percent(deployed, within):
    result = compare.compare(rows(LABEL_A, [2.0] * 3), rows(LABEL_A, [deployed] * 3))
    assert point(result).within is within


def test_the_tolerance_can_be_changed():
    sim, dep = rows(LABEL_A, [2.0] * 3), rows(LABEL_A, [2.5] * 3)
    assert point(compare.compare(sim, dep)).within is False
    assert point(compare.compare(sim, dep, tolerance=0.30)).within is True


def test_the_median_over_seeds_is_used_not_the_mean():
    result = compare.compare(rows(LABEL_A, [2.0, 2.0, 50.0]), rows(LABEL_A, [2.0, 2.1, 1.9]))
    p = point(result)
    assert (p.simulator, p.deployed, p.n_sim, p.n_deployed) == (2.0, 2.0, 3, 3)


def test_zero_in_the_simulator_is_handled_without_dividing_by_zero():
    both_zero = point(compare.compare(rows(LABEL_A, [0.0] * 3), rows(LABEL_A, [0.0] * 3)))
    assert (both_zero.difference, both_zero.within) == (0.0, True)
    dep_only = point(compare.compare(rows(LABEL_A, [0.0] * 3), rows(LABEL_A, [0.5] * 3)))
    assert (dep_only.difference, dep_only.within) == (None, False)  # no percentage exists, and it is not agreement


def test_other_metrics_can_be_compared():
    sim = rows(LABEL_A, [1.0] * 3, metric="complete_briefs_per_min")
    dep = rows(LABEL_A, [1.2] * 3, metric="complete_briefs_per_min")
    assert point(compare.compare(sim, dep, metric="complete_briefs_per_min")).difference == pytest.approx(0.2)


# ------------------------------------------------------ what is compared --------


def test_settings_not_yet_run_on_the_deployed_system_are_listed_as_pending():
    sim = rows(LABEL_A, [1.0] * 3) + rows(LABEL_B, [2.0] * 3)
    result = compare.compare(sim, rows(LABEL_A, [1.0] * 3))
    assert [p.setting for p in result.points] == [LABEL_A] and result.pending == [LABEL_B]


def test_a_deployed_setting_the_simulator_has_no_answer_for_is_an_error():
    with pytest.raises(ValueError, match="no simulator result"):
        compare.compare(rows(LABEL_A, [1.0] * 3), rows(LABEL_B, [1.0] * 3))


def test_the_edge_effect_compares_harness_style_counting_with_window_counting():
    sim = rows(LABEL_A, [4.0] * 3)  # drain: every job that finishes counts
    window = rows(LABEL_A, [3.4] * 3)
    p = point(compare.compare(sim, rows(LABEL_A, [4.0] * 3), window_rows=window))
    assert p.window == 3.4 and p.edge == pytest.approx((4.0 - 3.4) / 4.0)  # the window undercounts by 15%


# --------------------------------------------------------------- diagnosis -----


def test_diagnose_ranks_the_columns_by_how_far_deployed_is_from_the_simulator():
    sim = rows(LABEL_A, [3.0] * 3, upstream_calls=100, cache_hits=500, expired=2, wasted_calls=10)
    dep = rows(LABEL_A, [2.0] * 3, upstream_calls=105, cache_hits=250, expired=2, wasted_calls=30)
    ranked = compare.diagnose(sim, dep, LABEL_A)
    columns = [d.column for d in ranked]
    assert columns[0] == "wasted_calls" and columns.index("cache_hits") < columns.index("upstream_calls")
    top = ranked[0]
    assert (top.simulator, top.deployed) == (10, 30) and top.difference == pytest.approx(2.0)


def test_diagnose_skips_columns_missing_from_both_and_zero_baselines_sort_last():
    sim = rows(LABEL_A, [1.0] * 3, expired=0)
    dep = rows(LABEL_A, [1.0] * 3, expired=4)
    ranked = compare.diagnose(sim, dep, LABEL_A)
    assert [d.column for d in ranked] == ["expired"]
    assert ranked[0].difference is None  # 0 to 4 has no percentage


# ------------------------------------------------------------------ report -----


def test_the_markdown_table_lists_every_point_with_a_signed_percentage_and_a_flag():
    sim = rows(LABEL_A, [2.0] * 3) + rows(LABEL_B, [2.0] * 3)
    dep = rows(LABEL_A, [2.2] * 3) + rows(LABEL_B, [3.0] * 3)
    text = compare.markdown(compare.compare(sim, dep))
    assert LABEL_A in text and LABEL_B in text
    assert "+10.0%" in text and "+50.0%" in text
    lines = {ln.split("|")[1].strip(): ln for ln in text.splitlines() if ln.startswith("| reuse=")}
    assert "yes" in lines[LABEL_A].lower() and "no" in lines[LABEL_B].lower()
    assert "1 of 2 points are beyond 15%" in text


def test_the_markdown_says_when_a_setting_has_not_run_yet():
    text = compare.markdown(compare.compare(rows(LABEL_A, [1.0] * 3) + rows(LABEL_B, [1.0] * 3), rows(LABEL_A, [1.0] * 3)))
    assert "Not yet run on the deployed system" in text and LABEL_B in text


def test_the_command_line_writes_the_table_and_strict_fails_on_a_point_beyond_tolerance(tmp_path):
    from system import csv_row, run_jobs

    empty = run_jobs(workers=1, rate_per_min=1, n_subagents=1, k=1, cluster_size=1, pool_size=5, skew=0.0,
                     duration_s=60, n_jobs=0)  # a real result with every contract column, then the metric set by hand
    contract = lambda value: [csv_row(dict(empty, briefs_per_min=value), run_id=f"x:{s}", setting=LABEL_A, seed=s)
                              for s in range(3)]
    sim_csv, dep_csv, out = tmp_path / "sim.csv", tmp_path / "dep.csv", tmp_path / "table.md"
    sweep.write_rows(sim_csv, contract(2.0))
    sweep.write_rows(dep_csv, contract(3.0))
    assert compare.main(["--sim", str(sim_csv), "--deployed", str(dep_csv), "--out", str(out)]) == 0
    assert "+50.0%" in out.read_text()
    assert compare.main(["--sim", str(sim_csv), "--deployed", str(dep_csv), "--out", str(out), "--strict"]) == 1


def test_the_edge_effect_is_never_shown_as_negative_zero():
    sim = rows(LABEL_A, [1.03] * 3)
    p = point(compare.compare(sim, sim, window_rows=rows(LABEL_A, [1.03] * 3)))
    assert p.edge == 0.0 and math.copysign(1.0, p.edge) == 1.0
    assert "-0.0%" not in compare.markdown(compare.compare(sim, sim, window_rows=rows(LABEL_A, [1.03] * 3)))


def test_the_edge_effect_on_the_deployed_points_is_between_zero_and_ten_percent():
    """What experiments/e2/README.md says about the counting convention."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "results" / "prototype"
    result = compare.compare(sweep.read_rows(root / "e2_points_sim_drain_2026-11-28.csv"),
                             sweep.read_rows(root / "e2_points_sim_drain_2026-11-28.csv"),
                             window_rows=sweep.read_rows(root / "exp2_sweep_2026-11-28.csv"))
    edges = [p.edge for p in result.points]
    assert len(edges) == 9 and min(edges) >= 0.0 and max(edges) == pytest.approx(0.10, abs=0.005)
    assert "0% to 10%" in (Path(__file__).resolve().parents[1] / "experiments" / "e2" / "README.md").read_text()


def test_the_frozen_reference_compared_with_itself_agrees_everywhere():
    from pathlib import Path

    sim = sweep.read_rows(Path(__file__).resolve().parents[1] / "results" / "prototype" / "e2_points_sim_drain_2026-11-28.csv")
    result = compare.compare(sim, sim)
    assert len(result.points) == len(points.POINTS) * len(points.REUSE_MODES)
    assert all(p.within and (p.difference in (0.0, None) or math.isclose(p.difference, 0.0)) for p in result.points)
    assert result.pending == []
