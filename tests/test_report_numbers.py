"""The numbers in the report drafts (task S10) must match the frozen result files.

The report text is written by hand. These tests read its tables and its key figures back and compare them
with results/prototype/*.csv, so an edit to the text or a rerun of an experiment cannot leave them apart.
"""
import re
from pathlib import Path

import pytest

import sweep

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "prototype"
REPORT = ROOT / "docs" / "report"
E3 = sweep.read_rows(RESULTS / "exp3_gather_2026-11-28.csv")
E2 = sweep.read_rows(RESULTS / "exp2_sweep_2026-11-28.csv")


def table_rows(path: Path, first_cells: tuple) -> list[list[str]]:
    """The cells of every table row whose first cell is one of `first_cells`."""
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells and cells[0] in first_cells:
            rows.append(cells)
    return rows


def median(rows, setting, column):
    return sweep.median_by(rows, lambda r: r["setting"], column)[setting]


# ------------------------------------------------------------- Experiment 2 ----


def offered(n):
    return 1.5 * 20 / (n * 3)  # jobs a minute: 1.5 times what the provider serves without reuse


def share(pool, cluster, mode, n):
    """Median over the seeds of complete on-time briefs a minute, as a share of the offered jobs."""
    setting = f"reuse={mode},N={n},c={cluster},pool={pool}"
    return median(E2, setting, "complete_briefs_per_min") / offered(n)


POOL_NAMES = {"mostly unique": "mostly_unique", "hot": "hot"}


def test_e2_table_for_three_subagents_matches_the_frozen_csv():
    rows = table_rows(REPORT / "e2-reuse.md", tuple(POOL_NAMES))
    assert len(rows) == 6
    for pool, cluster, none, cache, merge in rows:
        pool, c = POOL_NAMES[pool], int(cluster)
        assert (none, cache, merge) == tuple(f"{share(pool, c, m, 3):.2f}" for m in ("none", "cache", "cache_merge"))


def test_e2_table_for_wide_jobs_matches_the_frozen_csv():
    rows = table_rows(REPORT / "e2-reuse.md", ("N=10, hot, c=9", "N=10, mostly unique, c=3"))
    assert len(rows) == 2
    for label, none, cache, merge in rows:
        _, pool, c = [part.strip() for part in label.split(",")]
        pool, c = POOL_NAMES[pool], int(c.split("=")[1])
        assert (none, cache, merge) == tuple(f"{share(pool, c, m, 10):.2f}" for m in ("none", "cache", "cache_merge"))


def test_e2_headline_numbers_in_the_text_match_the_data():
    text = prose(REPORT / "e2-reuse.md")
    settings = [(p, c, n) for p in POOL_NAMES.values() for c in (3, 9, 30) for n in (1, 3, 5, 10)]
    none_shares = [share(p, c, "none", n) for p, c, n in settings]
    assert (f"{min(none_shares):.2f}", f"{max(none_shares):.2f}") == ("0.03", "0.18") and "0.03 to 0.18" in text
    hot = [share("hot", c, m, n) for c in (3, 9, 30) for n in (1, 3, 5, 10) for m in ("cache", "cache_merge")]
    assert (f"{min(hot):.2f}", f"{max(hot):.2f}") == ("0.87", "1.14") and "0.87 to 1.14" in text

    above = {"none": 0, "cache": 0, "cache_merge": 0}
    runs = 0
    for r in E2:
        p = sweep.parse_setting(r["setting"])
        above[p["reuse"]] += r["complete_briefs_per_min"] > 20 / (int(p["N"]) * 3)
        runs += p["reuse"] == "none"
    assert runs == 72 and above == {"none": 0, "cache": 44, "cache_merge": 53}
    assert "0 of 72" in text and "44 of 72" in text and "53 of 72" in text

    gains = [round(share("mostly_unique", c, "cache_merge", 3) - share("mostly_unique", c, "cache", 3), 2) for c in (3, 9, 30)]
    assert gains == [0.16, 0.26, 0.05] and "+0.16, +0.26 and +0.05" in text


