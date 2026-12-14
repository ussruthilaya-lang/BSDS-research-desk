# Experiment 2: what do the cache and merging buy, and when?

**Purpose and tradeoff.** Subagents ask for the same searches. Inside one job, the subagents of one topic
overlap. Across jobs, popular topics come back. A shared cache reuses a recent result. Merging lets identical
searches that are in flight at the same moment share one provider call. Both save provider calls, and the
provider's call budget is the bottleneck of the system. The tradeoffs: a cache holds old results (staleness)
and uses memory, and a merged search waits for another caller's call instead of making its own. Experiment 2
measures how many more jobs finish when searches are reused, and in which workloads. It does not measure
staleness (see the limitations).

**Method.** A simulator sweep of 216 runs: three reuse modes (none, cache, cache with merging); four fan-outs
(N = 1, 3, 5, 10 subagents, each with 3 searches); three topic-cluster sizes (c = 3, 9, 30; a small cluster
means the subagents of one job repeat each other); two query pools (mostly unique: 5,000 queries; hot: 60
queries with skew, so that jobs repeat each other); and 3 seeds, each 30 simulated minutes. For each N, jobs
arrive at 1.5 times the rate the provider could serve without reuse (20 calls a minute divided by 3N). Every
setting is therefore equally overloaded without reuse, and the question is how much of the overload reuse
absorbs. There are 16 worker slots, so the workers are not the limit. The gather policy is the default
(`deadline_partial`). The metric is complete on-time briefs per minute, shown as a **share of the offered
jobs**: 1.0 means every job finished complete and on time. Without reuse at most 2/3 can finish, which is the
line in the figure.

![Share of offered jobs finished complete and on time against the number of subagents, for no reuse, cache, and cache with merging, in six panels: two query pools by three cluster sizes.](../../results/prototype/exp2_complete_briefs.png)

*Figure 1. Median of 3 seeds; the band is the best and worst seed. The line is the limit without reuse.*

Share of offered jobs finished complete and on time, N = 3 subagents (the data behind the middle of Figure 1):

| Pool | Cluster c | No reuse | Cache | Cache + merge |
|---|---|---|---|---|
| mostly unique | 3 | 0.12 | 0.79 | 0.95 |
| mostly unique | 9 | 0.13 | 0.42 | 0.68 |
| mostly unique | 30 | 0.10 | 0.14 | 0.19 |
| hot | 3 | 0.12 | 0.95 | 0.95 |
| hot | 9 | 0.13 | 0.95 | 0.95 |
| hot | 30 | 0.10 | 1.07 | 1.14 |

**Why a share can be above 1.** The share divides by the *average* number of jobs offered (here 100 in 30 minutes
at N = 3), but arrivals are random, and in some runs more jobs arrive than average. In the hot pool with c = 30,
seed 0 had 115 arrivals and seed 1 had 123, and the cache finished nearly all of them. Counted against the jobs
that actually arrived, these two runs finish 0.99 of them, never more than all. So a value above 1 means "more
jobs arrived than average", not that jobs finished twice.

Wide jobs, N = 10 subagents (30 searches, 90 s of provider calls at one every 3 s; alone, such a job finishes in 102 s
of its 120 s deadline, so under load it has almost no slack):

| Setting | No reuse | Cache | Cache + merge |
|---|---|---|---|
| N=10, hot, c=9 | 0.07 | 1.03 | 1.03 |
| N=10, mostly unique, c=3 | 0.03 | 1.00 | 1.13 |

**What the results show.**

- **Without reuse, throughput collapses far below its limit.** The share is 0.03 to 0.18 in all 24
  settings, where the provider budget alone would allow 0.67. As in Experiment 1, a first-come queue spends
  calls on jobs that later expire. No run without reuse beat the limit: 0 of 72.
