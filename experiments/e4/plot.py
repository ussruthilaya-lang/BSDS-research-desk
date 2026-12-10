"""E4 figure and summary table from the driver's CSV.

    python -m experiments.e4.plot results/e4/e4_compose.csv results/e4/e4_compose.png

Left: seconds (simulated) from the kill to the lease expiring (detection) and to the subagent finishing, against
lease length. Middle: duplicate provider calls. Right: false takeovers. Each dot is one seed; the line joins the
medians. The leases-off runs have no lease length: the caption counts how many of them finished (the point of the
baseline is that they do not).
"""
from __future__ import annotations

import csv
import math
import statistics
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402


def _num(x: str) -> float:
    return float(x) if x not in ("", None) else math.nan


def load(path: Path) -> list[dict]:
    return list(csv.DictReader(path.open()))


def summarize(rows: list[dict]) -> list[dict]:
    """One line per (leases, lease_ms): how many runs, how many finished, and the medians over the seeds."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["leases"], r["lease_ms"]), []).append(r)

    def med(rs, col):
        vals = [_num(r[col]) for r in rs if not math.isnan(_num(r[col]))]
        return statistics.median(vals) if vals else math.nan

    out = []
    for (leases, lease_ms), rs in sorted(groups.items(), key=lambda kv: (kv[0][0], _num(kv[0][1]))):
        out.append({"leases": leases, "lease_ms": lease_ms, "runs": len(rs),
                    "recovered": sum(r["recovered"] == "True" for r in rs),
                    "detection_s": med(rs, "detection_s"), "recovery_time_s": med(rs, "recovery_time_s"),
                    "finish_s": med(rs, "finish_s"), "duplicate_calls": med(rs, "duplicate_calls"),
                    "false_takeovers": med(rs, "false_takeovers"),
                    "violations": sum(int(r["violations"]) for r in rs)})
    return out


def draw(rows: list[dict], out: Path) -> None:
    on = [r for r in rows if r["leases"] == "on"]
    off = [r for r in rows if r["leases"] == "off"]
    lengths = sorted({int(r["lease_ms"]) for r in on})
    fig, axes = plt.subplots(1, 3, figsize=(13, 4))

    def panel(ax, col, title, ylabel, color, label=None):
        for length in lengths:
            ys = [_num(r[col]) for r in on if int(r["lease_ms"]) == length]
            ax.scatter([length / 1000] * len(ys), ys, color=color, alpha=0.5, s=18)
        med = [statistics.median([_num(r[col]) for r in on if int(r["lease_ms"]) == length
                                  and not math.isnan(_num(r[col]))] or [math.nan]) for length in lengths]
        ax.plot([x / 1000 for x in lengths], med, color=color, label=label)
        ax.set_title(title)
        ax.set_xlabel("lease length (simulated s)")
        ax.set_ylabel(ylabel)
        ax.set_xticks([x / 1000 for x in lengths])
        if col in ("duplicate_calls", "false_takeovers"):  # counts: a flat zero must not get a +-0.04 axis
            top = max([_num(r[col]) for r in on if not math.isnan(_num(r[col]))] + [1])
            ax.set_ylim(-0.25, top + 0.5)
            ax.set_yticks(range(0, int(top) + 1))

    panel(axes[0], "detection_s", "Time to notice a dead worker", "seconds after the kill (simulated)", "tab:orange",
          "kill to lease expired")
    panel(axes[0], "finish_s", "Time to notice a dead worker", "seconds after the kill (simulated)", "tab:blue",
          "kill to subagent done")
    axes[0].legend()
    panel(axes[1], "duplicate_calls", "Duplicate provider calls", "calls beyond the subagent's k steps", "tab:red")
    panel(axes[2], "false_takeovers", "False takeovers", "takeovers of a live worker", "tab:purple")
    off_done = sum(r["recovered"] == "True" for r in off)
    fig.suptitle(f"E4, leases on: crash recovery against lease length.  Leases off: {off_done} of {len(off)} runs "
                 f"finished the killed subagent", fontsize=10)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=140)
    plt.close(fig)


def main() -> None:
    src, dest = Path(sys.argv[1]), Path(sys.argv[2])
    rows = load(src)
    for line in summarize(rows):
        print(line)
    draw(rows, dest)


if __name__ == "__main__":
    main()
