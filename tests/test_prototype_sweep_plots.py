"""The Experiment 2 and 3 figures (task S5). Loading and aggregating the CSV needs only the stdlib;
rendering needs matplotlib (not a project dependency), so those tests skip without it."""
from pathlib import Path

import pytest

import plot_exp2
import plot_exp3
import sweep

RESULTS = Path(__file__).resolve().parents[1] / "results" / "prototype"
E2_CSV = RESULTS / "exp2_sweep_2026-11-28.csv"
E3_CSV = RESULTS / "exp3_gather_2026-11-28.csv"


def row(setting, seed, **values):
    base = {"run_id": f"t:{setting}:seed{seed}", "setting": setting, "seed": seed}
    base.update(values)
    return base


# ------------------------------------------------------------ Experiment 2 -----


def test_exp2_panels_normalize_by_the_offered_load_and_take_median_and_range_over_seeds():
    # N=3, k=3: offered load is 1.5 * 20 / 9 = 3.333 jobs a minute
    setting = "reuse=cache,N=3,c=9,pool=hot"
    rows = [row(setting, s, complete_briefs_per_min=v) for s, v in zip((0, 1, 2), (1.0, 2.0, 3.0))]
    panels = plot_exp2.panels(rows)
    (n, median, low, high) = panels[("hot", 9)]["cache"][0]
    assert n == 3
    assert median == pytest.approx(2.0 / (1.5 * 20 / 9))
    assert (low, high) == (pytest.approx(1.0 / (1.5 * 20 / 9)), pytest.approx(3.0 / (1.5 * 20 / 9)))


def test_exp2_panels_cover_every_pool_cluster_and_mode_in_the_frozen_csv():
    panels = plot_exp2.panels(sweep.read_rows(E2_CSV))
    assert sorted(panels) == sorted((p, c) for p in ("mostly_unique", "hot") for c in (3, 9, 30))
    for series in panels.values():
        assert sorted(series) == ["cache", "cache_merge", "none"]
        for points in series.values():
            assert [p[0] for p in points] == [1, 3, 5, 10]  # fan-out order


def test_exp2_no_reuse_is_below_its_ceiling_share_everywhere_in_the_frozen_csv():
    ceiling_share = 1 / 1.5  # no reuse can serve at most 20 / (N k) of the 1.5 * 20 / (N k) offered
    panels = plot_exp2.panels(sweep.read_rows(E2_CSV))
    assert all(point[1] <= ceiling_share for series in panels.values() for point in series["none"])


def test_exp2_renders_a_png(tmp_path):
    pytest.importorskip("matplotlib")
    out = tmp_path / "e2.png"
    plot_exp2.render(plot_exp2.panels(sweep.read_rows(E2_CSV)), out)
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and out.stat().st_size > 20_000


# ------------------------------------------------------------ Experiment 3 -----


def test_exp3_panels_group_by_metric_load_and_policy_in_slowdown_order():
    rows = []
    for slowdown, values in ((1, (1.0, 2.0, 3.0)), (5, (4.0, 5.0, 6.0))):
        for seed, v in zip((0, 1, 2), values):
            rows.append(row(f"gather=wait_all,slowdown={slowdown},load=heavy", seed, briefs_per_min=v))
    series = plot_exp3.panels(rows, "briefs_per_min")["heavy"]["wait_all"]
    assert series == [(1.0, 2.0, 1.0, 3.0), (5.0, 5.0, 4.0, 6.0)]


def test_exp3_panels_cover_every_policy_and_slowdown_in_the_frozen_csv():
    for metric in plot_exp3.METRICS:
        panels = plot_exp3.panels(sweep.read_rows(E3_CSV), metric)
        assert sorted(panels) == ["heavy", "moderate"]
        for by_policy in panels.values():
            assert sorted(by_policy) == ["deadline_partial", "wait_all"]
            assert all([p[0] for p in pts] == [1.0, 2.0, 5.0] for pts in by_policy.values())


def test_exp3_renders_a_png(tmp_path):
    pytest.importorskip("matplotlib")
    out = tmp_path / "e3.png"
    plot_exp3.render(sweep.read_rows(E3_CSV), out)
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and out.stat().st_size > 20_000
