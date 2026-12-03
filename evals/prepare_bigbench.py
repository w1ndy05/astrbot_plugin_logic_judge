"""Read a local BIG-bench snapshot and create an in-memory evaluation view.

This file intentionally does not copy or emit benchmark examples. The caller
may point it at BIG-bench's Apache-2.0 ``task.json`` and stream records into an
authorized evaluation runner. Do not use test examples for prompt tuning.
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from pathlib import Path


def iter_records(task_file: Path) -> Iterator[dict]:
    task = json.loads(task_file.read_text(encoding="utf-8"))
    for index, example in enumerate(task.get("examples", [])):
        scores = example.get("target_scores", {})
        yield {
            "external_id": f"bigbench-logical-fallacy-{index:04d}",
            "text": example.get("input", ""),
            "gold_validity": max(scores, key=scores.get) if scores else None,
            "source": "google/BIG-bench logical_fallacy_detection (Apache-2.0)",
        }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("task_json", type=Path)
    parser.add_argument("--count-only", action="store_true")
    args = parser.parse_args()
    records = iter_records(args.task_json)
    if args.count_only:
        print(sum(1 for _ in records))
    else:
        for record in records:
            print(json.dumps(record, ensure_ascii=False))


if __name__ == "__main__":
    main()
