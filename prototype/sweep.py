"""Shared helpers for the Experiment 2 and 3 sweeps: run every setting for every seed and read or
write the result as a contract section 12 CSV (one row per run, columns in contract order).

Needs researchdesk importable (pip install -e . or PYTHONPATH=src) for the column list.
"""
import csv
import math
import statistics
from pathlib import Path

from system import csv_row

TEXT_COLUMNS = ("run_id", "setting")


def run_sweep(settings, seeds, run, label: str) -> list[dict]:
    """Run `run(seed=..., **params)` for every (setting, seed); one contract row per run."""
    rows = []
    for setting, params in settings:
        for seed in seeds:
            result = run(seed=seed, **params)
            rows.append(csv_row(result, run_id=f"{label}:{setting}:seed{seed}", setting=setting, seed=seed))
    return rows


def parse_setting(text: str) -> dict[str, str]:
    """'reuse=cache,N=3' -> {'reuse': 'cache', 'N': '3'}."""
    return dict(part.split("=", 1) for part in text.split(","))


def write_rows(path, rows: list[dict]) -> None:
    """Write rows in contract column order. A value that does not exist (NaN) is left blank."""
    from researchdesk import contracts as c

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(c.HARNESS_CSV_COLUMNS))
        writer.writeheader()
        for row in rows:
            writer.writerow({
                name: "" if isinstance(value, float) and math.isnan(value)
                else round(value, 4) if isinstance(value, float) else value
                for name, value in row.items()
            })


def read_rows(path) -> list[dict]:
    """Read a CSV written by write_rows: seed is an int, other numbers are floats, blank is NaN."""
    rows = []
    with Path(path).open(newline="") as f:
        for raw in csv.DictReader(f):
            row = {}
            for name, text in raw.items():
                if name in TEXT_COLUMNS:
                    row[name] = text
                elif name == "seed":
                    row[name] = int(text)
                else:
                    row[name] = float(text) if text != "" else math.nan
            rows.append(row)
    return rows


def median_by(rows: list[dict], key, column: str) -> dict:
    """Median of `column` over the rows that share `key(row)`, ignoring NaN; NaN if none is left."""
    groups: dict = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row[column])
    return {
        k: (statistics.median(v for v in values if not math.isnan(v)) if any(not math.isnan(v) for v in values)
            else math.nan)
        for k, values in groups.items()
    }
