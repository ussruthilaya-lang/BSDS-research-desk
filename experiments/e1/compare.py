"""The simulator-vs-deployed table for E1 (task M9): median briefs per minute of the same setting in both, and the
difference. A point more than 15% apart (the proposed tolerance in docs/handoff/README.md) needs a measured cause in
the report; this table only flags it.

    python -m experiments.e1.compare results/e1/e1_compose_2026-12-09.csv --out results/e1/e1_sim_vs_deployed_2026-12-09.md
"""
from __future__ import annotations

import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "prototype"))

import sweep  # noqa: E402

SIM_CSV = Path(__file__).resolve().parents[2] / "results" / "prototype" / "exp1_admission_2026-12-09.csv"
TOLERANCE = 0.15
METRICS = ("briefs_per_min", "wasted_calls", "upstream_calls")


def relabel(rows: list[dict], old: str, new: str) -> list[dict]:
    """Copies of the rows with `admission=old` in the setting replaced by `admission=new`, so that a deployed
    `admission=on` run (the backlog rule since 2026-12-10) lines up with the simulator's `admission=backlog` rows.
    Rows that already say `admission=new` are a different rule and are dropped, or the two would share a setting."""
    kept = [r for r in rows if f"admission={new}" not in r["setting"]]
    return [{**r, "setting": r["setting"].replace(f"admission={old}", f"admission={new}")} for r in kept]


def medians(rows: list[dict], metric: str) -> dict[str, float]:
    return sweep.median_by(rows, lambda r: r["setting"], metric)


def compare(sim_rows: list[dict], deployed_rows: list[dict], metric: str = "briefs_per_min") -> list[dict]:
    """One entry per setting that is in both files, ordered as in the deployed file. `diff` is (deployed - sim) / sim."""
    sim, dep = medians(sim_rows, metric), medians(deployed_rows, metric)
    out = []
    for setting in dict.fromkeys(r["setting"] for r in deployed_rows):
        if setting not in sim:
            continue
        diff = (dep[setting] - sim[setting]) / sim[setting] if sim[setting] else float("nan")
        out.append({"setting": setting, "simulator": sim[setting], "deployed": dep[setting], "diff": diff,
                    "flag": abs(diff) > TOLERANCE})
    return out


def markdown(sim_rows: list[dict], deployed_rows: list[dict]) -> str:
    lines = []
    for metric in METRICS:
        lines += [f"### {metric} (median of the seeds)", "", "| Setting | Simulator | Deployed | Difference | |", "|---|---|---|---|---|"]
        for e in compare(sim_rows, deployed_rows, metric):
            mark = f"over {TOLERANCE:.0%}" if e["flag"] else ""
            lines.append(f"| {e['setting']} | {e['simulator']:.2f} | {e['deployed']:.2f} | {e['diff']:+.0%} | {mark} |")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("deployed_csv", type=Path)
    p.add_argument("--sim-csv", type=Path, default=SIM_CSV)
    p.add_argument("--out", type=Path)
    p.add_argument("--sim-admission", help="compare the deployed `admission=on` rows with this simulator mode "
                                           "(`backlog` for the rule in the service since 2026-12-10)")
    a = p.parse_args(argv)
    sim_rows = sweep.read_rows(a.sim_csv)
    if a.sim_admission:
        sim_rows = relabel(sim_rows, a.sim_admission, "on")
    text = markdown(sim_rows, sweep.read_rows(a.deployed_csv))
    print(text)
    if a.out:
        a.out.write_text(text)


if __name__ == "__main__":
    main()
