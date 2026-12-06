"""Task leases (docs/contracts.md section 8, task T7): `claim`, `heartbeat` and `ack`.

Workers read `rd:tasks` as consumers `worker_id` in the group `workers`. A task stays in the group's pending list
until it is acknowledged, which happens only when the subagent is done. If a worker dies, its entry stays pending
under its name. With `RD_LEASES=on` another worker may take it over; with `off` nothing is ever taken over, so the
dead worker's subagent never finishes (the baseline of experiment 4).

**Liveness comes from the heartbeat key, not from how long the entry has been idle.** A healthy subagent is idle on
the stream for its whole run, which can be longer than the lease, so `XAUTOCLAIM` (which claims anything idle long
enough) would steal live work. Instead `claim` lists the pending entries that have been idle for at least the lease,
checks each owner's `rd:hb:{worker_id}` key, and claims one entry with `XCLAIM` only if that key has expired. `XCLAIM`
takes the idle time as a condition and resets it on success, so two workers racing for one entry cannot both win. The
idle condition also keeps a task that was delivered a moment ago, whose owner has not had time to heartbeat yet, from
being taken.

The attempt is the entry's delivery count minus one: a new task is attempt 0, and every takeover adds one. A
takeover emits `task.lease_expired` and `task.reclaimed` and counts `rd_lease_expiries_total`. The contract names no
event for a takeover that turns out to be false (the old owner was only slow), so false takeovers are counted from
the events afterwards: the old worker's `task.step_done` after the `task.reclaimed`.

The worker loop heartbeats from a thread of its own (`worker.process_one`), so a long gateway wait does not stop it.
"""
from __future__ import annotations

import dataclasses
from typing import Optional

import redis

from researchdesk import contracts as c
from researchdesk.metrics import events

PENDING_BATCH = 100  # how many stale pending entries one claim looks at


def _lease_px(settings: c.Settings) -> int:
    """The lease in real milliseconds (RD_LEASE_MS is simulated time)."""
    return max(int(c.to_real_ms(settings.lease_ms, settings.time_scale)), 1)


def _ensure_group(r: redis.Redis) -> None:
    try:
        r.xgroup_create(c.TASK_STREAM, c.TASK_GROUP, id="0", mkstream=True)
    except redis.ResponseError as err:
        if "BUSYGROUP" not in str(err):
            raise


def heartbeat(settings: c.Settings, worker_id: str, entry_id: str) -> None:
    """Keep the lease: write `rd:hb:{worker_id}`, which lives for RD_LEASE_MS."""
    events.client(settings).set(c.heartbeat_key(worker_id), entry_id, px=_lease_px(settings))


def ack(settings: c.Settings, entry_id: str) -> None:
    """The subagent is done: take the entry off the pending list."""
    events.client(settings).xack(c.TASK_STREAM, c.TASK_GROUP, entry_id)


def claim(settings: c.Settings, worker_id: str) -> Optional[tuple[str, dict]]:
    """The next task: an orphan to take over (leases on) before a new one. Returns (entry id, fields) or None."""
    r = events.client(settings)
    _ensure_group(r)
    if settings.leases:
        taken = _take_over(settings, r, worker_id)
        if taken is not None:
            return taken
    got = r.xreadgroup(c.TASK_GROUP, worker_id, {c.TASK_STREAM: ">"}, count=1)
    if not got:
        return None
    entry_id, fields = got[0][1][0]
    return entry_id, dict(fields, attempt="0")


def _take_over(settings: c.Settings, r: redis.Redis, worker_id: str) -> Optional[tuple[str, dict]]:
    lease_px = _lease_px(settings)
    stale = r.xpending_range(c.TASK_STREAM, c.TASK_GROUP, "-", "+", PENDING_BATCH, idle=lease_px)
    for entry in stale:
        if entry["time_since_delivered"] < lease_px:
            continue
        owner = entry["consumer"]
        if r.exists(c.heartbeat_key(owner)):
            continue  # the owner is alive, however long this entry has been idle
        claimed = r.xclaim(c.TASK_STREAM, c.TASK_GROUP, worker_id, min_idle_time=lease_px,
                           message_ids=[entry["message_id"]])
        if not claimed or not claimed[0][1]:
            continue  # another worker got there first (the claim reset the idle time), or the entry is gone
        entry_id, fields = claimed[0]
        attempt = r.xpending_range(c.TASK_STREAM, c.TASK_GROUP, entry_id, entry_id, 1)[0]["times_delivered"] - 1
        task = dict(fields, attempt=str(attempt))
        _announce(settings, worker_id, owner, entry["time_since_delivered"], task)
        return entry_id, task
    return None


def _resume_step(settings: c.Settings, task: dict) -> int:
    job_id, sub = task["job_id"], int(task["subagent_id"])
    try:
        from researchdesk.workflow.runner import resume_step  # imported here: the runner does not need leases
    except ImportError:  # the runner is not built yet: count the checkpoints here
        r, step = events.client(settings), 0
        while r.exists(c.checkpoint_key(job_id, sub, step)):
            step += 1
        return step
    return resume_step(settings, job_id, sub)


def _announce(settings: c.Settings, worker_id: str, owner: str, idle_real_ms: int, task: dict) -> None:
    run_id = task.get("run_id", settings.run_id)

    def emit(name: str, who: str, **fields) -> None:
        events.emit(settings, c.EventRecord(
            ts_ms=events.now_ms(settings), run_id=run_id, client=task.get("client", c.Client.TEST.value),
            service="lease", event=name, trace_id=task.get("trace_id", ""), job_id=task.get("job_id", ""),
            subagent_id=int(task["subagent_id"]), worker_id=who, user=task.get("user", ""), fields=fields))

    emit(c.EventName.TASK_LEASE_EXPIRED.value, owner, idle_ms=c.to_sim_ms(idle_real_ms, settings.time_scale))
    events.count(dataclasses.replace(settings, run_id=run_id), "rd_lease_expiries_total", {})
    emit(c.EventName.TASK_RECLAIMED.value, worker_id, from_worker=owner, resume_step=_resume_step(settings, task))
