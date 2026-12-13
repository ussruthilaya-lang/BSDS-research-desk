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

Wide jobs, N = 10 subagents (30 searches, which take 150 s of provider time without reuse, longer than the
120 s deadline):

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
- **Wide jobs become possible.** A job of 10 subagents cannot finish by itself without reuse (150 s of
  provider time, 120 s deadline). With reuse, the hot pool finishes 1.03 of the offered jobs.
- **Merging was slightly worse than the cache alone in 4 of 72 runs.** All four have one subagent and the
  mostly unique pool, and each loses 1 to 3 briefs in 30 minutes. With one subagent there is nothing to merge
  inside a job. We did not isolate the cause and report it as an observation.

> **Pending: deployed comparison.** The same experiment is planned on the deployed system for three points
> (`base`, `merge` and `wide`), under all three reuse modes. The method, the counting convention (the
> simulator is counted like the replay harness; the difference from window counting is 0% to 10% on these
> points) and the comparison tool are in `experiments/e2/README.md`. When the runs exist, a table of the
> percentage difference per point, with the 15% tolerance and a measured cause for any point beyond it,
> replaces this note.

**Conclusion.** Reuse is what lets the system serve the offered load once searches overlap, and the overlap
decides everything: with a hot pool the cache alone is almost enough, with a mostly unique pool the gain
depends on repeats inside a job, and merging is what catches those. When searches are unique, nothing helps.

**Limitations.** The corpus never changes in the simulator, and the cache lifetime is fixed at 10 minutes, so
the staleness cost of reuse, which is half of the tradeoff, is not measured. The versioned corpus exists (`prototype/sim.py` and the provider service), but the
simulator's reuse layer (`prototype/reuse.py`) does not model staleness yet. The results come from the simulator, with scripted agents and a synthetic corpus, at one
overload level (1.5 times the limit) and with 16 worker slots. The hot pool has 60 queries; real traffic may
repeat less, so the results show when reuse pays, not how often. Three seeds show the direction well but not
the size of small differences, such as the four runs where merging was worse.
