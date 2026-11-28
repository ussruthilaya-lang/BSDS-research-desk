"""Write the replay-harness workload file for every Experiment 2 point and seed.

    python experiments/e2/make_workloads.py            # writes experiments/e2/workloads/<point>-seed<n>.json

The files are generated, not committed: they are deterministic and the same for every reuse mode.
Needs researchdesk importable (pip install -e .).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from experiments.e2 import points  # noqa: E402

DEFAULT_DIR = Path(__file__).resolve().parent / "workloads"


def write_all(out_dir: Path = DEFAULT_DIR) -> list[Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name in points.POINTS:
        for seed in points.SEEDS:
            path = out_dir / f"{name}-seed{seed}.json"
            path.write_text(points.workload_json(name, seed))
            written.append(path)
    return written


def main() -> None:
    for path in write_all():
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
