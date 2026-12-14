# Research Desk: Project Plan (v2)

> The current plan, rewritten on 2026-12-01 (task T10) from the v1 draft, after the TA's feedback on the
> proposal. This is the overview. Tasks and their targets are in `docs/handoff/`; every name, endpoint,
> key and setting is in `docs/contracts.md`. Changes that touch Satyaa's or Muskan's tasks are marked
> **proposed** until they confirm. Sruthilaya wrote this while both were on another deadline; Satyaa owns T10.

## 1. Summary

Research Desk is the backend that runs **deep-research jobs**. One question becomes N parallel subagent
tasks, and each subagent runs k paper searches. All of them share **one provider budget**, modelled on arXiv:
one call in flight, call starts at least 3 s apart, so at most 20 calls a minute for the whole system. We build
and measure the parts that get more correct briefs finished on time under that budget: a shared cache, merging
of identical in-flight searches, one paced gateway with admission control, a deadline-aware gather, and task
leases that resume a crashed subagent from its last step.

- **Scope rule.** Read-only tools only. Caching or merging a call with side effects is unsafe, and
  write-path contention is a different problem.
- **Agents are scripted** in every measured run, so results repeat exactly. A real Claude agent appears only
  in the demo, through the MCP server (Mode B).
- **Two places to run.** The simulator (`prototype/`) runs full sweeps in seconds. The deployed system
  (Docker Compose, then a few AWS points) confirms a few points of each sweep on the same workload files.

## 2. Where we are (2026-12-13, checked against `origin/main`)

| State | What |
|---|---|
| Merged and measured | Contract v1.2 and the section 5 wording change (admission counts the calls the admitted jobs still owe); the simulator with jobs, fan-out, gather, cache, merge and admission; the provider (T4), gateway (T5, T6), Job API, workers, runner (S7), lead (S8), leases (T7), versioned corpus (T1), the public MCP service (T12), the live control room, Grafana dashboard and the replay harness |
| Experiments done | E1 on the simulator, Compose (4 workers) and AWS (queue-depth rule, and the backlog rule at rates 2.5 and 6); E1 backlog rule on Compose (4 workers, and 1 and 2 workers at rates 2.5 and 6); E2 on the simulator and on Compose (27 runs, 7 of 9 points within 15%); E3 on the simulator; E2 on AWS (6 runs, seed 0, `results/deployed/e2_aws_2026-12-13.csv`); E4 on Compose at scale 0.1 and 1.0, and on AWS (one seed per arm, real speed, 2026-12-13) |
| Report material on `main` | E2 and E3 report sections, poster panels and blog section (S10); architecture, observability, E1 and simulator-against-deployed draft (M11, `docs/report/architecture-observability-e1.md`) |
| Not done, to state as limitations if it stays so | E2 at real speed; staleness on the deployed system (it is in a small simulator sweep only, `results/prototype/exp2_staleness_2026-12-13.csv`); the causes of the merge-below-cache runs and of the E2 N=3 no-reuse gap (leads tested, not proven); a real Claude Desktop connector test; the demo video (the slides are in `docs/slides/`) |

The simulator results already say a lot: without reuse throughput collapses past the ceiling (E1 baseline and E2);
reuse lifts it when searches overlap, and merging adds most where subagents of one job repeat each other (E2); stopping
at the deadline finishes more briefs on time but no more complete ones (E3); admission that counts the calls admitted
jobs still owe stops the collapse, in the simulator and on Compose (E1), where the first rule never rejected a job.

## 3. What the TA's feedback changed (proposed)

The TA's four points, and what each does to the plan. The same table, with owners and targets, is in
`docs/handoff/README.md`.

| TA point | Change |
|---|---|
| Build admission control earlier | New task **S11**: admission control in the simulator and the E1 simulator sweep, by Thu 12/3. It takes the simulator halves of T6 and M9. Admission in the service (T6) and the deployed E1 points (M9) keep their tasks |
| Test jobs with more than one subagent | E1 uses jobs of 3 subagents with 3 searches each. E2 and E3 already sweep N = 1 to 10. From the E2 sweep: without reuse and with 16 worker slots the queue sits at the gateway, at 14 for every N, and the queue bound (50) is never reached. The queue is set by the number of worker slots, not by N, and no job fails for a full queue, so admission control is the control that matters |
| Build the parts the experiments need first | Provider, gateway, Job API, worker, Compose, leases and admission in the service first (T4, T5, M3, M4, M5, T7, T6); then harness and metrics (M6, M7); last, the live control room, the MCP service and the demo (M12, T12, T12b, T13) |
| Check lease timing in E4 | At `RD_TIME_SCALE` 0.1 every lease is ten times shorter and network delays are not, so false takeovers are likelier than at real speed. Run at least one E4 point at scale 1.0, or state the limitation. The in-flight claim lease in the deployed E2 runs has the same issue |

