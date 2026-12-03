from __future__ import annotations

from copy import deepcopy
from typing import Any

from .models import ParsedConversation

RELATION_TYPES = {
    "supports",
    "attacks",
    "rebuts",
    "qualifies",
    "contradicts",
    "answers",
}


def swap_speaker_labels(payload: dict[str, Any], left: str = "A", right: str = "B") -> dict[str, Any]:
    """Return a label-swapped copy while preserving message order and text."""
    result = deepcopy(payload)
    for message in result.get("messages", []):
        label = message.get("speaker_id")
        if label == left:
            message["speaker_id"] = right
        elif label == right:
            message["speaker_id"] = left
    participants = result.get("participants", [])
    result["participants"] = [right if item == left else left if item == right else item for item in participants]
    return result


def conversation_for_model(conversation: ParsedConversation) -> dict[str, Any]:
    """Expose only anonymous, current-dispute data to the model."""
    return conversation.llm_payload()


def canonical_verdicts(result: dict[str, Any]) -> dict[str, str]:
    verdicts: dict[str, str] = {}
    for party in result.get("party_assessments", []):
        if isinstance(party, dict) and party.get("speaker_id"):
            verdicts[str(party["speaker_id"])] = str(party.get("overall", "unknown"))
    return verdicts


def swap_back_verdicts(verdicts: dict[str, str], left: str = "A", right: str = "B") -> dict[str, str]:
    restored = dict(verdicts)
    restored[left] = verdicts.get(right, "unknown")
    restored[right] = verdicts.get(left, "unknown")
    return restored
