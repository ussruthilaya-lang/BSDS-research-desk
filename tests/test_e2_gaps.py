"""The realized pacing gap read from `gateway.sent` events (experiments/e2/gaps.py)."""
import csv

import fakeredis

from experiments.e2 import gaps
from researchdesk import contracts as c


def emit(r, run_id, ts_ms, event="gateway.sent"):
    record = c.EventRecord(ts_ms=ts_ms, run_id=run_id, client="harness", service="gateway", event=event)
    r.xadd(c.EVENT_STREAM, {c.EVENT_FIELD: record.to_json()})


def test_the_gap_is_real_time_between_sends_divided_by_the_scale():
    # 315 real ms apart at scale 0.1 is a simulated gap of 3.15 s
    assert gaps.summarize([0, 315, 630, 945], 0.1, "x")["gap_median_s"] == 3.15


def test_only_the_runs_own_gateway_sent_events_count():
    r = fakeredis.FakeRedis(decode_responses=True)
    for t in (1000, 1300, 1600):
        emit(r, "a", t)
    emit(r, "b", 1100)  # another run
    emit(r, "a", 1200, event="gateway.dropped")  # another event
    assert gaps.sent_times_ms(r, "a") == [1000, 1300, 1600]


def test_a_run_with_fewer_than_two_sends_has_no_gap():
    row = gaps.summarize([5], 0.1, "x")
    assert row["sent"] == 1 and row["gap_median_s"] == ""


def test_rows_are_appended_to_a_sidecar_csv_next_to_the_results(tmp_path):
    out = tmp_path / "e2_aws.csv"
    assert gaps.gaps_path(out).name == "e2_aws_gaps.csv"
    gaps.append_row(gaps.gaps_path(out), gaps.summarize([0, 300, 600], 0.1, "r1"))
    gaps.append_row(gaps.gaps_path(out), gaps.summarize([0, 330, 660], 0.1, "r2"))
    rows = list(csv.DictReader(gaps.gaps_path(out).open()))
    assert [r["run_id"] for r in rows] == ["r1", "r2"] and rows[1]["gap_median_s"] == "3.3"