def test_e2_the_runs_where_merging_is_below_the_cache_are_the_four_the_text_reports():
    by = {}
    for r in E2:
        p = sweep.parse_setting(r["setting"])
        by[(p["reuse"], p["N"], p["c"], p["pool"], r["seed"])] = r["complete_briefs_per_min"]
    worse = [(k[1:], by[("cache_merge",) + k[1:]] - v) for k, v in by.items()
             if k[0] == "cache" and by[("cache_merge",) + k[1:]] < v - 1e-9]
    # each key is (N, c, pool, seed)
    assert len(worse) == 4 and all(k[0] == "1" and k[2] == "mostly_unique" for k, _ in worse)
    assert sorted({round(-d * 30) for _, d in worse}) == [1, 2, 3]  # briefs lost in 30 minutes
    text = prose(REPORT / "e2-reuse.md")
    assert "4 of 72" in text and "1 to 3 briefs" in text


# ----------------------------------------------- poster and blog repeat these ----

E2_NUMBERS = ("0 of 72", "44 of 72", "53 of 72", "0.03 to 0.18", "0.87 to 1.14")
E2_DEPLOYED_NUMBERS = ("27 runs", "7 of 9")
E3_NUMBERS = ("18 of 18", "0 to 10 briefs", "117 late briefs", "0.61")
SHORT_PIECES = [REPORT.parent / "poster" / "e2-e3-panels.md", REPORT.parent / "blog" / "e2-e3.md"]


@pytest.mark.parametrize("path", SHORT_PIECES, ids=lambda p: p.parent.name)
def test_poster_and_blog_use_the_numbers_of_the_report_and_say_what_is_not_measured(path):
    text = prose(path)
    for number in E2_NUMBERS + E2_DEPLOYED_NUMBERS:
        assert number in text and number in prose(REPORT / "e2-reuse.md"), (path.name, number)
    for number in E3_NUMBERS:
        assert number in text and number in prose(REPORT / "e3-gather.md"), (path.name, number)
    assert "staleness" in text.lower()  # not measured
    assert not re.search(r"\bpending\b", text.lower())  # the deployed comparison is done: no text may call it pending


# ------------------------------------------- Experiment 2 on the deployed system ----

DEPLOYED = sweep.read_rows(ROOT / "results" / "deployed" / "e2_compose_2026-12-12.csv")
SIM_DRAIN = sweep.read_rows(RESULTS / "e2_points_sim_drain_2026-11-28.csv")


def percent(value: float) -> str:
    text = f"{value:+.0f}%"
    return "0%" if text in ("+0%", "-0%") else text


def deployed_vs_simulator():
    from experiments.e2 import points

    sim = sweep.median_by(SIM_DRAIN, lambda r: r["setting"], "briefs_per_min")
    dep = sweep.median_by(DEPLOYED, lambda r: r["setting"], "briefs_per_min")
    for name in points.POINTS:
        for mode in points.REUSE_MODES:
            label = points.label(name, mode)
            yield f"{name} / {mode}", sim[label], dep[label], 100 * (dep[label] - sim[label]) / sim[label]


def test_e2_deployed_table_matches_the_two_csvs():
    expected = list(deployed_vs_simulator())
    assert len(expected) == 9
    cells = table_rows(REPORT / "e2-reuse.md", tuple(name for name, *_ in expected))
    assert len(cells) == 9
    for (name, sim, dep, diff), row in zip(expected, cells):
        assert row[:4] == [name, f"{sim:.2f}", f"{dep:.2f}", percent(diff)], row


def test_e2_deployed_headline_numbers_match_the_data():
    assert len(DEPLOYED) == 27 and all(float(r["violations"]) == 0 for r in DEPLOYED)
    within = sum(abs(diff) <= 15 for *_, diff in deployed_vs_simulator())
    assert within == 7
    outside = [name for name, *_, diff in deployed_vs_simulator() if abs(diff) > 15]
    assert outside == ["base / none", "merge / none"]
    text = prose(REPORT / "e2-reuse.md")
    assert "27 runs" in text and "7 of 9" in text and "not measured" in text


# ------------------------------------------------------- the bottleneck result ----


def test_bottleneck_table_matches_the_frozen_csv():
    import statistics

    import queue_bottleneck as qb

    import csv

    with (RESULTS / "bottleneck_2026-12-13.csv").open(newline="") as f:
        data = list(csv.DictReader(f))
    med = lambda setting, col: statistics.median(float(r[col]) for r in data if r["setting"] == setting)
    expected = []
    for label, params in qb.settings():
        n, load = params["n_subagents"], label.split("load=")[1].split(",")[0]
        expected.append([f"N={n} / {load}x", f"{med(label, 'complete_briefs_per_min'):.2f}",
                         f"{med(label, 'wasted_share'):.2f}", f"{med(label, 'max_gateway_queue'):.0f}",
                         f"{med(label, 'max_tasks_waiting'):.0f}"])
    cells = table_rows(REPORT / "bottleneck.md", tuple(row[0] for row in expected))
    assert [c[:5] for c in cells] == expected


