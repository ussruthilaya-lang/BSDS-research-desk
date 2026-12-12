"""E1 on Compose: the deployed half of the throughput-ceiling and admission experiment (task M9).

    python -m experiments.e1.run_compose --out results/e1/e1_compose_2026-12-09.csv --scale 0.1 \
        --rates 1.5,2.5,6 --admission off,on --seeds 0,1,2

One point = one fresh Compose stack (no state leaks between points), `--workers` workers, and one replay of a
workload made like the simulator's (`prototype/exp1_admission.py`): jobs of 3 subagents with 3 searches, mostly unique
searches, 120 s deadline, no reuse, the contract's default gather, a 30 minute window. The harness
(`harness/replay.py`) posts the jobs and writes the contract section 12 row, so every number comes from the
deployed system. `--admission on` is the contract's estimate (gateway queue depth). Run from the repository root with
a Docker daemon running, on a laptop that is not busy.

One difference from the simulator: the simulator counts only briefs that finish inside the window, and the replay
counts every posted job, so briefs of jobs that arrive in the last two minutes are counted here and not there
(at most a few percent of the total).
"""
from __future__ import annotations

import argparse
import csv
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "prototype"))

from experiments.e4.run import API, PROVIDER, REDIS_URL, REPO, SERVICES, override_yaml, wait_healthy  # noqa: E402
from researchdesk import contracts as c  # noqa: E402

PROJECT = "rd-e1"
N_SUBAGENTS, K = 3, 3
DURATION_S = 1800
DEADLINE_S = 120.0


def point_env(*, admission: bool, scale: float, seed: int, run_id: str) -> dict[str, str]:
    """The settings one point needs, on top of config/compose.env."""
    return {
        "RD_ADMISSION": "on" if admission else "off", "RD_TIME_SCALE": str(scale), "RD_SEED": str(seed),
        "RD_RUN_ID": run_id, "RD_REUSE_MODE": "none",
    }


def setting_label(workers: int, rate: float, admission: bool) -> str:
    return f"workers={workers},rate={rate:g},admission={'on' if admission else 'off'}"


def build_workload(rate_per_min: float, seed: int) -> str:
    """A contract WorkloadFile like the simulator's: only jobs that arrive inside the window."""
    import workload  # prototype/workload.py

    n_jobs = int(rate_per_min * DURATION_S / 60 * 1.5) + 5
    jobs = workload.make_jobs(n_jobs, rate_per_min, N_SUBAGENTS, K, 30, 5000, 0.0, DEADLINE_S, seed)
    inside = workload.JobList(j for j in jobs if j.arrival < DURATION_S)
    inside.params, inside.seed = jobs.params, jobs.seed
    return workload.to_json(inside, seed=seed, params={"duration_s": DURATION_S})


def compose(override: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    cmd = ["docker", "compose", "-p", PROJECT, "-f", str(REPO / "docker-compose.yml"), "-f", str(override), *args]
    return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=check)


def run_point(*, workers: int, rate: float, admission: bool, scale: float, seed: int, out: Path) -> None:
    run_id = f"e1-w{workers}-r{rate:g}-{'on' if admission else 'off'}-s{seed}"
    with tempfile.TemporaryDirectory() as tmp:
        override = Path(tmp) / "override.yml"
        override.write_text(override_yaml(point_env(admission=admission, scale=scale, seed=seed, run_id=run_id)))
        wl = Path(tmp) / "workload.json"
        wl.write_text(build_workload(rate, seed))
        try:
            compose(override, "down", "-v", check=False)
            compose(override, "up", "-d", "--scale", f"worker={workers}", *SERVICES)
            wait_healthy([API, PROVIDER, "http://localhost:8002"])
            subprocess.run([sys.executable, "-m", "harness.replay", str(wl), "--run-id", run_id, "--setting",
                            setting_label(workers, rate, admission), "--seed", str(seed), "--out", str(out),
                            "--scale", str(scale), "--api", API, "--provider", PROVIDER, "--redis", REDIS_URL],
                           cwd=REPO, check=True, stdout=subprocess.DEVNULL)
        finally:
            compose(override, "down", "-v", check=False)


def run_remote_point(*, workers: int, rate: float, admission: bool, scale: float, seed: int, out: Path,
                     api: str, provider: str, redis_url: str) -> None:
    """One replay against a stack that is already running (AWS): same workload, nothing is restarted.

    The stack keeps its own settings (time scale, admission, workers); `scale`, `workers` and `admission` only label the row.
    """
    run_id = f"e1-aws-w{workers}-r{rate:g}-{'on' if admission else 'off'}-s{seed}"
    with tempfile.TemporaryDirectory() as tmp:
        wl = Path(tmp) / "workload.json"
        wl.write_text(build_workload(rate, seed))
        subprocess.run([sys.executable, "-m", "harness.replay", str(wl), "--run-id", run_id, "--setting",
                        setting_label(workers, rate, admission), "--seed", str(seed), "--out", str(out),
                        "--scale", str(scale), "--api", api, "--provider", provider, "--redis", redis_url],
                       cwd=REPO, check=True, stdout=subprocess.DEVNULL)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--scale", type=float, default=0.1)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--rates", default="1.5,2.5,6")
    p.add_argument("--admission", default="off,on")
    p.add_argument("--seeds", default="0,1,2")
    p.add_argument("--remote", nargs=3, metavar=("API", "PROVIDER", "REDIS"),
                   help="replay against a running stack (AWS) instead of starting Compose; admission is whatever it runs")
    a = p.parse_args(argv)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    for rate in (float(x) for x in a.rates.split(",")):
        for mode in a.admission.split(","):
            for seed in (int(x) for x in a.seeds.split(",")):
                print(f"point: workers={a.workers} rate={rate:g} admission={mode} seed={seed}", flush=True)
                if a.remote:
                    run_remote_point(workers=a.workers, rate=rate, admission=(mode == "on"), scale=a.scale, seed=seed,
                                     out=a.out, api=a.remote[0], provider=a.remote[1], redis_url=a.remote[2])
                    continue
                run_point(workers=a.workers, rate=rate, admission=(mode == "on"), scale=a.scale, seed=seed, out=a.out)
    rows = list(csv.DictReader(a.out.open()))
    print(f"wrote {a.out} ({len(rows)} rows)")


if __name__ == "__main__":
    main()
