"""The Experiment 2 points that run on the deployed system (task S9).

The simulator sweeps 72 settings; a deployed point takes real minutes, so a few are chosen to show
the cases the report makes. Each point runs under all three reuse modes and three seeds. The workload
depends only on the point and the seed, never on the reuse mode, so the three modes see the same jobs,
and it is exactly the job list `run_jobs` simulates (the arrivals are cut at the end of the run, as the
replay harness posts every job in the file).
"""
from __future__ import annotations

import sys
from pathlib import Path

PROTOTYPE = Path(__file__).resolve().parents[2] / "prototype"
if str(PROTOTYPE) not in sys.path:  # the simulator modules are scripts, not an installed package
    sys.path.insert(0, str(PROTOTYPE))

import exp2_sweep  # noqa: E402
import workload  # noqa: E402
from system import jobs_for_run  # noqa: E402

POINTS = {
    "base": dict(pool="hot", cluster=9, n=3,
                 why="Searches repeat across jobs: the case where the cache lifts the ceiling most"),
    "merge": dict(pool="mostly_unique", cluster=9, n=3,
                  why="The only repeats are inside a job, which only merging catches"),
    "wide": dict(pool="hot", cluster=9, n=10,
                 why="Wide jobs of 30 searches: 150 s of provider time each without reuse"),
}
REUSE_MODES = exp2_sweep.REUSE_MODES
SEEDS = exp2_sweep.SEEDS
TIME_SCALE = 0.1  # RD_TIME_SCALE for the deployed runs: 30 simulated minutes take 3 real minutes


def label(name: str, mode: str) -> str:
    """The setting label, identical in the simulator sweep and in the harness CSV (so they join)."""
    p = POINTS[name]
    return f"reuse={mode},N={p['n']},c={p['cluster']},pool={p['pool']}"


def sim_params(name: str, mode: str) -> dict:
    """The simulator's own parameters for this point and mode (from the E2 sweep)."""
    return dict(exp2_sweep.settings())[label(name, mode)]


def jobs(name: str, seed: int):
    p = sim_params(name, "none")
    return jobs_for_run(
        rate_per_min=p["rate_per_min"], n_subagents=p["n_subagents"], k=p["k"], cluster_size=p["cluster_size"],
        pool_size=p["pool_size"], skew=p["skew"], duration_s=p["duration_s"], seed=seed, within_window=True)


def workload_json(name: str, seed: int) -> str:
    """The contract WorkloadFile for the replay harness; `duration_s` is the measurement window."""
    return workload.to_json(jobs(name, seed), seed=seed, params={"point": name})
