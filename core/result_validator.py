from __future__ import annotations

import json
import re
from typing import Any

from .models import ParsedConversation


class ResultValidationError(ValueError):
    pass


def extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError:
        start, end = cleaned.find("{"), cleaned.rfind("}")
        if start < 0 or end <= start:
            raise ResultValidationError("模型没有返回 JSON 对象。") from None
        try:
            value = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ResultValidationError(f"模型 JSON 无法解析：{exc.msg}") from exc
    if not isinstance(value, dict):
        raise ResultValidationError("模型结果必须是 JSON 对象。")
    return value


def validate_result(result: dict[str, Any], conversation: ParsedConversation) -> tuple[dict[str, Any], list[str]]:
    """Validate structure and remove findings whose quotes cannot be verified."""
    warnings: list[str] = []
    source = conversation.source_by_id()
    valid_labels = set(conversation.participant_names)
    result.setdefault("summary", "信息不足，未形成可靠结论。")
    result.setdefault("abstained", False)
    result.setdefault("abstention_reason", "")
    result.setdefault("logical_structure", {"nodes": [], "relations": []})
    result.setdefault("findings", [])
    result.setdefault("party_assessments", [])
    result.setdefault("limitations", [])

    if not isinstance(result["findings"], list):
        raise ResultValidationError("findings 必须是数组。")
    checked: list[dict[str, Any]] = []
    for item in result["findings"]:
        if not isinstance(item, dict):
            continue
        speaker_id = str(item.get("speaker_id", ""))
        if speaker_id not in valid_labels:
            warnings.append("删除了发言人标签无效的判断。")
            continue
        raw_ids = item.get("message_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raw_ids = [item.get("message_id")]
        message_ids = list(dict.fromkeys(str(value or "") for value in raw_ids if value))
        if not message_ids or any(message_id not in source for message_id in message_ids):
            warnings.append("删除了引用未知消息编号的判断。")
            continue
        raw_quotes = item.get("quotes")
        if not isinstance(raw_quotes, list) or not raw_quotes:
            raw_quotes = [{"message_id": item.get("message_id"), "quote": item.get("quote")}]
        quotes: list[dict[str, Any]] = []
        quote_failed = False
        for raw_quote in raw_quotes:
            if not isinstance(raw_quote, dict):
                quote_failed = True
                break
            quote_message_id = str(raw_quote.get("message_id", ""))
            quote = str(raw_quote.get("quote", "")).strip()
            message = source.get(quote_message_id)
            if message is None or not quote or quote not in message.text:
                quote_failed = True
                break
            quotes.append(
                {
                    "message_id": quote_message_id,
                    "quote": quote,
                    "quote_verified": True,
                }
            )
            if quote_message_id not in message_ids:
                message_ids.append(quote_message_id)
        if quote_failed or not quotes:
            warnings.append("删除了无法逐字核对全部原文引文的判断。")
            continue

        primary_message_id = quotes[0]["message_id"]
        if source[primary_message_id].speaker_label != speaker_id:
            warnings.append("发言人归属冲突：删除了主要引文不属于所报发言人的判断。")
            continue

        fallacy_id = str(item.get("fallacy_id", "unclassified"))
        if fallacy_id == "inconsistency":
            same_speaker = all(source[message_id].speaker_label == speaker_id for message_id in message_ids)
            reliable_identity = all(source[message_id].identity_basis != "unresolved" for message_id in message_ids)
            if not same_speaker or not reliable_identity:
                warnings.append("发言人归属冲突：删除了无法确认属于同一人的前提不一致判断。")
                continue

        item["message_ids"] = message_ids
        item["quotes"] = quotes
        item["message_id"] = quotes[0]["message_id"]
        item["quote"] = quotes[0]["quote"]
        item["speaker_id"] = speaker_id
        item["quote_verified"] = True
        item["fallacy_id"] = fallacy_id
        item.setdefault("fallacy_name", "未分类推理问题")
        item.setdefault("mechanism", "")
        item.setdefault("severity", "medium")
        item.setdefault("suggestion", "")
        checked.append(item)
    result["findings"] = checked

    if not isinstance(result["party_assessments"], list):
        result["party_assessments"] = []
    normalized = []
    seen = set()
    for item in result["party_assessments"]:
        if not isinstance(item, dict):
            continue
        label = str(item.get("speaker_id", ""))
        if label not in valid_labels or label in seen:
            continue
        seen.add(label)
        item.setdefault("overall", "mixed")
        item.setdefault("strengths", [])
        item.setdefault("problems", [])
        item.setdefault("assessment", "")
        normalized.append(item)
    for label in conversation.participant_names:
        if label not in seen:
            normalized.append(
                {
                    "speaker_id": label,
                    "overall": "insufficient",
                    "strengths": [],
                    "problems": [],
                    "assessment": "",
                }
            )
    result["party_assessments"] = normalized
    result["validation"] = {
        "quote_checks": len(checked),
        "all_returned_quotes_verified": not warnings,
        "warnings": warnings,
    }
    return result, warnings


def attribution_warnings(warnings: list[str]) -> list[str]:
    return [warning for warning in warnings if warning.startswith("发言人归属冲突：")]


def quote_accuracy(result: dict[str, Any]) -> float | None:
    findings = result.get("findings", [])
    if not findings:
        return None
    return sum(bool(item.get("quote_verified")) for item in findings) / len(findings)
