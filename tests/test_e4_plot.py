"""E4 summary and figure (task T8)."""
import csv
import math

import pytest

pytest.importorskip("matplotlib")  # not a project dependency (CI does not install it): skip, as the other plot tests do

from experiments.e4 import plot  # noqa: E402
from experiments.e4.run import COLUMNS  # noqa: E402


def row(**kw):
    base = {k: "" for k in COLUMNS} | {"run_id": "r", "seed": 0, "violations": 0, "recovered": "True"}
    return base | kw


def write(tmp_path, rows):
    p = tmp_path / "e4.csv"
    with p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return p


def sample():
    rows = []
    for seed, (d5, d10) in enumerate([(5.2, 10.4), (5.6, 10.1), (6.0, 10.9)]):
        rows.append(row(seed=seed, leases="on", lease_ms=5000, detection_s=d5, finish_s=d5 + 30, duplicate_calls=1,
                        false_takeovers=0))
        rows.append(row(seed=seed, leases="on", lease_ms=10000, detection_s=d10, finish_s=d10 + 30, duplicate_calls=0,
                        false_takeovers=0))
        rows.append(row(seed=seed, leases="off", recovered="False", duplicate_calls=0, false_takeovers=0))
    return rows


def test_summary_has_a_line_per_setting_with_medians_and_counts(tmp_path):
    lines = plot.summarize(plot.load(write(tmp_path, sample())))
    by = {(s["leases"], s["lease_ms"]): s for s in lines}
    assert set(by) == {("off", ""), ("on", "5000"), ("on", "10000")}
    assert by[("on", "5000")]["detection_s"] == 5.6 and by[("on", "5000")]["recovered"] == 3
    assert by[("on", "10000")]["duplicate_calls"] == 0
    assert by[("off", "")]["recovered"] == 0 and math.isnan(by[("off", "")]["detection_s"])


def test_summary_counts_violations(tmp_path):
    rows = sample()
    rows[0]["violations"] = 2
    assert sum(s["violations"] for s in plot.summarize(plot.load(write(tmp_path, rows)))) == 2


def test_the_figure_is_written(tmp_path):
    out = tmp_path / "fig" / "e4.png"
    plot.draw(plot.load(write(tmp_path, sample())), out)
    assert out.exists() and out.stat().st_size > 5000
