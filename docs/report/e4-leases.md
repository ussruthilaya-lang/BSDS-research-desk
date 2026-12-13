# Experiment 4: what happens to a subagent when its worker dies?

**Purpose and tradeoff.** A subagent runs on one worker for a minute or more. If that worker crashes, the
subagent is stuck. Leases fix this: every worker writes a heartbeat key that expires after the lease length,
and another worker may take over a task only when its owner's heartbeat key has expired. A short lease finds a
dead worker sooner, but it risks a *false takeover*: a healthy worker that was only slow loses its task, and the
provider is asked the same question twice. Experiment 4 asks two things. Does a lease bring a crashed
subagent to the end? And how much does each extra second of lease length delay the recovery?

**Method.** One job of 3 subagents with 6 searches each runs on 4 worker containers. The driver waits until the
worker running subagent 0 has finished 2 searches, then waits a seeded fraction of a further step and runs
`docker kill` on that worker's container. Every query is unique and nothing is cached, so each step is one
provider call and a repeated call is easy to see. We compare leases off with leases on at 5, 10 and 20 s,
with 3 seeds each, which is 12 runs per speed. Each point starts from a fresh stack. We ran every point twice:
on Docker Compose at a tenth of real time (`RD_TIME_SCALE=0.1`, results #66), and again at real speed
(`RD_TIME_SCALE=1.0`, results #68), because a heartbeat every 0.3 s of real time is easy to disturb on a laptop.
All times below are simulated seconds. Every number comes from the event stream, never from the simulator. All 24 runs were driven from Satyaa's laptop, against one Docker host.

We measure four things for the killed subagent:

- **Detection:** from the kill to `task.lease_expired`, the moment another worker notices.
- **Recovery time** (the contract's definition): from `task.lease_expired` to the `task.done` that follows
  `task.reclaimed`. It includes the steps the new worker still has to run.
- **Kill to done:** detection plus recovery time.
- **Duplicate calls and false takeovers:** provider calls for that subagent beyond its 6 steps, and takeovers
  of a task whose old owner was still working.

![Recovery time and detection time against lease length.](../../results/e4/e4_realspeed_2026-12-09.png)

*Figure 1. Real speed, median of 3 seeds. The Compose figure at a tenth of real time is `results/e4/e4_compose_2026-12-09.png`.*

| Leases | Lease (s) | Runs recovered | Detection (s) | Recovery time (s) | Kill to done (s) | Duplicate calls | False takeovers | Violations |
|---|---|---|---|---|---|---|---|---|
| off | none | 0 of 3 | never | never | never | 0 | 0 | 0 |
| on | 5 | 3 of 3 | 3.09 | 28.23 | 30.95 | 0 | 0 | 0 |
| on | 10 | 3 of 3 | 8.22 | 29.39 | 38.15 | 0 | 0 | 0 |
| on | 20 | 3 of 3 | 18.20 | 28.54 | 47.30 | 0 | 0 | 0 |

*Table 1. Real speed (`RD_TIME_SCALE=1.0`), median of the 3 seeds; the counts add the 3 seeds.*

**What the results show.**

- **Without leases the killed subagent never finishes.** In 3 of 3 runs only 2 of 3 subagents ended, the job
  stayed `admitted`, and the driver gave up after its wait budget. With leases, 9 of 9 runs finished all 3 subagents
  and the job ended `on_time`, at each speed.
- **A dead worker is noticed in less than one lease.** The medians are 3.1, 8.2 and 18.2 s for leases of 5, 10
  and 20 s. The heartbeat key's clock starts at the last heartbeat, which comes up to 3 s before the kill, so the
  key expires that much sooner after the kill than a full lease. The measured ratio fits this, but we did not
  measure the heartbeat age at each kill.
- **Recovery time barely moves with the lease.** It stays between 28 and 30 s for all three leases. Most of it
  is the steps the new worker still has to run, so it is not a measure of the lease. The cost of a longer lease
  is the detection time: kill to done grows from 31 s to 47 s as the lease grows from 5 s to 20 s.
- **No false takeovers, no repeated calls, no pacing violations.** The 9 runs made exactly 18 provider calls each
  (3 subagents times 6 steps). With leases off, the 3 runs made 14 to 15 calls, because the killed subagent stopped.
- **The same at both speeds.** At a tenth of real time the medians are 4.10, 8.44 and 19.15 s for detection, and the
  recovery times are 28.6, 30.0 and 29.1 s. Detection is within about 1 s of the real-speed medians and kill to done
  within 3 s, and 0 false takeovers occur at both speeds. So the results do not depend on the time scale we used.

**Conclusion.** A lease turns a stuck subagent into a delay of about one lease plus the work left. All three
lease lengths recovered every run without a false takeover, and the shorter ones finished sooner. We do not know
how short a lease can be before a healthy worker is taken over, because this test never made one look dead (see
the limits). The heartbeat comes every 3 s, so a 5 s lease leaves little margin.

**Limitations.** The test has 3 seeds, one laptop, one crash per run, and no network delay beyond Docker on one
host. The crash always lands after 2 finished steps of subagent 0, at a seeded point inside the next step. Duplicate
calls are 0 because the window between a provider reply and its checkpoint is a few milliseconds long, not because
the step that was in flight at the crash is safe to repeat: a crash inside that window would repeat one call. The
test never slowed a healthy worker down, so it shows no false takeover but also does not show where the short leases
would start to produce them. The AWS check is one seed per arm (see below). We did not test the loss of the
gateway, the provider or Redis: they are single points of failure here, and the failover of the gateway (E6) is future work.

**On AWS.** We ran one seed of each arm on two EC2 instances (the provider on its own `t3.small`; Redis, the gateway, the
API and 4 workers on a `t3.large`), at real speed, on 2026-12-13. The ssh driver `experiments/e4/aws.py` (#81) killed the
worker with `docker kill` on the app instance, from Satyaa's laptop, in her own Learner Lab account.

| Leases | Lease (s) | Recovered | Detection (s) | Recovery time (s) | Kill to done (s) | Duplicate calls | False takeovers | Provider calls | Violations |
|---|---|---|---|---|---|---|---|---|---|
| off | none | no | never | never | never | 0 | 0 | 15 | 0 |
| on | 10 | yes | 8.89 | 29.59 | 38.48 | 0 | 0 | 18 | 0 |

*Table 2. AWS, real speed, seed 0 (`results/e4/e4_aws_2026-12-13.csv`).*

The AWS run agrees with Docker Compose at real speed: detection 8.89 s against a median of 8.22 s, and kill to done
38.48 s against 38.15 s. Without leases the job never finished (2 of 3 subagents, status still `running` when the driver
stopped waiting). One seed per arm shows that recovery works across two machines, not how long it takes on average.
