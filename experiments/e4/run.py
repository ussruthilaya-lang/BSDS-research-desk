"""E4 driver: kill a worker mid-subagent on Compose and measure what leases buy (contract section 8).

    python -m experiments.e4.run --out results/e4/e4_compose.csv --scale 0.1 \
        --leases off,on --lease-ms 5000,10000,20000 --seeds 0,1,2

One point = one fresh Compose stack (so no state leaks between points), one job of `--n` subagents with `--k`
steps each, and `--workers` workers. The driver waits until the worker running subagent 0 has finished
`--kill-after` steps, then a seeded fraction of one more step, and runs `docker kill` on that worker's
container. With `RD_LEASES=on` another worker takes the subagent over once the dead worker's heartbeat key has
expired; with `off` the subagent never finishes, and the driver waits out the same budget before it says so.

Every query is unique and `RD_REUSE_MODE` is `none`, so each step is one provider call and a repeated call is a
duplicate (see experiments/e4/analyze.py). Run it from the repository root, with a Docker daemon running, on a
laptop that is not busy: at `RD_TIME_SCALE` 0.1 a heartbeat every 0.3 s of real time is easy to disturb.
Only Compose on this machine is driven here: the kill is a local `docker kill`, so an AWS point needs the same
kill done on the instance and is not covered by this script.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import httpx
import redis

from experiments.e4.analyze import analyze_point
from harness.replay import read_events
from researchdesk import contracts as c

REPO = Path(__file__).resolve().parents[2]
PROJECT = "rd-e4"
SERVICES = ["redis", "api", "provider", "gateway", "worker"]
ENV_SERVICES = ["api", "provider", "gateway", "worker"]
API, PROVIDER, GATEWAY = "http://localhost:8000", "http://localhost:8001", "http://localhost:8002"
REDIS_URL = "redis://localhost:6379/0"

@dataclass
class Target:
    """Where one point runs and how to reach it: three addresses, and the two things that differ between a local
    Compose stack and EC2, which are listing the worker containers and killing one."""
    api: str
    provider: str
    redis_url: str
    wait_ready: Callable[[], None]
    worker_containers: Callable[[], list[str]]
    kill: Callable[[str], int | None]  # returns the kill time in ms on the shared clock, or None to read it afterwards
    where: str = "compose"


COLUMNS = ("run_id", "setting", "seed", "time_scale", "leases", "lease_ms", "workers", "n_subagents", "k", "killed_sub",
           "recovered", "detection_s", "recovery_time_s", "finish_s", "duplicate_calls", "false_takeovers", "reclaims",
           "subagents_done", "upstream_calls", "violations", "job_status", "commit")


# ---------------------------------------------------------------- pure helpers ---


def point_env(*, leases: bool, lease_ms: int, scale: float, seed: int, run_id: str) -> dict[str, str]:
    """The settings one point needs, on top of config/compose.env."""
    return {
        "RD_LEASES": "on" if leases else "off", "RD_LEASE_MS": str(lease_ms), "RD_TIME_SCALE": str(scale),
        "RD_SEED": str(seed), "RD_RUN_ID": run_id,
        "RD_REUSE_MODE": "none",  # one provider call per step, so a repeated call is a duplicate
        "RD_ADMISSION": "off",  # E4 is about crashes, not about admission
        "RD_PROVIDER_LATENCY_JITTER": "0.1",  # so the seed changes the timings
        "RD_GATHER_POLICY": "wait_all",
    }


def override_yaml(env: dict[str, str]) -> str:
    """A Compose override that sets `env` on every service that reads settings (environment beats env_file)."""
    lines = ["services:"]
    for service in ENV_SERVICES:
        lines.append(f"  {service}:")
        lines.append("    environment:")
        lines += [f'      {k}: "{v}"' for k, v in sorted(env.items())]
    return "\n".join(lines) + "\n"


def build_plan(seed: int, n: int, k: int) -> list[c.SubagentPlan]:
    """n subagents of k steps; every query key is unique, so no step is a cache hit or a merge.

    One token per step (`e4s3a0t4`), because `query_key` sorts the words and drops repeats: "agent 0 step 3" and
    "agent 3 step 0" would be the same key.
    """
    return [c.SubagentPlan(i, [f"e4s{seed}a{i}t{j} crash recovery" for j in range(k)]) for i in range(n)]


def step_sim_ms(settings: c.Settings, n: int) -> int:
    """About how long one step takes for one subagent when n subagents share the gateway: n paced calls, then thinking."""
    return n * settings.pacing_ms + settings.think_ms


def wait_budget_real_s(settings: c.Settings, *, n: int, k: int, lease_ms: int) -> float:
    """How long to wait after the kill: two leases, the whole subagent again, and 20 s for Docker and Redis."""
    sim = 2 * lease_ms + (k + 2) * step_sim_ms(settings, n)
    return c.to_real_ms(sim, settings.time_scale) / 1000 + 20


def kill_delay_real_s(seed: int, settings: c.Settings, n: int) -> float:
    """A seeded fraction of one step after the kill-after steps, so the crash lands at a different point in a step."""
    return random.Random(seed).uniform(0.1, 0.9) * c.to_real_ms(step_sim_ms(settings, n), settings.time_scale) / 1000


def victim_container(container_ids: list[str], worker_id: str) -> str | None:
    """The container whose hostname (its short id) starts a worker id of the form `{hostname}-{pid}`."""
    hostname = worker_id.rsplit("-", 1)[0]
    return next((cid for cid in container_ids if cid.startswith(hostname)), None)


# ------------------------------------------------------------------ docker ---


def compose(override: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    cmd = ["docker", "compose", "-p", PROJECT, "-f", str(REPO / "docker-compose.yml"), "-f", str(override), *args]
    return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, check=check)


def wait_healthy(urls: list[str], timeout_s: float = 90) -> None:
    end = time.time() + timeout_s
    pending = list(urls)
    while pending and time.time() < end:
        for url in list(pending):
            try:
                if httpx.get(f"{url}/health", timeout=2).status_code == 200:
                    pending.remove(url)
            except httpx.HTTPError:
                pass
        time.sleep(0.5)
    if pending:
        raise RuntimeError(f"not healthy after {timeout_s}s: {pending}")


def commit() -> str:
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()


def local_target(override: Path) -> Target:
    """The Compose stack on this machine: the kill is a local `docker kill`."""
    def kill(container: str) -> None:
        subprocess.run(["docker", "kill", container], check=True, capture_output=True)

    return Target(
        api=API, provider=PROVIDER, redis_url=REDIS_URL,
        wait_ready=lambda: wait_healthy([API, PROVIDER, GATEWAY]),
        worker_containers=lambda: compose(override, "ps", "-q", "worker").stdout.split(), kill=kill)


# ------------------------------------------------------------------- a point ---


def run_point(*, leases: bool, lease_ms: int, scale: float, seed: int, workers: int, n: int, k: int,
              kill_after: int, tag: str) -> dict:
    run_id = f"{tag}-{'on' if leases else 'off'}-{lease_ms if leases else 0}-s{seed}"
    env = point_env(leases=leases, lease_ms=lease_ms, scale=scale, seed=seed, run_id=run_id)
    settings = c.Settings.from_env(env)
    with tempfile.TemporaryDirectory() as tmp:
        override = Path(tmp) / "override.yml"
        override.write_text(override_yaml(env))
        compose(override, "down", "-v", check=False)
        compose(override, "up", "-d", "--build", "--force-recreate", "--scale", f"worker={workers}", *SERVICES)
        try:
            return measure(local_target(override), settings, run_id=run_id, leases=leases, lease_ms=lease_ms,
                           seed=seed, workers=workers, n=n, k=k, kill_after=kill_after)
        finally:
            compose(override, "down", "-v", check=False)


def _wait_for(r: redis.Redis, run_id: str, predicate, timeout_s: float, what: str):
    end = time.time() + timeout_s
    while time.time() < end:
        found = predicate(read_events(r, run_id))
        if found:
            return found
        time.sleep(0.2)
    raise RuntimeError(f"timed out waiting for {what}")


def measure(target: Target, settings: c.Settings, *, run_id: str, leases: bool, lease_ms: int, seed: int,
            workers: int, n: int, k: int, kill_after: int) -> dict:
    """One point on a stack that is already up: submit the job, kill the worker, wait, and analyse the events."""
    target.wait_ready()
    r = redis.Redis.from_url(target.redis_url, decode_responses=True)
    http = httpx.Client(timeout=30)
    # every worker is up before the job, so the claim order is not a race with start-up
    end = time.time() + 60
    while time.time() < end:
        started = {e["worker_id"] for e in read_events(r, run_id) if e["event"] == "worker.started"}
        if len(started) >= workers:
            break
        time.sleep(0.3)
    http.post(f"{target.provider}/reset", json={"run_id": run_id}).raise_for_status()
    job_id = f"{run_id}-job"
    deadline_ms = int(60 * 60 * 1000)  # an hour of simulated time: the deadline must never be what ends a subagent
    req = c.JobRequest(question="e4 crash recovery", deadline_ms=deadline_ms, client=c.Client.HARNESS.value,
                       run_id=run_id, plan=build_plan(seed, n, k), job_id=job_id, gather="wait_all")
    http.post(f"{target.api}/jobs", json=req.to_dict()).raise_for_status()

    victim_sub = 0
    claimed = _wait_for(r, run_id, lambda evs: next((e for e in evs if e["event"] == "task.claimed"
                                                      and e["subagent_id"] == victim_sub), None), 60, "the claim")
    victim_worker = claimed["worker_id"]
    _wait_for(r, run_id, lambda evs: sum(e["event"] == "task.step_done" and e["subagent_id"] == victim_sub
                                         for e in evs) >= kill_after, 300, f"{kill_after} finished steps")
    time.sleep(kill_delay_real_s(seed, settings, n))
    ids = target.worker_containers()
    container = victim_container(ids, victim_worker)
    if container is None:
        raise RuntimeError(f"no container for worker {victim_worker}: {ids}")
    killed_at = target.kill(container) or c.redis_time_to_ms(r.time())

    budget = wait_budget_real_s(settings, n=n, k=k, lease_ms=lease_ms)
    end = time.time() + budget
    while time.time() < end:
        done = {e["subagent_id"] for e in read_events(r, run_id) if e["event"] == "task.done"}
        if len(done) >= n:
            break
        time.sleep(0.5)
    events = read_events(r, run_id)
    stats = http.get(f"{target.provider}/stats", params={"run_id": run_id}).json()
    view = http.get(f"{target.api}/jobs/{job_id}").json()
    for _ in range(40):  # the lead writes the final status a moment after the last subagent is done
        if view["status"] in {x.value for x in c.FINAL_JOB_STATUSES}:
            break
        time.sleep(0.25)
        view = http.get(f"{target.api}/jobs/{job_id}").json()
    result = analyze_point(events, job_id=job_id, k=k, victim_worker=victim_worker, victim_sub=victim_sub,
                           killed_at_ms=killed_at, time_scale=settings.time_scale)
    done_subs = {e["subagent_id"] for e in events if e["event"] == "task.done" and e["job_id"] == job_id}
    return {
        "run_id": run_id, "setting": f"leases={'on' if leases else 'off'},lease_ms={lease_ms if leases else ''},"
                                      f"scale={settings.time_scale}" + ("" if target.where == "compose" else f",where={target.where}"),
        "seed": seed, "time_scale": settings.time_scale, "leases": "on" if leases else "off",
        "lease_ms": lease_ms if leases else "", "workers": workers, "n_subagents": n, "k": k, "killed_sub": victim_sub,
        **result, "subagents_done": len(done_subs), "upstream_calls": stats["calls"],
        "violations": stats["overlap_violations"] + stats["pacing_violations"], "job_status": view["status"],
        "commit": commit(),
    }


def append_row(out: Path, row: dict) -> None:
    assert set(row) == set(COLUMNS), set(row) ^ set(COLUMNS)
    new = not out.exists()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        if new:
            w.writeheader()
        w.writerow({k: ("" if isinstance(v, float) and math.isnan(v) else v) for k, v in row.items()})


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--scale", type=float, default=0.1)
    p.add_argument("--leases", default="off,on", help="comma list of off and on")
    p.add_argument("--lease-ms", default="5000,10000,20000", help="simulated ms; ignored for off")
    p.add_argument("--seeds", default="0,1,2")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--n", type=int, default=3, help="subagents in the job")
    p.add_argument("--k", type=int, default=6, help="steps per subagent")
    p.add_argument("--kill-after", type=int, default=2, help="finished steps of subagent 0 before the kill")
    p.add_argument("--tag", default="e4")
    a = p.parse_args()
    modes = [m.strip() for m in a.leases.split(",")]
    lengths = [int(x) for x in a.lease_ms.split(",")]
    for seed in (int(x) for x in a.seeds.split(",")):
        for mode in modes:
            for lease_ms in (lengths if mode == "on" else lengths[:1]):  # off ignores the length: run it once
                row = run_point(leases=mode == "on", lease_ms=lease_ms, scale=a.scale, seed=seed, workers=a.workers,
                                n=a.n, k=a.k, kill_after=a.kill_after, tag=a.tag)
                append_row(Path(a.out), row)
                print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
