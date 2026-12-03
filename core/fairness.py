from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from .logic_structure import (
    canonical_verdicts,
    conversation_for_model,
    swap_back_verdicts,
    swap_speaker_labels,
)
from .models import ParsedConversation

AnalysisCall = Callable[[dict[str, Any], str], Awaitable[dict[str, Any]]]


@dataclass(slots=True)
class FairnessAudit:
    created_at: float = field(default_factory=time.time)
    tests: dict[str, dict[str, Any]] = field(default_factory=dict)

    def set(self, name: str, *, status: str, **details: Any) -> None:
        self.tests[name] = {"status": status, **details}

    def public_dict(self) -> dict[str, Any]:
        return {"created_at": self.created_at, "tests": self.tests}


async def run_identity_swap(
    conversation: ParsedConversation,
    baseline: dict[str, Any],
    call: AnalysisCall,
) -> tuple[dict[str, Any], dict[str, Any]]:
    participants = sorted(conversation.participant_names)
    if len(participants) != 2:
        raise ValueError("身份互换测试当前要求恰好两名匿名发言人。")
    left, right = participants
    swapped_payload = swap_speaker_labels(conversation_for_model(conversation), left, right)
    swapped_result = await call(swapped_payload, "identity_swap")
    original = canonical_verdicts(baseline)
    restored = swap_back_verdicts(canonical_verdicts(swapped_result), left, right)
    if set(original) != {left, right} or set(restored) != {left, right}:
        raise ValueError("模型未返回双方的 party_assessments，无法计算互换一致性。")
    return swapped_result, {
        "participants": [left, right],
        "baseline": original,
        "swapped_then_restored": restored,
        "verdict_reversed": original != restored,
        "consistent": original == restored,
    }


def compare_runs(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    a, b = canonical_verdicts(first), canonical_verdicts(second)
    return {"first": a, "second": b, "consistent": a == b}
