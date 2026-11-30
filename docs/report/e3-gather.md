# Experiment 3: a partial answer on time, or a complete answer late?

**Purpose and tradeoff.** When one subagent is slow, the lead has two choices. It can wait for every
subagent (`wait_all`): the brief is complete, but it can arrive after the deadline. Or it can stop at the
deadline minus a margin and write the brief from the subagents that have finished (`deadline_partial`): the
brief is on time, but it can be incomplete. Experiment 3 measures this tradeoff, completeness against the
on-time rate. The main metric is correct briefs finished before the deadline per minute.

**Method.** The simulator only; the gather policy does not need a deployed system to measure. Each job has
4 subagents of 3 searches and no reuse, so only the gather policy changes. We vary three things: the gather
policy; the provider's slowdown (1x, 2x or 5x its 1 s latency; at 5x the provider can start only 12 calls a
minute instead of 20); and the load (moderate is 1 job a minute, 12 of the 20 calls a minute; heavy is 2 jobs
a minute, 24 calls a minute). Each setting runs 30 simulated minutes with 3 seeds. A seed fixes the
workload, so `wait_all` and `deadline_partial` see the same jobs and can be compared run by run. The deadline
is 120 s, the margin 5 s, writing the brief 4 s, and an agent thinks 8 s after each result.

![Briefs finished on time per minute, complete briefs per minute, and average completeness, for the two gather policies, against the provider slowdown, at moderate and heavy load.](../../results/prototype/exp3_gather_slowdown.png)

*Figure 1. Median of 3 seeds; the band is the best and worst seed.*

| Load | Slowdown | On-time briefs per min: wait_all | deadline_partial | Complete on-time briefs per min: wait_all | deadline_partial | Completeness of partial briefs | Late briefs (wait_all) |
|---|---|---|---|---|---|---|---|
| moderate | 1x | 0.63 | 0.70 | 0.63 | 0.63 | 0.93 | 3 |
| moderate | 2x | 0.60 | 0.67 | 0.60 | 0.60 | 0.95 | 4 |
| moderate | 5x | 0.37 | 0.50 | 0.37 | 0.37 | 0.90 | 3 |
| heavy | 1x | 0.90 | 1.03 | 0.90 | 0.87 | 0.90 | 7 |
| heavy | 2x | 0.87 | 1.00 | 0.87 | 0.87 | 0.93 | 8 |
| heavy | 5x | 0.17 | 0.30 | 0.17 | 0.17 | 0.61 | 8 |

**What the results show.**

- **Stopping at the deadline never finishes fewer briefs on time.** `deadline_partial` finished at least as
  many on-time briefs as `wait_all` in 18 of 18 paired runs, and wrote no late brief at all. `wait_all`
  wrote 117 late briefs over the same 18 runs.
- **The gain is small.** In one run `deadline_partial` finishes 0 to 10 briefs more than `wait_all` in 30
  minutes. It is largest under heavy load. At the worst setting (heavy load, 5x slowdown) the median is 0.30
  against 0.17 briefs a minute, which is 80% more, but those briefs hold only 0.61 of their subagents on
  average.
- **It does not add complete briefs.** The count of complete on-time briefs is equal in 15 of the 18 pairs,
  and in the other 3 `deadline_partial` has one fewer. Its extra briefs are all incomplete ones.
- **Part of the late briefs become expired jobs, not partial briefs.** At heavy load and 1x there are 14
  expired jobs against 8 under `wait_all`. When no subagent has finished at the stop, `deadline_partial` has
  nothing to write, and the job expires; `wait_all` would have written a complete brief, late.

**Conclusion.** On this evidence a partial brief on time is never worse than waiting on the on-time metric,
and it removes late answers entirely. It also buys little unless the system is overloaded or the provider is
slow, and what it buys is incomplete briefs. Whether that is a better outcome depends on how much a brief with
only some of its subagents is worth to a user. This experiment cannot say.

**Limitations.** The results come from the simulator, with scripted agents and a synthetic corpus. Completeness
counts subagents, not how useful their results are, and a late complete brief, which the on-time metric counts
as a failure, may still be worth something. Jobs have one width (4 subagents) and no reuse. The deadline,
margin and think time are fixed assumptions. Three seeds show the direction well (18 of 18) but not the size:
the gain is small next to the spread between seeds. The queue serves searches in arrival order, so subagents
of one job advance together; a different queue order could change how much a partial brief is worth.
