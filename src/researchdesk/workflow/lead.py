"""The lead (docs/contracts.md section 6): `plan` and `gather`.

`plan` is the fallback the Job API uses when a request carries no plan (the experiments always send
the workload's plan, and the demo sends Claude's). `gather` runs in one background thread per job: it
waits per the job's policy, writes the brief (RD_SYNTH_MS), then sets the final status, the
completeness and `finished_at_ms` in the job hash.

Gather policies: `wait_all` waits for every subagent; `deadline_partial` also stops at the deadline
minus RD_GATHER_MARGIN_MS and keeps the subagents that have finished by then. The brief is the set of
subagents done at the moment the gather stops, so one that finishes while the brief is being written
is not in it (the simulator does the same). The final status is `contracts.final_job_status`, shared
with the simulator.

Known limit: `wait_all` has no upper bound. Healthy workers end every task by the deadline (a task fails
once its deadline has passed), but a crashed worker with RD_LEASES=off leaves its subagent running for
ever, and this thread with it. That is the experiment 4 baseline, where the job is simply never finished.
"""
from __future__ import annotations

import dataclasses
import json
import re
import time
from typing import Optional

from researchdesk import contracts as c
from researchdesk.metrics import events

MAX_SUBAGENTS = 5  # a fan-out in the range real deep-research systems use
QUERIES_PER_SUBAGENT = 3
POLL_S = 0.05  # how often the gather looks at the subagents, in real seconds

# one topic seen from several angles, so a single-topic question still fans out
ANGLES = ("overview", "methods", "evaluation")
# three different searches per subagent, so a subagent never repeats itself
_VARIANTS = ("{}", "{} survey", "{} recent advances")
_SPLIT = re.compile(r"\s*(?:[;?]|,|\band\b|\bvs\.?(?=\s)|\bversus\b)\s*", re.IGNORECASE)
_FINAL = {s.value for s in c.FINAL_JOB_STATUSES}
_DROP_REASONS = {reason.value for reason in c.DropReason}


def plan(settings: c.Settings, question: str) -> list[c.SubagentPlan]:
    """Split a question into subagent tasks: one per topic, or one topic seen from several angles.

    A fallback, not a planner: it splits on `;`, `?`, commas, "and", "vs" and "versus", gives each part
    three distinct searches, and caps the fan-out at MAX_SUBAGENTS. Deterministic.
    """
    text = " ".join(question.split())
    if not text:
        raise ValueError("question is empty")
    parts: list[str] = []
    for piece in _SPLIT.split(text):
        piece = piece.strip(" .:-")
        if piece and piece.lower() not in {p.lower() for p in parts}:
            parts.append(piece)
    if not parts:  # nothing but separators: search the text as it is
        parts = [text]
    if len(parts) == 1:
        parts = [f"{parts[0]} {angle}" for angle in ANGLES]
    return [c.SubagentPlan(i, [variant.format(part) for variant in _VARIANTS])
            for i, part in enumerate(parts[:MAX_SUBAGENTS])]


def _subagents(r, job_id: str, n: int) -> list[dict]:
    return [r.hgetall(c.subagent_key(job_id, i)) for i in range(n)]


def _reason(sub: dict) -> Optional[str]:
    """Why a subagent is not in the brief: its drop reason, or None if it was still queued or running."""
    if sub.get("status") != c.TaskStatus.FAILED.value:
        return None
    reason = sub.get("reason")
    return reason if reason in _DROP_REASONS else c.DropReason.PROVIDER_ERROR.value  # an old runner records none


