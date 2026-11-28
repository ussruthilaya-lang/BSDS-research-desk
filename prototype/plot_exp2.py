"""Figure for Experiment 2: how much of the offered load do the cache and merging let the system finish?

Reads the frozen sweep (results/prototype/exp2_sweep_2026-11-28.csv) and draws six small panels
(2 pools x 3 cluster sizes). Each panel has one line per reuse mode against the fan-out N. The y axis
is complete, on-time briefs per minute as a share of the OFFERED jobs per minute; because the load is
always 1.5 times the no-reuse ceiling for that N, every N shares one axis and the no-reuse ceiling is
always the same line, at 2/3.

    pip install matplotlib        # only needed to render; loading the data needs just the stdlib
    python prototype/plot_exp2.py
"""
import argparse
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from exp2_sweep import CLUSTER_SIZES, K, OUT as DEFAULT_CSV, POOLS  # noqa: E402
from plot_exp1 import AXIS, GRID, INK, INK_2, SURFACE  # noqa: E402

DEFAULT_PNG = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp2_complete_briefs.png"
LOAD_FACTOR = 1.5  # offered load as a multiple of the no-reuse ceiling (exp2_sweep.py)
MODES = ("none", "cache", "cache_merge")
MODE_LABELS = {"none": "No reuse", "cache": "Cache", "cache_merge": "Cache + merge"}
MODE_COLOURS = {"none": "#2a78d6", "cache": "#eb6834", "cache_merge": "#1baf7a"}  # blue, orange, aqua
MODE_MARKERS = {"none": "o", "cache": "s", "cache_merge": "D"}  # a second channel besides colour
MODE_OFFSET = {"none": -0.09, "cache": 0.0, "cache_merge": 0.09}  # nudged apart: cache and merge often coincide
POOL_LABELS = {"mostly_unique": "Mostly unique searches", "hot": "Hot pool (searches repeat)"}


def offered_jobs_per_min(n: int) -> float:
    return LOAD_FACTOR * 20 / (n * K)


def panels(rows: list[dict]) -> dict:
    """{(pool, cluster): {mode: [(N, median share, worst share, best share), ...]}}, N ascending."""
    grouped: dict = {}
    for r in rows:
        p = sweep.parse_setting(r["setting"])
        n = int(p["N"])
        share = r["complete_briefs_per_min"] / offered_jobs_per_min(n)
        grouped.setdefault((p["pool"], int(p["c"]), p["reuse"], n), []).append(share)
    out: dict = {}
    for (pool, cluster, mode, n), shares in sorted(grouped.items()):
        out.setdefault((pool, cluster), {}).setdefault(mode, []).append(
            (n, statistics.median(shares), min(shares), max(shares))
        )
    return out


def render(data: dict, out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"]
    pools = list(POOLS)
    # A share can go above 1 (a lucky window finishes more jobs than arrived), so leave room above it.
    top = max(1.1, 1.08 * max(p[3] for series in data.values() for points in series.values() for p in points))
    fig, axes = plt.subplots(len(pools), len(CLUSTER_SIZES), figsize=(7.4, 5.4), dpi=200, facecolor=SURFACE,
                             sharex=True, sharey=True)

    for r, pool in enumerate(pools):
        for col, cluster in enumerate(CLUSTER_SIZES):
            ax = axes[r][col]
            ax.set_facecolor(SURFACE)
            ax.axhline(1 / LOAD_FACTOR, color=INK_2, lw=1.0, zorder=1)  # no reuse can serve at most 2/3
            for mode in MODES:
                points = data[(pool, cluster)][mode]
                xs = [i + MODE_OFFSET[mode] for i in range(len(points))]
                colour = MODE_COLOURS[mode]
                ax.fill_between(xs, [p[2] for p in points], [p[3] for p in points], color=colour, alpha=0.12, lw=0,
                                zorder=2)
                ax.plot(xs, [p[1] for p in points], color=colour, lw=2, solid_capstyle="round", marker=MODE_MARKERS[mode],
                        ms=5.5, mfc=colour, mec=SURFACE, mew=1.4, zorder=3)
            ax.set_xlim(-0.45, len(data[(pool, cluster)]["none"]) - 0.55)
            ax.set_ylim(0, top)
            ax.set_xticks(range(len(data[(pool, cluster)]["none"])))
            ax.set_xticklabels([str(p[0]) for p in data[(pool, cluster)]["none"]])
            ax.set_yticks([0, 0.5, 1.0])
            ax.tick_params(colors="#898781", labelsize=7.5, length=0, pad=4)
            ax.grid(axis="y", color=GRID, lw=1.0, zorder=0)
            ax.set_axisbelow(True)
            for side in ("top", "right", "left"):
                ax.spines[side].set_visible(False)
            ax.spines["bottom"].set_color(AXIS)
            if r == 0:
                ax.set_title(f"cluster c = {cluster}", fontsize=8, color=INK_2, pad=6)
            if col == 0:
                ax.set_ylabel(POOL_LABELS[pool], fontsize=8, color=INK_2, labelpad=6)
            if r == len(pools) - 1:
                ax.set_xlabel("Subagents per job (N)", fontsize=7.5, color=INK_2, labelpad=4)
    # In the hot-pool row the area just above the line is empty, so the label does not touch a series.
    axes[-1][0].text(-0.4, 1 / LOAD_FACTOR + 0.03, "No-reuse ceiling (2/3 of offered jobs)", fontsize=6.5, color=INK_2,
                     ha="left", va="bottom")

    handles = [Line2D([0], [0], color=MODE_COLOURS[m], lw=2, marker=MODE_MARKERS[m], ms=5.5, mfc=MODE_COLOURS[m],
                      mec=SURFACE, label=MODE_LABELS[m]) for m in MODES]
    legend = fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False, fontsize=8, handlelength=2.2)
    for text in legend.get_texts():
        text.set_color(INK_2)
    fig.text(0.01, 0.985, "Reuse can finish jobs the provider budget alone cannot, but only when searches overlap",
             fontsize=10, fontweight="semibold", color=INK, ha="left", va="top")
    fig.text(0.01, 0.945, "Complete, on-time briefs as a share of offered jobs · load = 1.5x the no-reuse ceiling · "
             "16 worker slots · median of 3 seeds, band = best and worst seed", fontsize=7, color=INK_2, ha="left",
             va="top")
    fig.subplots_adjust(left=0.13, right=0.985, bottom=0.15, top=0.86, wspace=0.08, hspace=0.18)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--out", type=Path, default=DEFAULT_PNG)
    args = parser.parse_args(argv)
    render(panels(sweep.read_rows(args.csv)), args.out)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
