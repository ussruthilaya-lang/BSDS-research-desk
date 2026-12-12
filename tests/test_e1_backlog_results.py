"""Guards the deployed E1 rows for the backlog admission rule (task T6 follow-up): the claims in the PR and the report
must match the CSV. The no-admission baseline and the queue-depth rule are in the earlier Compose CSV."""
import csv
import statistics
from pathlib import Path

import pytest

RESULTS = Path(__file__).resolve().parents[1] / "results" / "e1"


def rows(name):
    return list(csv.DictReader((RESULTS / name).open()))


@pytest.fixture(scope="module")
def backlog():
    return rows("e1_compose_backlog_2026-12-09.csv")


@pytest.fixture(scope="module")
def before():
    return rows("e1_compose_2026-12-09.csv")


def med(rs, rate, col, admission=None):
    sel = [r for r in rs if f"rate={rate}," in r["setting"] and (admission is None or f"admission={admission}" in r["setting"])]
    return statistics.median(float(r[col]) for r in sel)


def test_shape_and_a_clean_provider(backlog):
    assert len(backlog) == 9 and {r["setting"].split(",")[2] for r in backlog} == {"admission=on"}
    assert sorted({int(r["seed"]) for r in backlog}) == [0, 1, 2]
    assert all(r["violations"] == "0" and r["wrong_briefs"] == "0" for r in backlog)


def test_the_rule_now_rejects_jobs_where_the_queue_depth_rule_rejected_none(backlog, before):
    assert all(r["rejected"] == "0" for r in before if "admission=on" in r["setting"])  # the finding it fixes
    assert sum(int(r["rejected"]) for r in backlog if "rate=6," in r["setting"]) > 300
    assert med(backlog, "2.5", "rejected") > 0 and med(backlog, "6", "rejected") > 50


def test_past_the_ceiling_it_stops_the_collapse(backlog, before):
    off, depth = med(before, "6", "briefs_per_min", "off"), med(before, "6", "briefs_per_min", "on")
    now = med(backlog, "6", "briefs_per_min")
    assert off < 0.6 and depth < 0.6 and now > 1.5  # 0.47 and 0.43 before, about 2 now
    assert now > 3 * off
    assert med(backlog, "6", "expired") < med(before, "6", "expired", "off") / 5  # jobs that expire: 183 down to 12
    assert med(backlog, "6", "wasted_calls") < med(before, "6", "wasted_calls", "off") / 3  # 487 down to 92


def test_below_the_ceiling_it_helps_a_little_and_hurts_nothing(backlog, before):
    assert med(backlog, "2.5", "briefs_per_min") > med(before, "2.5", "briefs_per_min", "off")  # 1.90 against 1.53
    assert med(backlog, "2.5", "wasted_calls") < med(before, "2.5", "wasted_calls", "off")
    assert med(backlog, "1.5", "briefs_per_min") >= 0.95 * med(before, "1.5", "briefs_per_min", "off")


def test_the_provider_stayed_saturated_not_idle(backlog):
    # rejecting jobs must not starve the provider: it still made about 600 calls in the window at 6 jobs a minute
    assert med(backlog, "6", "upstream_calls") > 550


def test_deployed_briefs_agree_with_the_simulators_backlog_rows_within_fifteen_percent(backlog):
    sim = rows("../prototype/exp1_admission_2026-12-09.csv")
    for rate in ("1.5", "2.5", "6"):
        s = statistics.median(float(r["briefs_per_min"]) for r in sim if f"workers=4,rate={rate},admission=backlog" in r["setting"])
        assert abs(med(backlog, rate, "briefs_per_min") - s) / s < 0.15, rate