## 4. Architecture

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

One search: the runner normalizes the query to a key and checks the cache. On a miss it tries to claim the key;
the winner dispatches to the gateway and everyone else waits for its result. The gateway rejects a job that
cannot fit (admission), drops a request that cannot finish before its deadline, paces the calls, and the result
goes into the cache. Each step of a subagent is checkpointed, so a task taken over after a crash resumes after
its last step. The lead gathers the subagents and writes the brief. Details: `docs/contracts.md`.

## 5. Experiments

Every setting runs with seeds 0, 1 and 2; we report the median and the range. The headline is correct,
complete briefs finished on time per minute.

| # | Question | Where | Lead | State |
|---|---|---|---|---|
| E1 | Where does throughput stop rising, and does admission control stop the collapse after it? | simulator, Compose, a few AWS points | Muskan (simulator half: S11) | Baseline without admission frozen. Simulator sweep with admission by Thu 12/3 (S11); deployed points by Sun 12/6 (M9) |
| E2 | How much do the cache and merging save, and when? | simulator, Compose, a few AWS points | Sruthilaya | Simulator sweep done (216 runs). Deployed points planned (S9). Staleness not measured until T1 |
| E3 | Is a partial answer on time better than a complete answer late? | simulator only | Sruthilaya | Done (36 runs) |
| E4 | Does a crashed worker cost the job? Leases off or on, three lease lengths | Compose, a few AWS points | Satyaa (T8) | Done on Compose at scales 0.1 and 1.0 (3 seeds); AWS one seed per arm at real speed (`results/e4/e4_aws_2026-12-13.csv`) |
| E5, E6 | Fairness across jobs; gateway failover | future work, not promised | none | none |

**Workloads.** Base case: a moderate arrival rate below the ceiling, N = 3 and k = 3, mostly unique topics, a
warm cache, normal provider latency. Worst case: a burst of wide jobs (N = 10, k = 5) on a cold cache with a
provider slowed to 5 times, and retries on.

**Simulator against deployed.** A deployed point agrees when its median `briefs_per_min` is within 15% of the
simulator's on the same workload file (proposed tolerance). The harness counts every job that finishes while
the simulator counts only the window, so the comparison uses the simulator in a harness-style mode; the
difference between the two countings is 0% to 10% on the planned points (`experiments/e2/README.md`).

## 6. Problems we address

| Problem | What we build | Measured by |
|---|---|---|
| Throughput collapse past the ceiling: calls spent on jobs that expire | Admission control, deadline check before dispatch | E1: wasted calls, briefs per minute |
| Duplicate searches | Shared cache; merging identical in-flight searches | E2 |
| Retry storms | Retry budget with backoff, merged retries | calls per brief under a slow provider |
| A slow subagent holds the whole answer back | Deadline-aware gather (stop at the deadline minus a margin) | E3 |
| A crashed worker | Task leases, a heartbeat, per-step checkpoints | E4: recovery time, duplicate calls |
| Stale cached answers | A cache lifetime; staleness check against the corpus version | E2, once T1 lands |
| Clock skew | Deadlines travel as remaining time; only the gateway paces | the provider's violation counters |

Out of scope, stated as limitations: consensus, configuration rollouts, data residency, security hardening.

## 7. Who builds what

| Person | Lane | Leads |
|---|---|---|
| Sruthilaya | Job model, subagent runner, cache and merge, lead (plan and gather), the simulator | E2, E3, simulator halves of E1 |
| Satyaa | Provider and gateway services, admission, leases, MCP server and demo | E4 |
| Muskan | Job API, workers, Compose, harness, observability, live control room, AWS | E1, simulator against deployed |

## 8. Build order

1. **Needed by the experiments.** S11 now (simulator). Then the services: T4, T5, M3, M4, M5, T7, T6. The runner (S7)
   and the lead (S8) are ready for them.
