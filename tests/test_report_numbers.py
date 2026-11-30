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