def job_view(settings: c.Settings, job_id: str) -> c.JobView:
    """The job as GET /jobs/{job_id} shows it, built from the job hash, the subagent hashes and the checkpoints."""
    r = events.client(settings)
    job = r.hgetall(c.job_key(job_id))
    if not job or "n_subagents" not in job:
        raise KeyError(job_id)
    views = []
    for i in range(int(job["n_subagents"])):
        sub = r.hgetall(c.subagent_key(job_id, i))
        if not sub:
            continue
        steps = int(sub["steps_done"])
        papers = []
        for step in range(steps):
            checkpoint = r.get(c.checkpoint_key(job_id, i, step))
            papers.append(json.loads(checkpoint)["paper_ids"] if checkpoint else [])
        views.append(c.SubagentView(i, sub["status"], steps, int(sub["k"]), papers, int(sub.get("stale_steps", 0))))
    finished = job.get("finished_at_ms")
    return c.JobView(job_id, job["status"], float(job["completeness"]), int(job["n_subagents"]), views,
                     int(job["created_at_ms"]), int(finished) if finished else None)


def gather(settings: c.Settings, job_id: str, poll_s: float = POLL_S) -> c.JobView:
    """Wait per the job's gather policy, write the brief, set the final status. Returns the final JobView."""
    r = events.client(settings)
    job = r.hgetall(c.job_key(job_id))
    if not job or "n_subagents" not in job:
        raise KeyError(job_id)
    if job["status"] in _FINAL:  # already finished (gather called twice): change nothing
        return job_view(settings, job_id)
    n, deadline_at = int(job["n_subagents"]), int(job["deadline_at_ms"])
    stop_at = deadline_at - int(c.to_real_ms(settings.gather_margin_ms, settings.time_scale))
    partial = job["gather"] == c.GatherPolicy.DEADLINE_PARTIAL.value
    marked_running = False

    while True:
        subs = _subagents(r, job_id, n)
        if not marked_running and any(s.get("status") not in (None, c.TaskStatus.QUEUED.value) for s in subs):
            if r.hget(c.job_key(job_id), "status") == c.JobStatus.ADMITTED.value:
                r.hset(c.job_key(job_id), "status", c.JobStatus.RUNNING.value)
            marked_running = True
        terminal = sum(s.get("status") in (c.TaskStatus.DONE.value, c.TaskStatus.FAILED.value) for s in subs)
        if terminal == n or (partial and events.now_ms(settings) >= stop_at):
            break
        time.sleep(poll_s)

    # The gather stops here. The brief is whoever is done at this moment.
    done = sum(s.get("status") == c.TaskStatus.DONE.value for s in subs)
    failed = sum(s.get("status") == c.TaskStatus.FAILED.value for s in subs)
    reasons = [_reason(s) for s in subs if s.get("status") != c.TaskStatus.DONE.value]
    completeness = done / n
    ctx = _Ctx(settings, job)
    ctx.emit(c.EventName.JOB_GATHERED.value, job_id, policy=job["gather"], completeness=completeness)

    time.sleep(c.to_real_ms(settings.synth_ms, settings.time_scale) / 1000)  # writing the brief
    now = events.now_ms(settings)
    status = c.final_job_status(done, reasons, now <= deadline_at)
    r.hset(c.job_key(job_id), mapping={
        "status": status, "done": done, "failed": failed, "completeness": completeness, "finished_at_ms": now})
    ctx.emit(c.EventName.JOB_FINISHED.value, job_id, status=status, completeness=completeness,
             latency_ms=c.to_sim_ms(now - int(job["created_at_ms"]), settings.time_scale))
    events.count(dataclasses.replace(settings, run_id=job["run_id"]), "rd_jobs_total", {"status": status})
    return job_view(settings, job_id)


class _Ctx:
    """Events of one job: the job's own run id, client and user, not the process's."""

    def __init__(self, settings: c.Settings, job: dict):
        self.settings, self.job = settings, job

    def emit(self, name: str, job_id: str, **fields) -> None:
        events.emit(self.settings, c.EventRecord(
            ts_ms=events.now_ms(self.settings), run_id=self.job["run_id"], client=self.job["client"], service="lead",
            event=name, trace_id=job_id, job_id=job_id, user=self.job["user"], fields=fields))