- **When searches overlap, reuse finishes nearly every offered job.** In the hot pool the share is 0.87 to
  1.14 for the cache and for cache with merging, at every N and c. Counted over all 72 pairs of setting and
  seed, the cache beat the no-reuse limit in 44 of 72 runs and cache with merging in 53 of 72.
- **In the mostly unique pool, the cache helps only as far as one job's subagents repeat each other.** At N = 3
  the cache finishes 0.79, 0.42 and 0.14 of the jobs for c = 3, 9 and 30.
- **Merging adds most where repeats happen at the same moment inside a job.** At N = 3 in the mostly unique
  pool, merging adds +0.16, +0.26 and +0.05 over the cache for c = 3, 9 and 30. The gain is smallest for
  c = 30, which has the fewest repeats, but it does not fall steadily with c. In the hot pool merging adds
  little, because the cache is already warm.
- **Wide jobs become possible under load.** Alone, a job of 10 subagents finishes in 102 s of its 120 s (simulator).
  At 1.5 times the no-reuse ceiling, only 0.07 of the offered wide jobs finish complete without reuse; with reuse,
  the hot pool finishes 1.03 of them.
- **Merging was slightly worse than the cache alone in 4 of 72 runs.** All four have one subagent and the
  mostly unique pool, and each loses 1 to 3 briefs in 30 minutes. With one subagent there is nothing to merge
  inside a job. We tested one explanation: that a merged call carries the latest waiter's deadline and so is kept
  alive for a waiter that has already expired. Giving the call the earliest waiter's deadline instead left all four
  runs unchanged (0 of 4 closed), because the deadline is fixed when the call starts and only its first asker is
  waiting then. **The cause is not found**; the loss is 1 to 3 briefs in 30 minutes.

**On the deployed system.** We ran three of the simulator's settings on the real services: `base` (N = 3, hot
pool, c = 9), `merge` (N = 3, mostly unique pool, c = 9) and `wide` (N = 10, hot pool, c = 9). Each ran under all
three reuse modes and 3 seeds: 27 runs, each on a fresh stack (a warm cache never carries over), with 16 workers,
admission control off and `RD_TIME_SCALE=0.1`. The provider counted 0 rule violations in every run. The services run
in Docker Compose on one laptop; a smaller set also ran on AWS, described below. The simulator reference is counted the way the replay
harness counts, so the two are comparable (the difference from window counting is 0% to 10% on these points). The
metric is briefs finished on time and correct, per minute; the table shows the median of the 3 seeds, and the
tolerance is 15% (proposed by the team).

| Point / reuse | Simulator | Deployed | Difference | Within 15% |
|---|---|---|---|---|
| base / none | 0.77 | 0.53 | -30% | **no** |
| base / cache | 3.27 | 3.27 | 0% | yes |
| base / cache_merge | 3.27 | 3.27 | 0% | yes |
| merge / none | 0.77 | 0.57 | -26% | **no** |
| merge / cache | 2.43 | 2.30 | -5% | yes |
| merge / cache_merge | 2.93 | 2.90 | -1% | yes |
| wide / none | 0.33 | 0.30 | -10% | yes |
| wide / cache | 1.03 | 1.03 | 0% | yes |
| wide / cache_merge | 1.03 | 1.03 | 0% | yes |

- **The reuse results reproduce on the real stack.** 7 of 9 points are within 15%. The cache lifts `base` from 0.53
  to 3.27 briefs a minute, and merging lifts `merge` from 2.30 to 2.90, as in the simulator.
