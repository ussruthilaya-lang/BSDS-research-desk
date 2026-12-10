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
