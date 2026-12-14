"""The numbers in docs/final-report/experiments-report.md must match the frozen result files.

Each test recomputes a table or a headline number from the CSV in results/ and looks for it in the report text,
so a rerun of an experiment or an edit of the text cannot leave them apart. The PDF itself is a build product.
"""
import csv
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = (ROOT / "docs" / "final-report" / "experiments-report.md").read_text(encoding="utf-8")
R = ROOT / "results"


def rows(path):
    with open(R / path, newline="") as f:
        return list(csv.DictReader(f))


def med(rs, col):
    return st.median(float(r[col]) for r in rs)


def cells(first):
    """Cells of the table row whose first cell is `first`."""
    for line in REPORT.splitlines():
        parts = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and parts[0] == first:
            return parts
    raise AssertionError(f"no table row starts with {first!r}")


def f2(x):
    return f"{x:.2f}"


def test_e5_table_matches_the_bottleneck_csv():
    data = rows("prototype/bottleneck_2026-12-13.csv")
    for n in (1, 3, 5):
        cols = {"briefs": [], "waste": [], "gate": [], "wait": []}
        for load in (0.5, 1.0, 1.5):
            sel = [r for r in data if r["setting"].startswith(f"N={n},load={load:g},")]
            assert len(sel) == 3
            cols["briefs"].append(f2(med(sel, "complete_briefs_per_min")))
            cols["waste"].append(f2(med(sel, "wasted_share")))
            cols["gate"].append(str(int(med(sel, "max_gateway_queue"))))
            cols["wait"].append(str(int(med(sel, "max_tasks_waiting"))))
        got = cells(f"N={n}")
        want = [" \u00b7 ".join(cols[k]) for k in ("briefs", "waste", "gate", "wait")]
        assert got[1:] == want, (n, got, want)


def test_e3_table_matches_the_gather_csv():
    data = rows("prototype/exp3_gather_2026-11-28.csv")
    for load, slow in (("heavy", 1), ("heavy", 2), ("heavy", 5)):
        def pick(policy):
            return [r for r in data if r["setting"] == f"gather={policy},slowdown={slow},load={load}"]
        wa, dp = pick("wait_all"), pick("deadline_partial")
        row = [l for l in REPORT.splitlines() if l.startswith(f"| {load} | {slow}x |")]
        assert len(row) == 1
        parts = [c.strip() for c in row[0].strip().strip("|").split("|")]
        assert parts[2:] == [f2(med(wa, "briefs_per_min")), f2(med(dp, "briefs_per_min")),
                             f2(med(dp, "completeness_mean")), str(int(med(wa, "late")))], parts


def test_e4_table_matches_the_real_speed_csv():
    data = rows("e4/e4_realspeed_2026-12-09.csv")
    for lease in (5, 10, 20):
        sel = [r for r in data if r["leases"] == "on" and int(r["lease_ms"]) == lease * 1000]
        assert len(sel) == 3 and all(r["recovered"] == "True" for r in sel)
        det, rec, fin = (f2(med(sel, c)) for c in ("detection_s", "recovery_time_s", "finish_s"))
        got = cells(f"{lease} s")
        assert got[2:5] == [det, rec, fin], (lease, got)
        assert sum(int(r["duplicate_calls"]) for r in sel) == 0 and sum(int(r["false_takeovers"]) for r in sel) == 0
    off = [r for r in data if r["leases"] == "off"]
    assert len(off) == 3 and not any(r["recovered"] == "True" for r in off)
    assert all(int(r["violations"]) == 0 for r in data)


