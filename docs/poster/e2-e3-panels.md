# Poster panels: Experiments 2 and 3

Text for the two panels that Sruthilaya owns. Keep it this short on the poster. The figures are in
`results/prototype/`. Every number is the report's (`docs/report/e2-reuse.md`, `docs/report/e3-gather.md`),
and a test keeps them equal.

## Panel: Experiment 2, reuse

**Headline.** Reuse can finish jobs the provider budget alone cannot, but only when searches overlap.

**Figure.** `results/prototype/exp2_complete_briefs.png` (all six panels; if space is short, the hot-pool row).

**Three points.**

- Without reuse, throughput collapses: only 0.03 to 0.18 of the offered jobs finish, though the budget allows 0.67.
- When searches repeat, the cache and merging finish 0.87 to 1.14 of the offered jobs. Runs that beat the
  no-reuse limit: 0 of 72 without reuse, 44 of 72 with the cache, 53 of 72 with cache and merging.
- Merging adds most where the subagents of one job repeat each other at the same moment.
- A longer cache lifetime saves calls but serves older answers: from 30 s to 600 s, provider calls fall from 426 to 130
  and, if the corpus changes every 300 s, the stale share of the hits rises from 0.02 to 0.59 (simulator sweep).
- On the real services (27 runs, Docker Compose), 7 of 9 points match the simulator within 15%; the cache lifts
  the hot pool from 0.53 to 3.27 briefs a minute. The two no-reuse points at N = 3 are 26% to 30% below it. On AWS
  (6 runs, one seed) the results match Compose, and the measured gap between provider calls is 3.15 s, not 3.0 s;
  a simulator at 3.15 s reproduces the calls and two of three seeds, and at real speed the gap is 3.015 s and the
  result lands on the simulator (22 against 23 briefs).

**Limit.** The sweep is simulator only; the deployed runs are three settings on one laptop plus 6 runs on AWS (one seed; one point at real speed). Staleness is measured only in that small simulator sweep.

## Panel: Experiment 3, partial answers

**Headline.** Stopping at the deadline finishes more briefs on time, but no more complete ones.

**Figure.** `results/prototype/exp3_gather_slowdown.png` (the top row if space is short).

**Three points.**

- Stopping at the deadline finished at least as many briefs on time as waiting in 18 of 18 paired runs.
- Waiting wrote 117 late briefs over those runs; stopping wrote none.
- The gain is small, 0 to 10 briefs in 30 minutes, and the extra briefs are incomplete: 0.61 of their
  subagents at the worst setting.

**Limit.** Simulator only, one job width, scripted agents. Whether a partial brief is worth having is not
measured. Staleness does not apply here (no reuse). Deployed run: none planned for this experiment.