2. **To measure.** The harness and metrics (M6, M7), then E1, E2 and E4 on Compose (M9, S9, T8), then a few AWS
   points (M8).
3. **To show, last.** The live control room (M12), the MCP service (T12), the optional progress card (T12b),
   the demo (T13). None of the results depend on them.
4. **To write.** The report, poster, blog and slides (S10, T11, M11).

## 9. Timeline (EST)

| Date | What |
|---|---|
| Tue 12/1 | This plan; message to the team about the four changes |
| Wed 12/2 | Decision point: are the provider and gateway services running? If not, the fallback in section 10 |
| Thu 12/3 | S11: admission control and the E1 simulator sweep |
| Sat 12/5 | Services joined up: one job end to end on Compose |
| Sun 12/6 | Target: build finished, every experiment run (simulator, Compose, a few AWS points) |
| Week of 12/7 | Final Mastery (individual): no build work |
| Wed 12/9 | Report sections, poster panels and blog drafts final (S10, T11, M11); demo video (T13) |
| Fri 12/11 | Target: every deliverable ready |
| Mon 12/14 | Final deliverables due at 12:00 pm; presentations 4 to 6 pm |

## 10. Risks

| Risk | What we do |
|---|---|
| Two of three people are on another deadline | Ask for small, specific things (a review, a date). Keep working on what depends on no one |
| The deployed stack is not built: provider and gateway are not on any branch | Decision point Wed 12/2. Fallback, proposed: port the prototype's gateway and provider simulator into minimal services on a separate branch; Satyaa's replace them |
| Leases ten times shorter at scale 0.1 cause false takeovers | One E4 point at scale 1.0, or a stated limitation (section 3) |
| Real-time pacing makes a deployed run slow | `RD_TIME_SCALE` 0.1 (a run is about 3 real minutes); full sweeps stay on the simulator |
| AWS credits | EC2 only, no NAT gateway, load balancer, ElastiCache or RDS; check the balance before and after each session; stop the instances after every session |
| Staleness is half of the reuse tradeoff and is not measured | T1 (versioned corpus); until then the report says so |
| Merging was slightly below the cache alone in 4 of 72 E2 runs, cause unknown | Reported as an observation; look into it if time allows |

## 11. Open decisions

**Reconcile with the team plan of 12/1** (`Research Desk team plan.pdf`, a proposal for approval). It agrees
with section 3 on all four TA points. It differs from this plan, and from the hub and the handoff files, in
these places, each of which needs one answer:

- **Admission control in the simulator.** The 12/1 plan gives it to Muskan (Wed 12/2); S11 gives it to
  Sruthilaya. Both edit `prototype/gateway.py` and `prototype/system.py`, so there must be one owner.
- **E1's sweep.** The 12/1 plan keeps 4 workers and sweeps N = 1, 3, 5. The proposal and the hub promise
  workers 1, 2 and 4, the scaling-ceiling half of E1. That half is cheap in the simulator; keep it.
- **Owner moves.** T6 to Muskan; T7 (leases) and T12 (MCP) to Sruthilaya, Satyaa reviewing. Satyaa to confirm.
- **Final Mastery week.** The 12/1 plan runs the Compose experiments on Mon 12/7 and the AWS ones on Tue 12/8.
  The hub keeps the week of 12/7 free of build work.
- **The lead (S8) is built.** The 12/1 plan schedules its `plan()` and `gather()` for 12/3 and 12/4. It needs
  review and the contract v1.2 approval, not new work. v1.2 is in neither plan's review rotation.
- **Provider endpoint.** The contract says `POST /search`; the 12/1 plan says `/call`. The contract wins.
- **Its own dates.** As of 12/5 none of its Day 1 to 4 pushes (provider, gateway, admission, E1 sweep) are on the
  remote, and the runner has no review. Either the work is local and unpushed, or the schedule has slipped.
  The schedule needs re-baselining either way.

**Earlier decisions**

- Satyaa and Muskan: confirm the four changes in section 3, and the fallback in section 10.
- Does the deployed E2 run at real speed for one point, given the AWS credits?
- The 15% tolerance between simulator and deployed (proposed; the team confirms).
- Who writes which part of the shared report (S10, T11, M11), and who assembles it.
