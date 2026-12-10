import math

from experiments.e1 import compare


def row(setting, seed, **values):
    return {"run_id": f"{setting}:{seed}", "setting": setting, "seed": seed, **values}


def test_compare_uses_the_median_over_seeds_and_flags_more_than_fifteen_percent():
    s = "workers=4,rate=2.5,admission=off"
    sim = [row(s, i, briefs_per_min=v) for i, v in enumerate((1.0, 2.0, 3.0))]  # median 2.0
    close = [row(s, i, briefs_per_min=v) for i, v in enumerate((1.8, 1.9, 2.5))]  # median 1.9: -5%
    far = [row(s, i, briefs_per_min=v) for i, v in enumerate((1.0, 1.4, 1.5))]  # median 1.4: -30%
    (a,) = compare.compare(sim, close)
    (b,) = compare.compare(sim, far)
    assert math.isclose(a["diff"], -0.05) and not a["flag"]
    assert math.isclose(b["diff"], -0.30) and b["flag"]


def test_compare_skips_settings_the_simulator_did_not_run_and_marks_the_flag_in_the_table():
    sim = [row("workers=4,rate=1.5,admission=off", 0, briefs_per_min=1.0, wasted_calls=10, upstream_calls=100)]
    dep = [row("workers=4,rate=1.5,admission=off", 0, briefs_per_min=0.5, wasted_calls=10, upstream_calls=100),
           row("workers=4,rate=9,admission=off", 0, briefs_per_min=9, wasted_calls=0, upstream_calls=0)]
    assert [e["setting"] for e in compare.compare(sim, dep)] == ["workers=4,rate=1.5,admission=off"]
    assert "over 15%" in compare.markdown(sim, dep)
