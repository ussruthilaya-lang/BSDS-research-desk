<p class="title">Research Desk: experiments report</p>
<p class="meta">Sruthilaya Umasankari Soma Shanmuga Sundaram, Satyaa Sudarshan Guruswamy Sethuraman, Muskan Jain · CS6650 Building Scalable Distributed Systems, Fall 2026</p>
<p class="meta">Code: <a href="https://github.com/ussruthilaya-lang/BSDS-research-desk">github.com/ussruthilaya-lang/BSDS-research-desk</a> · simulator in <code>prototype/</code> · deployed experiments in <code>experiments/</code> · frozen results in <code>results/</code></p>

## The system in one picture

<pre class="arch wide">  jobs --> JOB API --> lead.plan --> TASK QUEUE --> WORKERS --> CACHE/MERGE --> GATEWAY --> PROVIDER
           admit? (E1)               waits for a    leases (E4)  (E2)            3 s pacing  20 calls/min
                                     worker (E5)                                 1 in flight violations: 0
  lead.gather: wait_all | deadline_partial (E3) --> brief</pre>

- **Problem.** A deep-research job is one question split into N subagent tasks of k searches each. All searches share **one provider budget** (one call in flight, 3 s apart, 20 calls a minute). Two 3-search, 3-subagent jobs a minute already use almost all of it.
- **How we measured.** Scripted, repeatable runs: the simulator for wide sweeps, Docker Compose and AWS for chosen points. The provider counts every pacing violation: **it reads 0 in every run here.**

![Four panels: E1 admission, E2 reuse, E3 gather, E4 lease length.](fig_summary.png)

*Figure 1. One panel per experiment, medians of 3 seeds, drawn from the frozen CSVs (`make_figure.py`). E1, E2 and E3 are simulator results; E4 is real speed on Compose.*

## E1. Admission control: stop jobs that cannot finish

<div class="row" markdown="1"><div markdown="1">

- **Tested:** no admission, the first rule (calls plus gateway queue depth) and the backlog rule (calls the admitted jobs still owe), against the deadline.
- **Tradeoff:** denying individual jobs early at arrival vs. admitting every burst past the 20 calls/min ceiling, where jobs expire after spending calls and collapse goodput for everyone.
- **How:** 3 subagents × 3 searches, no reuse, 120 s deadline, 30 min, seeds 0 to 2. Simulator at 1, 2 and 4 workers; Compose and AWS at 4.

</div><pre class="arch">   job arrives
       |
   [ ADMIT? ]  owed calls x 3 s
       |       vs deadline left
  yes  |  no --> rejected at once,
       v         no call spent
   workers --> gateway --> provider</pre></div>

| Jobs a minute (4 workers, Compose, 3 seeds) | No admission | Backlog rule | Rejected | Expired, off to on | Wasted calls, off to on |
|---|---|---|---|---|---|
| 1.5 | 1.47 | 1.43 | 2 | 4 to 3 | 29 to 25 |
| 2.5 | 1.53 | 1.90 | 19 | 36 to 5 | 149 to 38 |
| 6 | 0.47 | **1.97** | 126 | 183 to 12 | 487 to 92 |

- **Analysis & limits:** without admission, 504 of 594 calls were wasted at 6 jobs/min. The first rule rejected **0 in all 72 simulator runs** because it checked only the gateway queue (at most W calls), whereas overload builds ahead of the workers. Counting owed work lifts 6/min goodput 0.47 → 1.97 and cuts wasted calls 487 → 92 (within 15% of simulator on Compose at all 3 rates). **Analysis limits:** at 2 workers and 6/min, 3 seeds cannot resolve <2-brief deltas (+18% is 13 vs. 11), and unlogged per-call AWS timing leaves the consistent +16% AWS gain unexplained.

