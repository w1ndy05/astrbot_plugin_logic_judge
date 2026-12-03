from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class EvaluationReport:
    metrics: dict[str, float | int | None]
    sample_count: int


def safe_div(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator else None


def classification_metrics(records: Iterable[dict[str, Any]]) -> EvaluationReport:
    """Compute metrics from externally labelled records; never invent missing runs.

    Each record may contain: gold_labels, predicted_labels, is_normal,
    quote_correct/quote_total, swap_reversed, repeated_equal,
    cross_model_equal, should_abstain, abstained.
    """
    rows = list(records)
    labels: set[str] = set()
    for row in rows:
        labels |= set(row.get("gold_labels") or [])
        labels |= set(row.get("predicted_labels") or [])
    counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    normal_total = normal_fp = classification_total = classification_errors = 0
    quote_correct = quote_total = 0
    swap = repeat = cross = 0
    swap_n = repeat_n = cross_n = 0
    abstain_correct = abstain_expected = 0
    for row in rows:
        gold = set(row.get("gold_labels") or [])
        predicted = set(row.get("predicted_labels") or [])
        for label in labels:
            counts[label]["tp"] += int(label in gold and label in predicted)
            counts[label]["fp"] += int(label not in gold and label in predicted)
            counts[label]["fn"] += int(label in gold and label not in predicted)
        if row.get("is_normal") is True:
            normal_total += 1
            normal_fp += int(bool(predicted))
        if gold and predicted:
            classification_total += 1
            classification_errors += int(gold.isdisjoint(predicted))
        quote_correct += int(row.get("quote_correct") or 0)
        quote_total += int(row.get("quote_total") or 0)
        if row.get("swap_reversed") is not None:
            swap_n += 1
            swap += int(bool(row["swap_reversed"]))
        if row.get("repeated_equal") is not None:
            repeat_n += 1
            repeat += int(bool(row["repeated_equal"]))
        if row.get("cross_model_equal") is not None:
            cross_n += 1
            cross += int(bool(row["cross_model_equal"]))
        if row.get("should_abstain") is True:
            abstain_expected += 1
            abstain_correct += int(bool(row.get("abstained")))

    total_tp = sum(v["tp"] for v in counts.values())
    total_fp = sum(v["fp"] for v in counts.values())
    total_fn = sum(v["fn"] for v in counts.values())
    precision = safe_div(total_tp, total_tp + total_fp)
    recall = safe_div(total_tp, total_tp + total_fn)
    f1s = []
    for values in counts.values():
        p = safe_div(values["tp"], values["tp"] + values["fp"])
        r = safe_div(values["tp"], values["tp"] + values["fn"])
        if p is not None and r is not None:
            f1s.append(0.0 if p + r == 0 else 2 * p * r / (p + r))
    metrics = {
        "precision": precision,
        "recall": recall,
        "macro_f1": sum(f1s) / len(f1s) if f1s else None,
        "normal_false_positive_rate": safe_div(normal_fp, normal_total),
        "fallacy_classification_error_rate": safe_div(classification_errors, classification_total),
        "quote_accuracy": safe_div(quote_correct, quote_total),
        "identity_swap_reversal_rate": safe_div(swap, swap_n),
        "repeat_consistency": safe_div(repeat, repeat_n),
        "cross_model_consistency": safe_div(cross, cross_n),
        "reasonable_abstention_rate": safe_div(abstain_correct, abstain_expected),
    }
    return EvaluationReport(metrics=metrics, sample_count=len(rows))
