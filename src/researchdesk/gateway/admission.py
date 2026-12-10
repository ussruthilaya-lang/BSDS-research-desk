"""Admission control (contract section 5, POST /admit): can this job finish before its deadline?

Estimate: calls = n_subagents x k x (1 - expected_hit_rate); time = (calls + current queue depth) x
RD_PACING_MS. Reject when the time is more than `deadline_ms`, or when the job alone needs more calls
than its user's `RD_USER_CALLS_PER_MIN` allows before the deadline (reason `user_quota`). A rejected
job is refused before it queues a single search, which is what stops the calls spent on jobs that
expire (E1).

Pure functions, so the simulator and the service can use the same rule.
"""
from __future__ import annotations

from researchdesk import contracts as c

SIM_MINUTE_MS = 60_000


def calls_needed(req: c.AdmitRequest) -> float:
    return req.n_subagents * req.k * (1 - req.expected_hit_rate)


def estimate_ms(settings: c.Settings, req: c.AdmitRequest, queue_depth: int) -> int:
    return round((calls_needed(req) + queue_depth) * settings.pacing_ms)


def decide(settings: c.Settings, req: c.AdmitRequest, queue_depth: int) -> c.AdmitResult:
    est = estimate_ms(settings, req, queue_depth)
    cap = settings.user_calls_per_min
    if cap > 0 and calls_needed(req) > cap * req.deadline_ms / SIM_MINUTE_MS:
        return c.AdmitResult(False, est, c.DropReason.USER_QUOTA.value)
    if est > req.deadline_ms:
        return c.AdmitResult(False, est, c.DropReason.DEADLINE_UNMEETABLE.value)
    return c.AdmitResult(True, est, None)
