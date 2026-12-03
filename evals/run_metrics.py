from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_logic_judge.core.evaluator import classification_metrics


def main() -> None:
    parser = argparse.ArgumentParser(description="Compute Logic Judge metrics from completed labelled runs")
    parser.add_argument("predictions", type=Path, help="JSONL with gold_labels and predicted_labels")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.predictions.read_text(encoding="utf-8").splitlines() if line.strip()]
    report = classification_metrics(rows)
    print(
        json.dumps(
            {"sample_count": report.sample_count, "metrics": report.metrics},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
