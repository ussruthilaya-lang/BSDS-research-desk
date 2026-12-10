"""Experiment 1, admission half: past the throughput ceiling, does admission control stop the collapse?

Deep-research jobs of N = 3 subagents with k = 3 searches, no reuse, mostly unique searches, 120 s
deadline, the contract default gather (deadline_partial). 1, 2 and 4 workers, arrival rates from well
below to well above the ceiling (20 calls a minute / 9 calls a job = 2.2 jobs a minute at the
provider), 3 seeds. Three admission settings:

  off      every job is admitted (the baseline that collapses)
  on       the contract's section 5 estimate: (the job's calls + the gateway queue depth) x pacing gap,
           against the time left after planning
  backlog  the same, but "ahead of it" is every call the admitted jobs still have to make, which
           includes tasks waiting for a worker slot

Why `backlog` exists: with W workers at most W searches are ever at the gateway, so the contract's queue
depth never exceeds W and `on` never rejects a job (the sweep shows `on` equal to `off`). The backlog
rule needs the Job API to count what it has admitted, which is a change to the section 5 estimate.

Writes one contract section 12 row per run to results/prototype/exp1_admission_2026-12-09.csv.

    python prototype/exp1_admission.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from system import run_jobs  # noqa: E402

WORKERS = (1, 2, 4)
RATES = (0.5, 1, 1.5, 2, 2.5, 3, 4, 6)  # jobs per minute
ADMISSION = ("off", "on", "backlog")
N, K = 3, 3
SEEDS = (0, 1, 2)
DURATION_S = 1800
CEILING_JOBS_PER_MIN = 20 / (N * K)
OUT = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp1_admission_2026-12-09.csv"


def settings(workers=WORKERS, rates=RATES, admission=ADMISSION):
    """Every (label, run_jobs parameters) in the grid."""
    for w in workers:
        for rate in rates:
            for mode in admission:
                params = dict(workers=w, rate_per_min=rate, n_subagents=N, k=K, cluster_size=30, pool_size=5000,
                              skew=0.0, duration_s=DURATION_S, reuse_mode="none", admission=mode)
                yield f"workers={w},rate={rate:g},admission={mode}", params


def build_rows(seeds=SEEDS, **grid) -> list[dict]:
    return sweep.run_sweep(list(settings(**grid)), seeds, run_jobs, label="e1")


def main() -> None:
    rows = build_rows()
    sweep.write_rows(OUT, rows)
    for column in ("briefs_per_min", "wasted_calls", "rejected"):
        table = sweep.median_by(rows, lambda r: r["setting"], column)
        print(f"\nmedian {column} (3 seeds)   provider ceiling = {CEILING_JOBS_PER_MIN:.2f} jobs/min")
        for w in WORKERS:
            print(f"workers={w}\n{'rate':>8}" + "".join(f"{m:>10}" for m in ADMISSION))
            for rate in RATES:
                cells = "".join(f"{table[f'workers={w},rate={rate:g},admission={m}']:>10.2f}" for m in ADMISSION)
                print(f"{rate:>8g}{cells}")
    print(f"\nwrote {OUT}  ({len(rows)} rows)")


if __name__ == "__main__":
    main()
