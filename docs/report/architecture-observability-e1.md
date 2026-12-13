# Architecture, observability, Experiment 1 and the simulator-against-deployed check

Draft of M11 (Muskan). Numbers come from the files named in each paragraph. Lines marked **PENDING** wait for runs
that are not in the repository yet; replace them or turn them into stated limitations before submission.

## 1. Architecture

Research Desk runs **deep-research jobs**: one question becomes N subagent tasks, and each subagent runs k paper
searches. Every search shares one provider budget modelled on arXiv: one call in flight, calls at least 3 s apart,
at most 20 calls a minute for the whole system (`docs/PLAN.md` section 1).

```
 Replay harness (scripted jobs) -> Job API -> lead.plan -> N subagent tasks on a Redis stream
                                                              |
                                          Workers 1..W  (runner: query key -> cache -> in-flight claim)
                                             |                    |
                                  lookup / claim                  | on a miss
                                             v                    v
                                  Shared state (Redis)      Gateway: admission, bounded queue,
                                  cache, in-flight table,   deadline check, one call in flight,
                                  leases, checkpoints       calls 3 s apart, retry budget
                                                                  |
                                                                  v
                                                  Provider simulator (counts every rule break; must read 0)
```

- **One search.** The runner normalizes the query to a key and checks the cache. On a miss it claims the key; the
  winner dispatches to the gateway and everyone else waits for the result (`src/researchdesk/workflow/runner.py`).
- **The gateway is the only caller of the provider.** It paces calls, drops a request that cannot finish before its
  deadline, and, for admission, estimates whether a new job fits (`src/researchdesk/gateway/`). Only the gateway paces,
  so clock skew between services cannot break the budget; deadlines travel as remaining time.
- **Each step of a subagent is checkpointed**, so a task taken over after a worker crash resumes after its last step
  (leases: `src/researchdesk/workflow/lease.py`, measured in E4).
- **The lead** gathers the subagents and writes the brief; with `deadline_partial` it stops at the deadline minus a
  margin and keeps whoever finished (`src/researchdesk/workflow/lead.py`, measured in E3).
- **Two places to run it.** The simulator (`prototype/`) runs full sweeps in seconds. The deployed system (Docker Compose,
  and two EC2 instances with the provider on its own machine, `deploy/up.sh`) confirms chosen points of each sweep on
  the same workload files.
- **Every measured run is scripted.** The harness posts a workload file, so runs repeat exactly. A real Claude agent
  appears only in the demo, through the MCP service (Mode B, client `claude`).

The contract that fixes every name, endpoint, key and setting is `docs/contracts.md`.

## 2. Observability

Every service reports through one helper, `researchdesk.metrics.events` (`emit` and `count`).

| Piece | What it gives | Where |
|---|---|---|
| Event stream | One record per event (`search.*`, `task.*`, `job.*`, `gateway.*`, `provider.violation`) with `run_id`, `client`, `user`, `trace_id` and `job_id`, appended to the Redis stream `rd:events` | `src/researchdesk/metrics/events.py` |
| Counters | `rd_*_total` counters per run in `rd:metrics:{run_id}` and on each service's `/metrics` | same |
| Prometheus | Scrapes the api, provider and gateway every 5 s, so a run shows movement while it happens | `config/prometheus.yml` |
| Grafana | One dashboard, 8 panels: provider violations (must be 0), gateway queue depth, provider calls per minute against the limit of 20, jobs by status, searches by source (cache, merged, provider), gateway drops by reason, admission decisions, lease expiries | `config/grafana/dashboard.json` |
| Timeline | The ordered events of one job, from `rd:events` | `python -m researchdesk.metrics.timeline JOB_ID` |
| Live control room | A page on port 8004 that only displays events: status strip, job board, gateway timeline, workers and leases, per-user quotas, event feed | `src/researchdesk/board/`; screenshots in `docs/demo/` |
| Replay harness | Posts jobs at their scaled arrival time and writes one contract section 12 row per run: briefs per minute, wasted calls, rejected, expired, upstream calls and `violations` from the provider's own `/stats` | `harness/replay.py` |

Every number in the results is taken from the deployed system by the harness, never from the simulator. `violations`
is the check that the budget was respected: it is 0 in every deployed run reported here.

## 3. Experiment 1: where does throughput stop, and does admission control stop the collapse?

**Setup.** Jobs of 3 subagents with 3 searches each (9 provider calls a job), no reuse, mostly unique searches, a 120 s
deadline, a 30-minute window, seeds 0, 1 and 2. The provider allows 20 calls a minute, so its ceiling is
20 / 9 = 2.2 jobs a minute (`experiments/e1/README.md`). The metric is correct on-time briefs per minute.