def test_e1_compose_table_matches_the_backlog_csvs():
    backlog = rows("e1/e1_compose_backlog_2026-12-09.csv")
    base = rows("e1/e1_compose_2026-12-09.csv")
    for rate, label in ((1.5, "1.5"), (2.5, "2.5"), (6, "6")):
        on = [r for r in backlog if f"rate={rate:g}," in r["setting"]]
        off = [r for r in base if f"rate={rate:g}," in r["setting"] and "admission=off" in r["setting"]]
        assert len(on) == 3 and len(off) == 3
        got = cells(label)
        assert got[1] == f2(med(off, "briefs_per_min")) and got[2].strip("*") == f2(med(on, "briefs_per_min")), got
        assert got[3] == f"{med(on, 'rejected'):.0f}", got
        assert got[4] == f"{med(off, 'expired'):.0f} to {med(on, 'expired'):.0f}", got
        assert got[5] == f"{med(off, 'wasted_calls'):.0f} to {med(on, 'wasted_calls'):.0f}", got
    assert all(int(r["violations"]) == 0 for r in backlog + base)


def test_e2_deployed_table_matches_the_compose_csv_and_the_simulator_drain_csv():
    dep = rows("deployed/e2_compose_2026-12-12.csv")
    sim = rows("prototype/e2_points_sim_drain_2026-11-28.csv")
    points = {"base": ("hot", 9, 3), "merge": ("mostly_unique", 9, 3), "wide": ("hot", 9, 10)}
    for name, (pool, c, n) in points.items():
        line = next(l for l in REPORT.splitlines() if l.startswith(f"| `{name}`"))
        parts = [p.strip() for p in line.strip().strip("|").split("|")]
        for col, mode in zip(parts[1:], ("none", "cache", "cache_merge")):
            key = f"reuse={mode},N={n},c={c},pool={pool}"
            s = f2(med([r for r in sim if r["setting"] == key], "briefs_per_min"))
            d = f2(med([r for r in dep if r["setting"] == key], "briefs_per_min"))
            assert col.startswith(f"{s} → {d}"), (name, mode, col, s, d)
    assert all(int(r["violations"]) == 0 for r in dep)


# ------------------------------------------------- limits that went stale ---

import re  # noqa: E402

# the slide text without HTML tags, so a phrase split by <b>…</b> is still found
SLIDES = re.sub(r"<[^>]+>", "", (ROOT / "docs" / "slides" / "submission" / "slides.html").read_text(encoding="utf-8"))


def test_limits_do_not_claim_runs_that_exist():
    """A limit row is free text, so the table tests above do not see it. These claims went stale once already
    (the report said the backlog rule was not run on AWS after it was). Each pair: a phrase, and the result file
    whose existence makes the phrase false."""
    stale = [
        ("Backlog rule not run on AWS", R / "e1" / "e1_aws_backlog_2026-12-14.csv"),
        ("1 and 2 workers not deployed", R / "e1" / "e1_compose_w1_combined_2026-12-13.csv"),
        ("AWS is +31%", R / "e1" / "e1_aws_backlog_2026-12-14.csv"),
    ]
    for phrase, path in stale:
        if path.exists():
            assert phrase not in REPORT, f"report still says {phrase!r} but {path.name} exists"
            assert phrase not in SLIDES, f"slides still say {phrase!r} but {path.name} exists"


def test_a_wide_job_is_30_calls_not_150_seconds():
    """E2 runs N subagents of K = 3 searches, one call every 3 s: a 10-subagent job is 30 calls, 90 s of pacing.
    The text once said 150 s and that such a job cannot finish without reuse; alone it finishes in about 102 s."""
    for text in (REPORT, SLIDES):
        flat = text.replace("**", "")
        assert "150 s of calls" not in flat and "finishes only with reuse" not in flat


def test_every_experiment_covers_tradeoff_analysis_limits_and_fig2():
    """Every experiment (E1-E5) states its tradeoff and analysis limits, and Figure 2 exists for E2 staleness + E5."""
    assert (ROOT / "docs" / "final-report" / "fig_e2_e5.png").exists()
    assert "fig_e2_e5.png" in REPORT
    sections = REPORT.split("\n## E")[1:]
    assert len(sections) == 5
    for idx, sec in enumerate(sections, 1):
        body = sec.split("\n## Conclusion", 1)[0]
        assert "**Tradeoff:**" in body, f"E{idx} missing explicit Tradeoff"
        assert "**Analysis & limits:**" in body, f"E{idx} missing explicit Analysis & limits"
