"""Regression guard for the frozen Experiment 2 and 3 sweeps (task S5).

results/prototype/exp2_sweep_2026-11-28.csv and exp3_gather_2026-11-28.csv are the runs behind the
figures. If a change is meant to alter them, say so in the PR and add new dated files; never edit
these. The second half pins the findings we report to the data, so a rerun that breaks one is noticed.
"""
from pathlib import Path

import pytest

import exp2_sweep
import exp3
import sweep
from researchdesk import contracts as c
from system import run_jobs

RESULTS = Path(__file__).resolve().parents[1] / "results" / "prototype"
E2 = sweep.read_rows(RESULTS / "exp2_sweep_2026-11-28.csv")
E3 = sweep.read_rows(RESULTS / "exp3_gather_2026-11-28.csv")


def by_setting_and_seed(rows):
    return {(r["setting"], r["seed"]): r for r in rows}


# ---------------------------------------------------------- the files -----------


def test_the_csvs_have_one_contract_row_per_run():
    assert len(E2) == len(list(exp2_sweep.settings())) * len(exp2_sweep.SEEDS) == 216
    assert len(E3) == len(list(exp3.settings())) * len(exp3.SEEDS) == 36
    for path in ("exp2_sweep_2026-11-28.csv", "exp3_gather_2026-11-28.csv"):
        header = (RESULTS / path).read_text().splitlines()[0].split(",")
        assert header == list(c.HARNESS_CSV_COLUMNS)


def test_every_recorded_run_has_no_wrong_briefs_and_no_provider_violations():
    for r in E2 + E3:
        assert r["wrong_briefs"] == 0 and r["violations"] == 0, r["run_id"]


@pytest.mark.parametrize(
    "label",
    ["reuse=cache_merge,N=3,c=9,pool=mostly_unique", "reuse=none,N=10,c=30,pool=hot", "reuse=cache,N=5,c=3,pool=hot"],
)
def test_exp2_reruns_match_the_frozen_csv(label):
    params = dict(exp2_sweep.settings())[label]
    frozen = by_setting_and_seed(E2)
    for seed in exp2_sweep.SEEDS:
        result = run_jobs(seed=seed, **params)
        row = frozen[(label, seed)]
        assert round(result["complete_briefs_per_min"], 4) == row["complete_briefs_per_min"]
        assert result["upstream_calls"] == row["upstream_calls"]
        assert result["cache_hits"] == row["cache_hits"] and result["merged"] == row["merged"]


@pytest.mark.parametrize(
    "label", ["gather=deadline_partial,slowdown=5,load=heavy", "gather=wait_all,slowdown=2,load=moderate"]
)
def test_exp3_reruns_match_the_frozen_csv(label):
    params = dict(exp3.settings())[label]
    frozen = by_setting_and_seed(E3)
    for seed in exp3.SEEDS:
        result = run_jobs(seed=seed, **params)
        row = frozen[(label, seed)]
        assert round(result["briefs_per_min"], 4) == row["briefs_per_min"]
        assert result["late"] == row["late"] and result["upstream_calls"] == row["upstream_calls"]


# ------------------------------------------------ findings pinned to the data ----


def e3_pairs():
    """(wait_all row, deadline_partial row) for every slowdown, load and seed: same seed, same workload."""
    frozen = by_setting_and_seed(E3)
    for load in exp3.LOADS:
        for slowdown in exp3.SLOWDOWNS:
            for seed in exp3.SEEDS:
                yield (
                    frozen[(f"gather=wait_all,slowdown={slowdown:g},load={load}", seed)],
                    frozen[(f"gather=deadline_partial,slowdown={slowdown:g},load={load}", seed)],
                )


def test_e3_partial_gather_never_finishes_fewer_briefs_on_time_and_never_has_a_late_one():
    pairs = list(e3_pairs())
    assert len(pairs) == 18
    assert all(partial["briefs_per_min"] >= wait["briefs_per_min"] for wait, partial in pairs)
    assert all(partial["late"] == 0 for _, partial in pairs)
    assert any(wait["late"] > 0 for wait, _ in pairs)  # wait_all does produce late briefs; that is what partial avoids


def test_e3_partial_gather_gains_no_complete_briefs_and_loses_at_most_one_per_run():
    one_brief = 1 / 30 + 1e-9  # a 30 minute window: one brief is 1/30 of a brief a minute
    for wait, partial in e3_pairs():
        assert partial["complete_briefs_per_min"] <= wait["complete_briefs_per_min"] + 1e-9  # never more
        assert partial["complete_briefs_per_min"] >= wait["complete_briefs_per_min"] - one_brief  # at most one fewer


