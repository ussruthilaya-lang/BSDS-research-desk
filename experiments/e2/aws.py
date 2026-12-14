"""E2 on the EC2 stack that `deploy/up.sh` brings up (task S9, the AWS points).

    export RD_KEY_FILE=~/Downloads/labsuser.pem
    RD_WORKERS=16 deploy/up.sh                      # your Learner Lab; writes deploy/.state
    python -m experiments.e2.make_workloads         # the workload files (generated, not committed)
    python -m experiments.e2.aws --dry-run --modes cache cache_merge --points base merge --seeds 0
    python -m experiments.e2.aws --out results/deployed/e2_aws_<date>.csv --modes cache cache_merge --points base merge --seeds 0
    deploy/down.sh

It does for each run what `experiments/e2/run_compose.py` does on one machine, over ssh on the two instances, using
the E4 driver's `Stack` (the same `deploy/.state`, ssh options and compose commands):

1. `down -v` on both instances, so no cache or job state is left from the last run;
2. a fresh `aws.override.yml` on each with the run's settings (`RD_REUSE_MODE`, `RD_TIME_SCALE`, `RD_RUN_ID`, `RD_SEED`,
   `RD_ADMISSION=off`) and the private addresses, then `up -d --force-recreate --scale worker=16`;
3. `harness.replay` from this laptop against the app instance, which appends one contract section 12 row.

It makes no AWS call. A run already in the output CSV is skipped, so a lab session that ends early can be resumed.
Run it alone: E1 and E4 share the provider's call budget, and E4 kills workers. `--dry-run` prints the ssh commands
and the replay command of the first run and exits.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from experiments.e2 import gaps, points
from experiments.e2.run_compose import DEFAULT_WORKLOADS, finished_run_ids, run_id
from experiments.e4.aws import STATE, Stack, read_state  # noqa: F401  (read_state is re-exported for the tests)

DEFAULT_WORKERS = 16  # the simulator's E2 sweep has 16 worker slots


def point_env(mode: str, scale: float, seed: int, rid: str) -> dict[str, str]:
    """The settings one run needs on every service, on top of config/compose.env. Admission is off: E2 compares
    reuse modes, and the contract default is on."""
    return {"RD_REUSE_MODE": mode, "RD_TIME_SCALE": str(scale), "RD_RUN_ID": rid, "RD_SEED": str(seed),
            "RD_ADMISSION": "off"}


def plan(out, modes, names, seeds, done: set) -> list[tuple[str, str, str, int]]:
    """(run id, point, mode, seed) for every run still to do, mode by mode."""
    for name in names:
        if name not in points.POINTS:
            raise ValueError(f"unknown point {name!r}; choose from {sorted(points.POINTS)}")
    for mode in modes:
        if mode not in points.REUSE_MODES:
            raise ValueError(f"unknown reuse mode {mode!r}; choose from {list(points.REUSE_MODES)}")
    return [(run_id(n, m, s), n, m, s) for m in modes for n in names for s in seeds if run_id(n, m, s) not in done]


def replay_argv(stack: Stack, name: str, mode: str, seed: int, rid: str, out: Path, scale: float,
                workloads: Path) -> list[str]:
    return [sys.executable, "-m", "harness.replay", str(workloads / f"{name}-seed{seed}.json"), "--run-id", rid,
            "--setting", points.label(name, mode), "--seed", str(seed), "--scale", str(scale), "--out", str(out),
            "--api", f"{stack.app_url}:8000", "--provider", f"http://{stack.state['PROVIDER_PUB']}:8001",
            "--redis", f"redis://{stack.state['APP_PUB']}:6379/0"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("results/deployed/e2_aws.csv"))
    parser.add_argument("--modes", nargs="+", default=list(points.REUSE_MODES))
    parser.add_argument("--points", nargs="+", default=list(points.POINTS))
    parser.add_argument("--seeds", nargs="+", type=int, default=list(points.SEEDS))
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--scale", type=float, default=points.TIME_SCALE)
    parser.add_argument("--workloads", type=Path, default=DEFAULT_WORKLOADS)
    parser.add_argument("--state", type=Path, default=STATE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    runs = plan(args.out, args.modes, args.points, args.seeds, finished_run_ids(args.out))
    if not runs:
        print("nothing to run: every requested run is already in", args.out)
        return 0
    key = os.environ.get("RD_KEY_FILE", "")
    if not key and not args.dry_run:
        raise SystemExit("set RD_KEY_FILE to the lab key .pem")
    stack = Stack(read_state(args.state), key or "KEY.pem", dry_run=args.dry_run)
    for rid, name, mode, seed in runs:
        print(f"run {rid}", flush=True)
        stack.start_point(point_env(mode, args.scale, seed, rid), args.workers)
        replay = replay_argv(stack, name, mode, seed, rid, args.out, args.scale, args.workloads)
        if args.dry_run:
            for which, remote in stack.commands:
                print(f"[{which}] {remote}")
            print("[laptop] " + " ".join(replay))
            return 0
        stack.wait_ready()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(replay, check=True, stdout=subprocess.DEVNULL)
        # the gateway's realized start-to-start gap, saved now because the next run starts from an empty Redis
        row = gaps.record(f"redis://{stack.state['APP_PUB']}:6379/0", rid, args.scale, args.out)
        print(f"  realized pacing gap: median {row['gap_median_s']} s over {row['sent']} sends", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
