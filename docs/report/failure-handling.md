# Failure handling: what breaks, what the system does, and how we know

**Purpose.** A deep-research job runs for about two minutes across several services. Things go wrong during that
time: the provider fails or slows down, a worker dies, a request cannot finish before its deadline. This section
lists each failure we planned for, what the system does, and the evidence for it. We separate three levels of
evidence, because they are not equal: **measured** on the deployed system, **tested** by an automated test only,
and **designed** with no test of the failure itself.

| Failure | What the system does | Evidence |
|---|---|---|
| A worker dies in the middle of a subagent | Its heartbeat key expires after the lease; another worker takes over the task and resumes after the last checkpoint. With leases off, the subagent never finishes. | **Measured** on Docker Compose: Experiment 4 (24 runs: all 18 runs with leases on recovered, none of the 6 with leases off) |
| The step that was running when the worker died | Finished steps have a checkpoint written once (`SET NX`), so they are never searched again. Only the step in flight can repeat. | **Measured**: 0 duplicate provider calls in 24 runs. This is partly luck: the window between a reply and its checkpoint is a few milliseconds |
| A healthy worker looks dead (slow, not dead) | The heartbeat runs on its own thread, so a long wait for the gateway does not stop it. A takeover needs the heartbeat key gone *and* a winning `XCLAIM` on that one entry, so two workers cannot both take the task. | **Measured**: 0 false takeovers in 24 runs. **Tested**: `tests/test_lease.py` has a healthy subagent longer than the lease that is never reclaimed, and a race where only one of two workers wins. Not tested: a worker made slow on purpose |
| The provider call fails | The gateway waits a random backoff and queues the request again, up to 2 retries, each still paced. Then it drops with `retry_budget_exhausted`, or with `provider_error` when the deadline leaves no time. | **Tested**: `tests/test_gateway.py`, including a retry that waits for a pacing slot. Not measured on the deployed system with an injected provider fault |
| A request cannot finish before its deadline | The gateway drops it as `deadline_unmeetable` before it takes a pacing slot, so it costs no provider call. | **Tested**. The rule is used in every deployed run; no run isolates it |
| The queue is full, or one user sends too much | `queue_full` (HTTP 503) or `user_quota` (HTTP 429). Under `fair_user` the queue serves users in turn. | **Tested** by unit tests; one screenshot of 35 quota drops on the public stack. Not measured for a second user's share |
| Too many jobs arrive for the provider | Admission control rejects a job at the door when the calls still owed plus its own do not fit before its deadline. | **Measured**: Experiment 1, on Compose and in the simulator (see the gateway section) |
| One subagent is slow or fails | The lead stops waiting at the deadline minus a margin and writes the brief from the subagents that are done (`deadline_partial`). | **Measured in the simulator only**: Experiment 3. Not run on a deployed system with an injected slowdown |
| Two workers ask the same question | One claims it with a short lease and the others wait for its result. If the claimant is dropped, a waiter whose deadline is still ahead claims again. | **Measured**: Experiment 2 (deployed on Compose) for the effect on calls; the claimant's death itself is **tested** only |
| The corpus changes while a result is cached | A cache hit older than the provider's current corpus version is served but counted as stale. | **Measured in the simulator only**: a small sweep of cache lifetime against how often the corpus changes (`prototype/exp2_staleness.py`, in the E2 section). Not measured on the deployed system, and the cost of a stale answer to a reader is not measured |

**What is not handled.** These failures stop the system, and we did not test them:

- *The gateway dies.* Nothing can search. The ledger of calls owed is lost with it. A standby gateway with a fencing
  token (E6) is future work.
- *Redis dies.* The task stream, the checkpoints, the cache and the heartbeats all live in one Redis. We did not
  add replication.
- *The provider is down for a long time.* Searches fail after their retries and jobs expire. We did not test it.
- *A caller disconnects while its request waits in the gateway queue.* The contract (v1.2) says the gateway drops
  such a request with `client_gone` and makes no provider call. We searched the gateway code and found no
  implementation of it, so a request from a crashed worker is still sent to the provider. It costs one wasted call
  at most for each such request.
- *A takeover that comes too late.* `lease.py` and `worker.py` never mention the task's deadline, so a takeover
  does not check it. We did not check whether the runner stops a step whose deadline has passed, so the new worker
  may do work that nobody will use.

**Limitations of the evidence.** Every failure we measured was a `docker kill` of one worker, once per run, on one
laptop. We did not kill the same worker twice, kill two workers at once, or pause a container instead of killing
it. The pause case is the one that would produce false takeovers.
