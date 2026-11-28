"""Figure for Experiment 3: is a partial answer on time better than a complete answer late?

Reads the frozen sweep (results/prototype/exp3_gather_2026-11-28.csv) and draws six small panels:
three metrics (rows) at two loads (columns), one line per gather policy against the provider
slowdown. The top row counts every correct on-time brief, partial ones included; the middle row only
the complete ones; the bottom row is the average share of subagents in the on-time briefs.

    pip install matplotlib        # only needed to render; loading the data needs just the stdlib
    python prototype/plot_exp3.py
"""
import argparse
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from exp3 import LOADS, OUT as DEFAULT_CSV  # noqa: E402
from plot_exp1 import AXIS, GRID, INK, INK_2, SURFACE  # noqa: E402

DEFAULT_PNG = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp3_gather_slowdown.png"
METRICS = ("briefs_per_min", "complete_briefs_per_min", "completeness_mean")
METRIC_LABELS = {
    "briefs_per_min": "On-time briefs per min\n(partial included)",
    "complete_briefs_per_min": "Complete on-time\nbriefs per min",
    "completeness_mean": "Average completeness\nof on-time briefs",
}
POLICIES = ("wait_all", "deadline_partial")
POLICY_LABELS = {"wait_all": "Wait for every subagent", "deadline_partial": "Stop at the deadline (partial)"}
POLICY_COLOURS = {"wait_all": "#2a78d6", "deadline_partial": "#eb6834"}  # blue, orange
POLICY_MARKERS = {"wait_all": "o", "deadline_partial": "s"}
POLICY_OFFSET = {"wait_all": -0.04, "deadline_partial": 0.04}
LOAD_LABELS = {"moderate": "Moderate load (1 job/min)", "heavy": "Heavy load (2 jobs/min)"}


def panels(rows: list[dict], metric: str) -> dict:
    """{load: {policy: [(slowdown, median, worst, best), ...]}}, slowdown ascending. Seeds without a
    value (NaN, for example no brief finished) are left out of that point."""
    grouped: dict = {}
    for r in rows:
        p = sweep.parse_setting(r["setting"])
        if not math.isnan(r[metric]):
            grouped.setdefault((p["load"], p["gather"], float(p["slowdown"])), []).append(r[metric])
    out: dict = {}
    for (load, policy, slowdown), values in sorted(grouped.items()):
        out.setdefault(load, {}).setdefault(policy, []).append(
            (slowdown, statistics.median(values), min(values), max(values))
        )
    return out


def render(rows: list[dict], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"]
    loads = list(LOADS)
    fig, axes = plt.subplots(len(METRICS), len(loads), figsize=(6.8, 6.4), dpi=200, facecolor=SURFACE, sharex=True,
                             sharey="row")
    for r, metric in enumerate(METRICS):
        data = panels(rows, metric)
        # one y range per row, from the data in both columns (the rows share their y axis)
        top = 1.08 if metric == "completeness_mean" else 1.12 * max(
            p[3] for by_policy in data.values() for points in by_policy.values() for p in points)
        for col, load in enumerate(loads):
            ax = axes[r][col]
            ax.set_facecolor(SURFACE)
            for policy in POLICIES:
                points = data[load][policy]
                xs = [i + POLICY_OFFSET[policy] for i in range(len(points))]
                colour = POLICY_COLOURS[policy]
                ax.fill_between(xs, [p[2] for p in points], [p[3] for p in points], color=colour, alpha=0.12, lw=0,
                                zorder=2)
                ax.plot(xs, [p[1] for p in points], color=colour, lw=2, solid_capstyle="round",
                        marker=POLICY_MARKERS[policy], ms=6, mfc=colour, mec=SURFACE, mew=1.5, zorder=3)
            ax.set_xlim(-0.35, 2.35)
            ax.set_xticks(range(3))
            ax.set_xticklabels([f"{p[0]:g}x" for p in data[load]["wait_all"]])
            ax.set_ylim(0, top)
            ax.tick_params(colors="#898781", labelsize=7.5, length=0, pad=4)
            ax.grid(axis="y", color=GRID, lw=1.0, zorder=0)
            ax.set_axisbelow(True)
            for side in ("top", "right", "left"):
                ax.spines[side].set_visible(False)
            ax.spines["bottom"].set_color(AXIS)
            if r == 0:
                ax.set_title(LOAD_LABELS[load], fontsize=8, color=INK_2, pad=6)
            if col == 0:
                ax.set_ylabel(METRIC_LABELS[metric], fontsize=7.5, color=INK_2, labelpad=6)
            if r == len(METRICS) - 1:
                ax.set_xlabel("Provider slowdown", fontsize=7.5, color=INK_2, labelpad=4)

    handles = [Line2D([0], [0], color=POLICY_COLOURS[p], lw=2, marker=POLICY_MARKERS[p], ms=6, mfc=POLICY_COLOURS[p],
                      mec=SURFACE, label=POLICY_LABELS[p]) for p in POLICIES]
    legend = fig.legend(handles=handles, loc="lower center", ncol=2, frameon=False, fontsize=8, handlelength=2.2)
    for text in legend.get_texts():
        text.set_color(INK_2)
    fig.text(0.01, 0.985, "Stopping at the deadline finishes more briefs on time, but no more complete ones", fontsize=10,
             fontweight="semibold", color=INK, ha="left", va="top")
    fig.text(0.01, 0.951, "4 subagents x 3 searches per job, no reuse · median of 3 seeds, band = best and worst seed",
             fontsize=7, color=INK_2, ha="left", va="top")
    fig.subplots_adjust(left=0.15, right=0.985, bottom=0.11, top=0.89, wspace=0.08, hspace=0.2)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--out", type=Path, default=DEFAULT_PNG)
    args = parser.parse_args(argv)
    render(sweep.read_rows(args.csv), args.out)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
