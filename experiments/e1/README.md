# E1, simulator half: does admission control stop the collapse past the ceiling?

Owner: Muskan. Run on the simulator only (the deployed points on Compose and AWS wait for the gateway, T5).
Sweep: `python prototype/exp1_admission.py`. Figure: `python prototype/plot_exp1_admission.py`.
Data: `results/prototype/exp1_admission_2026-12-09.csv` (216 rows, contract section 12 columns, `violations` 0 in every row).
Figure: `results/prototype/exp1_admission_2026-12-09.png`. Both are frozen by `tests/test_prototype_exp1_admission.py`.

**Setup.** Deep-research jobs of 3 subagents with 3 searches each (9 provider calls a job), no reuse, mostly unique
searches, 120 s deadline, gather `deadline_partial`, 8 s think time, a 30-minute window. Workers 1, 2 and 4; arrivals
from 0.5 to 6 jobs a minute; seeds 0, 1, 2 (median shown). The provider allows 20 calls a minute, so its ceiling is
20 / 9 = 2.2 jobs a minute. Three admission settings: `off`; `on`, the contract's section 5 estimate (the job's calls
plus the gateway queue depth, times the pacing gap); `backlog`, the same with every call the admitted jobs still owe
in place of the queue depth.

## Result (paragraph for the report)

Without admission control, throughput rises to a peak and then falls as arrivals grow. With 4 workers the peak is
1.5 correct on-time briefs a minute at 2.5 jobs a minute, just past the provider ceiling; at 6 jobs a minute it has
fallen to 0.43. The provider is not idle in that fall: it makes 594 calls in the 30 minutes, which is its maximum
(one call every 3 s), but 504 of them are wasted on jobs that expire or finish late. Admission control does not
raise the call count (593 calls with it); it changes what the calls are spent on. The contract's estimate does
nothing here. With W workers at most W searches are ever at the gateway, so the queue depth never exceeds W and the
estimate `(9 + W) x 3 s` is always under the 118 s left after planning: not one job is rejected in any of the 72 runs
with this setting, and its briefs per minute equal the baseline in every one. The queue that grows is the one in front of
the workers, which the gateway cannot see. Counting the calls the admitted jobs still owe sees it. At 4 workers and
6 jobs a minute that rule rejects 125 jobs (about 180 arrive in 30 minutes) and gives 2.07 correct on-time briefs a minute (4.8
times the baseline), 0.67 complete ones (3.4 times), and 233 wasted calls instead of 504. With 2 workers the figures
are 1.07 against 0.37 and with 1 worker 0.80 against 0.27. Below the ceiling the rule changes nothing (identical to
the baseline at 0.5 jobs a minute for every worker count).

| Workers | No admission: peak briefs/min (at jobs/min) | No admission at 6 jobs/min | Backlog rule at 6 jobs/min | Wasted calls at 6 jobs/min, off vs backlog |
|---|---|---|---|---|
| 1 | 0.63 (1) | 0.27 | 0.80 | 167 vs 107 |
| 2 | 1.03 (2.5) | 0.37 | 1.07 | 327 vs 234 |
| 4 | 1.53 (2.5) | 0.43 | 2.07 | 504 vs 233 |

## What this does not show
- **Simulator only.** No deployed point yet. The simulator-vs-deployed table (M9) needs the gateway, the Compose stack
  and AWS, and the deployed rule must be the backlog rule or it will reproduce the `on` row.
- **The backlog rule is now in the contract and the service** (2026-12-10). The gateway tracks the calls admitted jobs
  still owe and passes that to the estimate; section 5 says so. The deployed rows above are from before this change
  (`admission=on` was the queue-depth rule); the deployed backlog rows are in `results/e1/e1_compose_backlog_2026-12-09.csv`.
- **Complete briefs stay scarce at 1 worker.** The rule lifts briefs per minute there (0.80 against 0.27 at 6 jobs a
  minute), but complete ones stay at 0.03 a minute with or without it, because one worker is the limit, not admission.
