"""Why are the deployed E1 wasted calls below the simulator's under the backlog rule? (task T6 gap, 2026-12-13)

Hypothesis: the two systems count a *used* call differently.

  simulator   prototype/system.py `_finalize`: a call is used when its result is in a subagent that
              is in the brief (done at the moment the gather stops).
  harness     harness/replay.py: a call is used when it has a `task.step_done` event for a job whose brief
              was on time and correct, whichever subagent made it, in the brief or not.

A job whose gather stops with 1 of 3 subagents done wrote its brief from 3 calls, and the harness still
counts the other steps its other subagents finished as used. The lower the completeness, the bigger the gap.

This script runs the simulator on the E1 backlog settings and counts wasted calls both ways, then prints
them next to the deployed medians in results/e1/e1_compose_backlog_2026-12-09.csv (and, with no admission, e1_compose_2026-12-09.csv). It counts the window
like the frozen sweep does (it does not use `drain`, which is not on main yet); the definition of "used"
is what changes between the two columns.

    python -m experiments.e1.wasted_calls_check
"""
from __future__ import annotations

import csv
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "prototype"))

import system as sim_system  # noqa: E402

# (simulator admission mode, deployed file, deployed setting label): backlog rule, then no admission
CASES = (
    ("backlog", ROOT / "results" / "e1" / "e1_compose_backlog_2026-12-09.csv", "on"),
    ("off", ROOT / "results" / "e1" / "e1_compose_2026-12-09.csv", "off"),
    ("on", ROOT / "results" / "e1" / "e1_compose_2026-12-09.csv", "on"),  # queue-depth rule, Compose
    ("on", ROOT / "results" / "e1" / "e1_aws_2026-12-09.csv", "on"),  # queue-depth rule, AWS
)
RATES = (1.5, 2.5, 6)
SEEDS = (0, 1, 2)


def one_run(rate: float, seed: int, admission: str = "backlog") -> dict:
    """One run of the E1 backlog setting; returns wasted calls under both definitions."""
    jobs: dict[int, object] = {}
    arrive = sim_system.System._arrive

    def spy(self, job):  # keep every job object, so its tasks can be read after the run
        jobs[job.id] = job
        return arrive(self, job)

    captured = {}
    build = sim_system._simulation

    def capture(*a, **kw):
        out = build(*a, **kw)
        captured["backend"], captured["system"] = out[1], out[4]
        return out

    sim_system.System._arrive, sim_system._simulation = spy, capture
    try:
        result = sim_system.run_jobs(
            workers=4, rate_per_min=rate, n_subagents=3, k=3, cluster_size=30, pool_size=5000, skew=0.0,
            duration_s=1800.0, seed=seed, reuse_mode="none", admission=admission,
        )
    finally:
        sim_system.System._arrive, sim_system._simulation = arrive, build
    backend, system = captured["backend"], captured["system"]
    good_ids = {o.qid for o in system.outcomes if o.status == "on_time" and o.correct}
    in_brief = set().union(*(o.used_calls for o in system.outcomes if o.qid in good_ids)) if good_ids else set()
    any_step = {r.call_id for jid in good_ids for t in jobs[jid].tasks for r in t.results if hasattr(r, "call_id")}
    comp = [o.completeness for o in system.outcomes if o.status in ("on_time", "late")]
    return {
        "briefs_per_min": result["briefs_per_min"], "calls": backend.calls,
        "wasted_in_brief": backend.calls - len(in_brief),       # the simulator's definition
        "wasted_any_step": backend.calls - len(any_step),       # the harness's definition
        "completeness_mean": statistics.mean(comp) if comp else float("nan"),
    }


def deployed_medians(path: Path, label: str) -> dict[float, dict]:
    rows = list(csv.DictReader(path.open()))
    out = {}
    for rate in RATES:
        sel = [r for r in rows if f"rate={rate:g}," in r["setting"] and f"admission={label}" in r["setting"]]
        out[rate] = {m: statistics.median(float(r[m]) for r in sel)
                     for m in ("wasted_calls", "upstream_calls", "completeness_mean", "briefs_per_min")}
    return out


def main() -> None:
    print("| Admission | Deployed file | Jobs a minute | Simulator: wasted (in brief) | Simulator: wasted (any step, like the harness) "
          "| Deployed: wasted | Simulator completeness | Deployed completeness |")
    print("|---|---|---|---|---|---|---|---|")
    for mode, path, label in CASES:
        dep = deployed_medians(path, label)
        for rate in RATES:
            runs = [one_run(rate, s, mode) for s in SEEDS]
            med = lambda k: statistics.median(r[k] for r in runs)  # noqa: E731
            print(f"| {mode} | {path.name} | {rate:g} | {med('wasted_in_brief'):.0f} | {med('wasted_any_step'):.0f} | "
                  f"{dep[rate]['wasted_calls']:.0f} | {med('completeness_mean'):.2f} | {dep[rate]['completeness_mean']:.2f} |")


if __name__ == "__main__":
    main()
