"""Admission control (docs/contracts.md section 5): will this job fit before its deadline?

A pure function, so the gateway's `POST /admit` is a thin wrapper and the rule is tested on its own.

    calls = n_subagents x k x (1 - expected_hit_rate)
    time  = (calls + calls_ahead) x RD_PACING_MS            (simulated ms, rounded up)

The job is rejected when `time` is more than `deadline_ms`, or (reason `user_quota`) when the job alone needs
more calls than its user may make before the deadline (`RD_USER_CALLS_PER_MIN` calls a simulated minute;
0 = no cap).

`calls_ahead` is the caller's choice. The contract says the gateway's queue depth, but with W workers at most W
searches are ever at the gateway, so that depth never exceeds W and the simulator's E1 sweep never rejects a job
with it (results/prototype/exp1_admission_2026-12-09.csv, setting `admission=on`). Counting every call the admitted
jobs still owe (`admission=backlog`) holds throughput up past the ceiling. Which one the gateway passes is the open
question in the T6 PR; this module does not care.
"""
from __future__ import annotations

import math

from researchdesk import contracts as c


def _calls(req: c.AdmitRequest) -> float:
    if req.n_subagents < 1 or req.k < 1:
        raise ValueError("n_subagents and k must be at least 1")
    if not 0.0 <= req.expected_hit_rate <= 1.0:
        raise ValueError("expected_hit_rate must be between 0 and 1")
    return req.n_subagents * req.k * (1.0 - req.expected_hit_rate)


def estimate_ms(req: c.AdmitRequest, settings: c.Settings, calls_ahead: int) -> int:
    """Simulated ms the job needs at the gateway: its calls plus the calls ahead of it, one pacing gap each."""
    return math.ceil((_calls(req) + calls_ahead) * settings.pacing_ms)


def decide(req: c.AdmitRequest, settings: c.Settings, calls_ahead: int) -> c.AdmitResult:
    """The `AdmitResult` for one job. Raises ValueError on an invalid request (the endpoint maps it to 400)."""
    calls = _calls(req)
    estimated = estimate_ms(req, settings, calls_ahead)
    if settings.user_calls_per_min > 0 and calls > settings.user_calls_per_min * req.deadline_ms / 60_000:
        return c.AdmitResult(False, estimated, c.DropReason.USER_QUOTA.value)
    if estimated > req.deadline_ms:
        return c.AdmitResult(False, estimated, c.DropReason.ADMISSION_REJECTED.value)
    return c.AdmitResult(True, estimated)
