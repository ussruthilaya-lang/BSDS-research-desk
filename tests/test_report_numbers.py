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
E3_NUMBERS = ("18 of 18", "0 to 10 briefs", "117 late briefs", "0.61")
SHORT_PIECES = [REPORT.parent / "poster" / "e2-e3-panels.md", REPORT.parent / "blog" / "e2-e3.md"]


@pytest.mark.parametrize("path", SHORT_PIECES, ids=lambda p: p.parent.name)
def test_poster_and_blog_use_the_numbers_of_the_report_and_say_what_is_pending(path):
    text = prose(path)
    for number in E2_NUMBERS:
        assert number in text and number in prose(REPORT / "e2-reuse.md"), (path.name, number)
    for number in E3_NUMBERS:
        assert number in text and number in prose(REPORT / "e3-gather.md"), (path.name, number)
    assert "pending" in text.lower() and "staleness" in text.lower()  # the two things not done yet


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