# ------------------------------------------------------------- Experiment 3 ----


def test_e3_table_matches_the_frozen_csv():
    rows = table_rows(REPORT / "e3-gather.md", ("moderate", "heavy"))
    assert len(rows) == 6
    for load, slowdown, w_on, p_on, w_cmp, p_cmp, p_completeness, w_late in rows:
        wait = f"gather=wait_all,slowdown={slowdown.rstrip('x')},load={load}"
        part = f"gather=deadline_partial,slowdown={slowdown.rstrip('x')},load={load}"
        assert w_on == f"{median(E3, wait, 'briefs_per_min'):.2f}", (load, slowdown)
        assert p_on == f"{median(E3, part, 'briefs_per_min'):.2f}", (load, slowdown)
        assert w_cmp == f"{median(E3, wait, 'complete_briefs_per_min'):.2f}", (load, slowdown)
        assert p_cmp == f"{median(E3, part, 'complete_briefs_per_min'):.2f}", (load, slowdown)
        assert p_completeness == f"{median(E3, part, 'completeness_mean'):.2f}", (load, slowdown)
        assert w_late == f"{median(E3, wait, 'late'):.0f}", (load, slowdown)


def e3_pairs():
    by = {}
    for r in E3:
        p = sweep.parse_setting(r["setting"])
        by[(p["gather"], p["slowdown"], p["load"], r["seed"])] = r
    for (gather, slowdown, load, seed), partial in by.items():
        if gather == "deadline_partial":
            yield by[("wait_all", slowdown, load, seed)], partial


def prose(path: Path) -> str:
    """The file's text with line wrapping removed, so a phrase can be looked up whatever its line breaks."""
    return " ".join(path.read_text(encoding="utf-8").split())


def test_e3_headline_numbers_in_the_text_match_the_data():
    text = prose(REPORT / "e3-gather.md")
    pairs = list(e3_pairs())
    assert len(pairs) == 18 and "18 of 18" in text
    assert all(p["briefs_per_min"] >= w["briefs_per_min"] for w, p in pairs)
    gains = [round((p["briefs_per_min"] - w["briefs_per_min"]) * 30) for w, p in pairs]  # briefs in 30 minutes
    assert (min(gains), max(gains)) == (0, 10) and "0 to 10 briefs" in text
    assert sum(w["late"] for w, _ in pairs) == 117 and "117 late briefs" in text
    assert all(p["late"] == 0 for _, p in pairs)
    equal = sum(abs(p["complete_briefs_per_min"] - w["complete_briefs_per_min"]) < 1e-9 for w, p in pairs)
    assert equal == 15 and "15 of the 18" in text
    heavy5_w = median(E3, "gather=wait_all,slowdown=5,load=heavy", "briefs_per_min")
    heavy5_p = median(E3, "gather=deadline_partial,slowdown=5,load=heavy", "briefs_per_min")
    assert round(heavy5_p / heavy5_w - 1, 2) == 0.80 and "80%" in text
    assert f"{median(E3, 'gather=deadline_partial,slowdown=5,load=heavy', 'completeness_mean'):.2f}" == "0.61"
    expired_w = median(E3, "gather=wait_all,slowdown=1,load=heavy", "expired")
    expired_p = median(E3, "gather=deadline_partial,slowdown=1,load=heavy", "expired")
    assert (expired_w, expired_p) == (8, 14) and "14 expired jobs against 8" in text


def test_e2_shares_above_one_are_explained_by_the_random_number_of_arrivals():
    """The share divides by the nominal arrival rate; the jobs that actually arrive are random (Poisson)."""
    import exp2_sweep
    from system import jobs_for_run

    params = dict(exp2_sweep.settings())["reuse=cache_merge,N=3,c=30,pool=hot"]
    arrived = {s: len(jobs_for_run(rate_per_min=params["rate_per_min"], n_subagents=3, k=params["k"],
                                   cluster_size=params["cluster_size"], pool_size=params["pool_size"],
                                   skew=params["skew"], duration_s=params["duration_s"], seed=s, within_window=True))
               for s in (0, 1)}
    assert arrived == {0: 115, 1: 123}  # against 100 expected at 3.33 jobs a minute for 30 minutes
    text = prose(REPORT / "e2-reuse.md")
    assert "above 1" in text and "115" in text and "123" in text and "100" in text


