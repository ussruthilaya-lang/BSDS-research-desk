"""The simulator's answer for the deployed Experiment 2 points, counted like the replay harness.

    python experiments/e2/simulate.py

Writes one contract section 12 row per run (3 points x 3 reuse modes x 3 seeds) to
results/prototype/e2_points_sim_drain_2026-11-28.csv. `drain=True` means: only jobs that arrive by the end
of the run, the run goes on until every job has ended, and every job counts, which is what the harness does.
The frozen E2 sweep (window counting) has the same settings, so the gap between the two is the edge effect.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.e2 import points  # noqa: E402  (also puts prototype/ on sys.path)
import sweep  # noqa: E402
from system import run_jobs  # noqa: E402

OUT = Path(__file__).resolve().parents[2] / "results" / "prototype" / "e2_points_sim_drain_2026-11-28.csv"


def build_rows(names=None, seeds=points.SEEDS) -> list[dict]:
    names = list(points.POINTS) if names is None else names
    settings = [(points.label(n, m), dict(points.sim_params(n, m), drain=True))
                for n in names for m in points.REUSE_MODES]
    return sweep.run_sweep(settings, seeds, run_jobs, label="e2pts")


def main() -> None:
    rows = build_rows()
    sweep.write_rows(OUT, rows)
    med = sweep.median_by(rows, lambda r: r["setting"], "briefs_per_min")
    print("median briefs per minute, harness-style counting (3 seeds)")
    for name in points.POINTS:
        print(f"{name:<7}" + "".join(f"{m}={med[points.label(name, m)]:.2f}  " for m in points.REUSE_MODES))
    print(f"\nwrote {OUT}  ({len(rows)} rows)")


if __name__ == "__main__":
    main()
