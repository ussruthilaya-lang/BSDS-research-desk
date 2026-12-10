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
- **The backlog rule is not in the contract.** Section 5 says queue depth. Using the backlog means `POST /admit` has
  to know what admitted jobs still owe: the Job API can send it, or the gateway can track admitted calls. Proposed to
  Satyaa in the PR; not built in the service.
- **Complete briefs stay scarce at 1 worker.** The rule lifts briefs per minute there (0.80 against 0.27 at 6 jobs a
  minute), but complete ones stay at 0.03 a minute with or without it, because one worker is the limit, not admission.
- **Admitted-but-late jobs remain.** The estimate assumes the pacing gap is the only cost; think time and worker
  waits make some admitted jobs finish late. The `backlog` rows still waste 233 calls at 4 workers and 6 jobs a minute.
- **Per-user quotas (`user_quota`) are not modelled** here (one user).