- **Two points are off: no reuse at N = 3 (`base` and `merge`), 30% and 26% below the simulator.** Per seed, the
  shortfall is in seeds 0 and 2, the seeds with the most jobs (98 and 101): 15 and 16 briefs on time against 23 and
  21 in the simulator, and 7 and 12 complete briefs against 13 and 13. Seed 1 (87 jobs) matches on on-time briefs, 36
  against 36. In all three seeds the deployed system made 3% to 4% fewer provider calls (584 to 599 against 606
  to 626), which means its effective gap between calls is a little longer than 3 s. The gateway adds a 5 ms safety margin
  to every gap, which at our 10 times faster clock is 50 simulated ms, 1.7% of the gap, plus the time of the network
  hop. Rerunning the simulator with a 3.09 s gap (3% longer) gave 20, 36 and 17 briefs on time, which moves
  seeds 0 and 2 towards the deployed 15 and 16 but not all the way, and leaves more complete briefs (10, 19 and 9
  against 7, 23 and 12). So a slightly longer gap is consistent with part of the shortfall. We then measured the
  gap on AWS (next section): **it is 3.15 s, 5% longer than the contract's 3 s, and the simulator at that gap
  reproduces the deployed call counts. We call this the likely cause of the shortfall at seeds 0 and 2; seed 1 is
  not explained.** At real speed the same overhead is a tenth as large, and one point confirmed it (the AWS section).

**On AWS.** The same three modes ran at two of the points, `base` and `merge`, on the two-instance stack of
`deploy/up.sh` (a `t3.small` for the provider, a `t3.large` for the redis, gateway, API and 16 workers; us-east-1),
with `RD_TIME_SCALE=0.1`, admission off and a fresh stack per run: 6 runs, one seed (seed 0), 0 rule violations. The
table compares seed 0 in the simulator, in Compose and on AWS (briefs on time and correct, per minute; one seed, so
it is not the 3-seed median of the table above).

| Point / reuse | Simulator | Compose | AWS | AWS vs simulator | AWS vs Compose |
|---|---|---|---|---|---|
| base / none (seed 0) | 0.77 | 0.50 | 0.50 | -35% | 0% |
| base / cache (seed 0) | 3.27 | 3.27 | 3.27 | 0% | 0% |
| base / cache_merge (seed 0) | 3.27 | 3.27 | 3.27 | 0% | 0% |
| merge / none (seed 0) | 0.77 | 0.57 | 0.43 | -43% | -24% |
| merge / cache (seed 0) | 2.77 | 2.30 | 2.30 | -17% | 0% |
| merge / cache_merge (seed 0) | 3.03 | 2.90 | 2.87 | -5% | -1% |

- **AWS gives the Compose result.** Five of six points are within 1% of Compose, and four are identical, so the
  shortfall against the simulator is not an artefact of Docker on one laptop. The exception is `merge / none`: 13
  briefs on time on AWS against 17 in Compose, one seed (4 briefs); we do not know whether that is chance.
- **Merging helps at the `merge` point on AWS too.** With the cache alone 69 jobs finish on time and the provider
  makes 587 calls; with merging 86 finish and it makes 559 calls (93 searches were merged). At `base` merging gives
  the same 98 on-time briefs with 132 calls instead of 153.
