"""One summary figure for the experiments report, drawn only from frozen CSVs in results/.

    .venv/Scripts/python.exe docs/final-report/make_figure.py     writes docs/final-report/fig_summary.png
"""
from __future__ import annotations

import csv
import statistics as st
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[2]
R = ROOT / "results"
BLUE, ORANGE, GREEN, GREY = "#2b6fd6", "#e8602c", "#14a37f", "#666666"


def rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def med(rs, key, col):
    g = defaultdict(list)
    for r in rs:
        g[key(r)].append(float(r[col]))
    return {k: st.median(v) for k, v in g.items()}


plt.rcParams.update({"font.size": 7.5, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titlesize": 8, "axes.titleweight": "bold", "legend.frameon": False})
fig, ax = plt.subplots(1, 4, figsize=(7.3, 2.45))

# (a) E1: 4 workers, simulator lines, deployed (Compose) points
e1 = [r for r in rows(R / "prototype/exp1_admission_2026-12-09.csv") if r["setting"].startswith("workers=4,")]
for mode, color, label in (("off", BLUE, "no admission"), ("backlog", ORANGE, "backlog rule")):
    m = med([r for r in e1 if r["setting"].endswith("admission=" + mode)],
            lambda r: float(r["setting"].split("rate=")[1].split(",")[0]), "briefs_per_min")
    xs = sorted(m)
    ax[0].plot(xs, [m[x] for x in xs], color=color, lw=1.4, label=label + " (sim)")
ax[0].set_title("E1  admission, 4 workers")
ax[0].set_xlabel("jobs per minute"); ax[0].set_ylabel("on-time briefs / min")
ax[0].axvline(20 / 9, color=GREY, lw=0.7, ls=":")
ax[0].text(20 / 9 + 0.1, 0.12, "provider ceiling", color=GREY, fontsize=6)
ax[0].set_ylim(0, 2.9); ax[0].set_xticks([1, 2, 4, 6])
ax[0].legend(fontsize=6, loc="upper left")

# (b) E2: N = 3, share of offered jobs
e2 = rows(R / "prototype/exp2_sweep_2026-11-28.csv")
offered = 1.5 * 20 / 9
cells = [("mostly_unique", 3), ("mostly_unique", 9), ("mostly_unique", 30), ("hot", 9)]
width = 0.26
for i, (mode, color, label) in enumerate((("none", BLUE, "none"), ("cache", ORANGE, "cache"), ("cache_merge", GREEN, "cache+merge"))):
    vals = []
    for pool, c in cells:
        key = f"reuse={mode},N=3,c={c},pool={pool}"
        vals.append(st.median([float(r["complete_briefs_per_min"]) for r in e2 if r["setting"] == key]) / offered)
    ax[1].bar([x + (i - 1) * width for x in range(len(cells))], vals, width, color=color, label=label)
ax[1].set_xticks(range(len(cells)))
ax[1].set_xticklabels(["unique\nc3", "unique\nc9", "unique\nc30", "hot\nc9"], fontsize=6)
ax[1].axhline(2 / 3, color=GREY, lw=0.8, ls=":", label="no-reuse limit")
ax[1].set_ylim(0, 1.45)
ax[1].set_title("E2  reuse, N = 3"); ax[1].set_ylabel("share of offered jobs finished")
ax[1].legend(fontsize=5.5, loc="upper center", ncol=2, columnspacing=0.8, handlelength=1.2)

# (c) E3: on-time briefs per minute, heavy load
e3 = rows(R / "prototype/exp3_gather_2026-11-28.csv")
for pol, color, label in (("wait_all", BLUE, "wait_all"), ("deadline_partial", ORANGE, "deadline_partial")):
    m = med([r for r in e3 if f"gather={pol}," in r["setting"] and "load=heavy" in r["setting"]],
            lambda r: int(r["setting"].split("slowdown=")[1].split(",")[0]), "briefs_per_min")
    ax[2].plot(sorted(m), [m[x] for x in sorted(m)], marker="o", ms=3, color=color, lw=1.4, label=label)
ax[2].set_xticks([1, 2, 5]); ax[2].set_title("E3  gather, heavy load")
ax[2].set_xlabel("provider slowdown (x)"); ax[2].set_ylabel("on-time briefs / min")
ax[2].set_ylim(0, 1.2)
ax[2].legend(fontsize=6, loc="lower left")

# (d) E4: real speed, median of 3 seeds
e4 = [r for r in rows(R / "e4/e4_realspeed_2026-12-09.csv") if r["leases"] == "on"]
lease = sorted({int(r["lease_ms"]) // 1000 for r in e4})
det = [st.median([float(r["detection_s"]) for r in e4 if int(r["lease_ms"]) // 1000 == l]) for l in lease]
fin = [st.median([float(r["finish_s"]) for r in e4 if int(r["lease_ms"]) // 1000 == l]) for l in lease]
ax[3].plot(lease, fin, marker="o", ms=3, color=ORANGE, lw=1.4, label="kill to done")
ax[3].plot(lease, det, marker="s", ms=3, color=BLUE, lw=1.4, label="detection")
ax[3].plot(lease, [f - d for f, d in zip(fin, det)], marker="^", ms=3, color=GREEN, lw=1.4, label="recovery time")
ax[3].set_xticks(lease); ax[3].set_ylim(0, 66)
ax[3].set_title("E4  lease length"); ax[3].set_xlabel("lease (s)"); ax[3].set_ylabel("seconds after the kill")
ax[3].legend(fontsize=6, loc="upper left")

fig.tight_layout(pad=0.6, w_pad=0.8)
out = Path(__file__).with_name("fig_summary.png")
fig.savefig(out, dpi=230)
print("wrote", out)
