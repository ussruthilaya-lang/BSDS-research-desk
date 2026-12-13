"""Experiment 2, the staleness half: what does a longer cache lifetime cost when the corpus changes?

The cache saves provider calls and risks serving an answer that is older than the data behind it. This small sweep
puts the two together: jobs of N = 3 subagents with k = 3 searches, a hot pool of 60 queries (so the cache is used),
cache with merging, 16 worker slots, 1.5 times the provider's no-reuse ceiling, 30 simulated minutes, 3 seeds. It
varies

  ttl_s            how long a cached answer is reused (30 s, 120 s, 600 s)
  version_every_s  how often the provider's corpus version rises (never, every 900 s, 300 s, 60 s)

and records the provider calls (what the cache saves), the cache hits, the stale hits (a hit whose answer is from an
older corpus version than the provider's now) and the stale share of the hits.

The frozen sweep (`exp2_sweep.py`, `results/prototype/exp2_sweep_2026-11-28.csv`) has a fixed corpus and is not
changed. This one writes results/prototype/exp2_staleness_2026-12-13.csv.

    python prototype/exp2_staleness.py
"""
import csv
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from system import run_jobs  # noqa: E402

TTLS = (30, 120, 600)
VERSION_EVERY = (0, 900, 300, 60)  # seconds between corpus versions; 0 = never
N, K = 3, 3
WORKERS = 16
DURATION_S = 1800
SEEDS = (0, 1, 2)
COLUMNS = ("setting", "ttl_s", "version_every_s", "seed", "complete_briefs_per_min", "upstream_calls", "cache_hits",
           "stale_hits", "stale_share", "wrong_briefs", "violations")
OUT = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp2_staleness_2026-12-13.csv"


def settings():
    rate = round(1.5 * 20 / (N * K), 4)
    for ttl in TTLS:
        for every in VERSION_EVERY:
            params = dict(workers=WORKERS, rate_per_min=rate, n_subagents=N, k=K, cluster_size=9, pool_size=60,
                          skew=1.2, duration_s=DURATION_S, reuse_mode="cache_merge", ttl_s=float(ttl),
                          version_every=float(every))
            yield f"ttl={ttl},version_every={every}", params


def build_rows(seeds=SEEDS) -> list[dict]:
    rows = []
    for label, params in settings():
        for seed in seeds:
            r = run_jobs(seed=seed, **params)
            hits = r["cache_hits"]
            rows.append({"setting": label, "ttl_s": int(params["ttl_s"]), "version_every_s": int(params["version_every"]),
                         "seed": seed, "complete_briefs_per_min": r["complete_briefs_per_min"],
                         "upstream_calls": r["upstream_calls"], "cache_hits": hits, "stale_hits": r["stale_hits"],
                         "stale_share": r["stale_hits"] / hits if hits else 0.0, "wrong_briefs": r["wrong_briefs"],
                         "violations": r["violations"]})
    return rows


def write_rows(path, rows) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})


def main() -> None:
    rows = build_rows()
    write_rows(OUT, rows)
    med = lambda ttl, every, col: statistics.median(r[col] for r in rows if r["ttl_s"] == ttl and r["version_every_s"] == every)
    print("median of 3 seeds: provider calls | cache hits | stale share")
    print(f"{'ttl_s':>6}" + "".join(f"{'every ' + str(v) + ' s':>26}" for v in VERSION_EVERY))
    for ttl in TTLS:
        cells = "".join(f"{med(ttl, v, 'upstream_calls'):>8.0f} {med(ttl, v, 'cache_hits'):>8.0f} {med(ttl, v, 'stale_share'):>8.2f}  "
                        for v in VERSION_EVERY)
        print(f"{ttl:>6}{cells}")
    print(f"\nwrote {OUT}  ({len(rows)} rows)")


if __name__ == "__main__":
    main()
