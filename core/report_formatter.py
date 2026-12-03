from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from .models import ParsedConversation

OVERALL_FALLBACKS = {
    "sound": "现有记录中的主要论证结构较为完整，前提与结论的衔接基本合理。",
    "mostly_sound": "现有记录中的主要观点有一定论证支持，但部分环节仍需要补充限定或证据。",
    "mixed": "现有记录中既有能够支持观点的内容，也有需要进一步澄清或补强的推理环节。",
    "mostly_unsound": "现有记录中的部分核心结论尚未得到所列前提的充分支持，需要缩小结论范围或补充证据。",
    "insufficient": "现有记录不足以对其整体论证作出更具体的评价。",
}


def record_number(message_id: str) -> int | None:
    match = re.fullmatch(r"M(\d+)", str(message_id))
    return int(match.group(1)) if match else None


def finding_message_ids(item: dict[str, Any]) -> list[str]:
    values = item.get("message_ids")
    if not isinstance(values, list) or not values:
        values = [item.get("message_id")]
    unique: list[str] = []
    for value in values:
        text = str(value or "")
        if text and text not in unique:
            unique.append(text)
    return sorted(unique, key=lambda value: record_number(value) or 10**9)


def format_record_numbers(message_ids: Iterable[str]) -> str:
    numbers = sorted({number for message_id in message_ids if (number := record_number(message_id)) is not None})
    if not numbers:
        return "记录序号未知"
    groups: list[tuple[int, int]] = []
    start = previous = numbers[0]
    for number in numbers[1:]:
        if number == previous + 1:
            previous = number
            continue
        groups.append((start, previous))
        start = previous = number
    groups.append((start, previous))
    pieces = [str(start) if start == end else f"{start}—{end}" for start, end in groups]
    return f"记录第{'、'.join(pieces)}条"


def _quotes(item: dict[str, Any]) -> list[tuple[str, str]]:
    values = item.get("quotes")
    result: list[tuple[str, str]] = []
    if isinstance(values, list):
        for value in values:
            if isinstance(value, dict) and value.get("quote"):
                result.append((str(value.get("message_id", "")), str(value["quote"])))
    if not result and item.get("quote"):
        result.append((str(item.get("message_id", "")), str(item["quote"])))
    return result


def _rewritten_expression(value: Any) -> str:
    text = str(value or "").strip()
    if len(text) >= 2 and text[0] in {"“", '"'} and text[-1] in {"”", '"'}:
        text = text[1:-1].strip()
    return f"“{text}”" if text else "“现有信息不足，需补充相关事实后再作判断。”"


def _assessment(item: dict[str, Any] | None) -> str:
    if not item:
        return OVERALL_FALLBACKS["insufficient"]
    assessment = str(item.get("assessment", "")).strip()
    if assessment and assessment not in OVERALL_FALLBACKS:
        return assessment
    strengths = [str(value).strip() for value in item.get("strengths", []) if str(value).strip()]
    problems = [str(value).strip() for value in item.get("problems", []) if str(value).strip()]
    parts: list[str] = []
    if strengths:
        parts.append("较合理之处包括" + "；".join(strengths))
    if problems:
        parts.append("仍需注意" + "；".join(problems))
    if parts:
        return "，".join(parts) + "。"
    return OVERALL_FALLBACKS.get(str(item.get("overall", "")), OVERALL_FALLBACKS["insufficient"])


def format_report(result: dict[str, Any], conversation: ParsedConversation) -> str:
    """Render the stable public template without leaking internal message IDs."""
    lines = [f"{label}：{nickname}" for label, nickname in conversation.participant_names.items()]
    lines.append("\n一、逻辑问题")
    findings = result.get("findings", [])
    if findings:
        for index, item in enumerate(findings, 1):
            label = str(item.get("speaker_id", "?"))
            fallacy = str(item.get("fallacy_name", "未分类推理问题"))
            message_ids = finding_message_ids(item)
            lines.append(f"\n{index}. {label}：{fallacy}（{format_record_numbers(message_ids)}）")
            quotes = _quotes(item)
            if len(quotes) == 1:
                lines.append(f"\n原文：“{quotes[0][1]}”")
            elif quotes:
                lines.append("\n原文：")
                for message_id, quote in quotes:
                    number = record_number(message_id)
                    prefix = f"记录第{number}条" if number is not None else "相关记录"
                    lines.append(f"{prefix}：“{quote}”")
            lines.append(f"\n谬误分析：{str(item.get('mechanism', '')).strip()}")
            lines.append(f"\n如何合理化阐述：{_rewritten_expression(item.get('suggestion'))}")
    else:
        lines.append("\n未发现能够根据当前聊天记录明确认定的逻辑谬误。")

    lines.append("\n二、综合评价")
    assessments = {
        str(item.get("speaker_id")): item
        for item in result.get("party_assessments", [])
        if isinstance(item, dict) and item.get("speaker_id")
    }
    for label in conversation.participant_names:
        lines.append(f"\n{label}：{_assessment(assessments.get(label))}")
    return "\n".join(lines)


def split_text(text: str, limit: int = 3500) -> list[str]:
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if current and len(current) + len(line) > limit:
            chunks.append(current.rstrip())
            current = ""
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        current += line
    if current:
        chunks.append(current.rstrip())
    return chunks
