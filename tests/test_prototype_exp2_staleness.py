"""The small staleness sweep: cache lifetime (TTL) against how often the corpus changes. It is a new file; the frozen
E2 sweep (results/prototype/exp2_sweep_2026-11-28.csv) does not model staleness and is not changed. The last tests pin
the findings we report to results/prototype/exp2_staleness_2026-12-13.csv, which is never edited."""
import csv
import statistics
from pathlib import Path

import exp2_staleness as ex

CSV = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp2_staleness_2026-12-13.csv"


def rows():
    with CSV.open(newline="") as f:
        return list(csv.DictReader(f))


def med(ttl, every, column):
    return statistics.median(float(r[column]) for r in rows() if r["ttl_s"] == str(ttl) and r["version_every_s"] == str(every))


def test_the_grid_is_every_ttl_against_every_version_rate():
    grid = list(ex.settings())
    assert len(grid) == len(ex.TTLS) * len(ex.VERSION_EVERY)
    assert all(params["reuse_mode"] == "cache_merge" and params["workers"] == 16 for _, params in grid)


def test_the_csv_has_every_setting_and_seed_and_no_violations():
    data = rows()
    assert len(data) == len(ex.TTLS) * len(ex.VERSION_EVERY) * len(ex.SEEDS)
    assert all(float(r["violations"]) == 0 for r in data)


def test_finding_nothing_is_stale_when_the_corpus_never_changes():
    for ttl in ex.TTLS:
        assert med(ttl, 0, "stale_hits") == 0


def test_finding_a_longer_lifetime_serves_more_stale_answers_when_the_corpus_changes():
    for every in (v for v in ex.VERSION_EVERY if v):
        shares = [med(ttl, every, "stale_share") for ttl in sorted(ex.TTLS)]
        assert shares == sorted(shares) and shares[-1] > shares[0]


def test_finding_a_longer_lifetime_saves_provider_calls():
    for every in ex.VERSION_EVERY:
        calls = [med(ttl, every, "upstream_calls") for ttl in sorted(ex.TTLS)]
        assert calls == sorted(calls, reverse=True) and calls[0] > calls[-1]
