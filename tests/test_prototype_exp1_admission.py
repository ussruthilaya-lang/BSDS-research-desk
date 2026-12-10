"""The E1 admission sweep and its figure. results/prototype/exp1_admission_2026-12-09.csv is the run behind
the figure: if a change is meant to alter it, say so in the PR and add a new dated file; never edit this one.
The last tests pin the findings we report to the data."""
from pathlib import Path

import pytest

import exp1_admission
import plot_exp1_admission
import sweep
from researchdesk import contracts as c
from system import run_jobs

CSV = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp1_admission_2026-12-09.csv"
ROWS = sweep.read_rows(CSV)


def median(metric, workers, rate, mode):
    return sweep.median_by(ROWS, lambda r: r["setting"], metric)[f"workers={workers},rate={rate:g},admission={mode}"]


def test_the_csv_has_one_contract_row_per_run():
    assert len(ROWS) == len(list(exp1_admission.settings())) * len(exp1_admission.SEEDS) == 216
    assert CSV.read_text().splitlines()[0].split(",") == list(c.HARNESS_CSV_COLUMNS)


def test_every_recorded_run_has_no_wrong_briefs_and_no_provider_violations():
    for r in ROWS:
        assert r["wrong_briefs"] == 0 and r["violations"] == 0, r["run_id"]


@pytest.mark.parametrize("label", ["workers=1,rate=3,admission=backlog", "workers=4,rate=6,admission=off"])
def test_reruns_match_the_frozen_csv(label):
    params = dict(exp1_admission.settings())[label]
    frozen = {(r["setting"], r["seed"]): r for r in ROWS}
    for seed in exp1_admission.SEEDS:
        result = run_jobs(seed=seed, **params)
        for column in ("briefs_per_min", "wasted_calls", "rejected", "upstream_calls"):
            assert frozen[(label, seed)][column] == pytest.approx(result[column], abs=1e-3), column


def test_panels_group_by_workers_and_admission_with_median_and_range():
    setting = "workers=2,rate=3,admission=off"
    rows = [{"run_id": f"t{s}", "setting": setting, "seed": s, "briefs_per_min": v} for s, v in zip((0, 1, 2), (1.0, 2.0, 3.0))]
    assert plot_exp1_admission.panels(rows, "briefs_per_min") == {2: {"off": [(3.0, 2.0, 1.0, 3.0)]}}


# ------------------------------------------------------------ the findings ------


def test_the_contract_estimate_never_rejects_a_job():
    assert all(r["rejected"] == 0 for r in ROWS if "admission=on" in r["setting"])
    for w in exp1_admission.WORKERS:
        for rate in exp1_admission.RATES:
            assert median("briefs_per_min", w, rate, "on") == median("briefs_per_min", w, rate, "off")


def test_without_admission_throughput_collapses_past_the_ceiling():
    for w in exp1_admission.WORKERS:
        assert median("briefs_per_min", w, 6, "off") < 0.7 * max(
            median("briefs_per_min", w, rate, "off") for rate in exp1_admission.RATES)


def test_the_backlog_estimate_keeps_throughput_up_and_wastes_fewer_calls_when_overloaded():
    for w in exp1_admission.WORKERS:
        for rate in (3, 4, 6):  # past the provider ceiling of 2.2 jobs a minute
            assert median("briefs_per_min", w, rate, "backlog") > median("briefs_per_min", w, rate, "off")
            assert median("wasted_calls", w, rate, "backlog") < median("wasted_calls", w, rate, "off")
            assert median("rejected", w, rate, "backlog") > 0
    # four workers, six jobs a minute: the baseline has collapsed to a fifth of the backlog result
    assert median("briefs_per_min", 4, 6, "backlog") > 4 * median("briefs_per_min", 4, 6, "off")


def test_the_backlog_estimate_costs_nothing_below_the_ceiling():
    for w in exp1_admission.WORKERS:
        assert median("briefs_per_min", w, 0.5, "backlog") == median("briefs_per_min", w, 0.5, "off")


def test_the_figure_renders(tmp_path):
    pytest.importorskip("matplotlib")
    out = tmp_path / "fig.png"
    plot_exp1_admission.render(ROWS, out)
    assert out.stat().st_size > 10_000
