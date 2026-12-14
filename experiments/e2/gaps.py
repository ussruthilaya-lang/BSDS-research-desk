"""The realized pacing gap of one run, from the gateway's `gateway.sent` events (a lead on the E2 gap).

The contract's gap is RD_PACING_MS (3 s simulated). The gateway adds a safety margin and the return hop of every
provider reply, and at RD_TIME_SCALE 0.1 one real millisecond is ten simulated ones, so the gap a run really
gets can be longer than 3 s. A simulated gap near 3.15 s reproduces the deployed call counts at the no-reuse
points (tests/test_pacing_gap_probe.py). This reads the gap the deployed stack really had, so the lead can be checked.

    python -m experiments.e2.gaps --redis redis://localhost:6379/0 --run-id base-none-seed0 --scale 0.1

`rd:events` lives in Redis until the stack is brought down, so the AWS driver calls `record` right after each
replay and appends one row to `<out>_gaps.csv`.
"""
from __future__ import annotations

import argparse
import csv
import statistics
from pathlib import Path

import redis

from researchdesk import contracts as c

COLUMNS = ["run_id", "sent", "gap_median_s", "gap_mean_s", "gap_p10_s", "gap_p90_s", "gap_min_s"]


def sent_times_ms(r: redis.Redis, run_id: str) -> list[int]:
    """Real `ts_ms` of every `gateway.sent` event of the run, in time order."""
    out = []
    for _id, fields in r.xrange(c.EVENT_STREAM):
        record = c.EventRecord.from_json(fields[c.EVENT_FIELD])
        if record.event == c.EventName.GATEWAY_SENT.value and record.run_id == run_id:
            out.append(record.ts_ms)
    return sorted(out)


def summarize(times_ms: list[int], scale: float, run_id: str = "") -> dict:
    """Gaps between consecutive sends, in simulated seconds (real seconds divided by the time scale)."""
    gaps = [(b - a) / 1000 / scale for a, b in zip(times_ms, times_ms[1:])]
    row = {"run_id": run_id, "sent": len(times_ms)}
    if not gaps:
        return {**row, **{k: "" for k in COLUMNS[2:]}}
    cuts = statistics.quantiles(gaps, n=10) if len(gaps) >= 2 else [gaps[0]] * 9
    return {**row, "gap_median_s": round(statistics.median(gaps), 3), "gap_mean_s": round(statistics.mean(gaps), 3),
            "gap_p10_s": round(cuts[0], 3), "gap_p90_s": round(cuts[-1], 3), "gap_min_s": round(min(gaps), 3)}


def gaps_path(out: Path) -> Path:
    return out.with_name(out.stem + "_gaps.csv")


def append_row(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        if new:
            writer.writeheader()
        writer.writerow(row)


def record(redis_url: str, run_id: str, scale: float, out: Path) -> dict:
    client = redis.Redis.from_url(redis_url, decode_responses=True)
    row = summarize(sent_times_ms(client, run_id), scale, run_id)
    append_row(gaps_path(out), row)
    return row


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--redis", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--scale", type=float, default=0.1)
    args = parser.parse_args(argv)
    client = redis.Redis.from_url(args.redis, decode_responses=True)
    print(summarize(sent_times_ms(client, args.run_id), args.scale, args.run_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