| Limit | Why | Future work |
|---|---|---|
| AWS (backlog rule) is +16% at 6 jobs a minute, +12% at 2.5 | Above the simulator in all 3 seeds; at 6 jobs a minute 72 to 74 on-time briefs a run against the simulator's 62 to 63 (at 2.5: 60 to 68 against 54 to 61); cause not measured | Log per-call timing on AWS and compare it with the simulator |
| 1 and 2 workers deployed on Compose only | 7 of 8 points within 15% of the simulator (worst +18%, 0.43 against 0.37 briefs a minute) | Run them on AWS |
| Deployed wasted calls differ from the simulator by 13% to 61% | Partly a counting difference: the simulator counts a call as used only if it is in the brief, the harness any step of a good job. Counted alike, 5 of 9 Compose points match within 15% | Count used calls one way in both |

## E2. Cache and merging: stop paying twice for the same search

<div class="row" markdown="1"><div markdown="1">

- **Tested:** no reuse, cache, cache with merging.
- **Tradeoff:** saving scarce provider calls vs. serving stale answers as the corpus changes (and coupling merged waiters to the claimant's fixed deadline).
- **How:** 216 simulator runs (N = 1 to 10 subagents, 3 cluster sizes, unique or hot query pool, 3 seeds) at 1.5× the no-reuse ceiling; 27 Compose runs; 6 AWS runs.

</div><pre class="arch">  subagent A --+
               v
         key --> [CACHE] hit --> answer
  subagent B     | miss
   (same key)    v
      waits <-- [IN-FLIGHT claim]
      (merge)    | winner only
                 v
              gateway --> provider</pre></div>

| Briefs a minute, deployed (median of 3 seeds), sim → deployed | none | cache | cache + merge |
|---|---|---|---|
| `base` (N=3, hot pool) | 0.77 → 0.53 (**-30%**) | 3.27 → 3.27 | 3.27 → 3.27 |
| `merge` (N=3, unique pool) | 0.77 → 0.57 (**-26%**) | 2.43 → 2.30 | 2.93 → 2.90 |
| `wide` (N=10, hot pool) | 0.33 → 0.30 | 1.03 → 1.03 | 1.03 → 1.03 |

- **Advantages:** without reuse only 0.03 to 0.18 of offered jobs finish; with a hot pool the cache finishes 0.87 to 1.14. Merging adds +0.16, +0.26 and +0.05 (cluster sizes 3, 9, 30) when repeats are inside a job. A 10-subagent job needs 30 calls (alone it finishes in 102 s of its 120 s); at 1.5× load only 0.07 of them finish complete without reuse, and all of them with reuse. On AWS, merging finishes 86 jobs on time with 559 calls against 69 with 587 for the cache alone. Deployed against simulator: 7 of 9 points within 15%.
- **Analysis & limits:** cache lifetime 30 s → 600 s cuts calls 426 → 130, but at one corpus bump every 300 s stale hits rise 0.02 → 0.59 (Figure 2a). **Analysis limits:** a 3.15 s real call gap explains no-reuse seeds 0 and 2, while seed 1 and 4 of 72 worse-merge runs remain unexplained, and staleness was not measured on the deployed stack.

| Limit | Why | Future work |
|---|---|---|
| The two no-reuse points are 26% and 30% low | The measured call gap is **3.15 s**, not 3 s (3.015 s at real speed), which explains seeds 0 and 2; **seed 1 is unexplained**. At real speed on AWS: 22 briefs against the simulator's 23 (one seed) | Split the 15 ms per-call overhead; more seeds |
| Merging was worse in 4 of 72 runs (1 to 3 briefs) | One explanation tested, none confirmed | Trace those runs' events |
| Deployed corpus never changes; cost of a stale answer unmeasured | Staleness was measured in the simulator only | Versioned corpus on the stack; rate answer quality |
| 60-query hot pool is synthetic | Shows when reuse pays, not how often | Replay real query logs |

## E3. Gather policy: a partial brief on time, or a complete brief late

<div class="row" markdown="1"><div markdown="1">

- **Tested:** `wait_all` against `deadline_partial` (stop at deadline minus 5 s).
- **Tradeoff:** waiting for the slowest subagent (100% complete, late) vs. cutting off at the margin (on time, partial brief).
- **How:** simulator, 4 subagents × 3 searches, provider slowdown 1×, 2×, 5×, moderate and heavy load, 3 seeds; the same jobs under both policies.

</div><pre class="arch">  subagents  A  B  C  D(slow)
  wait_all ........ waits for D
        --> brief LATE, 100% complete
  deadline_partial: stop at deadline-5s
        --> brief ON TIME, 75% complete
            (A, B, C only)</pre></div>

| Load | Slowdown | On time per min: wait_all | deadline_partial | Completeness of partial briefs | Late briefs, wait_all (median run) |
|---|---|---|---|---|---|
| heavy | 1x | 0.90 | 1.03 | 0.90 | 7 |
| heavy | 2x | 0.87 | 1.00 | 0.93 | 8 |
| heavy | 5x | 0.17 | 0.30 | 0.61 | 8 |

- **Analysis & limits:** `deadline_partial` was at least as good on time in **18 of 18** paired runs and wrote **no late brief** (`wait_all` wrote 117). However, gains are modest (0–10 briefs in 30 min), all extra briefs are incomplete (complete on-time counts tie in 15 of 18 pairs), and at heavy load 1× it expired 14 jobs vs. 8 when no subagent finished by the margin. **Analysis limit:** `completeness` counts subagents rather than usefulness, so we cannot prove partial briefs outvalue late ones without a quality rubric.

| Limit | Why | Future work |
|---|---|---|
| We cannot say a partial brief is worth more than a late one | Completeness counts subagents, not usefulness | Rate brief quality with a rubric or readers |
| Fixed 5 s margin and one job width | Held constant to isolate the policy | Tune the margin per job; vary width |
| Simulator only | The policy needs no deployed system, but real agents vary | Run the policy on the stack |

## E4. Leases: resume a subagent whose worker died

<div class="row" markdown="1"><div markdown="1">

- **Tested:** leases off against 5, 10 and 20 s.
- **Tradeoff:** short leases detect worker crashes quickly vs. risking false takeovers and duplicate provider calls when a healthy worker pauses.
- **How:** 1 job, 3 subagents × 6 searches, 4 workers, `docker kill` after 2 steps, 3 seeds, Compose at 0.1× and real speed, one AWS run per arm.

</div><pre class="arch">  worker 1: heartbeat every 3 s  [X killed]
        redis key expires after lease
  worker 2 sees expired key
        --> reclaims the task
        --> resumes at last checkpoint
        --> job ends on time</pre></div>

| Leases | Recovered | Detection (s) | Recovery time (s) | Kill to done (s) | Duplicates / false takeovers |
|---|---|---|---|---|---|
| off | 0 of 3 | never | never | never | 0 / 0 |
| 5 s | 3 of 3 | 3.09 | 28.23 | 30.95 | 0 / 0 |
| 10 s | 3 of 3 | 8.22 | 29.39 | 38.15 | 0 / 0 |
| 20 s | 3 of 3 | 18.20 | 28.54 | 47.30 | 0 / 0 |

- **Analysis & limits:** without leases the job never finishes; with them 9 of 9 finish `on_time` with exact 18 provider calls each. Detection takes under one lease while remaining recovery stays ~29 s, so longer leases add only detection delay (matching at 0.1× and on AWS: 8.89 s detect, 38.48 s kill to done). **Analysis limit:** because no slow healthy worker pauses were injected, the safe lower bound before false takeovers start is unknown.

| Limit | Why | Future work |
|---|---|---|
| False-takeover threshold unknown | The test never slowed a healthy worker | Inject pauses and slowness; find the shortest safe lease |
| A crash between provider reply and checkpoint repeats one call | Window of a few ms | Idempotent request ids at the provider |
| Gateway, provider and Redis are single points of failure | Out of scope here | Gateway failover; replicated Redis |
| 3 seeds, one crash per run, one AWS run per arm | Time | More crashes and seeds |

## E5. Which queue binds when jobs have several subagents?

<div class="row" markdown="1"><div markdown="1">

- **Tested:** the size of the queue at the gateway against the queue of tasks waiting for a worker.
- **Tradeoff:** provisioning worker slots vs. gateway buffering — where overload queues up determines which queue admission must measure.
- **How:** simulator, 4 workers, N = 1, 3, 5 subagents, no reuse, no admission, load 0.5×, 1× and 1.5× the provider's capacity, 3 seeds.

</div><pre class="arch">  jobs --> [ task queue ] --> 4 workers
           waits for a worker   |
           grows to 46          v
                          [ gateway queue ]
                          stays at 3 or less
                                |
                                v
                            provider</pre></div>

| N (load 0.5× · 1× · 1.5×) | Complete briefs a min | Wasted share of calls | Gateway queue, max | Tasks waiting for a worker, max |
|---|---|---|---|---|
| N=1 | 3.17 · 5.57 · 1.93 | 0.01 · 0.07 · 0.70 | 2 · 3 · 2 | 3 · 11 · 27 |
| N=3 | 1.00 · 1.23 · 0.63 | 0.04 · 0.27 · 0.56 | 2 · 3 · 3 | 9 · 26 · 46 |
| N=5 | 0.43 · 0.67 · 0.57 | 0.04 · 0.18 · 0.34 | 3 · 3 · 3 | 11 · 23 · 36 |

- **Analysis & limits:** **worker slots bind, not the gateway** (Figure 2b). Tasks waiting for a worker climb to 46 while the gateway queue stays ≤ 3 (and at most 20 of 50 in any measured run), explaining why E1's gateway-depth rule rejected 0 jobs. **Analysis limit:** simulator-only with 4 workers and no reuse, omitting Redis stream and worker IPC overhead.

| Limit | Why | Future work |
|---|---|---|
| Simulator only; 4 workers; no reuse | Wide sweeps are cheap there | Deployed sweep over N, workers and reuse |

![Two panels: E2 cache calls vs staleness and E5 worker vs gateway queue.](fig_e2_e5.png)

*Figure 2. (a) E2 cache TTL tradeoff across corpus update intervals (`exp2_staleness_2026-12-13.csv`). (b) E5 worker queue growth vs. flat gateway queue (`bottleneck_2026-12-13.csv`).*

## Conclusion: why this matters in practice

**Scenario.** A company runs an AI research assistant. Hundreds of users each ask a question, and every question fans out into several agents that search a literature API (arXiv, PubMed, Semantic Scholar) through one shared, rate-limited key. Agents run for minutes, burst together, repeat each other's searches and sometimes crash. Without control, bursts blow the rate limit (the key gets blocked), jobs time out after spending their calls, and a crash loses a whole task.

| Real problem | What Research Desk does | Evidence |
|---|---|---|
| Rate limit blocks the key | One paced gateway is the only caller | Violations read **0** in every run |
| A burst of jobs makes everything late | Admission rejects early (E1) | Briefs 0.47 → 1.97 a minute; wasted calls 487 → 92 |
| Agents repeat the same searches | Shared cache and merging (E2) | Same 20 calls a minute: 3.27 briefs a minute instead of 0.53 when searches repeat (`base`) |
| One slow agent delays the answer | Deadline-aware gather (E3) | No late briefs; partial ones are marked incomplete |
| A worker crashes mid-job | Leases and checkpoints (E4) | 9 of 9 recovered; none without leases |
| Where to look when load grows | Worker queue binds (E5) | Gateway queue at most 3 of 50 |
| Real agents, several users at once | Public MCP service with per-user quotas (live run, 2026-12-14, 3 users, Claude Code) | 6 of 6 jobs on time; a flood got **19** `user_quota` drops, the other handles none in the scenes; **0** provider violations (37 calls) |

**What to take away.** When many agents share one limited resource, **what you spend calls on matters more than how many you make.** Reject what cannot finish, never pay twice, return what you have by the deadline, and resume what dies. The same design applies to any shared, rate-limited tool behind agents. **Honest limits:** the provider is a simulator of arXiv, agents are scripted in every measured run (real Claude agents appear only in the live demo, one run, which shows the service works for several users and is not a measurement), the gains depend on how much searches overlap, and most points have 3 seeds, so the direction is clear but small differences are not.
