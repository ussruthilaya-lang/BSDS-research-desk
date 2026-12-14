# Project management

How we moved from the first design to the final system, who built what, and what went wrong on the way.
The dated, item-by-item record is [`LOG.md`](LOG.md); this page is the summary.

## 1. From the first design to the final state

| | First design (v1, 11/19) | Final system (v2) |
|---|---|---|
| Scenario | Support-style flow: a student question becomes a few searches | **Deep research**: one question, N parallel subagent tasks, k searches each |
| Idea | Share search results: cache and merge identical in-flight searches | Five fixes under one shared budget: cache, merging, paced gateway with admission, deadline-aware gather, task leases |
| Experiments | Workers against a fixed budget; none vs cache vs cache + merge; optional gateway failover | E1 admission, E2 reuse, E3 gather (simulator only), E4 leases, E5 which queue binds |
| Agents | Not decided | Scripted in every measured run (repeatable); real Claude agents only in the demo, over MCP |
| Where it runs | Not decided | Simulator for sweeps, Docker Compose, a few AWS points |

What drove the change: the first design had one search per question, so there was no fan-out and no deadline
problem. On 11/22 we moved to deep research and wrote the **contract first** (`docs/contracts.md`,
`src/researchdesk/contracts.py`): one document names every endpoint, key, event and metric, and a contract change is one
PR approved by all three owners. On 12/1 the TA asked us to build admission control earlier, test jobs with several
subagents, and check lease timing at real speed; plan v2 (`docs/PLAN.md`) took all three.

## 2. Who did what

| Person | Lane | Leads |
|---|---|---|
| Sruthilaya | Job model, subagent runner, cache and merge, gather | E2, E3; E2 on AWS |
| Satyaa | Contract, provider simulator, gateway, admission, leases, MCP server, demo | E4 |
| Muskan | Job API, workers, Compose, replay harness, observability, live control room, AWS | E1, simulator-against-deployed check |

Task lists with task IDs (S, T, M) are in [`docs/handoff/`](../handoff/). Contract reviews, merge reviews and the
final report sections were shared across all three.

## 3. How we worked

- One GitHub issue per task, one branch per task named `name/short-topic`, and every PR reviewed by a teammate.
- Tests first, and the suite stays green (about 750 tests, run by CI on every PR).
- The provider's violation counters must read 0 in every run. A non-zero count is a bug, not a result.
- Every state change emits an event, so the live control room shows what the services did.
- Decisions and problems go in `LOG.md` with a date and a name.

## 4. Timeline: planned and actual

| Target (from the plan) | Planned | Actual |
|---|---|---|
| Contract and handoff files | 11/22 | 11/22 (v1.1 and v1.2 followed on 11/22 and 11/25) |
| Admission control in the simulator | 12/3 (after the TA feedback) | 12/9 |
| Service parts: provider, gateway, Job API, workers, leases | before the experiments | 12/5 to 12/9, merged in a stack of PRs |
| Build finished, every experiment run | Sun 12/6 | Sun 12/13: the deployed and AWS runs slipped by about a week |
| Every deliverable ready | Fri 12/11 | Sun 12/13 |
| Final deliverables | Mon 12/14, 12:00 pm | Mon 12/14, 12:00 pm |

The slip came from the deployed experiments: the AWS stack and the three separate lab accounts took longer than the
simulator work, and several results needed a second run (see below).

## 5. Problems met, and what we did

| Problem | What happened | What we did |
|---|---|---|
| Admission rule rejected nothing | The contract's first rule (job calls plus gateway queue depth) rejected 0 jobs in 72 simulator runs, because the queue that grows is in front of the workers | Changed the rule to count the calls admitted jobs still owe (contract wording change, all three approved) |
| Provider calls started too early | About 1 call in 20 started under the 3 s gap against the real provider | The gateway now paces by the provider's reported start, not our send time |
| Stale Docker images | The first E1 run with "admission on" equalled "off" because the images pre-dated the new rule | Rebuilt, reran both arms on one build, logged the correction |
| Simulator and deployed disagreed | E2's no-reuse points were 26% and 30% low | Measured the real call gap: 3.15 s at 0.1x time, 3.015 s at real speed (a fixed per-call overhead). One seed is still unexplained and is reported as such |
| Dropped connections on AWS | Two E2 runs failed on POST /jobs | The harness retries a dropped connection once |
| A flaky gateway test | A timing test with 5 real ms of slack failed on slow CI runners | Widened the slack (PR #101) |
| Three people, three AWS lab accounts | Credits and sessions are per person | Each of us ran our own AWS points and logged them |

## 6. Where the evidence is

- Planning: [`docs/PLAN.md`](../PLAN.md), [`docs/handoff/`](../handoff/), [`docs/contracts.md`](../contracts.md)
- Decisions and problems, dated: [`LOG.md`](LOG.md)
- Tasks, reviews and history: the repository's GitHub issues, pull requests and commit history
- Results and reports: [`docs/final-report/`](../final-report/), [`docs/report/`](../report/), [`results/`](../../results/)