**Without admission control, throughput rises and then collapses.** In the simulator with 4 workers the peak is 1.5
briefs a minute at 2.5 jobs a minute; at 6 jobs a minute it falls to 0.43. The provider is not idle in that fall: it
makes 594 calls in 30 minutes, its maximum, but 504 are wasted on jobs that expire or finish late.

**The contract's first admission rule never rejects a job.** It estimated a job's calls plus the gateway queue depth.
With W workers at most W searches are ever at the gateway, so the depth stays at or below W and the estimate is always
under the deadline: 0 rejections in all 72 simulator runs with this rule, and 0 in all 9 deployed runs with it on
Compose and 0 on AWS. The queue that grows is the one in front of the workers, which the gateway cannot see.

**Counting the calls the admitted jobs still owe does work.** The gateway keeps that ledger (contract section 5, changed
2026-12-10). Simulator, 4 workers, 6 jobs a minute: 2.07 correct on-time briefs a minute against 0.43 with no admission,
and 233 wasted calls instead of 504. With 2 workers it is 1.07 against 0.37 and with 1 worker 0.80 against 0.27.

**Deployed on Compose (4 workers, scale 0.1, 3 seeds, 9 runs, violations 0, wrong briefs 0)**
(`results/e1/e1_compose_backlog_2026-12-09.csv`):

| Jobs a minute | No admission | Queue-depth rule | Backlog rule | Rejected | Expired (off to backlog) | Wasted calls (off to backlog) |
|---|---|---|---|---|---|---|
| 1.5 | 1.47 | 1.47 | 1.43 | 2 | 4 to 3 | 29 to 25 |
| 2.5 | 1.53 | 1.53 | 1.90 | 19 | 36 to 5 | 149 to 38 |
| 6 | 0.47 | 0.43 | **1.97** | 126 | 183 to 12 | 487 to 92 |

At 6 jobs a minute, past the ceiling, the backlog rule restores 1.97 briefs a minute against 0.47, cuts expired jobs
from 183 to 12 and wasted calls from 487 to 92. It does not raise the number of provider calls; it changes what they
are spent on.

**E1 with 1 and 2 workers on Compose: PENDING.** Runs started 2026-12-13 (`results/e1/e1_compose_w1_*.csv`,
`e1_compose_w2_*.csv`); add the table and the 15% check when they finish.

## 4. Simulator against deployed

A deployed point agrees when its median `briefs_per_min` is within 15% of the simulator's on the same workload file
(proposed tolerance, `docs/handoff/README.md`). The harness counts every job that finishes while the simulator counts
only the window, so a point can differ by a few percent from counting alone.

| Experiment | Where | Points within 15% | Beyond 15% |
|---|---|---|---|
| E1, queue-depth rule | Compose, 4 workers | 3 of 3 (+7%, 0%, +8%) | none |
| E1, backlog rule | Compose, 4 workers | 3 of 3 (briefs within 5%) | wasted calls 51% and 61% below the simulator at 2.5 and 6 jobs a minute |
| E1, queue-depth rule | AWS, 4 workers | 2 of 3 (+12%, +11%) | **6 jobs a minute: +31%** |
| E2 | Compose, 3 points x 3 reuse modes | 7 of 9 | the two N=3 no-reuse points, 26% and 30% below |

**The +31% point on AWS is a three-to-four-brief difference.** Correct on-time briefs per seed at 6 jobs a minute:
AWS 17, 16 and 19; simulator 13, 13 and 19; Compose 13, 13 and 17 (`results/e1/e1_aws_2026-12-09.csv`,
`results/prototype/exp1_admission_2026-12-09.csv`). Seed 2 matches the simulator exactly. Seeds 0 and 1 have 3 and 4
more briefs out of about 190 jobs. At a median of 13 briefs, 15% is two briefs, so the tolerance is tighter than three
seeds can resolve at this point. The cause of those 3 to 4 briefs is **not measured**; one run (seed 2) was redone under
a new run id after the API dropped a connection while 180 jobs were posted at once. **PENDING:** the AWS rerun with the
backlog rule (the AWS runs used the queue-depth rule); replace this paragraph with its table.

## 5. Limitations

- One workers setting on AWS (4); workers 1 and 2 run on Compose only (PENDING above).
- One laptop as the load generator, scale 0.1, three seeds per point.
- No AWS point for E2 or E4 yet (**PENDING**: if not run, state it as not done).
- Wasted calls on the deployed system differ from the simulator by 13% to 61% depending on the point; the cause is not
  measured. Deployed runs count briefs of jobs that arrive in the last two minutes, which the simulator does not.
- Per-user quotas are not in force in any measured run; they are on only in the public MCP service, which is never used
  during a measured run.
- Admission rules were compared under one workload shape (3 subagents, 3 searches, no reuse).
