"""Guard for the deployed E1 run (results/e1/e1_compose_2026-12-09.csv). A change meant to alter it adds a new dated file."""
from pathlib import Path

import sweep
from researchdesk import contracts as c

CSV = Path(__file__).resolve().parents[1] / "results" / "e1" / "e1_compose_2026-12-09.csv"
ROWS = sweep.read_rows(CSV)


def test_one_contract_row_per_run_with_no_violations_and_no_wrong_briefs():
    assert len(ROWS) == 18
    assert CSV.read_text().splitlines()[0].split(",") == list(c.HARNESS_CSV_COLUMNS)
    assert all(r["violations"] == 0 and r["wrong_briefs"] == 0 for r in ROWS)


def test_the_contract_estimate_rejects_nothing_and_throughput_collapses_past_the_ceiling():
    assert all(r["rejected"] == 0 for r in ROWS)
    med = sweep.median_by(ROWS, lambda r: r["setting"], "briefs_per_min")
    assert med["workers=4,rate=6,admission=off"] < 0.5 * med["workers=4,rate=2.5,admission=off"]
    for rate in (1.5, 2.5, 6):
        assert med[f"workers=4,rate={rate:g},admission=on"] <= 1.1 * med[f"workers=4,rate={rate:g},admission=off"]


def test_the_aws_run_has_nine_clean_rows():
    aws = sweep.read_rows(CSV.with_name("e1_aws_2026-12-09.csv"))
    assert len(aws) == 9
    assert all(r["violations"] == 0 and r["wrong_briefs"] == 0 and r["rejected"] == 0 for r in aws)