def test_e3_the_price_of_partial_gather_is_completeness_and_it_is_largest_at_5x_heavy():
    means = sweep.median_by(E3, lambda r: r["setting"], "completeness_mean")
    assert all(means[f"gather=wait_all,slowdown={s:g},load={ld}"] == 1.0 for s in exp3.SLOWDOWNS for ld in exp3.LOADS)
    partial = {k: v for k, v in means.items() if "deadline_partial" in k}
    assert all(0.5 < v < 1.0 for v in partial.values())
    assert min(partial, key=partial.get) == "gather=deadline_partial,slowdown=5,load=heavy"


def e2_triples():
    frozen = by_setting_and_seed(E2)
    for label, params in exp2_sweep.settings(reuse_modes=("none",)):
        for seed in exp2_sweep.SEEDS:
            yield tuple(
                frozen[(label.replace("reuse=none", f"reuse={mode}"), seed)] for mode in exp2_sweep.REUSE_MODES
            ), params


def test_e2_the_cache_is_never_worse_than_no_reuse_and_no_reuse_never_beats_its_ceiling():
    for (none, cache, merge), params in e2_triples():
        ceiling = 20 / (params["n_subagents"] * params["k"])
        assert cache["complete_briefs_per_min"] >= none["complete_briefs_per_min"]
        assert none["complete_briefs_per_min"] <= ceiling


def test_e2_merging_is_at_least_as_good_as_the_cache_except_a_few_one_subagent_runs():
    worse = [
        (sweep.parse_setting(merge["setting"]), merge["complete_briefs_per_min"] - cache["complete_briefs_per_min"])
        for (none, cache, merge), _ in e2_triples()
        if merge["complete_briefs_per_min"] < cache["complete_briefs_per_min"]
    ]
    assert len(worse) == 4
    assert all(p["N"] == "1" and p["pool"] == "mostly_unique" for p, _ in worse)  # nothing to merge inside one subagent
    assert all(-0.11 < delta < 0 for _, delta in worse)  # one to three briefs over the 30 minutes


def test_e2_reuse_lifts_many_runs_above_the_no_reuse_ceiling_and_merging_lifts_more():
    above = {m: 0 for m in exp2_sweep.REUSE_MODES}
    for triple, params in e2_triples():
        ceiling = 20 / (params["n_subagents"] * params["k"])
        for mode, row in zip(exp2_sweep.REUSE_MODES, triple):
            above[mode] += row["complete_briefs_per_min"] > ceiling
    assert above == {"none": 0, "cache": 44, "cache_merge": 53}


def test_e2_merging_helps_in_the_mostly_unique_pool_where_the_only_overlap_is_inside_a_job():
    """Only merging catches repeats that happen at the same moment inside one job. The gain is smallest
    for c = 30 (fewest within-job repeats) but not monotonic in c: at N = 3 it is +0.54, +0.87, +0.16 for
    c = 3, 9, 30, so only the c = 9 versus c = 30 comparison is pinned."""
    med = sweep.median_by(E2, lambda r: r["setting"], "complete_briefs_per_min")
    gain = {c_: med[f"reuse=cache_merge,N=3,c={c_},pool=mostly_unique"] - med[f"reuse=cache,N=3,c={c_},pool=mostly_unique"]
            for c_ in (3, 9, 30)}
    assert gain[9] > gain[30] > 0  # a bigger cluster means fewer within-job repeats, so less for merging to catch
    assert gain[9] > 0.5


def test_e2_without_reuse_the_gateway_queue_is_set_by_the_worker_slots_and_never_reaches_its_bound():
    """What docs/PLAN.md says after the TA's feedback: with 16 worker slots the queue sits at the gateway,
    near the number of slots, for every fan-out, and the bound (RD_QUEUE_MAX = 50) is never reached, so no
    job fails for a full queue and admission control is the control that matters."""
    import statistics

    none = [r for r in E2 if sweep.parse_setting(r["setting"])["reuse"] == "none"]
    assert len(none) == 72
    by_n: dict = {}
    for r in none:
        by_n.setdefault(sweep.parse_setting(r["setting"])["N"], []).append(r["max_queue_depth"])
    assert sorted(by_n) == ["1", "10", "3", "5"]
    for n, depths in by_n.items():
        assert statistics.median(depths) == 14, n
        assert max(depths) <= exp2_sweep.WORKERS - 1, n  # one slot's search is in flight, the rest are queued
    assert all(r["max_queue_depth"] < 50 for r in none)
    assert all(r["failed"] == 0 for r in none)


def test_e2_without_reuse_most_calls_are_wasted_at_every_fan_out():
    import statistics

    for n in ("1", "3", "5", "10"):
        shares = [r["wasted_calls"] / r["upstream_calls"] for r in E2
                  if sweep.parse_setting(r["setting"])["reuse"] == "none" and sweep.parse_setting(r["setting"])["N"] == n]
        assert 0.6 < statistics.median(shares) < 0.9, n  # about two thirds to seven eighths, 1.5x overload
