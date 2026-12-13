# The gateway: one door to a provider that allows one call every 3 seconds

**Purpose and tradeoff.** The provider behaves like arXiv: it accepts one call every 3 s for the whole system, no
matter how many agents ask. Calls that arrive closer than that are *violations*, and a real provider would block us.
So every provider call goes through one service, the gateway, and nothing else may call the provider. The gateway
decides who goes next and when to refuse. It trades latency for safety: a request may wait in a queue, or be
dropped, so that the provider never sees a violation. The deadline is the other limit. A search that cannot finish
before its job's deadline is worth nothing, so the gateway also has to decide which requests to throw away.

**Design.** Each part below is in `src/researchdesk/gateway/` and described in contract section 5.

- **One dispatcher, one call in flight.** A single loop takes the next request from a bounded queue (50 requests
  by default) and sends it. Call starts are at least the pacing gap apart (3 s of simulated time), plus a 5 ms
  real-time safety margin. The gap is measured from when the provider says a call started, not only from when we sent it,
  because a slow first request can reach the provider late and make two starts land closer than the gap.
  We found that against the real provider service: about 1 call in 20 started under the gap in about every other run
  until we changed this (LOG, 2026-12-09).
- **Drop before spending a slot.** If the time left for a request is below the 95th percentile of the last 100
  provider latencies, the gateway drops it as `deadline_unmeetable`. No call is made and no pacing slot is used.
- **Retries.** When the provider fails, the request waits a random backoff and is queued again, up to a budget of
  2 retries. A retry still obeys pacing. Every attempt gets a new `request_id`, so a result can be traced to the exact
  call that produced it.
- **Queue order.** `fifo`, `round_robin` (one request per job in turn) or `fair_user` (one request per user in turn,
  the setting for the public service).
- **Per-user quotas.** With `RD_USER_CALLS_PER_MIN` set, one user cannot make more provider calls than that in any
  rolling minute; the rest are dropped as `user_quota` with HTTP 429. `RD_USER_QUEUE_MAX` caps the user's queued
  requests the same way. Both default to 0 (no cap), so experiments are not distorted; the public service sets them.
- **Admission control** (`POST /admit`). Before a job starts, the API asks the gateway whether the job can finish.
  The gateway estimates the time the job needs as (the job's calls + the calls that admitted jobs still owe) times
  the pacing gap, and rejects the job when that is longer than its deadline.

**Why admission counts the calls admitted jobs still owe.** Our first rule used the length of the gateway queue
instead. With W workers, at most W searches are ever at the gateway at once, so the queue never got longer than W
and the rule rejected nothing: 0 rejected jobs in all 9 deployed runs and in the simulator. The waiting jobs sit in
the workers' queue, which the gateway cannot see. So the gateway now keeps a ledger. It adds a job's calls when it
admits the job, takes one off for each of the job's searches that it sends or drops, and forgets the job at its
deadline. This changed contract section 5 (PR #79).

![Briefs per minute against the arrival rate with admission off and on.](../../results/prototype/exp1_admission_2026-12-09.png)

*Figure 1. Simulator sweep (Experiment 1). The deployed points are in Table 1.*

| Jobs a minute | Rule | Correct on-time briefs a minute | Rejected jobs | Expired jobs | Wasted calls |
|---|---|---|---|---|---|
| 2.5 | no admission | 1.53 | 0 | 36 | 149 |
| 2.5 | calls still owed | 1.90 | 19 | 5 | 38 |
| 6 | no admission | 0.47 | 0 | 183 | 487 |
| 6 | queue depth | 0.43 | 0 | 184 | 494 |
| 6 | calls still owed | 1.97 | 126 | 12 | 92 |

*Table 1. Docker Compose, 4 workers, 30 simulated minutes at a tenth of real time, median of 3 seeds
(Experiment 1; results in `results/e1/`).*

**What the results show.**

- **Past the ceiling, throughput collapses without admission.** The provider can serve 20 calls a minute, which is
  about 2.2 jobs of 9 calls. At 6 jobs a minute the system finishes 0.47 correct briefs a minute, and 487 of its 605
  provider calls are wasted on jobs that expire.
- **Counting the calls still owed stops the collapse.** At 6 jobs a minute it finishes 1.97 briefs a minute, 4.2
  times as many, by rejecting 126 jobs at the door. The simulator predicted 2.07, within 5%.
- **The provider never saw a violation.** Across the 89 deployed runs (Experiments 1, 2 and 4, on Compose and AWS),
  `violations` is 0 in every row. This also holds in the 26 runs where a worker was killed.
- **Quotas drop only the user over the limit.** The public stack's control room showed 35 `user_quota` drops for
  one handle, whose calls in the last minute stood at 8 (`docs/demo/control-room-aws-quota-2026-12-10.png`).
  We did not measure how much of a second user's share is kept; that is Scene 3 of the demo.

**Conclusion.** One gateway is enough to keep the provider's limit exact, and admission control is what keeps
the system useful above its ceiling. The gateway's job is to refuse early: a rejected job costs no provider call,
while an admitted job that expires costs several.

**Limitations.**

- *Single point of failure.* There is one gateway. If it dies, no search runs. A standby with a fencing token (E6)
  is future work and is not built.
- *The ledger lives in the gateway's memory.* A restarted gateway forgets what admitted jobs still owe, so it would
  admit more than it should until the ledger fills again.
- *Wasted calls differ from the simulator.* With the new rule they are 51% and 61% below the simulator's at 2.5 and 6
  jobs a minute. We measured part of the cause: the two systems count a "used" call differently (see
  `experiments/e1/README.md`, "Wasted calls under the calls-still-owed rule"). The remainder is not measured.
- *Scope of the tests.* One laptop, 4 workers, 3 seeds, 3 arrival rates. The new rule had not been run on AWS when this was written. Per-user quotas have unit tests and one
  public-stack screenshot, not a measured sweep.
- *No login.* A handle in the MCP address is not proof of identity, so a quota stops a careless client, not an
  attacker. OAuth is future work.
