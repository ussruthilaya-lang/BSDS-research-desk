"""Experiment 2 on the simulator: how much do the cache and merging buy, and when?

Sweep (3 seeds each, deep-research jobs of N subagents with k = 3 searches):
  reuse        none, cache, cache_merge
  fan-out N    1, 3, 5, 10
  cluster c    3, 9, 30 queries per topic cluster: a small cluster means the subagents of one job
               repeat each other's searches (within-job overlap)
  pool         mostly_unique (5000 queries, no skew) or hot (60 queries, skew 1.2): a hot pool means
               different jobs repeat each other (across-job overlap)

For every N the arrival rate is 1.5 times the no-reuse provider ceiling for that N
(20 calls/min / (N * k) jobs/min), so each setting is equally overloaded without reuse and the
question is how much of that overload reuse absorbs. 16 worker slots keep the workers from being the
limit. The gather policy is the contract default (deadline_partial), so the headline is
`complete_briefs_per_min` (correct briefs with every subagent in them), not the partial ones.

Not in this sweep: corpus versions (so staleness and the cache-lifetime tradeoff are not measured;
waiting for the versioned corpus) and the deployed system. Writes one contract section 12 row per
run to results/prototype/exp2_sweep_2026-11-28.csv.

    python prototype/exp2_sweep.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from system import run_jobs  # noqa: E402

REUSE_MODES = ("none", "cache", "cache_merge")
FAN_OUT = (1, 3, 5, 10)
CLUSTER_SIZES = (3, 9, 30)
K = 3
POOLS = {"mostly_unique": dict(pool_size=5000, skew=0.0), "hot": dict(pool_size=60, skew=1.2)}
WORKERS = 16
DURATION_S = 1800
SEEDS = (0, 1, 2)
OUT = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp2_sweep_2026-11-28.csv"


def settings(fan_out=FAN_OUT, cluster_sizes=CLUSTER_SIZES, pools=tuple(POOLS), reuse_modes=REUSE_MODES):
    """Every (label, run_jobs parameters) in the grid."""
    for pool in pools:
        for cluster in cluster_sizes:
            for n in fan_out:
                for mode in reuse_modes:
                    params = dict(
                        workers=WORKERS, rate_per_min=1.5 * 20 / (n * K), n_subagents=n, k=K, cluster_size=cluster,
                        duration_s=DURATION_S, reuse_mode=mode, **POOLS[pool],
                    )
                    yield f"reuse={mode},N={n},c={cluster},pool={pool}", params


def build_rows(seeds=SEEDS, **grid) -> list[dict]:
    return sweep.run_sweep(list(settings(**grid)), seeds, run_jobs, label="e2")


def main() -> None:
    rows = build_rows()
    sweep.write_rows(OUT, rows)
    headline = sweep.median_by(rows, lambda r: r["setting"], "complete_briefs_per_min")
    print("median complete briefs per minute (3 seeds)")
    for pool in POOLS:
        for cluster in CLUSTER_SIZES:
            print(f"\npool={pool}, cluster c={cluster}")
            print(f"{'N':>4}{'no-reuse ceiling':>18}" + "".join(f"{m:>14}" for m in REUSE_MODES))
            for n in FAN_OUT:
                ceiling = 20 / (n * K)
                cells = "".join(f"{headline[f'reuse={m},N={n},c={cluster},pool={pool}']:>14.2f}" for m in REUSE_MODES)
                print(f"{n:>4}{ceiling:>18.2f}{cells}")
    print(f"\nwrote {OUT}  ({len(rows)} rows)")


if __name__ == "__main__":
    main()
