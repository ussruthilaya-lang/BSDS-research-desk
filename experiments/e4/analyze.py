"""E4 analysis (contract sections 10 and 12): what one crash-recovery run's events say.

Every number comes from `rd:events` and the harness's own kill time, never from the simulator. Times in
the result are simulated seconds (real elapsed time divided by `RD_TIME_SCALE`).

For the subagent whose worker was killed:

* detection_s      kill -> `task.lease_expired` (how long a dead worker's task sat before anyone noticed)
* recovery_time_s  `task.lease_expired` -> the `task.done` that follows `task.reclaimed`. This is the contract's
                   definition (docs/contracts.md section 10). It includes the steps the new worker still has
                   to run, so it falls as the crash comes later in the subagent; `finish_s` and
                   `detection_s` say where the time went.
* finish_s         kill -> that `task.done`
* duplicate_calls  provider calls (`gateway.sent`) for that subagent beyond its k steps. Finished steps are
                   never searched again (they have checkpoints), so this is at most the step that was in
                   flight at the crash. Exact only when every query is unique and `RD_REUSE_MODE` is `none`.
* false_takeovers  `task.reclaimed` events where the old owner was still alive: the owner was not the killed
                   worker, or it emitted `task.step_done` or `task.done` for that subagent after the takeover.
"""
from __future__ import annotations

import math

NAN = math.nan


def _sim_s(real_ms: float, time_scale: float) -> float:
    return real_ms / time_scale / 1000


def analyze_point(events: list[dict], *, job_id: str, k: int, victim_worker: str, victim_sub: int,
                  killed_at_ms: int, time_scale: float) -> dict:
    job = [e for e in events if e.get("job_id") == job_id]
    reclaimed = sorted((e for e in job if e["event"] == "task.reclaimed"), key=lambda e: e["ts_ms"])
    expired = [e for e in job if e["event"] == "task.lease_expired"]
    dones = [e for e in job if e["event"] == "task.done"]
    progress = [e for e in job if e["event"] in ("task.step_done", "task.done")]

    def false_takeover(r: dict) -> bool:
        old = r["fields"].get("from_worker")
        if old != victim_worker:
            return True
        return any(p["worker_id"] == old and p["subagent_id"] == r["subagent_id"] and p["ts_ms"] > r["ts_ms"]
                   for p in progress)

    out = {"recovered": False, "detection_s": NAN, "recovery_time_s": NAN, "finish_s": NAN,
           "duplicate_calls": 0, "false_takeovers": sum(false_takeover(r) for r in reclaimed),
           "reclaims": len(reclaimed)}
    sent = [e for e in job if e["event"] == "gateway.sent" and e["subagent_id"] == victim_sub]
    out["duplicate_calls"] = max(len(sent) - k, 0)

    takeover = next((r for r in reclaimed if r["subagent_id"] == victim_sub
                     and r["fields"].get("from_worker") == victim_worker), None)
    if takeover is None:
        return out
    before = [e for e in expired if e["subagent_id"] == victim_sub and e["ts_ms"] <= takeover["ts_ms"]]
    lease_expired_at = max((e["ts_ms"] for e in before), default=takeover["ts_ms"])
    finish = next((d for d in sorted(dones, key=lambda e: e["ts_ms"]) if d["subagent_id"] == victim_sub
                   and d["worker_id"] == takeover["worker_id"] and d["ts_ms"] >= takeover["ts_ms"]), None)
    out["detection_s"] = _sim_s(lease_expired_at - killed_at_ms, time_scale)
    if finish is not None:
        out["recovered"] = True
        out["recovery_time_s"] = _sim_s(finish["ts_ms"] - lease_expired_at, time_scale)
        out["finish_s"] = _sim_s(finish["ts_ms"] - killed_at_ms, time_scale)
    return out
