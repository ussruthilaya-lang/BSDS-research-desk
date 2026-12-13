# Which queue binds when jobs have several subagents?

**Question.** All our first results used one subagent per job, where jobs waited for workers, not for the gateway.
The project is about many subagents sharing one search limit, so we asked: with jobs of several subagents, does
the queue grow at the gateway, or at the workers? The answer sets how large the gateway queue needs to be.

**Method.** Simulator, 4 workers, jobs of N = 1, 3 and 5 subagents with 3 searches each, no reuse, no admission
control, mostly unique searches, 120 s deadline, the default gather, 30 simulated minutes, 3 seeds. For each N the
arrival rate is 0.5, 1.0 and 1.5 times what the provider can serve without reuse (20 calls a minute divided by
3N jobs). We record both queues: the calls waiting at the gateway and the subagent tasks waiting for a free worker.
The table shows the median over the 3 seeds of each run's maximum.

| N / load | Complete briefs a minute | Wasted share of calls | Gateway queue, max | Tasks waiting for a worker, max |
|---|---|---|---|---|
| N=1 / 0.5x | 3.17 | 0.01 | 2 | 3 |
| N=1 / 1x | 5.57 | 0.07 | 3 | 11 |
| N=1 / 1.5x | 1.93 | 0.70 | 2 | 27 |
| N=3 / 0.5x | 1.00 | 0.04 | 2 | 9 |
| N=3 / 1x | 1.23 | 0.27 | 3 | 26 |
| N=3 / 1.5x | 0.63 | 0.56 | 3 | 46 |
| N=5 / 0.5x | 0.43 | 0.04 | 3 | 11 |
| N=5 / 1x | 0.67 | 0.18 | 3 | 23 |
| N=5 / 1.5x | 0.57 | 0.34 | 3 | 36 |

**What it shows.**

- **The worker slots bind, not the gateway.** The gateway queue never exceeded 3 in any run. With 4 workers, at most
  4 searches are at the gateway at once, one in flight and at most 3 waiting, whatever the load.
- **The queue is in front of the workers.** The tasks waiting for a worker grow with the load for every N, up to 46
  at N = 3 and 1.5 times the ceiling. At the gateway the bound we set (50 calls) is never approached, so no job
  fails because the queue is full.
- **Past the ceiling, provider calls are wasted.** At 0.5 times the ceiling at most 0.04 of the calls are wasted. At
  1.5 times, 0.70 (N = 1), 0.56 (N = 3) and 0.34 (N = 5) of the calls end in no on-time brief. This is the
  collapse that admission control is meant to stop, and the queue that has to be controlled is the workers' queue.

**Limits.** Simulator only. 4 workers and no reuse; with reuse the load on the provider falls (Experiment 2). The
deployed system was checked at N = 3 in Experiment 1 and was not swept over N.
