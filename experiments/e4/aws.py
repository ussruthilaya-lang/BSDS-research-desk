"""E4 on the EC2 stack that `deploy/up.sh` brings up (task T8, the AWS point).

    export RD_KEY_FILE=~/Downloads/labsuser.pem
    deploy/up.sh                                   # your Learner Lab; prints the addresses and writes deploy/.state
    python -m experiments.e4.aws --out results/e4/e4_aws_<date>.csv --leases on --lease-ms 10000 --seeds 0
    deploy/down.sh

What this does NOT do: it makes no AWS API call. It reads the addresses from `deploy/.state`, talks to the two
instances over ssh and plain HTTP, and the stack's own start-up and tear-down stay in `deploy/up.sh` and
`deploy/down.sh`. It cannot create or delete an instance.

One point, on the machine layout of `deploy/up.sh` (the provider on its own instance, redis, gateway, api and the
workers on the other):

1. `docker compose down -v` on both instances, so no state leaks between points.
2. Write a fresh `aws.override.yml` on each, with the point's settings (`RD_LEASES`, `RD_LEASE_MS`, `RD_TIME_SCALE`,
   `RD_SEED`, `RD_RUN_ID`, ...) and the private addresses, then `docker compose up -d --force-recreate`. The app
   instance comes up first, because the provider writes `rd:corpus_version` to its redis when it starts. Images are
   built once by `deploy/up.sh`, so this does not rebuild.
3. The same measurement as the local driver (`experiments.e4.run.measure`), with the worker killed by
   `ssh ... docker kill` on the app instance.

Only the security group's open ports are used from this laptop: ssh, the API (8000), the provider (8001) and redis
(6379), all open to this laptop's IP only. The gateway's health is checked over ssh.

Run the worker kills **last**, with nothing else on the stack (the E1 and E2 runs share the provider's budget);
`--dry-run` prints the ssh commands for the first point and exits, so they can be read before a lab session.
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import httpx

from experiments.e4.run import (COLUMNS, REPO, Target, append_row, measure, point_env, wait_healthy)  # noqa: F401
from researchdesk import contracts as c

STATE = REPO / "deploy" / ".state"
REMOTE_DIR = "/opt/rd"
OVERRIDE = "aws.override.yml"
APP_SERVICES = ["api", "gateway", "board", "worker"]  # the services on the app instance that read settings
APP_UP = ["redis", "api", "gateway", "worker"]  # the board is not needed for E4
REQUIRED = ("PROVIDER_PUB", "PROVIDER_PRIV", "APP_PUB", "APP_PRIV")


def read_state(path: Path = STATE) -> dict[str, str]:
    """The addresses `deploy/up.sh` wrote (KEY=VALUE lines). Refuses to go on without the four it needs."""
    if not path.exists():
        raise SystemExit(f"{path} not found: run deploy/up.sh first (it writes the addresses there)")
    state = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    missing = [k for k in REQUIRED if not state.get(k)]
    if missing:
        raise SystemExit(f"{path} is missing {missing}: up.sh did not finish; run deploy/down.sh and start again")
    return state


def ssh_command(key_file: str, host: str, remote: str) -> list[str]:
    """The ssh call, with the same options `deploy/up.sh` uses (instances are new each time, so no host key check)."""
    return ["ssh", "-i", key_file, "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
            "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=10", f"ec2-user@{host}", remote]


def override_yaml(services: list[str], env: dict[str, str]) -> str:
    lines = ["services:"]
    for service in services:
        lines += [f"  {service}:", "    environment:"] + [f'      {k}: "{v}"' for k, v in sorted(env.items())]
    return "\n".join(lines) + "\n"


def write_override(yaml: str) -> str:
    """A remote command that writes the override file next to docker-compose.yml."""
    return f"cd {REMOTE_DIR} && cat > {OVERRIDE} <<'Y'\n{yaml}Y"


def compose_cmd(*args: str) -> str:
    return f"cd {REMOTE_DIR} && sudo docker compose -f docker-compose.yml -f {OVERRIDE} " + " ".join(args)


class Stack:
    """The two EC2 instances, driven over ssh. With `dry_run` it records the commands and runs none of them."""

    def __init__(self, state: dict[str, str], key_file: str, dry_run: bool = False):
        self.state, self.key_file, self.dry_run = state, key_file, dry_run
        self.commands: list[tuple[str, str]] = []  # (host name, remote command), in order

    @property
    def app_url(self) -> str:
        return f"http://{self.state['APP_PUB']}"

    def ssh(self, which: str, remote: str, check: bool = True) -> str:
        host = self.state["APP_PUB" if which == "app" else "PROVIDER_PUB"]
        self.commands.append((which, remote))
        if self.dry_run:
            return ""
        done = subprocess.run(ssh_command(self.key_file, host, remote), capture_output=True, text=True, check=check)
        return done.stdout

    def start_point(self, env: dict[str, str], workers: int) -> None:
        provider_env = {**env, "RD_REDIS_URL": f"redis://{self.state['APP_PRIV']}:6379/0"}
        app_env = {**env, "RD_PROVIDER_URL": f"http://{self.state['PROVIDER_PRIV']}:8001"}
        for which in ("provider", "app"):  # a clean slate on both
            self.ssh(which, write_override(override_yaml(["provider"] if which == "provider" else APP_SERVICES,
                                                         provider_env if which == "provider" else app_env)))
            self.ssh(which, compose_cmd("down", "-v"), check=False)
        self.ssh("app", compose_cmd("up", "-d", "--force-recreate", "--scale", f"worker={workers}", *APP_UP))
        self.ssh("provider", compose_cmd("up", "-d", "--force-recreate", "--no-deps", "provider"))

    def wait_ready(self) -> None:
        wait_healthy([f"{self.app_url}:8000", f"http://{self.state['PROVIDER_PUB']}:8001"], timeout_s=180)
        end = time.time() + 90  # the gateway's port is not open to this laptop: ask from inside the app instance
        while time.time() < end:
            if self.ssh("app", "curl -fsS -m 3 localhost:8002/health", check=False):
                return
            time.sleep(3)
        raise RuntimeError("the gateway did not become healthy on the app instance")

    def worker_containers(self) -> list[str]:
        return self.ssh("app", compose_cmd("ps", "-q", "worker")).split()

    def kill(self, container: str) -> int | None:
        """Kill the container and return the kill time in ms. Redis runs in a container on this same instance, so its
        clock (the shared clock) is the instance's: `date` right after `docker kill` is the kill time, without the ssh
        round trip that would add several simulated seconds at RD_TIME_SCALE 0.1."""
        out = self.ssh("app", f"sudo docker kill {shlex.quote(container)} >/dev/null && date +%s%3N").strip()
        return int(out) if out.isdigit() else None

    def target(self) -> Target:
        return Target(api=f"{self.app_url}:8000", provider=f"http://{self.state['PROVIDER_PUB']}:8001",
                      redis_url=f"redis://{self.state['APP_PUB']}:6379/0", wait_ready=self.wait_ready,
                      worker_containers=self.worker_containers, kill=self.kill, where="aws")


def run_point(stack: Stack, *, leases: bool, lease_ms: int, scale: float, seed: int, workers: int, n: int, k: int,
              kill_after: int, tag: str) -> dict:
    run_id = f"{tag}-{'on' if leases else 'off'}-{lease_ms if leases else 0}-s{seed}"
    env = point_env(leases=leases, lease_ms=lease_ms, scale=scale, seed=seed, run_id=run_id)
    stack.start_point(env, workers)
    return measure(stack.target(), c.Settings.from_env(env), run_id=run_id, leases=leases, lease_ms=lease_ms,
                   seed=seed, workers=workers, n=n, k=k, kill_after=kill_after)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True)
    p.add_argument("--scale", type=float, default=0.1)
    p.add_argument("--leases", default="off,on", help="comma list of off and on")
    p.add_argument("--lease-ms", default="5000,10000,20000", help="simulated ms; ignored for off")
    p.add_argument("--seeds", default="0")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--n", type=int, default=3, help="subagents in the job")
    p.add_argument("--k", type=int, default=6, help="steps per subagent")
    p.add_argument("--kill-after", type=int, default=2, help="finished steps of subagent 0 before the kill")
    p.add_argument("--tag", default="e4aws")
    p.add_argument("--state", default=str(STATE))
    p.add_argument("--key-file", default=os.environ.get("RD_KEY_FILE", ""))
    p.add_argument("--dry-run", action="store_true", help="print the ssh commands for the first point and stop")
    a = p.parse_args(argv)
    if not a.key_file and not a.dry_run:
        raise SystemExit("set RD_KEY_FILE (or --key-file) to the Learner Lab .pem")
    stack = Stack(read_state(Path(a.state)), a.key_file or "KEY.pem", dry_run=a.dry_run)
    modes = [m.strip() for m in a.leases.split(",")]
    lengths = [int(x) for x in a.lease_ms.split(",")]
    for seed in (int(x) for x in a.seeds.split(",")):
        for mode in modes:
            for lease_ms in (lengths if mode == "on" else lengths[:1]):  # off ignores the length: run it once
                if a.dry_run:
                    env = point_env(leases=mode == "on", lease_ms=lease_ms, scale=a.scale, seed=seed, run_id="dry-run")
                    stack.start_point(env, a.workers)
                    for which, cmd in stack.commands:
                        print(f"[{which}] " + cmd.replace("\n", "\n      "))
                    print("[app] (later, once per point) sudo docker kill <the victim's container id>")
                    return
                row = run_point(stack, leases=mode == "on", lease_ms=lease_ms, scale=a.scale, seed=seed,
                                workers=a.workers, n=a.n, k=a.k, kill_after=a.kill_after, tag=a.tag)
                append_row(Path(a.out), row)
                print(json.dumps(row), flush=True)
    print("Done. Tear the stack down with deploy/down.sh and note the Learner Lab credit balance.", file=sys.stderr)


if __name__ == "__main__":
    main()
