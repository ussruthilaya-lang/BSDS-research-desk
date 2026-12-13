# Handoff: who builds what

Written 2026-11-22. One file per person. Each file says what you build, what you hand to the others,
what you need from them, and the order to work in.

| Person | File | Lane | Leads |
|---|---|---|---|
| Sruthilaya | [sruthilaya.md](sruthilaya.md) | job model, subagent runner, cache and merge, gather | E2, E3 (simulator) |
| Satyaa | [satyaa.md](satyaa.md) | provider simulator, gateway, admission, leases, MCP server, demo | E4 |
| Muskan | [muskan.md](muskan.md) | Job API, workers, Compose, harness, observability, live control room, AWS | E1, simulator-vs-real check |

## How to use this with Claude Code

1. Open a terminal at the repo root and start `claude`. The root `CLAUDE.md` loads by itself; it
   holds the shared rules.
2. First message: `Read docs/handoff/<your name>.md and docs/contracts.md, then start the first task
   that is not done. Write the tests first.`
3. Track status in GitHub issues (one per task ID), not by editing someone else's handoff file.

## Experiments (this numbering replaces README.md and docs/PLAN.md)

| # | Question | Where it runs | Lead |
|---|---|---|---|
| E1 | Where does throughput stop rising, and does admission control stop the collapse after it? | simulator, Compose, a few AWS points | Muskan |
| E2 | How much do the cache and merging save, and when? | simulator, Compose, a few AWS points | Sruthilaya |
| E3 | Is a partial answer on time better than a complete answer late? | **simulator only** | Sruthilaya |
| E4 | Does a crashed worker cost the job? Leases off vs on, three lease lengths | Compose, a few AWS points | Satyaa |
| E5, E6 | Fairness; gateway failover | **future work, not promised** | — |

Every setting runs with seeds 0, 1 and 2; report the median and the range.

**Workloads (HW9 item 6b):**
- **Base case:** a moderate arrival rate below the ceiling, N = 3 subagents, k = 3 searches each,
  mostly unique topics, warm cache, `slowdown` 1.0. Most jobs should finish complete and on time.
- **Worst case:** a burst of wide jobs (N = 10, k = 5), cold cache, `slowdown` 5.0, retries on.
  Calls needed far exceed 20 a minute; the queue fills; calls go to jobs that will fail anyway.

**Simulator vs deployed:** a deployed result agrees when its median `briefs_per_min` is within 15%
of the simulator's on the same workload file (proposed; confirm as a team).

**Experiment 1 baseline:** `results/prototype/exp1_baseline_2026-11-22.csv`, guarded by
`tests/test_prototype_baseline.py`. Never edit it; add a new dated file if E1 is meant to change.

## The order things fit together

1. **Contract** (`docs/contracts.md`): drafted. Each owner reviews their sections and approves the
   PR (S6, T3, M2).
2. **Simulator v2** in `prototype/`: job model (S2), fan-out and gather (S3), cache and merge (S4),
   versioned corpus and latency (T1), admission (T6, simulator version S11). Fast, so E1 to E3 sweeps run here first.
3. **Services**, built in parallel against the contract, each with stubs for the others: provider
   (T4), gateway (T5), Job API (M3), runner (S7), worker (M4), leases (T7), Compose (M5).
4. **Joined up:** one job end to end on Compose, then cache, merge, leases and admission.
5. **Measured:** harness (M6), E1, E2 and E4 on Compose and a few AWS points (M9, S9, T8).
6. **Shown, last, once the experiments have run:** live control room (M12); the **public MCP service** anyone's Claude Desktop can add
   through the Cloudflare tunnel, with per-user quotas (T12, T6); optional progress card (T12b); the
   demo video with two users at once (T13). The service is live on demand, while a lab session runs.
7. **Written:** report, poster, blog post, slides (S10, T11, M11).

Nothing waits for a checkpoint: start your next task as soon as its inputs exist, using stubs
behind the contract until the real thing lands.

## Changes after the TA's feedback (2026-12-01, proposed: Satyaa and Muskan to confirm)

The TA called the proposal excellent and asked for four changes. Each is below with who does it. The
overview is in `docs/PLAN.md`.

| # | TA point | Change | Who | Target |
|---|---|---|---|---|
| 1 | Build admission control earlier: it is the main E1 result, and E1's date (Sun 12/6) is late | New task **S11**: admission control in the simulator and the E1 simulator sweep. It takes the simulator halves of T6 and M9. The services follow: admission in the gateway (T6) and the deployed E1 points (M9) keep their own tasks | Sruthilaya | Thu 12/3 |
| 2 | Test jobs with more than one subagent | E1 uses jobs of N = 3 subagents with k = 3 searches, never one subagent. E2 and E3 already sweep N = 1 to 10. From the E2 sweep (`max_queue_depth` in `exp2_sweep_2026-11-28.csv`): without reuse and with 16 worker slots the queue sits at the gateway, at 14 for every N, and the bound `RD_QUEUE_MAX` = 50 is never reached, so no job fails for a full queue. The queue is set by the number of worker slots, not by N. Admission control is the control that matters | all | with S11 |
| 3 | Build the parts the experiments need first, the demo last | Order: provider, gateway, Job API, worker, Compose, leases, admission in the service (T4, T5, M3, M4, M5, T7, T6); then harness and metrics (M6, M7); last, the live control room, the MCP service and the demo (M12, T12, T12b, T13). T12's target of Tue 12/1 moves to after the experiments have run | Satyaa, Muskan | after Sat 12/5 |
| 4 | Check lease timing in E4 | `RD_TIME_SCALE` 0.1 shrinks every lease tenfold and leaves network delays alone, so false takeovers are likelier than at real speed. Run at least one E4 point at scale 1.0, or state the limitation. The same holds for the in-flight claim lease (`RD_INFLIGHT_LEASE_MS`) in the deployed E2 runs | Satyaa (T8), Sruthilaya (S9) | with T8, S9 |

**Fallback, proposed.** If the provider and gateway services are not running on Compose by Wed 12/2,
Sruthilaya ports `prototype/gateway.py` and the provider simulator into minimal services on a separate
branch, so the deployed runs can still happen. Satyaa's own versions replace them when they land.

## Dates (EST)

| Date | What |
|---|---|
| Mon 11/23, 12:00 pm | HW9 due (one PDF, Satyaa submits; everyone joins the project group on Canvas People first) |
| Mon 11/30, 12:00 pm | Assignment 10 due (individual) |
| Wed 12/2 | Decision point: are the provider and gateway services running? If not, the fallback above |
| Thu 12/3 | Target: S11, admission control and the E1 simulator sweep |
| Sun 12/6 | Target: build finished, every experiment run |
| Week of 12/7 | Final Mastery (individual, 15%): keep it free of build work |
| Fri 12/11 | Target: every deliverable ready |
| Mon 12/14, 12:00 pm | Final deliverables due: poster, blog report or paper, code repository, presentation |
| Mon 12/14, 4–6 pm | Final presentations |
