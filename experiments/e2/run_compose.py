"""Run the Experiment 2 points on the deployed stack (task S9): Compose on a laptop, or the same
stack on AWS (see README.md).

    python experiments/e2/make_workloads.py
    python experiments/e2/run_compose.py --dry-run     # print every command, run nothing
    python experiments/e2/run_compose.py               # restart per reuse mode, replay every point and seed

For each reuse mode it restarts the stack with RD_REUSE_MODE set (the mode is a service setting, not
something the harness can switch), waits for the services to answer /health, then replays each
point's workload with harness/replay.py, which appends one contract section 12 row per run. A run whose
id is already in the output CSV is skipped, so a session that ends early (an AWS lab, for one) can be resumed.

Not yet run against a live stack: the provider and gateway services are not on main. Only the planning is tested.
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.e2 import points  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
OVERRIDE = Path(__file__).resolve().parent / "docker-compose.e2.yml"
DEFAULT_OUT = ROOT / "results" / "deployed" / "e2_compose_2026-11-28.csv"
DEFAULT_WORKLOADS = Path(__file__).resolve().parent / "workloads"
HOST_URLS = dict(api="http://localhost:8000", provider="http://localhost:8001", redis="redis://localhost:6379/0")
HEALTH_PORTS = (8000, 8001, 8002)  # api, provider, gateway


@dataclass(frozen=True)
class Step:
    kind: str  # "restart", "wait" or "replay"
    argv: list
    env: dict = field(default_factory=dict)
    note: str = ""


def run_id(name: str, mode: str, seed: int) -> str:
    return f"e2-{name}-{mode}-s{seed}"


def finished_run_ids(path: Path) -> set:
    path = Path(path)
    if not path.exists():
        return set()
    with path.open(newline="") as f:
        return {row["run_id"] for row in csv.DictReader(f)}


def plan(out: Path, modes, names, seeds, done: set, workloads: Path = DEFAULT_WORKLOADS, scale: float = 0.1,
         workers: int = 4, api: str = HOST_URLS["api"], provider: str = HOST_URLS["provider"],
         redis: str = HOST_URLS["redis"]) -> list[Step]:
    """Every command to run, in order. A mode with nothing left to run is not restarted."""
    for name in names:
        if name not in points.POINTS:
            raise ValueError(f"unknown point {name!r}; choose from {sorted(points.POINTS)}")
    for mode in modes:
        if mode not in points.REUSE_MODES:
            raise ValueError(f"unknown reuse mode {mode!r}; choose from {list(points.REUSE_MODES)}")
    steps: list[Step] = []
    for mode in modes:
        todo = [(n, s) for n in names for s in seeds if run_id(n, mode, s) not in done]
        if not todo:
            continue
        steps.append(Step(
            "restart",
            ["docker", "compose", "-f", "docker-compose.yml", "-f", str(OVERRIDE), "up", "-d", "--force-recreate",
             "--scale", f"worker={workers}"],
            {"RD_REUSE_MODE": mode, "RD_TIME_SCALE": str(scale)}))
        steps.append(Step("wait", [], note="wait until the api, provider and gateway answer /health"))
        for name, seed in todo:
            steps.append(Step("replay", [
                "python", "-m", "harness.replay", str(workloads / f"{name}-seed{seed}.json"),
                "--run-id", run_id(name, mode, seed), "--setting", points.label(name, mode), "--seed", str(seed),
                "--scale", str(scale), "--out", str(out), "--api", api, "--provider", provider, "--redis", redis]))
    return steps


def wait_until_healthy(timeout_s: float = 180.0) -> None:
    import httpx

    deadline = time.monotonic() + timeout_s
    pending = {f"http://localhost:{port}/health" for port in HEALTH_PORTS}
    while pending and time.monotonic() < deadline:
        for url in sorted(pending):
            try:
                if httpx.get(url, timeout=2).status_code == 200:
                    pending.discard(url)
            except httpx.HTTPError:
                pass
        time.sleep(2)
    if pending:
        raise RuntimeError(f"not healthy after {timeout_s:.0f} s: {sorted(pending)}")


def show(step: Step) -> str:
    env = " ".join(f"{k}={v}" for k, v in step.env.items())
    return (env + " " if env else "") + (" ".join(step.argv) if step.argv else f"# {step.note}")


def execute(steps: list[Step], dry_run: bool) -> None:
    for step in steps:
        print(show(step), flush=True)
        if dry_run:
            continue
        if step.kind == "wait":
            wait_until_healthy()
        else:
            subprocess.run(step.argv, env={**os.environ, **step.env}, cwd=ROOT, check=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modes", nargs="+", default=list(points.REUSE_MODES))
    parser.add_argument("--points", nargs="+", default=list(points.POINTS))
    parser.add_argument("--seeds", nargs="+", type=int, default=list(points.SEEDS))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--scale", type=float, default=points.TIME_SCALE)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--api", default=HOST_URLS["api"])
    parser.add_argument("--provider", default=HOST_URLS["provider"])
    parser.add_argument("--redis", default=HOST_URLS["redis"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    steps = plan(args.out, args.modes, args.points, args.seeds, finished_run_ids(args.out), scale=args.scale,
                 workers=args.workers, api=args.api, provider=args.provider, redis=args.redis)
    if not steps:
        print("nothing to run: every requested run is already in", args.out)
        return 0
    execute(steps, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
