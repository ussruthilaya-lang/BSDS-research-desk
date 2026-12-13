"""The numbers in the gateway, failure-handling and E4 report sections (task T11) must match the result files.

The text is written by hand. These tests read its tables back and compare them with results/e1 and results/e4,
so a rerun of an experiment or an edit to the text cannot leave the two apart.
"""
import csv
import statistics
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "report"
E4_REAL = ROOT / "results" / "e4" / "e4_realspeed_2026-12-09.csv"
E4_COMPOSE = ROOT / "results" / "e4" / "e4_compose_2026-12-09.csv"
E1_OFF = ROOT / "results" / "e1" / "e1_compose_2026-12-09.csv"
E1_BACKLOG = ROOT / "results" / "e1" / "e1_compose_backlog_2026-12-09.csv"
E2 = ROOT / "results" / "deployed" / "e2_compose_2026-12-12.csv"
E4_AWS = ROOT / "results" / "e4" / "e4_aws_2026-12-13.csv"


def rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def median(selected: list[dict], column: str) -> float:
    return statistics.median(float(r[column]) for r in selected)


def table(path: Path, first_cells: tuple) -> list[list[str]]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and cells and cells[0] in first_cells:
            out.append(cells)
    return out


def test_e4_table_matches_the_real_speed_csv():
    data = rows(E4_REAL)
    text = [row for row in table(REPORT / "e4-leases.md", ("off", "on")) if len(row) == 9]
    assert len(text) == 4
    for leases, lease_s, recovered, detection, recovery, finish, dup, false, viol in text:
        sel = [r for r in data if r["leases"] == leases and (leases == "off" or int(r["lease_ms"]) == int(lease_s) * 1000)]
        assert len(sel) == 3
        assert recovered == f"{sum(r['recovered'] == 'True' for r in sel)} of 3"
        assert dup == str(sum(int(r["duplicate_calls"]) for r in sel))
        assert false == str(sum(int(r["false_takeovers"]) for r in sel))
        assert viol == str(sum(int(r["violations"]) for r in sel))
        if leases == "on":
            assert detection == f"{median(sel, 'detection_s'):.2f}"
            assert recovery == f"{median(sel, 'recovery_time_s'):.2f}"
            assert finish == f"{median(sel, 'finish_s'):.2f}"


def test_e4_text_quotes_the_compose_detection_medians():
    data = rows(E4_COMPOSE)
    med = {ms: median([r for r in data if r["leases"] == "on" and r["lease_ms"] == ms], "detection_s")
           for ms in ("5000", "10000", "20000")}
    assert [f"{med[m]:.2f}" for m in ("5000", "10000", "20000")] == ["4.10", "8.44", "19.15"]
    assert "4.10, 8.44 and 19.15 s for detection" in (REPORT / "e4-leases.md").read_text(encoding="utf-8")


def test_e4_calls_are_18_per_run_with_leases_and_14_to_15_without():
    for path in (E4_REAL, E4_COMPOSE):
        data = rows(path)
        assert {int(r["upstream_calls"]) for r in data if r["leases"] == "on"} == {18}
        assert {int(r["upstream_calls"]) for r in data if r["leases"] == "off"} <= {14, 15}
        assert all(int(r["subagents_done"]) == 2 for r in data if r["leases"] == "off")
        assert all(int(r["subagents_done"]) == 3 and r["job_status"] == "on_time" for r in data if r["leases"] == "on")


def test_gateway_table_matches_the_e1_csvs():
    off, backlog = rows(E1_OFF), rows(E1_BACKLOG)

    def pick(data, rate, admission):
        return [r for r in data if f"rate={rate}," in r["setting"] and f"admission={admission}" in r["setting"]]

    expected = {
        ("2.5", "no admission"): pick(off, "2.5", "off"),
        ("2.5", "calls still owed"): pick(backlog, "2.5", "on"),
        ("6", "no admission"): pick(off, "6", "off"),
        ("6", "queue depth"): pick(off, "6", "on"),
        ("6", "calls still owed"): pick(backlog, "6", "on"),
    }
    text = table(REPORT / "gateway.md", ("2.5", "6"))
    assert len(text) == 5
    for rate, rule, briefs, rejected, expired, wasted in text:
        sel = expected[(rate, rule)]
        assert len(sel) == 3
        assert briefs == f"{median(sel, 'briefs_per_min'):.2f}"
        assert rejected == f"{median(sel, 'rejected'):.0f}"
        assert expired == f"{median(sel, 'expired'):.0f}"
        assert wasted == f"{median(sel, 'wasted_calls'):.0f}"


def test_no_deployed_run_has_a_pacing_violation():
    paths = [E1_OFF, E1_BACKLOG, ROOT / "results" / "e1" / "e1_aws_2026-12-09.csv", E4_REAL, E4_COMPOSE, E4_AWS]
    data = [r for p in paths for r in rows(p)]
    assert len(data) == 62  # 18 + 9 + 9 + 12 + 12 + 2
    assert all(int(float(r["violations"])) == 0 for r in data)


@pytest.mark.skipif(not E2.exists(), reason="the E2 results file is missing")
def test_the_89_run_claim_includes_the_27_e2_runs_with_no_violation():
    data = rows(E2)
    assert len(data) == 27 and all(int(float(r["violations"])) == 0 for r in data)
    assert "89 deployed runs" in (REPORT / "gateway.md").read_text(encoding="utf-8")


def test_e4_aws_table_matches_the_aws_csv():
    data = {r["leases"]: r for r in rows(E4_AWS)}
    text = table(REPORT / "e4-leases.md", ("off", "on"))
    aws = [row for row in text if len(row) == 10]
    assert len(aws) == 2
    for leases, lease_s, recovered, detection, recovery, finish, dup, false, calls, viol in aws:
        r = data[leases]
        assert recovered == ("yes" if r["recovered"] == "True" else "no")
        assert (dup, false, calls, viol) == (r["duplicate_calls"], r["false_takeovers"], r["upstream_calls"], r["violations"])
        if leases == "on":
            assert int(lease_s) * 1000 == int(r["lease_ms"])
            assert (detection, recovery, finish) == tuple(f"{float(r[k]):.2f}" for k in ("detection_s", "recovery_time_s", "finish_s"))
