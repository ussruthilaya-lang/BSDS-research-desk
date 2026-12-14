# Experiment 2 on the deployed system (task S9)

Runs a few Experiment 2 points on the real services and compares them with the simulator. The simulator
sweeps 72 settings in two minutes; a deployed point takes real minutes, so three are chosen.

**Status.** Compose, 2026-12-12: 27 runs (3 points x 3 reuse modes x 3 seeds, 16 worker containers, `RD_TIME_SCALE=0.1`,
0 provider violations). Results: `results/deployed/e2_compose_2026-12-12.csv`; comparison with the simulator:
`results/deployed/e2_compare_2026-12-12.md`. 7 of the 9 points are within 15%; the two `none` points with N=3 are
26% to 30% below the simulator. AWS, 2026-12-13: 6 runs (`base` and `merge` x 3 modes, seed 0,
`results/deployed/e2_aws_2026-12-13.csv`), and one real-speed point (`e2_aws_realspeed_2026-12-13.csv`). The realized pacing gap is 3.15 s, not 3 s,
at scale 0.1 and 3.015 s at real speed, which explains the shortfall (`docs/report/e2-reuse.md`).

## The points

| Point | Setting | Why |
|---|---|---|
| `base` | N=3, hot pool, c=9 | Searches repeat across jobs: where the cache lifts the ceiling most |
| `merge` | N=3, mostly unique pool, c=9 | The only repeats are inside a job, which only merging catches |
| `wide` | N=10, hot pool, c=9 | Wide jobs of 30 searches: 150 s of provider time each without reuse |

Each point runs under all three reuse modes (`none`, `cache`, `cache_merge`) and three seeds: 27 runs.
At `RD_TIME_SCALE=0.1` one run is about 3 real minutes plus the drain.

## How simulator and deployed are counted (read this before comparing)

The replay harness posts **every job in its workload file** and counts **every job that ever finishes**,
using the run length only as the denominator of the rate. The simulator's default counts only briefs that
finish inside the window. Compared directly, the deployed numbers would read higher for no real reason.

So the reference for these points is the simulator in **drain mode** (`run_jobs(drain=True)`): only jobs
that arrive by the end of the run, the run continues until every job has ended, and every job counts.
`results/prototype/e2_points_sim_drain_2026-11-28.csv` holds it. The frozen window-counting sweep has the
same settings, and the comparison prints the gap between the two as the **edge effect**: a counting
convention (0% to 10% on these points: largest without reuse, and for the wide jobs), not a difference between the systems.

## On Compose

```
pip install -e ".[dev]"
python experiments/e2/make_workloads.py            # one workload file per point and seed (generated, not committed)
python experiments/e2/run_compose.py --dry-run     # print every command first
python experiments/e2/run_compose.py               # writes results/deployed/e2_compose_2026-12-12.csv
```

For each reuse mode the driver restarts the stack with `RD_REUSE_MODE` set (the mode is a service setting; the
harness cannot switch it), waits for `/health` on the api, provider and gateway, and replays each workload.
`experiments/e2/docker-compose.e2.yml` passes the mode and the time scale to the services, over the shared
`config/compose.env`. A run already in the CSV is skipped, so an interrupted session resumes where it stopped.

Narrow a run with `--modes`, `--points`, `--seeds`; use `--workers N` for the number of worker containers.

## On AWS

The same stack on EC2, per `docs/PLAN.md` section 8: EC2 only, no NAT gateway, load balancer, ElastiCache or
RDS; the provider simulator on its own instance so the gateway-to-provider call crosses the network.

- Check the credit balance in the lab console before and after each session and log it in
  `docs/project-management/LOG.md`. Stop the instances at the end of every session.
- Bring the stack up with `RD_WORKERS=16 deploy/up.sh`, then `python -m experiments.e2.make_workloads`.
- `python -m experiments.e2.aws --dry-run --modes none cache cache_merge --points base merge --seeds 0` prints the ssh and
  replay commands; without `--dry-run` it runs them. Each run restarts both instances' services (`down -v`) so no cache
  carries over, and a run already in the output CSV is skipped, so a lab session can be resumed.
- It writes `<out>` and, next to it, `<out>_gaps.csv`: the realized pacing gap of each run, from `gateway.sent` events
  (`experiments/e2/gaps.py`). Only runs that keep the provider busy give a meaningful gap.
- On Windows: set `RD_KEY_FILE` to a `D:/...` path (not `/d/...`), restrict the key's permissions with `icacls`, and
  set `MSYS_NO_PATHCONV=1` in Git Bash before `deploy/up.sh`.
- `--scale 1.0` runs at real speed (about 35 minutes for one point).

## Comparing

```
python experiments/e2/compare.py --deployed results/deployed/e2_compose_2026-12-12.csv --out results/deployed/e2_compare.md
```

It joins the two CSVs by setting label, takes the median over the seeds, and prints, per point,
(deployed - simulator) / simulator. A point more than **15%** off (the proposed tolerance, contract section 12)
needs a **measured cause** in the report. The script lists the columns where deployed differs most from the
simulator (cache hits, merges, calls, wasted calls, expired jobs, p95) for each such point: that is where
to look, not the cause itself. `--strict` exits 1 when any point is beyond the tolerance.

Differences that real deployment brings, to check by measurement and not to assume:

- the gateway adds a 5 real ms safety margin to every pacing gap (`RD_PACING_SAFETY_REAL_MS`), which is
  1.7% of a 300 ms gap at scale 0.1, so slightly fewer calls a minute;
- HTTP and Redis latency, and the 20 ms polling of a waiter, are real time that the simulator does not have;
- the provider's latency jitter, if it is switched on.
