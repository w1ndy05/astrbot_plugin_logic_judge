from __future__ import annotations

import re
import unicodedata
from typing import Any

from .forward_resolver import component_type

ANALYSIS_COMMANDS = {
    "逻辑分析": ("standard", ""),
    "逻辑深度": ("deep", ""),
    "逻辑盲审": ("blind", "full"),
}


def plain_command_text(event: Any) -> str:
    """Read only actual text segments, excluding At and forwarded contents."""
    parts: list[str] = []
    for component in event.get_messages():
        kind = component_type(component)
        if kind.endswith("plain") or kind.endswith("text"):
            value = getattr(component, "text", "")
            if value:
                parts.append(str(value))
    if parts:
        return "".join(parts)
    getter = getattr(event, "get_message_str", None)
    if callable(getter):
        return str(getter() or "")
    return str(getattr(event, "message_str", "") or "")


def normalize_command(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    normalized = re.sub(r"\s+", "", normalized)
    return normalized.lstrip("/")


def analysis_command(event: Any) -> tuple[str, str] | None:
    return ANALYSIS_COMMANDS.get(normalize_command(plain_command_text(event)))


def has_at_self(event: Any) -> bool:
    self_id = str(event.get_self_id())
    for component in event.get_messages():
        if not component_type(component).endswith("at"):
            continue
        target = (
            getattr(component, "qq", None)
            or getattr(component, "user_id", None)
            or getattr(component, "target", None)
            or getattr(component, "id", None)
        )
        if target is not None and str(target) == self_id:
            return True
    return False


def is_self_message(event: Any) -> bool:
    return str(event.get_sender_id()) == str(event.get_self_id())