- **The pacing gap is 3.15 s.** The gateway's `gateway.sent` events give the time between consecutive provider
  calls. In the four runs that keep the provider busy (the two no-reuse runs, `merge / cache` and `merge / cache_merge`;
  the other two leave it idle, so their gaps include waiting) the median gap is 3.15 to 3.16 s, with 10th to 90th percentile 3.14 to
  3.18 s and a minimum of 3.13 s: never below the contract's 3 s, so no rule was broken, but about 0.15 s (5%) longer.
  At `RD_TIME_SCALE=0.1` that is 15 to 16 real ms per call beyond the 300 ms gap; 5 ms of it is the gateway's safety
  margin, and **the other 10 to 11 ms (wake-up and the provider's reply) we did not separate**. Rerunning the simulator
  with a 3.15 s gap gives 16, 32 and 14 briefs on time for seeds 0 to 2 (3.0 s: 23, 36, 21; Compose: 15, 36, 16) and
  598, 592 and 579 provider calls (Compose: 599, 595, 584). So a gap of 3.15 s reproduces the calls within 1% and
  seeds 0 and 2; **seed 1 still differs (32 against 36), and with 3 seeds of 14 to 36 briefs we cannot say the gap
  explains all of the shortfall.**
- **At real speed the gap is 3.015 s and the shortfall is gone.** One more AWS run, `base / none` with seed 0 at
  `RD_TIME_SCALE=1.0` (`results/deployed/e2_aws_realspeed_2026-12-13.csv`, 0 violations), had a median gap of 3.015 s
  (10th to 90th percentile 3.014 to 3.017 s), made 622 provider calls and finished 22 briefs on time (0.73 a minute).
  The simulator at 3 s has 626 calls and 23 briefs. The overhead is about 15 real ms per call at both clock speeds, so
  it is a fixed real-time cost: our ten-times-faster clock stretches it to 0.15 s (5%), and at real speed it is 0.015 s
  (0.5%). This is one point and one seed, and we did not split the 15 ms between the gateway's 5 ms margin, wake-up
  time and the reply.

**Staleness.** The frozen sweep above has a fixed corpus, so it cannot show the price of the cache. We ran a small
separate sweep (`prototype/exp2_staleness.py`, the frozen sweep is unchanged): jobs of 3 subagents, the hot pool, cache
with merging, 16 workers, 1.5 times the no-reuse ceiling, 3 seeds. The provider's corpus version rises every 900, 300
or 60 simulated seconds, or never. A cache hit is **stale** when its answer is from an older version than the provider's
now; it is still served, as a real cache would serve it. The table shows the median over the 3 seeds.

| Cache lifetime | Provider calls | Cache hits | Stale share if the corpus changes every 900 s | every 300 s | every 60 s |
|---|---|---|---|---|---|
| 30 s | 426 | 338 | 0.00 | 0.02 | 0.23 |
| 120 s | 274 | 538 | 0.03 | 0.08 | 0.64 |
| 600 s | 130 | 721 | 0.17 | 0.59 | 0.91 |

- **A longer lifetime saves calls and serves older answers.** Going from 30 s to 600 s cuts the provider calls from 426 to
  130 and raises the cache hits from 338 to 721. The share of those hits that are stale rises with the lifetime for every
  rate of change: at one new version every 300 s it goes from 0.02 to 0.59, and at one every 60 s from 0.23 to 0.91.
- **When the corpus changes every 15 minutes, the default lifetime is cheap.** With 600 s, 0.17 of the hits are stale; with
  120 s, 0.03, at the cost of 274 provider calls instead of 130.
- **The calls do not depend on the version rate, because a stale hit is still served.** A system that refreshed stale
  answers would spend more calls; we did not model that. Nor did we measure what a stale answer costs a reader.

**Conclusion.** Reuse is what lets the system serve the offered load once searches overlap, and the overlap
decides everything: with a hot pool the cache alone is almost enough, with a mostly unique pool the gain
depends on repeats inside a job, and merging is what catches those. When searches are unique, nothing helps.

**Limitations.** The corpus never changes in the simulator, and the cache lifetime is fixed at 10 minutes, so
the staleness cost of reuse is measured only in the small simulator sweep above: the frozen sweep and the deployed
runs have a fixed corpus, and what a stale answer costs a reader is not measured. The 216-run sweep comes from the simulator, with scripted agents and a
synthetic corpus, at one overload level (1.5 times the limit) and with 16 worker slots. The 27 deployed runs
cover three settings, on one laptop with Docker networking only; the 6 AWS runs cover two of them with one seed, at
`RD_TIME_SCALE=0.1`, plus one point at real speed (`base / none`, seed 0). The hot pool has 60 queries; real traffic may
repeat less, so the results show when reuse pays, not how often. Three seeds show the direction well but not
the size of small differences, such as the four runs where merging was worse. No run came near the gateway's queue limit (the deepest queue was 20 of 50), so the
handling of a full queue (`queue_full`) is not exercised by any result here.