# ------------------------------------------------------------ staleness sweep ----


def test_staleness_table_matches_the_frozen_csv():
    import csv
    import statistics

    import exp2_staleness as ex

    with (RESULTS / "exp2_staleness_2026-12-13.csv").open(newline="") as f:
        data = list(csv.DictReader(f))
    med = lambda ttl, every, col: statistics.median(float(r[col]) for r in data
                                                    if r["ttl_s"] == str(ttl) and r["version_every_s"] == str(every))
    expected = []
    for ttl in ex.TTLS:
        row = [f"{ttl} s", f"{med(ttl, 0, 'upstream_calls'):.0f}", f"{med(ttl, 0, 'cache_hits'):.0f}"]
        row += [f"{med(ttl, every, 'stale_share'):.2f}" for every in ex.VERSION_EVERY if every]
        expected.append(row)
    cells = table_rows(REPORT / "e2-reuse.md", tuple(r[0] for r in expected))
    assert [c[:6] for c in cells] == expected
    assert "stale" in prose(REPORT / "e2-reuse.md").lower()


# ------------------------------------------------------- Experiment 2 on AWS ----

AWS = sweep.read_rows(ROOT / "results" / "deployed" / "e2_aws_2026-12-13.csv")
AWS_GAPS = sweep.read_rows(ROOT / "results" / "deployed" / "e2_aws_2026-12-13_gaps.csv")


def seed0(rows):
    return {r["setting"]: float(r["briefs_per_min"]) for r in rows if float(r["seed"]) == 0}


def test_e2_aws_table_matches_the_three_csvs():
    from experiments.e2 import points

    sim, comp, aws = seed0(SIM_DRAIN), seed0(DEPLOYED), seed0(AWS)
    names = tuple(f"{n} / {m} (seed 0)" for n in ("base", "merge") for m in points.REUSE_MODES)
    cells = table_rows(REPORT / "e2-reuse.md", names)
    assert len(cells) == 6
    for row in cells:
        name, mode = row[0].replace(" (seed 0)", "").split(" / ")
        label = points.label(name, mode)
        assert row[1:4] == [f"{sim[label]:.2f}", f"{comp[label]:.2f}", f"{aws[label]:.2f}"], row
        assert row[4] == percent(100 * (aws[label] - sim[label]) / sim[label]), row
        assert row[5] == percent(100 * (aws[label] - comp[label]) / comp[label]), row


def test_e2_aws_runs_broke_no_rule_and_the_pacing_gap_is_in_the_text():
    assert len(AWS) == 6 and all(float(r["violations"]) == 0 for r in AWS)
    busy = [r for r in AWS_GAPS if int(r["sent"]) > 500]  # the provider was never idle in these
    assert len(busy) == 4
    medians = [float(r["gap_median_s"]) for r in busy]
    assert (min(medians), max(medians)) == (3.15, 3.16)
    assert min(float(r["gap_min_s"]) for r in AWS_GAPS) >= 3.0  # the contract's gap is never broken
    text = prose(REPORT / "e2-reuse.md")
    assert "3.15 to 3.16 s" in text and "6 runs" in text and "seed 1 still differs" in text


def test_e2_real_speed_point_matches_its_csvs_and_the_text():
    run = sweep.read_rows(ROOT / "results" / "deployed" / "e2_aws_realspeed_2026-12-13.csv")
    gap = sweep.read_rows(ROOT / "results" / "deployed" / "e2_aws_realspeed_2026-12-13_gaps.csv")
    assert len(run) == 1 and float(run[0]["violations"]) == 0
    assert (int(float(run[0]["upstream_calls"])), int(float(run[0]["on_time_correct"]))) == (622, 22)
    assert float(gap[0]["gap_median_s"]) == 3.015 and (float(gap[0]["gap_p10_s"]), float(gap[0]["gap_p90_s"])) == (3.014, 3.017)
    text = prose(REPORT / "e2-reuse.md")
    assert "3.015 s" in text and "622 provider calls" in text and "22 briefs on time" in text
