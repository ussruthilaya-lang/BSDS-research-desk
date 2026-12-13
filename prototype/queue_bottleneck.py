"""Which queue binds when jobs have several subagents? (The TA's second point, plan item "bottleneck test".)

4 workers, jobs of N = 1, 3 and 5 subagents with k = 3 searches, no reuse, no admission, mostly unique searches,
120 s deadline, the contract default gather. For each N the arrival rate is 0.5, 1.0 and 1.5 times the provider
ceiling for that N (20 calls a minute / (N * k) jobs a minute), 3 seeds. Both queues are recorded:

  max_gateway_queue   the most calls waiting at the gateway
  max_tasks_waiting   the most subagent tasks waiting for a free worker slot (the gateway cannot see these)

and the share of provider calls that ended in no on-time brief (`wasted_share`).

Writes results/prototype/bottleneck_2026-12-13.csv (not a contract section 12 file: it has the two queue columns).

    python prototype/queue_bottleneck.py
"""
import csv
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from system import run_jobs  # noqa: E402

WORKERS = 4
FAN_OUT = (1, 3, 5)
LOADS = (0.5, 1.0, 1.5)  # times the provider's no-reuse ceiling
K = 3
SEEDS = (0, 1, 2)
DURATION_S = 1800
COLUMNS = ("setting", "seed", "briefs_per_min", "complete_briefs_per_min", "upstream_calls", "wasted_calls",
           "wasted_share", "max_gateway_queue", "max_tasks_waiting", "violations")
OUT = Path(__file__).resolve().parents[1] / "results" / "prototype" / "bottleneck_2026-12-13.csv"


def settings():
    """Every (label, run_jobs parameters) in the grid."""
    for n in FAN_OUT:
        for load in LOADS:
            rate = round(20 / (n * K) * load, 4)
            params = dict(workers=WORKERS, rate_per_min=rate, n_subagents=n, k=K, cluster_size=30, pool_size=5000,
                          skew=0.0, duration_s=DURATION_S, reuse_mode="none", admission="off")
            yield f"N={n},load={load:g},rate={rate:g}", params


def _row(label: str, seed: int, result: dict) -> dict:
    calls = result["upstream_calls"]
    return {"setting": label, "seed": seed, "briefs_per_min": result["briefs_per_min"],
            "complete_briefs_per_min": result["complete_briefs_per_min"], "upstream_calls": calls,
            "wasted_calls": result["wasted_calls"], "wasted_share": result["wasted_calls"] / calls if calls else 0.0,
            "max_gateway_queue": result["max_queue_depth"], "max_tasks_waiting": result["max_pending"],
            "violations": result["violations"]}


def run_one(n: int, load: float, seed: int, duration_s: int = DURATION_S) -> dict:
    label, params = next((lab, p) for lab, p in settings() if p["n_subagents"] == n and f"load={load:g}," in lab)
    params = dict(params, duration_s=duration_s)
    return _row(label, seed, run_jobs(seed=seed, **params))


def build_rows(seeds=SEEDS) -> list[dict]:
    return [_row(label, seed, run_jobs(seed=seed, **params)) for label, params in settings() for seed in seeds]


def write_rows(path, rows) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()})


def main() -> None:
    rows = build_rows()
    write_rows(OUT, rows)
    print(f"{'setting':<28}{'briefs/min':>11}{'wasted':>8}{'gw queue':>10}{'tasks waiting':>15}   (median of 3 seeds)")
    for label, _ in settings():
        mine = [r for r in rows if r["setting"] == label]
        med = lambda col: statistics.median(r[col] for r in mine)
        print(f"{label:<28}{med('complete_briefs_per_min'):>11.2f}{med('wasted_share'):>8.2f}"
              f"{med('max_gateway_queue'):>10.0f}{med('max_tasks_waiting'):>15.0f}")
    print(f"\nwrote {OUT}  ({len(rows)} rows)")


if __name__ == "__main__":
    main()
