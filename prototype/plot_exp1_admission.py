"""Figure for Experiment 1, admission half: on-time briefs and wasted provider calls against the arrival
rate, one column per worker count, one line per admission setting.

Reads the frozen sweep (results/prototype/exp1_admission_2026-12-09.csv).

    pip install matplotlib        # only needed to render; loading the data needs just the stdlib
    python prototype/plot_exp1_admission.py
"""
import argparse
import math
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import sweep  # noqa: E402
from exp1_admission import ADMISSION, CEILING_JOBS_PER_MIN, OUT as DEFAULT_CSV, WORKERS  # noqa: E402
from plot_exp1 import AXIS, GRID, INK, INK_2, SURFACE  # noqa: E402

DEFAULT_PNG = Path(__file__).resolve().parents[1] / "results" / "prototype" / "exp1_admission_2026-12-09.png"
METRICS = ("briefs_per_min", "wasted_calls")
METRIC_LABELS = {"briefs_per_min": "Correct on-time briefs per min", "wasted_calls": "Provider calls wasted\n(30 min)"}
LABELS = {"off": "No admission control", "on": "Contract estimate (gateway queue depth)",
          "backlog": "Backlog estimate (calls admitted jobs still owe)"}
COLOURS = {"off": "#2a78d6", "on": INK_2, "backlog": "#eb6834"}  # blue, grey, orange
STYLES = {"off": dict(lw=2, ls="-", ms=6, marker="o"), "on": dict(lw=1.2, ls=(0, (2, 2)), ms=3, marker="o"),
          "backlog": dict(lw=2, ls="-", ms=6, marker="s")}


def panels(rows: list[dict], metric: str) -> dict:
    """{workers: {admission: [(rate, median, worst, best), ...]}}, rate ascending."""
    grouped: dict = {}
    for r in rows:
        p = sweep.parse_setting(r["setting"])
        if not math.isnan(r[metric]):
            grouped.setdefault((int(p["workers"]), p["admission"], float(p["rate"])), []).append(r[metric])
    out: dict = {}
    for (workers, mode, rate), values in sorted(grouped.items()):
        out.setdefault(workers, {}).setdefault(mode, []).append((rate, statistics.median(values), min(values), max(values)))
    return out


def render(rows: list[dict], out: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    plt.rcParams["font.family"] = "sans-serif"
    plt.rcParams["font.sans-serif"] = ["Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans"]
    fig, axes = plt.subplots(len(METRICS), len(WORKERS), figsize=(7.4, 5.6), dpi=200, facecolor=SURFACE, sharex=True,
                             sharey="row")
    for r, metric in enumerate(METRICS):
        data = panels(rows, metric)
        top = 1.12 * max(p[3] for by_mode in data.values() for points in by_mode.values() for p in points)
        for col, workers in enumerate(WORKERS):
            ax = axes[r][col]
            ax.set_facecolor(SURFACE)
            for mode in ADMISSION:
                points = data[workers][mode]
                colour = COLOURS[mode]
                xs = [p[0] for p in points]
                if mode != "on":
                    ax.fill_between(xs, [p[2] for p in points], [p[3] for p in points], color=colour, alpha=0.12, lw=0,
                                    zorder=2)
                style = STYLES[mode]
                ax.plot(xs, [p[1] for p in points], color=colour, lw=style["lw"], ls=style["ls"], marker=style["marker"],
                        ms=style["ms"], mfc=colour, mec=SURFACE, mew=1.2, zorder=4 if mode == "on" else 3)
            if metric == "briefs_per_min":
                ax.axvline(CEILING_JOBS_PER_MIN, color=AXIS, lw=1, zorder=1)
                if col == 0:
                    ax.text(CEILING_JOBS_PER_MIN + 0.08, top * 0.97, "provider\nceiling", fontsize=6.5, color=INK_2,
                            va="top")
            ax.set_ylim(0, top)
            ax.tick_params(colors="#898781", labelsize=7.5, length=0, pad=4)
            ax.grid(axis="y", color=GRID, lw=1.0, zorder=0)
            ax.set_axisbelow(True)
            for side in ("top", "right", "left"):
                ax.spines[side].set_visible(False)
            ax.spines["bottom"].set_color(AXIS)
            if r == 0:
                ax.set_title(f"{workers} worker{'s' if workers > 1 else ''}", fontsize=8, color=INK_2, pad=6)
            if col == 0:
                ax.set_ylabel(METRIC_LABELS[metric], fontsize=7.5, color=INK_2, labelpad=6)
            if r == len(METRICS) - 1:
                ax.set_xlabel("Arrivals (jobs per min)", fontsize=7.5, color=INK_2, labelpad=4)

    handles = [Line2D([0], [0], color=COLOURS[m], lw=STYLES[m]["lw"], ls=STYLES[m]["ls"], marker=STYLES[m]["marker"],
                      ms=STYLES[m]["ms"], mfc=COLOURS[m], mec=SURFACE, label=LABELS[m]) for m in ADMISSION]
    legend = fig.legend(handles=handles, loc="lower center", ncol=3, frameon=False, fontsize=7, handlelength=2.2)
    for text in legend.get_texts():
        text.set_color(INK_2)
    fig.text(0.01, 0.985, "Counting what admitted jobs still owe holds throughput up past the ceiling", fontsize=10,
             fontweight="semibold", color=INK, ha="left", va="top")
    fig.text(0.01, 0.951, "3 subagents x 3 searches per job, no reuse, 120 s deadline · median of 3 seeds, band = best and "
             "worst seed · the contract estimate never rejects a job, so it sits on the baseline",
             fontsize=6.5, color=INK_2, ha="left", va="top")
    fig.subplots_adjust(left=0.12, right=0.985, bottom=0.12, top=0.89, wspace=0.08, hspace=0.2)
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
