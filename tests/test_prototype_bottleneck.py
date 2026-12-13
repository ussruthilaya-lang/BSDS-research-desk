"""The bottleneck test the TA asked for (4 workers, jobs of N = 1, 3 and 5 subagents): which queue binds, the
queue at the gateway or the tasks waiting for a worker? The structure tests run the script's own grid; the last
tests pin what we report to the frozen CSV, results/prototype/bottleneck_2026-12-13.csv, which is never edited
(a change that is meant to alter it adds a new dated file)."""
import csv
from pathlib import Path

import queue_bottleneck as bottleneck
import sweep

CSV = Path(__file__).resolve().parents[1] / "results" / "prototype" / "bottleneck_2026-12-13.csv"


def rows():
    with CSV.open(newline="") as f:
        return list(csv.DictReader(f))


def test_the_grid_is_four_workers_three_fan_outs_and_three_loads_around_each_ceiling():
    grid = list(bottleneck.settings())
    assert len(grid) == len(bottleneck.FAN_OUT) * len(bottleneck.LOADS) == 9
    for label, params in grid:
        assert params["workers"] == 4 and params["reuse_mode"] == "none" and params["admission"] == "off"
        n = params["n_subagents"]
        ceiling = 20 / (n * bottleneck.K)  # jobs a minute the provider can serve with no reuse
        assert params["rate_per_min"] == round(ceiling * float(label.split("load=")[1].split(",")[0]), 4)


def test_a_row_records_both_queues_and_the_wasted_share():
    row = bottleneck.run_one(bottleneck.FAN_OUT[0], 1.0, seed=0, duration_s=300)
    for column in ("max_gateway_queue", "max_tasks_waiting", "wasted_share", "violations"):
        assert column in row
    assert 0 <= row["wasted_share"] <= 1 and row["violations"] == 0


def test_the_csv_has_every_setting_and_seed_and_no_violations():
    data = rows()
    assert len(data) == 9 * len(bottleneck.SEEDS)
    assert all(float(r["violations"]) == 0 for r in data)


def median(setting_part, column):
    import statistics

    return statistics.median(float(r[column]) for r in rows() if setting_part in r["setting"])


def test_finding_the_gateway_queue_never_exceeds_the_worker_count_minus_one():
    """With W workers at most W searches are at the gateway, so one is in flight and at most W - 1 wait."""
    assert max(float(r["max_gateway_queue"]) for r in rows()) <= bottleneck.WORKERS - 1


def test_finding_tasks_wait_for_a_worker_far_longer_than_calls_wait_at_the_gateway():
    for n in bottleneck.FAN_OUT:
        assert median(f"N={n},load=1.5", "max_tasks_waiting") >= 10 * median(f"N={n},load=1.5", "max_gateway_queue")
    # and the worker queue grows with the load for every fan-out
    for n in bottleneck.FAN_OUT:
        waiting = [median(f"N={n},load={load:g}", "max_tasks_waiting") for load in bottleneck.LOADS]
        assert waiting == sorted(waiting) and waiting[-1] > waiting[0]


def test_finding_past_the_ceiling_a_third_or_more_of_the_provider_calls_are_wasted():
    for n in bottleneck.FAN_OUT:
        assert median(f"N={n},load=1.5", "wasted_share") >= 0.30
        assert median(f"N={n},load=0.5", "wasted_share") <= 0.05
