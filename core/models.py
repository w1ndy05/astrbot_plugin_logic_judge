from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass(slots=True)
class ForwardReference:
    platform_id: str
    group_id: str
    forwarder_id: str
    message_id: str
    forward_id: str
    received_at: float
    processing: bool = False
    processed: bool = False


@dataclass(slots=True)
class AnalysisMessage:
    analysis_id: str
    record_index: int
    speaker_key: str
    speaker_label: str
    nickname: str
    timestamp: int | None
    text: str
    message_type: str = "text"
    source_message_id: str = ""
    reply_to_source_id: str = ""
    reply_to_analysis_id: str = ""
    forward_depth: int = 0
    nesting_path: tuple[int, ...] = ()
    normalized_nickname: str = ""
    identity_basis: str = "unresolved"
    identity_uncertain: bool = False
    sender_source: str = ""
    content_missing: bool = False
    raw_segments: list[dict[str, Any]] = field(default_factory=list, repr=False)

    def llm_dict(self) -> dict[str, Any]:
        """Return the privacy-minimized representation sent to the model."""
        return {
            "message_id": self.analysis_id,
            "record_index": self.record_index,
            "speaker_id": self.speaker_label,
            "time": self.timestamp,
            "text": self.text,
            "message_type": self.message_type,
            "reply_to": self.reply_to_analysis_id or None,
            "forward_depth": self.forward_depth,
            "content_missing": self.content_missing,
        }


@dataclass(slots=True)
class ParsedConversation:
    messages: list[AnalysisMessage]
    participant_names: dict[str, str]
    warnings: list[str] = field(default_factory=list)
    truncated: bool = False
    diagnostics: list[dict[str, Any]] = field(default_factory=list, repr=False)
    raw_identity_count: int = 0

    def llm_payload(self) -> dict[str, Any]:
        return {
            "participants": sorted(self.participant_names),
            "messages": [message.llm_dict() for message in self.messages],
            "warnings": list(self.warnings),
            "truncated": self.truncated,
        }

    def source_by_id(self) -> dict[str, AnalysisMessage]:
        return {message.analysis_id: message for message in self.messages}

    def speaker_diagnostic_summary(self) -> dict[str, Any]:
        payload = self.llm_payload()
        return {
            "raw_protocol_identities": self.raw_identity_count,
            "parsed_identities": len({message.speaker_key for message in self.messages}),
            "abc_labels": len(self.participant_names),
            "llm_participants": len(payload["participants"]),
            "messages": len(self.messages),
        }


@dataclass(slots=True)
class AnalysisRecord:
    analysis_id: str
    created_at: float
    result: dict[str, Any]
    conversation: ParsedConversation
    mode: str

    def public_dict(self) -> dict[str, Any]:
        return {
            "analysis_id": self.analysis_id,
            "created_at": datetime.fromtimestamp(self.created_at, tz=timezone.utc).isoformat(),
            "result": self.result,
            "mode": self.mode,
        }


def dataclass_dict(value: Any) -> dict[str, Any]:
    return asdict(value)
