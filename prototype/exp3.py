"""Experiment 3 on the simulator: is a partial answer on time better than a complete answer late?

Sweep (3 seeds each, jobs of N = 4 subagents with k = 3 searches, no reuse so only the gather
policy changes):
  gather     wait_all (every subagent, however long it takes) or deadline_partial (stop at the
             deadline minus the 5 s margin and keep the subagents that have finished)
  slowdown   1x, 2x or 5x the provider's 1 s latency (at 5x one call takes 5 s, so the provider can
             start only 12 calls a minute instead of 20)
  load       moderate = 1 job/min (12 of the 20 calls a minute), heavy = 2 jobs/min (24 calls a minute)

The tradeoff is completeness against the on-time rate. `briefs_per_min` counts every correct on-time
brief, partial ones included; `complete_briefs_per_min` counts only those with every subagent in
them; `completeness_mean` is the average share of subagents in the on-time briefs. Writes one
contract section 12 row per run to results/prototype/exp3_gather_2026-11-28.csv.

    python prototype/exp3.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from system import run_jobs  # noqa: E402

GATHERS = ("wait_all", "deadline_partial")
SLOWDOWNS = (1.0, 2.0, 5.0)
LOADS = {"moderate": 1.0, "heavy": 2.0}  # jobs per minute
BASE = dict(workers=16, n_subagents=4, k=3, cluster_size=6, pool_size=200, skew=1.0, duration_s=1800,
            reuse_mode="none")
SEEDS = (0, 1, 2)
OUT = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp3_gather_2026-11-28.csv"


def settings(gathers=GATHERS, slowdowns=SLOWDOWNS, loads=tuple(LOADS)):
    """Every (label, run_jobs parameters) in the grid."""
    for load in loads:
        for slowdown in slowdowns:
            for gather in gathers:
                yield (
                    f"gather={gather},slowdown={slowdown:g},load={load}",
                    dict(BASE, gather=gather, slowdown=slowdown, rate_per_min=LOADS[load]),
                )


def build_rows(seeds=SEEDS, **grid) -> list[dict]:
    return sweep.run_sweep(list(settings(**grid)), seeds, run_jobs, label="e3")


def main() -> None:
    rows = build_rows()
    sweep.write_rows(OUT, rows)
    columns = ("briefs_per_min", "complete_briefs_per_min", "completeness_mean", "late", "expired")
    medians = {c: sweep.median_by(rows, lambda r: r["setting"], c) for c in columns}
    print(f"{'setting':<46}" + "".join(f"{c[:14]:>16}" for c in columns))
    for label, _ in settings():
        print(f"{label:<46}" + "".join(f"{medians[c][label]:>16.2f}" for c in columns))
    print(f"\nwrote {OUT}  ({len(rows)} rows)")


if __name__ == "__main__":
    main()
