"""Guards the frozen E4 results: the claims in the report must match the CSV (task T8)."""
import csv
from pathlib import Path

import pytest

from experiments.e4.run import COLUMNS

RESULTS = Path(__file__).resolve().parents[1] / "results" / "e4"


def rows(name):
    return list(csv.DictReader((RESULTS / name).open()))


@pytest.fixture(scope="module")
def compose():
    return rows("e4_compose_2026-12-09.csv")


def test_columns_and_shape(compose):
    assert tuple(compose[0]) == COLUMNS
    assert len(compose) == 12  # 3 seeds x (leases off, and on at 5, 10 and 20 s)
    assert {r["time_scale"] for r in compose} == {"0.1"}
    assert sorted({int(r["seed"]) for r in compose}) == [0, 1, 2]


def test_the_provider_never_saw_a_violation(compose):
    assert all(r["violations"] == "0" for r in compose)


def test_without_leases_the_killed_subagent_never_finishes(compose):
    off = [r for r in compose if r["leases"] == "off"]
    assert len(off) == 3 and all(r["recovered"] == "False" and r["subagents_done"] == "2" for r in off)


def test_with_leases_every_run_recovers_with_one_takeover_and_no_repeat_calls(compose):
    on = [r for r in compose if r["leases"] == "on"]
    assert len(on) == 9 and all(r["recovered"] == "True" and r["reclaims"] == "1" and r["subagents_done"] == "3"
                                for r in on)
    assert all(r["false_takeovers"] == "0" and r["duplicate_calls"] == "0" and r["upstream_calls"] == "18" for r in on)


def test_a_longer_lease_takes_longer_to_notice_a_dead_worker(compose):
    def median(length):
        v = sorted(float(r["detection_s"]) for r in compose if r["lease_ms"] == str(length))
        return v[len(v) // 2]

    assert median(5000) < median(10000) < median(20000)
    for r in compose:  # a takeover happens within one lease of the kill
        if r["leases"] == "on":
            assert float(r["detection_s"]) <= int(r["lease_ms"]) / 1000 + 1


def test_the_figure_is_there():
    assert (RESULTS / "e4_compose_2026-12-09.png").stat().st_size > 5000


# ---- the same experiment at real speed (RD_TIME_SCALE=1.0), the TA's lease-timing check ----


@pytest.fixture(scope="module")
def realspeed():
    return rows("e4_realspeed_2026-12-09.csv")


def test_realspeed_has_the_same_shape_at_scale_one(realspeed):
    assert len(realspeed) == 12 and {r["time_scale"] for r in realspeed} == {"1.0"}
    assert sorted({int(r["seed"]) for r in realspeed}) == [0, 1, 2]


def test_realspeed_gives_the_same_results_as_scale_point_one(realspeed):
    assert all(r["violations"] == "0" for r in realspeed)
    off = [r for r in realspeed if r["leases"] == "off"]
    on = [r for r in realspeed if r["leases"] == "on"]
    assert all(r["recovered"] == "False" and r["subagents_done"] == "2" for r in off)
    assert len(on) == 9 and all(r["recovered"] == "True" and r["reclaims"] == "1" and r["upstream_calls"] == "18"
                                and r["false_takeovers"] == "0" and r["duplicate_calls"] == "0" for r in on)


def test_realspeed_times_agree_with_scale_point_one_within_a_few_seconds(compose, realspeed):
    def median(rs, length, col):
        v = sorted(float(r[col]) for r in rs if r["lease_ms"] == str(length))
        return v[len(v) // 2]

    for length in (5000, 10000, 20000):
        for col in ("detection_s", "finish_s"):
            assert abs(median(compose, length, col) - median(realspeed, length, col)) < 3, (length, col)


def test_the_realspeed_figure_is_there():
    assert (RESULTS / "e4_realspeed_2026-12-09.png").stat().st_size > 5000
