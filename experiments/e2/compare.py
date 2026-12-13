"""Simulator against deployed for the Experiment 2 points (task S9).

    python experiments/e2/compare.py --deployed results/deployed/e2_compose.csv [--strict]

Joins the simulator's rows (harness-style counting, results/prototype/e2_points_sim_drain_*.csv) with the
deployed rows (what harness/replay.py wrote) by setting label, takes the median over seeds, and prints
a table with the percentage difference per point: (deployed - simulator) / simulator. A point more than
15% off (the proposed tolerance, docs/contracts.md section 12) needs a MEASURED cause in the report; the
diagnosis below ranks the columns by how far deployed is from the simulator, which is where to look.
The frozen window-counting sweep sits alongside, so the edge effect (a counting convention, not a
system difference) is visible separately.
"""
from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.e2 import points  # noqa: E402  (also puts prototype/ on sys.path)
import sweep  # noqa: E402

TOLERANCE = 0.15  # proposed; the team confirms (contracts.md section 12)
ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SIM = ROOT / "results" / "prototype" / "e2_points_sim_drain_2026-11-28.csv"
DEFAULT_WINDOW = ROOT / "results" / "prototype" / "exp2_sweep_2026-11-28.csv"
# where to look when a point disagrees: the counts that explain a difference in throughput
DIAGNOSTIC_COLUMNS = (
    "upstream_calls", "cache_hits", "merged", "wasted_calls", "expired", "late", "failed", "completeness_mean",
    "p95_latency_s", "max_queue_depth", "calls_per_brief",
)


@dataclass(frozen=True)
class PointComparison:
    setting: str
    simulator: float
    deployed: float
    difference: float | None  # (deployed - simulator) / simulator; None when the simulator is 0 and deployed is not
    within: bool
    n_sim: int
    n_deployed: int
    window: float | None = None  # the same simulator runs counted by the window, when given
    edge: float | None = None  # how much window counting undercounts: (simulator - window) / simulator


@dataclass(frozen=True)
class Comparison:
    metric: str
    tolerance: float
    points: list
    pending: list  # settings the simulator has answered but the deployed system has not run yet


@dataclass(frozen=True)
class Diagnosis:
    column: str
    simulator: float
    deployed: float
    difference: float | None


def _median(rows: list[dict], metric: str) -> dict:
    return sweep.median_by(rows, lambda r: r["setting"], metric)


def _count(rows: list[dict]) -> dict:
    counts: dict = {}
    for r in rows:
        counts[r["setting"]] = counts.get(r["setting"], 0) + 1
    return counts


def _relative(simulator: float, deployed: float) -> float | None:
    if simulator == 0:
        return 0.0 if deployed == 0 else None
    return (deployed - simulator) / simulator


def compare(sim_rows: list[dict], deployed_rows: list[dict], metric: str = "briefs_per_min",
            tolerance: float = TOLERANCE, window_rows: list[dict] | None = None) -> Comparison:
    sim, deployed = _median(sim_rows, metric), _median(deployed_rows, metric)
    unknown = sorted(set(deployed) - set(sim))
    if unknown:
        raise ValueError(f"no simulator result for: {', '.join(unknown)}")
    window = _median(window_rows, metric) if window_rows else {}
    n_sim, n_dep = _count(sim_rows), _count(deployed_rows)
    out = []
    for setting in sim:
        if setting not in deployed:
            continue
        diff = _relative(sim[setting], deployed[setting])
        w = window.get(setting)
        edge = _relative(sim[setting], w) if w is not None and sim[setting] else None
        out.append(PointComparison(
            setting, sim[setting], deployed[setting], diff, diff is not None and abs(diff) <= tolerance + 1e-12,
            n_sim[setting], n_dep[setting], w, None if edge is None else 0.0 - edge))
    pending = [s for s in sim if s not in deployed]
    return Comparison(metric, tolerance, out, pending)


def diagnose(sim_rows: list[dict], deployed_rows: list[dict], setting: str) -> list[Diagnosis]:
    """The diagnostic columns for one setting, the biggest relative gap first (a zero baseline sorts last)."""
    out = []
    for column in DIAGNOSTIC_COLUMNS:
        if not any(column in r for r in sim_rows) or not any(column in r for r in deployed_rows):
            continue
        s = _median([r for r in sim_rows if r["setting"] == setting], column).get(setting, math.nan)
        d = _median([r for r in deployed_rows if r["setting"] == setting], column).get(setting, math.nan)
        if math.isnan(s) or math.isnan(d):
            continue
        out.append(Diagnosis(column, s, d, _relative(s, d)))
    return sorted(out, key=lambda x: (x.difference is None, -abs(x.difference) if x.difference is not None else 0.0))


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:+.1f}%"


def markdown(result: Comparison) -> str:
    """The table for the report."""
    lines = [
        f"Metric: `{result.metric}`, median of the seeds. Difference = (deployed - simulator) / simulator.",
        "The simulator is counted like the harness: every job that arrives in the window counts, however late it finishes.",
        "",
        "| Setting | Simulator | Deployed | Difference | Within "
        f"{result.tolerance * 100:.0f}% | Seeds (sim, deployed) | Edge effect |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in result.points:
        lines.append(
            f"| {p.setting} | {p.simulator:.2f} | {p.deployed:.2f} | {_pct(p.difference)} | "
            f"{'yes' if p.within else 'NO'} | {p.n_sim}, {p.n_deployed} | {_pct(p.edge)} |")
    beyond = sum(not p.within for p in result.points)
    lines += ["", f"{beyond} of {len(result.points)} points are beyond {result.tolerance * 100:.0f}%."
              + (" Each needs a measured cause in the report." if beyond else "")]
    if result.pending:
        lines += ["", "Not yet run on the deployed system:", *[f"- {s}" for s in result.pending]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--deployed", type=Path, required=True, help="CSV written by harness/replay.py")
    parser.add_argument("--sim", type=Path, default=DEFAULT_SIM)
    parser.add_argument("--window", type=Path, default=DEFAULT_WINDOW, help="frozen window-counting sweep, for the edge effect")
    parser.add_argument("--metric", default="briefs_per_min")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE)
    parser.add_argument("--out", type=Path, help="also write the table here")
    parser.add_argument("--strict", action="store_true", help="exit 1 if any point is beyond the tolerance")
    args = parser.parse_args(argv)
    sim, deployed = sweep.read_rows(args.sim), sweep.read_rows(args.deployed)
    window = sweep.read_rows(args.window) if args.window and args.window.exists() else None
    result = compare(sim, deployed, args.metric, args.tolerance, window)
    text = markdown(result)
    for p in (q for q in result.points if not q.within):
        text += f"\nWhere to look for {p.setting} (deployed vs simulator, biggest gap first):\n"
        for d in diagnose(sim, deployed, p.setting)[:5]:
            text += f"- {d.column}: simulator {d.simulator:.2f}, deployed {d.deployed:.2f} ({_pct(d.difference)})\n"
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    return 1 if args.strict and any(not p.within for p in result.points) else 0


if __name__ == "__main__":
    sys.exit(main())