- **Admitted-but-late jobs remain.** The estimate assumes the pacing gap is the only cost; think time and worker
  waits make some admitted jobs finish late. The `backlog` rows still waste 233 calls at 4 workers and 6 jobs a minute.
- **Per-user quotas (`user_quota`) are not modelled** here (one user).

## Deployed on Compose (4 workers, scale 0.1)

`python -m experiments.e1.run_compose` replays the same workload shape through the real stack (api, gateway, provider,
4 workers, leases on) for rates 1.5, 2.5 and 6 jobs a minute, admission off and on, seeds 0 to 2.
Data: `results/e1/e1_compose_2026-12-09.csv` (18 rows, `violations` 0 and `wrong_briefs` 0 in every row).
Table: `results/e1/e1_sim_vs_deployed_2026-12-09.md` (`python -m experiments.e1.compare`).

- **The collapse is reproduced.** Median correct on-time briefs a minute: 1.47 at 1.5 jobs a minute, 1.53 at 2.5 and
  0.47 at 6 (simulator 1.37, 1.53 and 0.43). Every point is within 15% of the simulator (+7%, 0%, +8%).
- **The contract estimate rejects nothing on the deployed system either.** All 9 runs with admission `on` have 0
  rejected jobs and the same briefs a minute as `off`, as the simulator predicted. The backlog rule was not built in the
  service when these 18 runs were made, so their admission result is "no effect". With the backlog rule in the service
  (2026-12-10) the deployed `on` rows stop the collapse: see "Deployed, backlog rule" below.
- **Provider calls match.** 413, 536 and 605 calls in the window against 395, 534 and 594 in the simulator. The provider is
  saturated from 2.5 jobs a minute up, as in the simulator.
- **Wasted calls differ more at low load.** At 1.5 jobs a minute 29 against 37 (-22%), at 2.5 jobs 149 against 172 (-13%)
  and 135 against 172 with admission on (-22%). These are counts of a few dozen from three seeds, and the deployed
  runs count briefs of jobs that arrive in the last two minutes, which the simulator does not (see the driver's
  docstring). No cause is measured here, so treat the wasted-call match at 1.5 and 2.5 jobs a minute as unexplained.
- **Limits.** One workers setting (4), three rates, one laptop, scale 0.1. Workers 1 and 2 and the AWS points are not run.

## Deployed on AWS (4 workers, scale 0.1, 2026-12-09)

`deploy/up.sh` (#71): a `t3.small` for the provider and a `t3.large` for redis, gateway, api and 4 workers, us-east-1. The
replay ran from this laptop against their public addresses, so the runs include real network delay (the Compose runs did not).
The stack was left on its default admission setting (`on`, the contract estimate), so all rows are labelled `admission=on`.
Data: `results/e1/e1_aws_2026-12-09.csv` (9 rows, violations 0, wrong briefs 0, rejected 0). Table: `results/e1/e1_sim_vs_aws_2026-12-09.md`.

| Jobs/min | AWS briefs/min | Compose | Simulator | AWS vs simulator |
|---|---|---|---|---|
| 1.5 | 1.53 | 1.47 | 1.37 | +12% |
| 2.5 | 1.70 | 1.53 | 1.53 | +11% |
| 6 | 0.57 | 0.47 | 0.43 | **+31%, over the 15% tolerance** |

- The collapse past the ceiling holds on AWS (0.57 at 6 jobs a minute against 1.70 at 2.5), and the contract estimate again rejects 0 jobs.
- **The rate-6 point is 31% above the simulator. No cause is measured.** One run (seed 2) had to be redone under a new run id
  (`-retry`) after the API dropped a connection while 180 jobs were posted at once; the median of the three includes it.
- Limits: one laptop as the load generator, one workers setting, 3 rates, 3 seeds, admission was not switched off on AWS.
- Cost: balance read $8.20 before and $8.20 after (the lab page may lag); the instances ran about 1.5 hours, roughly $0.15.

## Deployed, backlog rule (4 workers, scale 0.1)

Since 2026-12-10 the gateway admits against the calls the admitted jobs still owe (contract section 5). The nine
`admission=on` runs of rates 1.5, 2.5 and 6 jobs a minute, seeds 0 to 2, were repeated on Compose with the new gateway:
`results/e1/e1_compose_backlog_2026-12-09.csv` (violations 0 and wrong_briefs 0 in every row). The comparison with the
simulator's `backlog` rows is `python -m experiments.e1.compare results/e1/e1_compose_backlog_2026-12-09.csv --sim-admission backlog`.

| Jobs a minute | Rule | Correct on-time briefs a minute | Rejected | Expired | Wasted calls |
|---|---|---|---|---|---|
| 1.5 | no admission | 1.47 | 0 | 4 | 29 |
| 1.5 | queue depth (the 18 runs above) | 1.47 | 0 | 4 | 29 |
| 1.5 | **backlog** | 1.43 | 2 | 3 | 25 |
| 2.5 | no admission | 1.53 | 0 | 36 | 149 |
| 2.5 | queue depth | 1.53 | 0 | 34 | 135 |
| 2.5 | **backlog** | **1.90** | 19 | 5 | 38 |
| 6 | no admission | 0.47 | 0 | 183 | 487 |
| 6 | queue depth | 0.43 | 0 | 184 | 494 |
| 6 | **backlog** | **1.97** | 126 | 12 | 92 |

(Medians over the three seeds.) Past the ceiling the collapse is stopped on the real stack: 1.97 briefs a minute against
0.47, as the simulator predicted (2.07). Briefs agree with the simulator within 5% at all three rates. **Wasted calls are
51% and 61% below the simulator's at 2.5 and 6 jobs a minute (38 against 77, 92 against 233), over the 15% tolerance; the
cause is not measured.** The AWS runs in `results/e1/e1_aws_2026-12-09.csv` used the queue-depth rule. Limits: one
workers setting, one laptop, no AWS point for the backlog rule, no per-user quota.

## Wasted calls under the calls-still-owed rule: the cause, partly measured (2026-12-13)

Deployed wasted calls are 51% and 61% below the simulator's at 2.5 and 6 jobs a minute (38 against 77, 92 against 233),
while briefs and upstream calls agree within 5%. So the same number of calls were made, and more of them count as used.

**Cause found: the simulator and the harness define "used" differently.**

- The simulator (`prototype/system.py`, `_finalize`) counts a call as used when its result is in a subagent that is
  *in the brief*, meaning done when the gather stopped.
- The harness (`harness/replay.py`) counts a call as used when it has a `task.step_done` event for a job whose brief was on
  time and correct, whichever subagent made it. Contract section 12 says "a step that belongs to an on-time correct brief",
  which both readings fit.

The two agree when every subagent is in the brief and differ when the brief is partial. Completeness at 6 jobs a minute
is 0.57 deployed (0.64 simulated), so the gap is large there and small at 1.5 jobs a minute (0.97).

`python -m experiments.e1.wasted_calls_check` runs the simulator on the same three settings and counts both ways:

| Jobs a minute | Simulator, calls in the brief (its own definition) | Simulator, any step of a good job (the harness's definition) | Deployed |
|---|---|---|---|
| 1.5 | 27 | 21 | 25 |
| 2.5 | 77 | 21 | 38 |
| 6 | 233 | 55 | 92 |

The definition accounts for most of the gap, but not all: the deployed number lies between the two simulator counts.

The same check on the runs **without admission** (E1 on Compose, the nine `off` runs) shows the definition also explains the
low-load gaps in the first E1 table (-22%, -13%, -3% at 1.5, 2.5 and 6 jobs a minute):

| Jobs a minute | Simulator, calls in the brief | Simulator, any step of a good job | Deployed |
|---|---|---|---|
| 1.5 | 37 | 28 | 29 |
| 2.5 | 172 | 123 | 149 |
| 6 | 504 | 482 | 487 |

Counted the harness's way, the simulator is within 4% of the deployed system at 1.5 and 6 jobs a minute (28 against 29, 482
against 487). At 2.5 it is 17% below the deployed 149, so the definition does not explain that point on its own.

**Not measured:** why the deployed number is higher than the harness-style simulator count at 2.5 jobs a minute (with no
admission) and at 2.5 and 6 jobs a minute (with the calls-still-owed rule). A likely reason is that the deployed worker
runs a subagent's remaining steps for a different time after the brief is written than the simulator does, but the
deployed runs kept no event streams (only the CSV), so this cannot be checked without a new run. Report both numbers with the
definition they use.

**The queue-depth rows and AWS (added 2026-12-13).** The same check on the Compose runs with the queue-depth rule
(`admission=on` in `e1_compose_2026-12-09.csv`) and on the nine AWS runs (`e1_aws_2026-12-09.csv`, also the queue-depth rule):

| Jobs a minute | Simulator, any step of a good job | Compose, queue depth | AWS, queue depth |
|---|---|---|---|
| 1.5 | 28 | 29 (+4%) | 15 (-46%) |
| 2.5 | 123 | 135 (+10%) | 108 (-12%) |
| 6 | 482 | 494 (+2%) | 436 (-10%) |

Counted the same way, every Compose queue-depth point is within 15% of the simulator, so the -22%, -22% and -2% gaps in the
first table are the counting difference. On AWS, 2.5 and 6 jobs a minute are within 15%, but 1.5 is not: 15 wasted calls
against 28. That point is **not explained**. AWS also finished more briefs than the simulator at 6 jobs a minute (the +31%
point), and more used calls means fewer wasted ones, so the two gaps may share a cause; that is not measured either.
`python -m experiments.e1.wasted_calls_check` prints all four cases.

## Deployed on Compose, 1 and 2 workers (2026-12-13)

`python -m experiments.e1.run_compose --workers 1` and `--workers 2`, rates 2.5 and 6 jobs a minute, admission off and on,
seeds 0 to 2 (24 runs, `violations` 0 and `wrong_briefs` 0 in every row), all on Docker images rebuilt on 2026-12-13. A
first run on images from 2026-12-09, before the backlog rule, rejected 0 jobs with admission on (it equalled `off`), so both
arms were rerun after `docker compose build` and the first run is not used. `results/e1/e1_compose_w{1,2}_combined_2026-12-13.csv`
hold the two reruns. Tables: `results/e1/e1_sim_vs_deployed_w{1,2}_2026-12-13.md`
(`python -m experiments.e1.compare <csv> --sim-admission backlog`). Briefs a minute are within 15% of the simulator at 7 of 8
points (largest +10%); the eighth, 2 workers at 6 jobs a minute without admission, is +18% (13 briefs against 11). Rejected
jobs match (34/34, 139/141, 26/27, 134/134); wasted calls are 19% to 56% below the simulator at 6 of 8 points, which is the gap
already described above. Limits: two rates, one laptop, scale 0.1. The driver does not rebuild images, so run
`docker compose -p rd-e1 -f docker-compose.yml build` after any change to `src/` before an E1 run.

## Deployed on AWS, backlog rule (2026-12-14)

A fresh two-instance stack from `main` (`bd20998`: `t3.large` app with 4 workers and a `t3.small` provider, admission on by default,
scale 0.1), replayed from this laptop: `python -m experiments.e1.run_compose --admission on --rates 6,2.5 --seeds 0,1,2 --remote ...`.
Data: `results/e1/e1_aws_backlog_2026-12-14.csv` (6 rows, violations 0, wrong briefs 0). Table: `results/e1/e1_sim_vs_aws_backlog_2026-12-14.md`.
Median briefs a minute: 2.40 at 6 jobs a minute (simulator 2.07, **+16%**) and 2.10 at 2.5 (simulator 1.87, +12%); rejected jobs match the
simulator (123, 136, 93 against 125, 138, 95 at 6 jobs a minute). The +16% is one point over the 15% tolerance and its cause is not measured.
One run (rate 6, seed 2) crashed in the harness (`Server disconnected`, while posting 180 jobs at once) and was redone as `...-s2-retry`.
The wasted-call column is not reliable here: back-to-back runs on one stack leave a run's tail calls in the next, and two runs show
negative values. Limits: one workers setting, two rates, one laptop, one stack, the "off" arm was not run on AWS.
